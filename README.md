# Absolute Cinema • proyek kelas dan praktikum

## Menjalankan proyek
1. Di DBeaver hubungkan PostgreSQL ke database absolute_cinema atau database pilihan. Buka kelompok_05_database.sql pada koneksi itu. Jalankan semua perintah dengan Alt+X. Skema proyek laporan adalah kelompok_05. Skema dari versi sebelumnya terpisah. Skrip dapat dijalankan ulang untuk menambah jadwal ke depan. 
2. Empat file kelompok_05_01082250024.sql hingga 01082250018.sql berisi fungsi dan prosedur per anggota yang juga dipasang oleh berkas kelompok. Jalankan sesudah skrip kelompok jika ingin memuat ulang per anggota.
3. Dari folder kode, jalankan perintah PowerShell berikut.
   
       python -m venv .venv
       .\.venv\Scripts\python.exe -m pip install psycopg2-binary bcrypt
       .\.venv\Scripts\python.exe Absolute_Cinema_Tkinter.py

4. Isi host, port, database dan skema sesuai koneksi di DBeaver. Skema bawaan adalah kelompok_xx. Buka loket dan daftar atau masuk ke akun penonton. Pembayaran memakai mode simulasi.

## Memeriksa pesanan Python di DBeaver

Jika versi proyek dengan empat prosedur pr_ sudah terpasang, tutup loket lama
dan jalankan Absolute_Cinema_Tkinter.py dari folder kode paket ini. Aplikasi dapat
langsung membaca tabel yang sudah ada. Pembaruan ini tidak memerlukan instalasi ulang database.

1. Pilih kursi lalu klik **Reservasi kursi**. Rincian pesanan menampilkan nomor AC, status MENUNGGU, dan lokasi PostgreSQL (alamat, port, database, skema). Detail tiket sudah tersimpan saat tahap ini. Baris pembayaran dibuat setelah **Bayar simulasi** berhasil.
2. Klik **Salin SQL untuk DBeaver** di rincian pesanan. Buka editor SQL baru di DBeaver pada server dan database yang sama, tempel, lalu jalankan satu SELECT dengan Ctrl+Enter. Query menggunakan nama skema serta ID tiket yang sebenarnya. Jalankan lagi setelah membayar untuk melihat DIKONFIRMASI dan BERHASIL.
3. Untuk melihat jumlah pesanan yang tersimpan, jalankan SELECT **D1** di bagian paling akhir SQL utama. Untuk mencari pesanan yang dibuat sebelum pembaruan, buka **lihat_pesanan_gui.sql**. Periksa lokasi koneksi, daftar skema, lalu jalankan SELECT untuk skema yang sesuai. Jika memakai tab Data tabel, muat ulang isi tab tersebut dan periksa filter aktifnya. ID yang sama dapat digunakan oleh dua skema yang berbeda.
4. C1–C4 memakai transaksi latihan tersendiri. ROLLBACK di akhir demo hanya membatalkan latihan pada sesi SQL itu. Query rekonsiliasi pada query_kelas.sql menampilkan selisih nominal; hasil kosong berarti tidak ditemukan selisih.

## Mengulang bukti
- Jalankan query_kelas.sql di DBeaver untuk tiga analisis.
- Unit test: .\.venv\Scripts\python.exe -m unittest -v test_domain
- Pengujian delapan skenario: atur PGHOST, PGPORT, PGDATABASE, PGUSER serta PGPASSWORD di lingkungan terminal, lalu jalankan .\.venv\Scripts\python.exe uji_kasus.py. Gunakan database proyek uji. Script menampilkan hasil dan menulis hasil_uji/hasil.json. Data uji di-rollback. Nomor identity dapat maju. Opsi --foto digunakan pada Linux/X11 saat menyusun laporan.
- Demo C1–C4 dijalankan di satu tab dan transaksi. Ulangi C2 untuk memperlihatkan kursi ditahan dan terjual sebelum ROLLBACK. Skenario servis tersedia pada uji_kasus.py.
- Sebelum pengumpulan, ganti XX, NIM dan informasi penyusun sesuai identitas. Jika skema memakai nomor kelompok asli, gunakan skema yang sama pada semua SQL (termasuk SET search_path di definisi rutin), skrip uji, laporan dan kolom Skema proyek pada loket.
- Repositori lokal dapat dipulihkan dari Absolute_Cinema.bundle dengan git clone Absolute_Cinema.bundle AbsoluteCinema. Isi URL Git kampus dan kontribusi faktual setelah diverifikasi kelompok. Snapshot distribusi tidak mewakili kontribusi historis tiap mahasiswa.
