"""Jalankan setelah instalasi. Gunakan variabel koneksi PG* yang sama dengan psql.
Semua data uji di-rollback. Mode --foto menampilkan hasil aktual dan menyimpan tangkapan jendela (X11)."""
import os, sys, json, subprocess
from pathlib import Path
import psycopg2
out=Path(os.getenv("AC_HASIL","hasil_uji"));out.mkdir(exist_ok=True)
db=psycopg2.connect(""); cur=db.cursor()
def run(q,params=None):
    cur.execute(q,params)
    return cur.fetchall() if cur.description else []
run("SET LOCAL search_path=kelompok_xx,public")
def one(q):return run(q)[0][0]
studio=one("SELECT id_studio FROM studio WHERE nama_studio='Studio 1'")
film=one("SELECT min(id_film) FROM film WHERE judul_film='Jejak Pagi'")
day=one("SELECT greatest(current_date+30,max(waktu_selesai)::date+2) FROM jadwal_tayang")
from datetime import datetime,time,timedelta
mulai=datetime.combine(day,time(11)); servis=mulai+timedelta(hours=6)
run("INSERT INTO pemeliharaan_studio(id_studio,mulai,selesai,alasan) VALUES (%s,%s,%s,'Kalibrasi proyektor')",(studio,servis,servis+timedelta(hours=2)))
uid=one("INSERT INTO pengguna(nama,email,password_hash) VALUES ('Uji',txid_current()||'@uji.invalid','!uji') RETURNING id_pengguna")
pop=one("SELECT min(id_snack) FROM snack WHERE jenis_snack='Popcorn Original'")
logs=[]
def uji(tag,before,cmd,after,expected,fail=False):
    old=run(before);run("SAVEPOINT skenario")
    try:
        val=run(cmd); actual=str(val)
        if fail: raise AssertionError("Seharusnya ditolak")
    except psycopg2.Error as e:
        if not fail or e.pgcode!='45000':raise
        actual=e.diag.message_primary;run("ROLLBACK TO SAVEPOINT skenario")
    new=run(after); assert expected in actual or expected in str(new),(tag,actual,new)
    if fail: assert old==new
    import textwrap
    ls=[tag,"","SEBELUM",str(old),"","PERINTAH",cmd,"","HASIL",actual,"","SESUDAH",str(new)]
    lines="\n".join("\n".join(textwrap.wrap(x,95,replace_whitespace=False)) for x in ls)
    print(lines);logs.append([tag,cmd,str(old),actual,str(new)])
    if "--foto" in sys.argv:
        import tkinter as tk
        w=tk.Tk();w.title(tag);w.configure(bg="#18343a")
        tk.Label(w,text="PostgreSQL   /   "+tag,bg="#18343a",fg="white",font=("DejaVu Sans",17,"bold")).pack(anchor="w",padx=14,pady=9)
        tk.Label(w,text=lines.split("\n",2)[2],justify="left",anchor="w",bg="white",fg="#182b34",font=("DejaVu Sans Mono",12),padx=14,pady=10).pack(fill="both")
        w.update();subprocess.run(["import","-display",os.environ["DISPLAY"],"-window","root","-crop",f"{w.winfo_width()}x{w.winfo_height()}+{w.winfo_rootx()}+{w.winfo_rooty()}",str(out/(tag[:2]+".png"))],check=True);w.destroy()
    return val if not fail else None
def sh(t):return f"CALL pr_tambah_jadwal({studio},{film},timestamp '{t}',45000,NULL)"
def count(t):return f"SELECT count(*) FROM jadwal_tayang WHERE id_studio={studio} AND waktu_mulai=timestamp '{t}'"
j=uji("1A Jadwal normal",count(mulai),sh(mulai),count(mulai),"[(1,)]")[0][0]
uji("1B Studio dalam perawatan",count(servis),sh(servis),count(servis),"perawatan",True)
before="SELECT count(*) FROM kursi WHERE id_studio="+str(studio)
uji("2A Denah tersedia",before,f"CALL pr_cek_kursi({j},'kursi_uji')","FETCH FIRST FROM kursi_uji","TERSEDIA")
uji("2B Jadwal tidak ditemukan",before,"CALL pr_cek_kursi(-1,'invalid')",before,"tidak ditemukan",True)
def book():return f"""CALL pr_buat_pemesanan({uid},{j},'["A1","A2"]','[{{"id_snack":{pop},"jumlah":1}}]',NULL)"""
state=f"SELECT status_pemesanan,total_harga FROM pemesanan WHERE id_pengguna={uid}"
p=uji("3A Pesan dua kursi",state,book(),state,"115000")[0][0]
uji("3B Kursi ditahan",state,book(),state,"dipegang",True)
q=f"SELECT p.status_pemesanan,b.status_pembayaran,b.total_pembayaran FROM pemesanan p LEFT JOIN pembayaran b USING(id_pemesanan) WHERE p.id_pemesanan={p}"
uji("4B Nominal tidak cocok",q,f"CALL pr_bayar_pemesanan({uid},{p},100,'SIMULASI',NULL)",q,"Nominal",True)
uji("4A Bayar sesuai tagihan",q,f"CALL pr_bayar_pemesanan({uid},{p},115000,'SIMULASI',NULL)",q,"BERHASIL")
(out/"hasil.json").write_text(json.dumps(logs,indent=2))
db.rollback();db.close()
