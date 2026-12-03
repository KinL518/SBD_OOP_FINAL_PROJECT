import unittest
from decimal import Decimal
from Absolute_Cinema_Tkinter import Keranjang, AturanBooking, ItemPesanan

class UjiKeranjang(unittest.TestCase):
    def setUp(self):
        self.k = Keranjang(7, Decimal("45000"))

    def test_total_campuran(self):
        for nomor in ("A1", "A2"):
            self.k.pilih_kursi(nomor)
        self.k.atur_snack(1, "Popcorn", 25000, 1)
        self.assertEqual(self.k.total(), 115000)

    def test_batalkan_pilihan(self):
        for _ in range(2):
            self.k.pilih_kursi("B3")
        self.assertEqual(self.k.kursi, ())

    def test_batas_jumlah(self):
        for jumlah in (-1, 100):
            with self.assertRaises(AturanBooking):
                self.k.atur_snack(1, "Popcorn", 100, jumlah)

    def test_hapus_snack(self):
        self.k.atur_snack(1, "Popcorn", 100, 2)
        self.k.atur_snack(1, "Popcorn", 100, 0)
        self.assertEqual(self.k.total(), 0)

    def test_kontrak_abstrak(self):
        with self.assertRaises(TypeError):
            ItemPesanan()

if __name__ == "__main__":
    unittest.main()
