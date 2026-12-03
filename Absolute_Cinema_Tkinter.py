"""Absolute Cinema — aplikasi loket Tkinter dan PostgreSQL untuk proyek OOP.

Jalankan kelompok_XX_database.sql di DBeaver terlebih dahulu.
Windows: python -m pip install psycopg2-binary bcrypt
         python Absolute_Cinema_Tkinter.py
"""

from __future__ import annotations

import math
import os
import random
import re
import tkinter as tk
from abc import ABC, abstractmethod
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal
from time import monotonic
from tkinter import font as tkfont, messagebox, ttk
from typing import Callable

try:
    import bcrypt
    import psycopg2
    from psycopg2 import sql
    from psycopg2.extras import Json, RealDictCursor
except ImportError as exc:
    raise SystemExit(
        "Pasang dependensi pada Python yang sama: " "python -m pip install psycopg2-binary bcrypt"
    ) from exc


# Model domain. Seluruh nilai uang memakai Decimal.
class AturanBooking(ValueError):
    """Pesan aturan bisnis yang aman ditampilkan ke pengguna."""


class ItemPesanan(ABC):
    @abstractmethod
    def subtotal(self) -> Decimal:
        """Kembalikan biaya untuk satu baris pembelian."""


@dataclass(frozen=True)
class Tiket(ItemPesanan):
    kursi: str
    harga: Decimal

    def subtotal(self) -> Decimal:
        return self.harga


@dataclass(frozen=True)
class SnackPesanan(ItemPesanan):
    kode: int
    nama: str
    harga: Decimal
    jumlah: int

    def subtotal(self) -> Decimal:
        return self.harga * self.jumlah


def urutan_kursi(nomor):
    bagian = re.fullmatch(r"(.*?)(\d+)", nomor)
    return (bagian[1], int(bagian[2])) if bagian else (nomor, 0)


class Keranjang:
    def __init__(self, jadwal: int, harga: Decimal):
        self.__jadwal = jadwal
        self.__harga = Decimal(harga)
        self.__tiket: dict[str, Tiket] = {}
        self.__snack: dict[int, SnackPesanan] = {}

    @property
    def jadwal(self):
        return self.__jadwal

    @property
    def kursi(self):
        return tuple(sorted(self.__tiket, key=urutan_kursi))

    @property
    def snack(self):
        return tuple(self.__snack.values())

    @property
    def items(self) -> tuple[ItemPesanan, ...]:
        return tuple(self.__tiket.values()) + self.snack

    def pilih_kursi(self, nomor: str):
        if not nomor or len(nomor) > 5:
            raise AturanBooking("Nomor kursi tidak valid.")
        if nomor in self.__tiket:
            del self.__tiket[nomor]
        else:
            self.__tiket[nomor] = Tiket(nomor, self.__harga)

    def atur_snack(self, kode, nama, harga, jumlah):
        if type(jumlah) is not int or not 0 <= jumlah <= 99:
            raise AturanBooking("Jumlah snack harus antara 0 dan 99.")
        if jumlah:
            self.__snack[kode] = SnackPesanan(kode, nama, Decimal(harga), jumlah)
        else:
            self.__snack.pop(kode, None)

    def total(self) -> Decimal:
        return sum((item.subtotal() for item in self.items), Decimal(0))


@dataclass(frozen=True)
class Pengguna:
    kode: int
    nama: str
    email: str


class BioskopDB:
    """Satu transaksi per operasi pengguna. Data yang ditampilkan berasal dari PostgreSQL."""

    def __init__(self, host, port, database, user, password, skema="kelompok_xx"):
        if not skema or "\x00" in skema or len(skema.encode("utf-8")) > 63:
            raise AturanBooking("Isi nama skema proyek seperti yang tertera di DBeaver.")
        self.__skema = skema
        self.__atur_skema = sql.SQL("SET LOCAL search_path TO pg_catalog, {}, pg_temp").format(
            sql.Identifier(skema)
        )
        self.__opsi = dict(
            host=host,
            port=port,
            dbname=database,
            user=user,
            password=password,
            connect_timeout=5,
            application_name="Absolute Cinema Tk",
            options="-c timezone=Asia/Jakarta",
        )

    @contextmanager
    def transaksi(self):
        try:
            with closing(psycopg2.connect(**self.__opsi)) as koneksi:
                with koneksi, koneksi.cursor(cursor_factory=RealDictCursor) as kursor:
                    kursor.execute(self.__atur_skema)
                    yield kursor
        except psycopg2.Error as exc:
            if exc.pgcode == "45000":
                raise AturanBooking(exc.diag.message_primary) from exc
            raise

    def periksa(self):
        with self.transaksi() as c:
            c.execute(
                """SELECT current_database() AS db, inet_server_addr() AS alamat,
                          inet_server_port() AS port, to_regclass('pemesanan')::oid AS oid_pesanan"""
            )
            info = c.fetchone()
            c.execute(
                """SELECT p.proname, cfg.option_value AS jalur
                   FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                   LEFT JOIN LATERAL pg_options_to_table(p.proconfig) cfg
                     ON cfg.option_name = 'search_path'
                   WHERE n.nspname = %s AND p.prokind = 'p' AND p.proname IN
                     ('pr_tambah_jadwal','pr_cek_kursi','pr_buat_pemesanan','pr_bayar_pemesanan')""",
                (self.__skema,),
            )
            prosedur = c.fetchall()
            if not info["oid_pesanan"] or len({r["proname"] for r in prosedur}) != 4:
                raise AturanBooking(
                    f"Periksa database {info['db']} dan skema {self.__skema}. Loket memerlukan tabel "
                    "pemesanan dan empat prosedur pr_ dari kelompok_XX_database.sql."
                )
            # Setelah ALTER SCHEMA, prosedur dapat masih menunjuk tabel di skema lama.
            for jalur in {r["jalur"] for r in prosedur if r["jalur"]}:
                c.execute("SELECT pg_catalog.set_config('search_path', %s, true)", (jalur,))
                c.execute("SELECT pg_catalog.to_regclass('pemesanan')::oid AS oid")
                if c.fetchone()["oid"] != info["oid_pesanan"]:
                    raise AturanBooking(
                        f"Prosedur di {self.__skema} memakai tujuan tabel lain. "
                        "Samakan skema pada SET search_path di definisi prosedur dengan skema proyek."
                    )
            alamat = info["alamat"] or self.__opsi["host"]
            port = info["port"] or self.__opsi["port"]
            if ":" in alamat:
                alamat = f"[{alamat}]"
            return f"{alamat}:{port}  /  {info['db']}  /  {self.__skema}"

    def agenda(self):
        with self.transaksi() as c:
            c.execute(
                """SELECT j.*,f.judul_film,f.genre,f.durasi_menit,f.sinopsis,st.nama_studio,st.tipe_studio
                         FROM jadwal_tayang j JOIN film f USING(id_film) JOIN studio st USING(id_studio)
                         WHERE j.waktu_mulai>fn_sekarang_wib()
                         ORDER BY j.waktu_mulai,st.nama_studio,j.id_jadwal"""
            )
            return c.fetchall()

    def katalog(self):
        with self.transaksi() as c:
            c.execute("SELECT * FROM film ORDER BY id_film")
            return c.fetchall()

    def daftar(self, nama, email, sandi):
        nama, email = nama.strip(), email.strip().lower()
        if (
            not 1 <= len(nama) <= 100
            or len(email) > 254
            or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)
        ):
            raise AturanBooking("Isi nama dan alamat email yang valid.")
        raw = sandi.encode()
        if len(sandi) < 8 or len(raw) > 72:
            raise AturanBooking("Gunakan minimal 8 karakter dan maksimal 72 byte untuk kata sandi.")
        hashed = bcrypt.hashpw(raw, bcrypt.gensalt()).decode()
        try:
            with self.transaksi() as c:
                c.execute("SELECT 1 FROM pengguna WHERE lower(email)=%s", (email,))
                if c.fetchone():
                    raise AturanBooking("Email sudah terdaftar. Silakan masuk.")
                c.execute(
                    """INSERT INTO pengguna(nama,email,password_hash) VALUES(%s,%s,%s)
                             RETURNING id_pengguna""",
                    (nama, email, hashed),
                )
                return Pengguna(c.fetchone()["id_pengguna"], nama, email)
        except psycopg2.errors.UniqueViolation as exc:
            raise AturanBooking("Email sudah terdaftar. Silakan masuk.") from exc

    def masuk(self, email, sandi):
        with self.transaksi() as c:
            c.execute("SELECT * FROM pengguna WHERE lower(email)=%s", (email.strip().lower(),))
            baris = c.fetchone()
        raw = sandi.encode()
        try:
            cocok = baris and len(raw) <= 72 and bcrypt.checkpw(raw, baris["password_hash"].encode())
        except ValueError:
            cocok = False
        if not cocok:
            raise AturanBooking("Email atau kata sandi tidak cocok.")
        return Pengguna(baris["id_pengguna"], baris["nama"], baris["email"])

    def denah(self, jadwal):
        with self.transaksi() as c:
            c.execute("CALL pr_cek_kursi(%s,'denah_loket')", (jadwal,))
            c.execute("FETCH ALL FROM denah_loket")
            kursi = sorted(c.fetchall(), key=lambda x: urutan_kursi(x["nomor_kursi"]))
            c.execute("SELECT * FROM snack ORDER BY id_snack")
            return kursi, c.fetchall()

    def reservasi(self, pemilik: Pengguna, keranjang: Keranjang):
        daftar = [{"id_snack": x.kode, "jumlah": x.jumlah} for x in keranjang.snack]
        with self.transaksi() as c:
            c.execute(
                "CALL pr_buat_pemesanan(%s,%s,%s::jsonb,%s::jsonb,NULL)",
                (pemilik.kode, keranjang.jadwal, Json(list(keranjang.kursi)), Json(daftar)),
            )
            kode = c.fetchone()["p_pesanan_baru"]
            # Harga yang dilihat pelanggan harus sama dengan snapshot tiap baris di DB.
            c.execute("SELECT nomor_kursi,harga_satuan FROM detail_pemesanan WHERE id_pemesanan=%s", (kode,))
            tiket_db = {r["nomor_kursi"]: r["harga_satuan"] for r in c.fetchall()}
            c.execute("SELECT id_snack,harga_satuan FROM detail_snack WHERE id_pemesanan=%s", (kode,))
            snack_db = {r["id_snack"]: r["harga_satuan"] for r in c.fetchall()}
            if tiket_db != {
                t.kursi: t.harga for t in keranjang.items if isinstance(t, Tiket)
            } or snack_db != {s.kode: s.harga for s in keranjang.snack}:
                raise AturanBooking("Harga telah berubah. Buka ulang program untuk melihat harga baru.")
        # Di sini transaksi reservasi sudah berhasil di-commit oleh konteks koneksi.
        return kode

    def bayar(self, pemilik, kode, nominal):
        with self.transaksi() as c:
            c.execute("CALL pr_bayar_pemesanan(%s,%s,%s,'SIMULASI',NULL)", (pemilik.kode, kode, nominal))
            return c.fetchone()["p_hasil"]

    def batalkan(self, pemilik, kode):
        with self.transaksi() as c:
            c.execute(
                """UPDATE pemesanan SET status_pemesanan=CASE WHEN batas_waktu_bayar<=fn_sekarang_wib()
                            THEN 'KEDALUWARSA' ELSE 'DIBATALKAN' END
                         WHERE id_pemesanan=%s AND id_pengguna=%s AND status_pemesanan='MENUNGGU'
                         RETURNING status_pemesanan""",
                (kode, pemilik.kode),
            )
            baris = c.fetchone()
            if not baris:
                raise AturanBooking("Pesanan sudah ditutup atau tidak tersedia untuk akun ini.")
            return baris["status_pemesanan"]

    def _lepas_yang_habis(self, c, uid):
        c.execute(
            """UPDATE pemesanan SET status_pemesanan='KEDALUWARSA'
                     WHERE id_pengguna=%s AND status_pemesanan='MENUNGGU'
                     AND batas_waktu_bayar<=fn_sekarang_wib()""",
            (uid,),
        )

    def riwayat(self, pemilik):
        with self.transaksi() as c:
            self._lepas_yang_habis(c, pemilik.kode)
            c.execute(
                """SELECT p.id_pemesanan,p.total_harga,p.status_pemesanan,p.tanggal_pemesanan,
                         min(f.judul_film) AS judul_film,count(d.nomor_kursi) AS jumlah
                         FROM pemesanan p LEFT JOIN detail_pemesanan d USING(id_pemesanan)
                         LEFT JOIN jadwal_tayang j USING(id_jadwal) LEFT JOIN film f USING(id_film)
                         WHERE p.id_pengguna=%s GROUP BY p.id_pemesanan ORDER BY p.id_pemesanan DESC""",
                (pemilik.kode,),
            )
            return c.fetchall()

    def rincian(self, pemilik, kode):
        with self.transaksi() as c:
            self._lepas_yang_habis(c, pemilik.kode)
            c.execute(
                """SELECT p.*,fn_sekarang_wib() AS waktu_server,b.status_pembayaran,b.waktu_bayar,b.metode_pembayaran
                         FROM pemesanan p LEFT JOIN pembayaran b USING(id_pemesanan)
                         WHERE p.id_pemesanan=%s AND p.id_pengguna=%s""",
                (kode, pemilik.kode),
            )
            head = c.fetchone()
            if not head:
                raise AturanBooking("Pesanan tidak ditemukan untuk akun ini.")
            # Kueri portabel untuk mengecek ID ini dari sesi DBeaver yang terpisah.
            head["sql_dbeaver"] = sql.SQL(
                """SELECT current_database() AS database_aktif, inet_server_addr() AS ip_server,
       inet_server_port() AS port_server, {skema_teks} AS skema,
       p.id_pemesanan, p.status_pemesanan, p.total_harga,
       (SELECT string_agg(d.nomor_kursi, ', ' ORDER BY d.nomor_kursi)
        FROM {skema}.detail_pemesanan d WHERE d.id_pemesanan = p.id_pemesanan) AS kursi,
       b.status_pembayaran, b.total_pembayaran, tiket.id AS id_dicari,
       CASE WHEN current_database() <> tiket.db THEN 'DATABASE BERBEDA'
            WHEN p.id_pemesanan IS NULL THEN 'PESANAN BELUM COCOK'
            ELSE 'DITEMUKAN' END AS hasil_cek
FROM (VALUES ({db}, {kode}, {pemilik}, {dibuat})) AS tiket(db, id, pemilik, dibuat)
LEFT JOIN {skema}.pemesanan p ON current_database() = tiket.db
    AND p.id_pemesanan = tiket.id AND p.id_pengguna = tiket.pemilik
    AND p.tanggal_pemesanan = tiket.dibuat
LEFT JOIN {skema}.pembayaran b USING (id_pemesanan);"""
            ).format(
                skema_teks=sql.Literal(self.__skema),
                skema=sql.Identifier(self.__skema),
                db=sql.Literal(c.connection.info.dbname),
                kode=sql.Literal(kode),
                pemilik=sql.Literal(pemilik.kode),
                dibuat=sql.Literal(head["tanggal_pemesanan"]),
            ).as_string(c)
            c.execute(
                """SELECT d.nomor_kursi,d.harga_satuan,f.judul_film,j.waktu_mulai,st.nama_studio
                         FROM detail_pemesanan d JOIN jadwal_tayang j USING(id_jadwal)
                         JOIN film f USING(id_film) JOIN studio st ON st.id_studio=j.id_studio
                         WHERE d.id_pemesanan=%s ORDER BY d.nomor_kursi""",
                (kode,),
            )
            tiket = c.fetchall()
            c.execute(
                """SELECT s.jenis_snack,d.jumlah,d.harga_satuan FROM detail_snack d
                         JOIN snack s USING(id_snack) WHERE id_pemesanan=%s ORDER BY d.id_snack""",
                (kode,),
            )
            return head, tiket, c.fetchall()


# Bahasa tampilan dan tema.
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
BG, PANEL, LIFT, LINE = "#101b1c", "#182829", "#233739", "#375254"
INK, MUTED, ACCENT, CREAM, DARK = "#f7f5e8", "#b1c4bd", "#ffbe79", "#f1e8d6", "#182422"
DANGER = "#ffaaa2"


def tanggal(hari):
    return f"{HARI[hari.weekday()]}, {hari.day} {BULAN[hari.month-1]} {hari.year}"


def rupiah(harga):
    n = Decimal(harga)
    return "Rp" + (f"{n:,.0f}" if n == n.to_integral() else f"{n:,.2f}").translate(str.maketrans(",.", ".,"))


def jam(h):
    return h.strftime("%H.%M")


def pesan_gagal(exc):
    if isinstance(exc, AturanBooking):
        return str(exc)
    if isinstance(exc, psycopg2.OperationalError):
        return "Koneksi PostgreSQL gagal. Periksa server, nama database, user dan kata sandi di DBeaver."
    if isinstance(exc, psycopg2.Error):
        return exc.diag.message_primary or "Operasi database gagal. Periksa koneksi."
    return str(exc)


def warna(a, b, rasio):
    ca = bytes.fromhex(a[1:])
    cb = bytes.fromhex(b[1:])
    return "#" + "".join(f"{round(x*(1-rasio)+y*rasio):02x}" for x, y in zip(ca, cb))


# Ilustrasi vektor asli. Seluruh poster digambar di Canvas dan ikut dalam file Python ini.
POSTER = {
    "Langit di Atas Kota": ("kota", "#bd704f", "#ffcf80", "#233f44"),
    "Jejak Pagi": ("hutan", "#6c927d", "#edb979", "#183a35"),
    "Orbit Terakhir": ("orbit", "#537885", "#ffbd82", "#172a3e"),
    "Pasang Selatan": ("laut", "#659499", "#ead19b", "#174858"),
    "Surat dari Lantai Tiga": ("surat", "#cd8c85", "#ffdcaf", "#603e48"),
    "Arsip Tengah Malam": ("arsip", "#5f637e", "#e5b187", "#23273e"),
    "Frekuensi Biru": ("radio", "#528b9c", "#edbf84", "#173c59"),
    "Kota Lipat": ("lipat", "#d69866", "#f3dca3", "#4e5c59"),
    "Sisa Bara": ("bara", "#ad6250", "#ffd17d", "#502e36"),
    "Taman Setelah Hujan": ("taman", "#81a480", "#e8d787", "#304a42"),
    "Peron Tujuh": ("peron", "#8f7986", "#efc490", "#39394b"),
    "Senandung Utara": ("gunung", "#758a9b", "#f1cb94", "#35495b"),
}


class Poster(tk.Canvas):
    def __init__(self, parent, judul, tinggi=185):
        super().__init__(parent, height=tinggi, width=140, highlightthickness=0, bg=PANEL)
        self.judul = judul
        self.bind("<Configure>", self.lukis)

    def lukis(self, event):
        w, h = event.width, event.height
        if min(w, h) < 5:
            return
        self.delete("all")
        motif, langit, mentari, bayangan = POSTER.get(self.judul, ("gunung", "#758a9b", "#f1cb94", "#35495b"))

        def coords(points):
            return [v for x, y in points for v in (x * w, y * h)]

        def poly(points, fill):
            self.create_polygon(*coords(points), fill=fill, outline="")

        def garis(points, fill, tebal=1):
            self.create_line(*coords(points), fill=fill, width=tebal)

        def box(x, y, xx, yy, c):
            self.create_rectangle(x * w, y * h, xx * w, yy * h, fill=c, outline="")

        def disk(x, y, r, c):
            self.create_oval(x * w - r * h, y * h - r * h, x * w + r * h, y * h + r * h, fill=c, outline="")

        rng = random.Random(self.judul)
        for i in range(28):
            box(0, i / 28, 1, (i + 1) / 28 + 0.008, warna(langit, mentari, i / 45))
        sunx = 0.70 if motif not in ("hutan", "peron", "kota") else 0.36
        disk(sunx, 0.38, 0.25, mentari)
        if motif == "orbit":
            for _ in range(45):
                disk(rng.random(), rng.random(), 0.004, CREAM)
            for k in range(4):
                self.create_arc(
                    0.07 * w,
                    (-0.18 + k * 0.045) * h,
                    0.95 * w,
                    (0.76 + k * 0.08) * h,
                    start=184,
                    extent=150,
                    style="arc",
                    outline=bayangan,
                    width=2,
                )
            poly([(-0.1, 1), (0.18, 0.88), (0.43, 0.78), (0.83, 0.87), (1, 0.75), (1, 1)], bayangan)
        elif motif in ("kota", "arsip", "peron", "surat"):
            for layer in range(2):
                n = 16 if layer == 0 else 10
                for i in range(n):
                    x = i / n - 0.015
                    base = 0.69 + 0.18 * layer
                    top = base - rng.uniform(0.10, 0.46)
                    c = warna(langit, bayangan, 0.40 + layer * 0.48)
                    box(x, top, x + 0.08 + layer * 0.045, 1, c)
                    if motif in ("kota", "surat", "arsip"):
                        for k in range(3):
                            for j in range(2):
                                if rng.random() > 0.36:
                                    box(
                                        x + 0.018 + j * 0.023,
                                        top + 0.05 + k * 0.085,
                                        x + 0.027 + j * 0.023,
                                        top + 0.063 + k * 0.085,
                                        mentari,
                                    )
            if motif == "peron":
                poly([(0, 1), (0.63, 0.51), (0.70, 0.51), (1, 1)], bayangan)
                for x in (-0.25, 0.12, 0.85, 1.24):
                    garis([(x, 1), (0.665, 0.51)], mentari, 2)
                for y in (0.65, 0.74, 0.86, 0.96):
                    garis([(0.57 - (y - 0.65), y), (0.73 + (y - 0.65), y)], mentari)
            elif motif == "surat":
                poly([(0.40, 0.45), (0.75, 0.30), (0.78, 0.53), (0.43, 0.69)], mentari)
                garis([(0.40, 0.45), (0.60, 0.55), (0.75, 0.30)], bayangan, 2)
            elif motif == "arsip":
                for i in range(3):
                    poly(
                        [
                            (0.39 + i * 0.04, 0.33 + i * 0.065),
                            (0.73 + i * 0.04, 0.42 + i * 0.065),
                            (0.68 + i * 0.04, 0.50 + i * 0.065),
                            (0.33 + i * 0.04, 0.43 + i * 0.065),
                        ],
                        mentari,
                    )
        elif motif in ("laut", "radio"):
            for k in range(5):
                points = [
                    (i / 36, 0.55 + k * 0.09 + math.sin(i * 0.41 + k * 0.9) * (0.045 + k * 0.003))
                    for i in range(-1, 39)
                ]
                if motif == "laut":
                    poly(points + [(1.1, 1), (-0.1, 1)], warna(langit, bayangan, 0.35 + k * 0.13))
                else:
                    garis(points, bayangan, 2)
            if motif == "laut":
                poly([(0.45, 0.56), (0.56, 0.25), (0.56, 0.54)], CREAM)
                poly([(0.55, 0.56), (0.57, 0.34), (0.63, 0.56)], bayangan)
                poly([(0.42, 0.58), (0.65, 0.58), (0.60, 0.65), (0.46, 0.64)], bayangan)
            else:
                garis([(0.48, 0.93), (0.55, 0.27), (0.63, 0.93)], bayangan, 4)
                for rr in (0.09, 0.16, 0.24):
                    self.create_arc(
                        0.55 * w - rr * h,
                        0.27 * h - rr * h,
                        0.55 * w + rr * h,
                        0.27 * h + rr * h,
                        start=-60,
                        extent=120,
                        style="arc",
                        outline=mentari,
                        width=2,
                    )
        elif motif in ("taman", "bara", "lipat"):
            for k in range(11):
                x = k * 0.11 - 0.02
                top = rng.uniform(0.32, 0.72)
                poly(
                    [(x - 0.13, 1), (x + 0.025, top), (x + 0.18, 1)],
                    warna(langit, bayangan, 0.38 + 0.50 * rng.random()),
                )
                if motif == "lipat":
                    poly([(x + 0.025, top), (x + 0.04, 0.85), (x + 0.18, 1)], warna(bayangan, mentari, 0.35))
                elif motif == "taman":
                    garis([(x, 0.96), (x + 0.05, top)], bayangan, 3)
                    disk(x + 0.05, top, 0.05, warna(mentari, langit, 0.25))
            if motif == "bara":
                for _ in range(35):
                    disk(rng.uniform(0.23, 0.83), rng.uniform(0.10, 0.80), rng.uniform(0.002, 0.011), mentari)
        else:
            for level in range(3):
                pts = (
                    [(-0.1, 1)]
                    + [(i / 8 - 0.04, 0.41 + 0.15 * level + rng.uniform(-0.16, 0.12)) for i in range(10)]
                    + [(1.1, 1)]
                )
                poly(pts, warna(langit, bayangan, 0.32 + 0.31 * level))
            if motif == "hutan":
                for k in range(14):
                    x = k / 13 - 0.03
                    y = rng.uniform(0.39, 0.73)
                    poly([(x - 0.048, 0.93), (x, y), (x + 0.048, 0.93)], bayangan)
                poly(
                    [
                        (0.40, 1),
                        (0.55, 0.79),
                        (0.50, 0.73),
                        (0.57, 0.65),
                        (0.54, 0.73),
                        (0.60, 0.79),
                        (0.51, 1),
                    ],
                    mentari,
                )
            else:
                garis([(0.13, 0.92), (0.37, 0.74), (0.47, 0.77), (0.63, 0.64), (0.84, 0.57)], mentari, 2)
        # Serat cetak dan bingkai tipis menyatukan dua belas ilustrasi.
        for _ in range(min(450, w * h // 160)):
            x, y = rng.random() * w, rng.random() * h
            self.create_line(x, y, x + 1.2, y, fill=warna(langit, mentari, 0.36))
        self.create_rectangle(7, 7, w - 8, h - 8, outline=warna(langit, CREAM, 0.5))


class Loket(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Absolute Cinema  |  Loket")
        self.geometry(f"{min(1180,self.winfo_screenwidth()-36)}x{min(810,self.winfo_screenheight()-70)}")
        self.minsize(800, 520)
        self.configure(bg=BG)
        fonts = set(tkfont.families(self))
        self.sans = next((f for f in ("Segoe UI", "Inter", "DejaVu Sans") if f in fonts), "TkDefaultFont")
        self.serif = next((f for f in ("Georgia", "Liberation Serif", "DejaVu Serif") if f in fonts), "Times")
        self.db = None
        self.user = None
        self.cart = None
        self.shows = []
        self.dates = []
        self.day = None
        self.pilihan_id = None
        self.timer = None
        self.screen = ""
        self.dialog = None
        self.key_buttons = {}
        self.report_callback_exception = self._callback_error

        self.bar = tk.Frame(self, bg=BG)
        self.bar.pack(fill="x", padx=26, pady=(13, 11))
        self.nav_buttons = {}
        self._nav()
        tk.Frame(self, height=1, bg=LINE).pack(fill="x")
        self.shell = tk.Frame(self, bg=BG)
        self.shell.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(self.shell, bg=BG, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self.shell, orient="vertical", command=self.viewport.yview)
        self.scrollbar.pack(side="right", fill="y")
        self.viewport.pack(side="left", fill="both", expand=True)
        self.viewport.configure(yscrollcommand=self.scrollbar.set)
        self.inner = tk.Frame(self.viewport, bg=BG)
        self.window_id = self.viewport.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind(
            "<Configure>", lambda e: self.viewport.configure(scrollregion=self.viewport.bbox("all"))
        )
        self.viewport.bind(
            "<Configure>", lambda e: self.viewport.itemconfigure(self.window_id, width=e.width)
        )
        self.bind_all("<MouseWheel>", self._wheel)
        self.bind_all("<Button-4>", self._wheel)
        self.bind_all("<Button-5>", self._wheel)
        self.koneksi()

    def _wheel(self, event):
        if self.dialog is not None and self.dialog.winfo_exists():
            return
        if self.inner.winfo_height() <= self.viewport.winfo_height():
            return
        arah = -1 if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0 else 1
        self.viewport.yview_scroll(arah * 3, "units")

    def _callback_error(self, jenis, exc, trace):
        if not isinstance(exc, (AturanBooking, psycopg2.Error)):
            import traceback

            traceback.print_exception(jenis, exc, trace)
        messagebox.showerror("Absolute Cinema", pesan_gagal(exc), parent=self.dialog or self)

    def text(self, parent, isi, size=10, *, bold=False, serif=False, fg=INK, bg=None, wrap=0, anchor="w"):
        return tk.Label(
            parent,
            text=isi,
            bg=bg or parent.cget("bg"),
            fg=fg,
            anchor=anchor,
            justify="left",
            bd=0,
            wraplength=wrap,
            font=(self.serif if serif else self.sans, size, "bold" if bold else "normal"),
        )

    def tombol(self, parent, isi, aksi, kind="netral", *, px=13, py=7):
        colors = {
            "utama": (ACCENT, DARK),
            "netral": (LIFT, INK),
            "diam": (parent.cget("bg"), MUTED),
            "aktif": (CREAM, DARK),
            "bahaya": (PANEL, DANGER),
        }
        bg, fg = colors[kind]
        return tk.Button(
            parent,
            text=isi,
            command=aksi,
            bg=bg,
            fg=fg,
            activebackground=warna(bg, INK, 0.13),
            activeforeground=fg,
            relief="flat",
            bd=0,
            padx=px,
            pady=py,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=bg,
            highlightcolor=ACCENT,
            font=(self.sans, 10, "bold" if kind in ("utama", "aktif") else "normal"),
        )

    def field(self, parent, label, default="", secret=False, columns=26):
        self.text(parent, label, 9, bold=True, fg=MUTED).pack(anchor="w", pady=(9, 3))
        var = tk.StringVar(parent, value=default)
        entry = tk.Entry(
            parent,
            textvariable=var,
            show="*" if secret else "",
            width=columns,
            bg=BG,
            fg=INK,
            insertbackground=INK,
            selectbackground=LINE,
            relief="flat",
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=ACCENT,
            font=(self.sans, 11),
        )
        entry.pack(fill="x", ipady=5)
        return var, entry

    def _nav(self):
        for child in self.bar.winfo_children():
            child.destroy()
        self.nav_buttons.clear()
        logo = tk.Canvas(self.bar, bg=BG, width=32, height=31, highlightthickness=0)
        logo.pack(side="left")
        for i in range(3):
            x = 1 + 9 * i
            logo.create_polygon(x, 24, x + 7, 6, x + 13, 6, x + 6, 24, fill=ACCENT, outline="")
        self.text(self.bar, "ABSOLUTE CINEMA", 14, bold=True).pack(side="left", padx=(4, 24))
        if self.db is not None:
            for code, label, cmd in (
                ("program", "Program", self.program),
                ("katalog", "Katalog", self.katalog),
                ("riwayat", "Tiket saya", self.riwayat),
            ):
                b = self.tombol(self.bar, label, cmd, "diam", px=10, py=4)
                b.pack(side="left", padx=2)
                self.nav_buttons[code] = b
            if self.user:
                self.tombol(self.bar, "Keluar", self.keluar, "diam", px=8, py=4).pack(side="right")
                self.text(self.bar, self.user.nama[:22], 10, fg=ACCENT).pack(side="right", padx=6)
            else:
                self.tombol(self.bar, "Masuk / Daftar", lambda: self.autentikasi(), "netral", py=4).pack(
                    side="right"
                )
        else:
            self.text(self.bar, "Koneksi loket", 10, fg=MUTED).pack(side="right")

    def page(self, code):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.screen = code
        for child in self.inner.winfo_children():
            child.destroy()
        for key, b in self.nav_buttons.items():
            b.configure(fg=ACCENT if key == code else MUTED)
        self.viewport.yview_moveto(0)
        p = tk.Frame(self.inner, bg=BG)
        p.pack(fill="x", padx=26, pady=(16, 24))
        self.key_buttons = {}
        return p

    def heading(self, p, title, small=""):
        row = tk.Frame(p, bg=BG)
        row.pack(fill="x", pady=(0, 9))
        self.text(row, title, 29, serif=True).pack(side="left")
        if small:
            self.text(row, small, 10, fg=MUTED).pack(side="right")

    def koneksi(self):
        page = self.page("koneksi")
        page.columnconfigure(0, weight=1, uniform="login")
        page.columnconfigure(1, weight=1, uniform="login")
        art = tk.Frame(page, bg=PANEL)
        art.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        Poster(art, "Langit di Atas Kota", 225).pack(fill="x")
        body = tk.Frame(art, bg=PANEL)
        body.pack(fill="x", padx=24, pady=24)
        self.text(body, "ABSOLUTE CINEMA", 10, bold=True, fg=ACCENT).pack(anchor="w")
        self.text(body, "Loket bioskop", 28, serif=True).pack(anchor="w", pady=(3, 8))
        self.text(
            body,
            "Gunakan koneksi PostgreSQL yang sama dengan DBeaver. Akun penonton dibuat setelah loket terbuka.",
            11,
            wrap=335,
            fg=MUTED,
        ).pack(anchor="w")
        form = tk.Frame(page, bg=PANEL)
        form.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        f = tk.Frame(form, bg=PANEL)
        f.pack(fill="both", expand=True, padx=26, pady=20)
        self.text(f, "Koneksi PostgreSQL", 20, serif=True).pack(anchor="w")
        hp = tk.Frame(f, bg=PANEL)
        hp.pack(fill="x")
        self.fields = {}
        for lab, key, default, col in (("Host", "host", "localhost", 22), ("Port", "port", "5432", 8)):
            sub = tk.Frame(hp, bg=PANEL)
            sub.pack(side="left", fill="x", expand=key == "host", padx=(0, 8) if key == "host" else 0)
            self.fields[key], _ = self.field(sub, lab, os.getenv("PG" + key.upper(), default), columns=col)
        for lab, key, env, default in [
            ("Nama database", "database", "PGDATABASE", "absolute_cinema"),
            ("Skema proyek", "skema", "AC_SCHEMA", "kelompok_xx"),
            ("User PostgreSQL", "user", "PGUSER", "postgres"),
            ("Kata sandi PostgreSQL", "password", "PGPASSWORD", ""),
        ]:
            self.fields[key], entry = self.field(f, lab, os.getenv(env, default), key == "password")
        err = self.text(f, "", 9, fg=DANGER, wrap=340)
        err.pack(anchor="w", pady=(6, 0))

        def sambung():
            vals = {k: v.get() if k == "password" else v.get().strip() for k, v in self.fields.items()}
            try:
                db = BioskopDB(**vals)
                lokasi = db.periksa()
                rows = db.agenda()
            except (psycopg2.Error, AturanBooking) as exc:
                err.configure(text=pesan_gagal(exc))
                return
            self.db = db
            self.lokasi_db = lokasi
            self.title(f"Absolute Cinema  |  {lokasi}")
            self.fields["password"].set("")
            self.shows = rows
            self._nav()
            self.program(False)

        self.key_buttons["sambung"] = self.tombol(f, "Buka loket   →", sambung, "utama")
        self.key_buttons["sambung"].pack(anchor="w", pady=(6, 0))
        entry.bind("<Return>", lambda e: sambung())

    def autentikasi(self, lanjut: Callable | None = None):
        if self.user:
            if lanjut:
                lanjut()
            return
        if self.dialog is not None and self.dialog.winfo_exists():
            self.dialog.lift()
            return
        win = tk.Toplevel(self)
        self.dialog = win
        win.configure(bg=PANEL)
        win.title("Akun penonton • Absolute Cinema")
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        win.geometry(f"+{self.winfo_rootx()+90}+{self.winfo_rooty()+65}")

        def tutup():
            self.dialog = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", tutup)

        def form(baru):
            for child in win.winfo_children():
                child.destroy()
            box = tk.Frame(win, bg=PANEL)
            box.pack(padx=28, pady=24)
            self.text(box, "AKUN PENONTON", 9, bold=True, fg=ACCENT).pack(anchor="w")
            self.text(box, "Buat akun" if baru else "Selamat datang", 24, serif=True).pack(
                anchor="w", pady=(2, 9)
            )
            nama = None
            self.auth_fields = {}
            if baru:
                nama, e_nama = self.field(box, "Nama penonton")
                self.auth_fields["nama"] = nama
            email, e_mail = self.field(box, "Email")
            sandi, e_sandi = self.field(
                box, "Kata sandi" + (" (minimal 8 karakter)" if baru else ""), secret=True
            )
            self.auth_fields.update(email=email, sandi=sandi)
            err = self.text(box, "", 9, fg=DANGER, wrap=295)
            err.pack(anchor="w", pady=4)

            def submit():
                try:
                    akun = (
                        self.db.daftar(nama.get(), email.get(), sandi.get())
                        if baru
                        else self.db.masuk(email.get(), sandi.get())
                    )
                except (AturanBooking, psycopg2.Error) as exc:
                    err.configure(text=pesan_gagal(exc))
                    return
                self.user = akun
                tutup()
                self._nav()
                if lanjut:
                    lanjut()
                else:
                    for key, b in self.nav_buttons.items():
                        b.configure(fg=ACCENT if key == self.screen else MUTED)

            self.auth_submit = self.tombol(box, "Daftar dan masuk" if baru else "Masuk", submit, "utama")
            self.auth_submit.pack(fill="x")
            self.auth_switch = self.tombol(
                box,
                "Sudah punya akun? Masuk" if baru else "Belum punya akun? Daftar",
                lambda: form(not baru),
                "diam",
            )
            self.auth_switch.pack(fill="x", pady=(5, 0))
            e_sandi.bind("<Return>", lambda e: submit())
            (e_nama if baru else e_mail).focus_set()

        form(False)

    def keluar(self):
        self.user = None
        self.cart = None
        self._nav()
        self.program()

    def program(self, muat=True):
        if muat:
            self.shows = self.db.agenda()
        self.dates = sorted({s["waktu_mulai"].date() for s in self.shows})
        if self.day not in self.dates:
            self.day = self.dates[0] if self.dates else None
        p = self.page("program")
        self.heading(p, "Program tayang", "Waktu Indonesia Barat  /  WIB")
        if not self.dates:
            self.text(
                p,
                "Belum ada sesi mendatang. Jalankan kembali skrip SQL untuk mengisi program 14 hari.",
                12,
                wrap=650,
            ).pack(anchor="w", pady=25)
            self.tombol(p, "Perbarui", self.program).pack(anchor="w")
            return
        strip = tk.Frame(p, bg=BG)
        strip.pack(fill="x", pady=(0, 14))
        posisi = self.dates.index(self.day)
        awal = (posisi // 7) * 7

        def ganti(hari):
            self.day = hari
            self.program(False)

        if awal:
            self.tombol(strip, "‹", lambda: ganti(self.dates[awal - 1]), "netral", px=8).pack(
                side="left", fill="y", padx=(0, 4)
            )
        for d in self.dates[awal : awal + 7]:
            b = self.tombol(
                strip,
                f"{HARI[d.weekday()][:3]}\n{d.day:02} {BULAN[d.month-1]}",
                lambda x=d: ganti(x),
                "aktif" if d == self.day else "netral",
                px=4,
                py=2,
            )
            b.pack(side="left", expand=True, fill="x", padx=(0, 4))
            self.key_buttons[("date", d)] = b
        if awal + 7 < len(self.dates):
            self.tombol(strip, "›", lambda: ganti(self.dates[awal + 7]), "netral", px=8).pack(
                side="left", fill="y"
            )
        rows = [s for s in self.shows if s["waktu_mulai"].date() == self.day]
        pilihan = next((s for s in rows if s["id_jadwal"] == self.pilihan_id), rows[0])
        self.pilihan_id = pilihan["id_jadwal"]
        stack = tk.Frame(p, bg=BG)
        stack.pack(fill="x")
        stack.columnconfigure(0, weight=4, uniform="split")
        stack.columnconfigure(1, weight=6, uniform="split")
        hero = tk.Frame(stack, bg=PANEL)
        hero.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        Poster(hero, pilihan["judul_film"], 178).pack(fill="x")
        hb = tk.Frame(hero, bg=PANEL)
        hb.pack(fill="x", padx=18, pady=13)
        self.text(
            hb, f"{pilihan['genre'].upper()}   /   {pilihan['durasi_menit']} MENIT", 8, bold=True, fg=ACCENT
        ).pack(anchor="w")
        self.text(hb, pilihan["judul_film"], 23, serif=True, wrap=310).pack(anchor="w", pady=(3, 3))
        if pilihan["sinopsis"]:
            self.text(
                hb, pilihan["sinopsis"], 10, fg=MUTED, wrap=max(230, min(375, self.winfo_width() * 0.32))
            ).pack(anchor="w", pady=(0, 8))
        self.text(hb, f"{pilihan['nama_studio']}  ·  {jam(pilihan['waktu_mulai'])} WIB", 10, bold=True).pack(
            anchor="w"
        )
        self.key_buttons["pesan"] = self.tombol(
            hb,
            "Pilih kursi   →    " + rupiah(pilihan["harga_tiket"]),
            lambda: self.booking(pilihan),
            "utama",
            py=6,
        )
        self.key_buttons["pesan"].pack(fill="x", pady=(10, 0))
        panel = tk.Frame(stack, bg=BG)
        panel.grid(row=0, column=1, sticky="new")
        groups = {}
        for s in rows:
            groups.setdefault(s["nama_studio"], []).append(s)
        for studio, sesi in sorted(groups.items()):
            bar = tk.Frame(panel, bg=BG)
            bar.pack(fill="x", pady=(0, 4))
            self.text(bar, studio, 15, bold=True).pack(side="left")
            self.text(bar, sesi[0]["tipe_studio"], 9, fg=MUTED).pack(side="right")
            for s in sesi:
                current = s["id_jadwal"] == self.pilihan_id
                shade = LIFT if current else PANEL
                line = tk.Frame(
                    panel, bg=shade, highlightthickness=1, highlightbackground=ACCENT if current else LINE
                )
                line.pack(fill="x", pady=(0, 4))
                self.text(line, jam(s["waktu_mulai"]), 12, bold=True, fg=ACCENT).pack(
                    side="left", padx=(10, 8), pady=7
                )
                self.text(
                    line,
                    s["judul_film"],
                    10,
                    bold=current,
                    wrap=max(140, min(300, self.winfo_width() * 0.20)),
                ).pack(side="left")
                self.text(line, rupiah(s["harga_tiket"]), 9, fg=MUTED).pack(side="right", padx=10)

                def select(event=None, baris=s):
                    self.pilihan_id = baris["id_jadwal"]
                    self.program(False)

                for item in [line, *line.winfo_children()]:
                    item.configure(cursor="hand2")
                    item.bind("<Button-1>", select)
                line.configure(takefocus=1)
                line.bind("<Return>", select)
                line.bind("<space>", select)
            tk.Frame(panel, bg=BG, height=7).pack()

    def katalog(self):
        films = self.db.katalog()
        self.shows = self.db.agenda()
        p = self.page("katalog")
        self.heading(p, "Katalog film", f"{len(films)} judul")
        cols = 3 if self.winfo_width() >= 1000 else 2
        grid = tk.Frame(p, bg=BG)
        grid.pack(fill="x")
        for col in range(cols):
            grid.columnconfigure(col, weight=1, uniform="films")
        for n, film in enumerate(films):
            sesi = [s for s in self.shows if s["id_film"] == film["id_film"]]
            card = tk.Frame(grid, bg=PANEL)
            card.grid(row=n // cols, column=n % cols, sticky="nsew", padx=5, pady=6)
            Poster(card, film["judul_film"], 126).pack(fill="x")
            body = tk.Frame(card, bg=PANEL)
            body.pack(fill="x", padx=14, pady=11)
            self.text(body, f"{film['genre']}   /   {film['durasi_menit']} min", 9, fg=ACCENT).pack(
                anchor="w"
            )
            self.text(body, film["judul_film"], 17, serif=True, wrap=240).pack(anchor="w", pady=3)
            b = self.tombol(body, f"Lihat jadwal ({len(sesi)})", lambda f=film: self.jadwal_film(f), py=3)
            b.pack(anchor="w")
            self.key_buttons[("film", film["id_film"])] = b

    def jadwal_film(self, film):
        rows = [s for s in self.db.agenda() if s["id_film"] == film["id_film"]]
        p = self.page("katalog")
        self.tombol(p, "‹   Katalog", self.katalog, "diam", px=0, py=1).pack(anchor="w")
        self.heading(p, film["judul_film"], f"{film['genre']}  ·  {film['durasi_menit']} min")
        if film["sinopsis"]:
            self.text(p, film["sinopsis"], 11, fg=MUTED, wrap=690).pack(anchor="w", pady=(0, 12))
        if not rows:
            self.text(p, "Jadwal penayangan berikutnya belum tersedia.", 12).pack(anchor="w")
        hari = None
        for s in rows:
            if s["waktu_mulai"].date() != hari:
                hari = s["waktu_mulai"].date()
                self.text(p, tanggal(hari), 12, bold=True).pack(anchor="w", pady=(8, 3))
            bar = tk.Frame(p, bg=PANEL)
            bar.pack(fill="x", pady=(0, 3))
            self.text(
                bar, f"{jam(s['waktu_mulai'])} – {jam(s['waktu_selesai'])}   ·   {s['nama_studio']}", 11
            ).pack(side="left", padx=12, pady=7)
            self.tombol(
                bar, "Pilih kursi  ·  " + rupiah(s["harga_tiket"]), lambda sesi=s: self.booking(sesi), py=4
            ).pack(side="right", padx=5)

    def booking(self, sesi, keranjang=None, pesan=""):
        nomor_jadwal = sesi["id_jadwal"]
        denah, snacks = self.db.denah(nomor_jadwal)
        self.day, self.pilihan_id = sesi["waktu_mulai"].date(), nomor_jadwal
        self.cart = keranjang or Keranjang(nomor_jadwal, sesi["harga_tiket"])
        cart = self.cart
        tersedia = {k["nomor_kursi"] for k in denah if k["status_kursi"] == "TERSEDIA"}
        for nomor in set(cart.kursi) - tersedia:
            cart.pilih_kursi(nomor)
        p = self.page("program")
        self.tombol(p, "‹   Program", self.program, "diam", px=0, py=0).pack(anchor="w")
        self.heading(p, "Pilih kursi", sesi["nama_studio"] + "  /  " + sesi["tipe_studio"])
        self.text(
            p,
            f"{sesi['judul_film']}   ·   {tanggal(sesi['waktu_mulai'])}   ·   {jam(sesi['waktu_mulai'])} WIB",
            12,
            fg=MUTED,
            wrap=680,
        ).pack(anchor="w", pady=(0, 10))
        cols = tk.Frame(p, bg=BG)
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=6, uniform="seatcols")
        cols.columnconfigure(1, weight=4, uniform="seatcols")
        ruang = tk.Frame(cols, bg=PANEL)
        ruang.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        layar = tk.Canvas(ruang, bg=PANEL, height=63, highlightthickness=0)
        layar.pack(fill="x", padx=20, pady=(8, 0))

        def garis(e):
            layar.delete("all")
            w = e.width
            layar.create_line(15, 29, w / 2, 6, w - 15, 29, smooth=True, fill=ACCENT, width=2)
            layar.create_text(w / 2, 40, text="L A Y A R", fill=MUTED, font=(self.sans, 9))

        layar.bind("<Configure>", garis)
        denah_frame = tk.Frame(ruang, bg=PANEL)
        denah_frame.pack(pady=(2, 10))
        warna_kursi = {
            "TERSEDIA": (LIFT, INK),
            "DIPILIH": (ACCENT, DARK),
            "DITAHAN": ("#614c48", "#ffdbbe"),
            "TERJUAL": ("#354042", "#9ba5a5"),
        }
        tombol_kursi = {}
        barisan = {}
        for k in denah:
            barisan.setdefault(urutan_kursi(k["nomor_kursi"])[0], []).append(k)
        for i, (huruf, baris) in enumerate(barisan.items()):
            self.text(denah_frame, huruf, 9, bold=True, fg=MUTED).grid(row=i, column=0, padx=(0, 3))
            for j, k in enumerate(baris):
                no, status = k["nomor_kursi"], k["status_kursi"]

                def pilih(n=no):
                    cart.pilih_kursi(n)
                    hitung()

                b = self.tombol(denah_frame, no, pilih, px=2, py=4)
                bg, fg = warna_kursi[status]
                b.configure(
                    width=3,
                    bg=bg,
                    fg=fg,
                    highlightbackground=bg,
                    disabledforeground=fg,
                    state="normal" if no in tersedia else "disabled",
                )
                b.grid(row=i, column=j + 1, padx=(6 if j == len(baris) // 2 else 1, 1), pady=2)
                tombol_kursi[no] = b
                self.key_buttons[("seat", no)] = b
        leg = tk.Frame(ruang, bg=PANEL)
        leg.pack(pady=(0, 12))
        for n, label in (
            ("TERSEDIA", "Tersedia"),
            ("DIPILIH", "Pilihan"),
            ("DITAHAN", "Ditahan"),
            ("TERJUAL", "Terjual"),
        ):
            tk.Frame(leg, bg=warna_kursi[n][0], width=11, height=11).pack(side="left", padx=(6, 3))
            self.text(leg, label, 8, fg=MUTED).pack(side="left")
        self.tombol(ruang, "Perbarui denah", lambda: self.booking(sesi, cart), "diam", py=3).pack(
            pady=(0, 10)
        )

        ticket = tk.Frame(cols, bg=CREAM)
        ticket.grid(row=0, column=1, sticky="nsew")
        slip = tk.Frame(ticket, bg=CREAM)
        slip.pack(fill="both", expand=True, padx=17, pady=14)
        self.text(slip, "RINGKASAN PESANAN", 8, bold=True, fg="#626a60").pack(anchor="w")
        self.text(slip, "Tiket kamu", 23, serif=True, fg=DARK).pack(anchor="w", pady=(1, 6))
        detail = self.text(slip, "", 11, fg=DARK, wrap=260)
        detail.pack(anchor="w")
        self.text(slip, rupiah(sesi["harga_tiket"]) + " per kursi", 9, fg="#4e5e55").pack(anchor="w")
        rincian_snack = self.text(slip, "", 10, fg="#4e5e55", wrap=260)
        rincian_snack.pack(anchor="w", pady=(6, 3))
        tk.Frame(slip, height=1, bg="#afa997").pack(fill="x", pady=6)
        total = self.text(slip, "", 20, bold=True, fg=DARK)
        total.pack(anchor="w")
        err = self.text(slip, pesan, 9, fg="#87362b", wrap=260)
        err.pack(anchor="w", pady=3)

        def checkout():
            if not cart.kursi:
                err.configure(text="Pilih sekurangnya satu kursi.")
                return
            if self.user is None:
                self.autentikasi(checkout)
                return
            try:
                kode = self.db.reservasi(self.user, cart)
            except (AturanBooking, psycopg2.Error) as exc:
                err.configure(text=pesan_gagal(exc))
                return
            self.cart = None
            self.tampilkan_setelah_simpan(kode)

        self.key_buttons["reservasi"] = self.tombol(slip, "Reservasi kursi   →", checkout, "utama")
        self.key_buttons["reservasi"].pack(anchor="w", fill="x", pady=(2, 0))

        self.text(p, "Tambahkan snack", 19, serif=True).pack(anchor="w", pady=(16, 5))
        counts = {}
        for s in snacks:
            kode = s["id_snack"]
            row = tk.Frame(p, bg=PANEL)
            row.pack(fill="x", pady=(0, 3))
            self.text(row, s["jenis_snack"], 11, bold=True).pack(side="left", padx=12, pady=5)
            self.text(row, rupiah(s["harga_snack"]), 10, fg=MUTED).pack(side="left", padx=4)

            def ubah(arah, sn=s):
                n = next((x.jumlah for x in cart.snack if x.kode == sn["id_snack"]), 0) + arah
                cart.atur_snack(sn["id_snack"], sn["jenis_snack"], sn["harga_snack"], max(0, min(n, 99)))
                hitung()

            b = self.tombol(row, "+", lambda fn=ubah: fn(1), px=10, py=2)
            b.pack(side="right", padx=(0, 6))
            self.key_buttons[("plus", kode)] = b
            counts[kode] = self.text(row, "0", 11, bold=True)
            counts[kode].pack(side="right", padx=6)
            self.tombol(row, "−", lambda fn=ubah: fn(-1), px=10, py=2).pack(side="right")

        def hitung():
            for n in tersedia:
                bg, fg = warna_kursi["DIPILIH" if n in cart.kursi else "TERSEDIA"]
                tombol_kursi[n].configure(bg=bg, fg=fg, highlightbackground=bg)
            detail.configure(text=", ".join(cart.kursi) if cart.kursi else "Pilih kursi pada denah")
            rincian_snack.configure(
                text="Snack  ·  " + (", ".join(f"{s.jumlah}× {s.nama}" for s in cart.snack) or "—")
            )
            for kode, lbl in counts.items():
                lbl.configure(text=next((s.jumlah for s in cart.snack if s.kode == kode), 0))
            total.configure(text=rupiah(cart.total()))

        hitung()

    def riwayat(self):
        if self.user is None:
            self.autentikasi(self.riwayat)
            return
        rows = self.db.riwayat(self.user)
        p = self.page("riwayat")
        self.heading(p, "Tiket saya", self.user.email)
        if not rows:
            self.text(p, "Belum ada pemesanan pada akun ini.", 12, fg=MUTED).pack(anchor="w", pady=8)
            self.tombol(p, "Lihat program tayang", self.program, "utama").pack(anchor="w")
        for r in rows:
            bar = tk.Frame(p, bg=PANEL)
            bar.pack(fill="x", pady=3)
            kiri = tk.Frame(bar, bg=PANEL)
            kiri.pack(side="left", padx=14, pady=10)
            self.text(
                kiri, f"AC-{r['id_pemesanan']:06}  /  {r['status_pemesanan']}", 9, bold=True, fg=ACCENT
            ).pack(anchor="w")
            self.text(kiri, r["judul_film"] or "Detail pesanan", 16, serif=True).pack(anchor="w")
            self.text(kiri, f"{r['jumlah']} kursi  ·  {tanggal(r['tanggal_pemesanan'])}", 9, fg=MUTED).pack(
                anchor="w"
            )
            btn = self.tombol(bar, "Buka tiket", lambda kode=r["id_pemesanan"]: self.rincian_ui(kode), py=5)
            btn.pack(side="right", padx=12)
            self.key_buttons[("tiket", r["id_pemesanan"])] = btn
            self.text(bar, rupiah(r["total_harga"]), 12, bold=True).pack(side="right", padx=3)

    def tampilkan_setelah_simpan(self, kode):
        try:
            self.rincian_ui(kode)
        except (AturanBooking, psycopg2.Error) as exc:
            # Commit telah selesai. Jika pembacaan gagal, ulangi hanya pembacaan.
            p = self.page("riwayat")
            self.heading(p, "Pesanan tersimpan", f"AC-{kode:06}")
            self.text(p, self.lokasi_db, 11, fg=MUTED).pack(anchor="w")
            self.text(p, "Rincian belum termuat. " + pesan_gagal(exc), 11, wrap=620).pack(anchor="w", pady=8)
            self.tombol(p, "Muat ulang rincian", lambda: self.tampilkan_setelah_simpan(kode)).pack(anchor="w")

    def rincian_ui(self, kode):
        head, tiket, snack = self.db.rincian(self.user, kode)
        p = self.page("riwayat")
        self.tombol(p, "‹   Tiket saya", self.riwayat, "diam", px=0, py=0).pack(anchor="w")
        status = head["status_pemesanan"]
        self.heading(p, "Tiket terbit" if status == "DIKONFIRMASI" else "Rincian pesanan", f"AC-{kode:06}")
        box = tk.Frame(p, bg=CREAM)
        box.pack(fill="x", pady=(0, 12))
        col = tk.Frame(box, bg=CREAM)
        col.pack(fill="both", padx=22, pady=16)
        self.text(col, status, 10, bold=True, fg="#3d6052").pack(anchor="w")
        groups = {}
        for t in tiket:
            groups.setdefault(
                (t["judul_film"], t["nama_studio"], t["waktu_mulai"], t["harga_satuan"]), []
            ).append(t["nomor_kursi"])
        for (judul, studio, mulai, harga), nomor in groups.items():
            self.text(col, judul, 25, serif=True, fg=DARK, wrap=680).pack(anchor="w")
            self.text(col, f"{studio}  ·  {tanggal(mulai)}  ·  {jam(mulai)} WIB", 11, fg=DARK).pack(
                anchor="w", pady=2
            )
            teks = ", ".join(sorted(nomor, key=urutan_kursi))
            self.text(
                col, f"Kursi {teks}   /   {len(nomor)} × {rupiah(harga)}", 11, bold=True, fg=DARK, wrap=670
            ).pack(anchor="w")
        for s in snack:
            self.text(
                col, f"{s['jenis_snack']}  ·  {s['jumlah']} × {rupiah(s['harga_satuan'])}", 10, fg="#46554b"
            ).pack(anchor="w", pady=(4, 0))
        tk.Frame(col, height=1, bg="#a8a99a").pack(fill="x", pady=10)
        self.text(col, "Total  " + rupiah(head["total_harga"]), 18, bold=True, fg=DARK).pack(anchor="w")
        if head["waktu_bayar"]:
            self.text(
                col,
                f"{head['status_pembayaran']}  ·  {head['metode_pembayaran']}  ·  "
                f"{tanggal(head['waktu_bayar'])} {jam(head['waktu_bayar'])} WIB",
                10,
                fg="#46554b",
            ).pack(anchor="w")
        sumber = tk.Frame(p, bg=BG)
        sumber.pack(fill="x", pady=(0, 8))
        self.text(sumber, "Tersimpan di PostgreSQL", 10, bold=True).pack(anchor="w")
        self.text(sumber, self.lokasi_db, 10, fg=MUTED, wrap=650).pack(anchor="w")

        def salin_sql():
            self.clipboard_clear()
            self.clipboard_append(head["sql_dbeaver"])
            salin.configure(text="SQL tersalin  ·  Tempel di DBeaver")

        salin = self.tombol(sumber, "Salin SQL untuk DBeaver", salin_sql, py=3)
        salin.pack(anchor="w", pady=(4, 0))
        if status == "MENUNGGU":
            clock = self.text(p, "", 12, bold=True, fg=ACCENT)
            clock.pack(anchor="w", pady=(0, 3))
            self.text(p, "Pembayaran simulasi untuk demonstrasi kelas.", 10, fg=MUTED).pack(anchor="w")
            line = tk.Frame(p, bg=BG)
            line.pack(anchor="w", pady=8)

            def bayar():
                self.db.bayar(self.user, kode, head["total_harga"])
                self.tampilkan_setelah_simpan(kode)

            self.key_buttons["bayar"] = self.tombol(
                line, "Bayar simulasi   ·   " + rupiah(head["total_harga"]), bayar, "utama"
            )
            self.key_buttons["bayar"].pack(side="left")

            def batal():
                if messagebox.askyesno("Batalkan pesanan", "Lepaskan kursi pada pesanan ini?", parent=self):
                    self.db.batalkan(self.user, kode)
                    self.tampilkan_setelah_simpan(kode)

            self.tombol(line, "Batalkan", batal, "bahaya").pack(side="left", padx=8)
            awal = monotonic()
            durasi = (head["batas_waktu_bayar"] - head["waktu_server"]).total_seconds()

            def tick():
                s = max(0, math.ceil(durasi - (monotonic() - awal)))
                clock.configure(text=f"Sisa waktu bayar  {s//60:02}:{s%60:02}")
                if s:
                    self.timer = self.after(1000, tick)
                else:
                    self.timer = self.after(250, lambda: self.rincian_ui(kode))

            tick()


if __name__ == "__main__":
    Loket().mainloop()
