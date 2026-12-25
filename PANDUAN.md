# Bot futures: BTC, ETH, SOL, BNB, XRP

Bot menjalankan dua strategi dengan modal dan catatan terpisah:
- **trend**: arah dan entry dari candle 4h, trailing stop 3x ATR.
- **ema5m**: arah EMA 4h, entry pullback di 5m, stop 2,5x ATR 4h, target 3 kali risiko.

Bot ini tidak bisa memakai uang nyata. Order hanya disimulasikan (paper) atau dikirim ke Binance Futures Testnet.

## Menjalankan
| Perintah | Fungsi |
|---|---|
| `python bot.py` | Paper trading kedua strategi, tanpa API key |
| `python bot.py --strategy trend` | Hanya satu strategi (`trend` atau `ema5m`) |
| `python bot.py --status` | Lihat modal, posisi, dan trade (boleh saat bot berjalan) |
| `python bot.py --mode testnet` | Kirim order ke testnet (hanya strategi trend) |
| `python bot.py --mode testnet --status` | Status mode testnet |
| `python bot.py --resume` | Izinkan entry lagi setelah penahanan (hentikan bot lama dulu) |

Hentikan dengan Ctrl+C. Modal dan posisi tersimpan dan dilanjutkan saat bot dijalankan lagi.
Modal awal 5.000 USDT per strategi, 1.000 per koin. Ubah dengan `--capital 10000`, hanya berlaku saat pertama kali.
Untuk mengulang paper dari nol, hentikan bot lalu hapus file `bot_state/paper*.json` dan `bot_state/paper*_trades.csv`.

## Menyiapkan testnet
1. Buat API key di Binance Futures **Testnet**, bukan di akun asli.
2. Salin `.env.example` menjadi `.env`, lalu isi kedua key. Jangan bagikan file ini.
3. Pakai akun testnet khusus untuk bot. Bot mengaturnya ke one-way mode, isolated margin, dan leverage 3x.

## Aturan
- Sinyal trend dihitung saat candle 4h tutup: 07.00, 11.00, 15.00, 19.00, 23.00, 03.00 WIB.
- Sinyal ema5m dihitung setiap candle 5m tutup.
- Entry, stop, dan exit kedua strategi sama dengan backtest. Risiko 1% dari modal koin per trade.
- Bila posisi di bawah order minimum bursa, bot menaikkannya ke minimum selama risikonya paling banyak 5% modal koin; selain itu sinyal dilewati.
- Bila modal strategi turun dari puncaknya 10% (trend) atau 15% (ema5m), entry baru strategi itu ditahan. Posisi lama tetap dijaga.

## Bila komputer mati
- **Paper:** stop yang tersentuh saat bot mati dihitung dari riwayat harga.
- **Testnet:** stop tetap aktif di bursa, tetapi tidak bergeser sampai bot hidup lagi.
- Sinyal masuk yang terlewat lebih dari 15 menit (trend) atau 5 menit (ema5m) tidak dikejar.

Semua catatan ada di folder `bot_state/`.

## Dashboard
Jalankan `python dashboard.py` di terminal lain, lalu buka http://localhost:8765. Halaman memperbarui diri tiap 10 detik.
Dashboard hanya membaca catatan bot. Bawaannya hanya bisa dibuka dari komputer ini.
- Ganti port: `python dashboard.py --port 9000`
- Lewat Tailscale: `python dashboard.py --host 0.0.0.0`, lalu buka `http://<IP Tailscale>:8765`. Memakai `--host <IP Tailscale>` membatasi akses hanya ke perangkat Tailscale Anda.
- Buka dari ponsel atau komputer lain di jaringan yang sama: `python dashboard.py --host 0.0.0.0`, lalu buka alamat yang ditampilkan. Tidak ada kata sandi, jadi pakai hanya di jaringan yang Anda percaya dan jangan teruskan port-nya ke internet.

 Untuk testnet: `python dashboard.py --mode testnet`.
Grafik modal dicatat bot tiap 5 menit selama bot berjalan.

## Memasang di komputer lain
1. Pasang Python 3.12, lalu `pip install pandas numpy requests matplotlib pytest`.
2. Bot dan dashboard langsung bisa dijalankan. Catatan bot (`bot_state/`) dan `.env` tidak ikut di repo.
3. Backtest dan tes butuh data harga, yang diunduh dengan tiga perintah ini:
   - `python data.py`
   - `python backtest_coins.py`
   - `python -c "from data_ltf import download; download(['BTCUSDT','ETHUSDT','SOLUSDT','BNBUSDT','XRPUSDT'])"`

Hasil backtest tidak menjamin profit ke depan. Ini bukan saran keuangan.
