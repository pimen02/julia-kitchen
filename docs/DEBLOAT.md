# Remove Bloatware / Debloat — Julia Kitchen v1

> **Catatan:** dokumen ini ditulis untuk dilipat ke `README.md` saat README
> dibuat. Isinya sudah sesuai dengan implementasi di
> `src/julia_kitchen/debloat.py` (bukan rencana).

## Cara kerja

Debloat bekerja di **level ROM, bukan di HP yang sudah nyala**:

1. Unpack ROM dulu (`kitchen unpack` / tab Proyek & ROM).
2. Debloat memindai APK sistem di:
   `system/app`, `system/priv-app`, `product/app`, `product/priv-app`,
   `vendor/app`, `vendor/priv-app`, `system_ext/app`, `system_ext/priv-app`,
   `odm/app`, `odm/priv-app`.
3. Pengguna memilih APK yang dihapus; saat repack, APK itu tidak ikut
   disertakan (file `.apk` dihapus dari folder hasil unpack, beserta
   saudara `.odex`/`.vdex` kalau ada).

## Cara pakai — CLI

```bash
# 1. Lihat daftar aplikasi sistem (beserta penanda KRITIS / hati-hati)
kitchen debloat list rom-unpack/

# 2. Hapus yang dipilih (nama APK, tanpa .apk)
kitchen debloat remove rom-unpack/ YouTube Chrome --project proyek-ku

# 3. Lihat dulu tanpa menghapus
kitchen debloat remove rom-unpack/ YouTube --dry-run

# 4. Backup ke folder lain (default: rom-unpack/.julia-kitchen/debloat-backup/<waktu>/)
kitchen debloat remove rom-unpack/ YouTube --backup-dir ~/backup-debloat
```

## Cara pakai — GUI

Tab **Debloat**: isi "Root ROM / folder system" (dan "Folder project"
kalau mau hasilnya dicatat ke manifest) → **Muat Daftar Aplikasi
Sistem** → centang aplikasi yang mau dihapus → **Hapus yang Dipilih**.
Daftar aplikasi yang sudah dihapus tampil di bawah daftar centang, dan
detailnya (termasuk lokasi backup) ada di log.

## Keamanan — WAJIB dibaca

- **Backup dulu, baru hapus.** Setiap APK yang dihapus disalin dulu ke
  folder backup (`<root>/.julia-kitchen/debloat-backup/<waktu>/` atau
  `--backup-dir`), beserta laporan `report.json` berisi daftar yang
  dihapus, ukuran, dan apakah ada yang kritis.
- **Aplikasi KRITIS tidak bisa dihapus diam-diam.** Daftar kritis:
  `SystemUI`, `Settings`, `SettingsProvider`, `Telecom`,
  `TelephonyProvider`, `PackageInstaller`, `framework-res`,
  `DownloadProvider`, `MediaProvider`, `ContactsProvider`, `KeyChain`,
  `CertInstaller`, `CellBroadcastReceiver`, `EmergencyInfo`, dan
  sejenisnya. Menghapusnya hampir pasti bikin ROM tidak bisa boot.
  Tanpa konfirmasi eksplisit (`--force-critical` di CLI / dialog
  konfirmasi di GUI), penghapusan **DITOLAK dan tidak ada file yang
  diubah sama sekali** (dicek dulu, baru dihapus).
- **Aplikasi "hati-hati"** (`WebView`, `Launcher`, `SetupWizard`,
  `GooglePlayServices`, `Play Store`, `MMS`, `Contacts`, `Dialer`):
  boleh dihapus, tapi banyak aplikasi lain bergantung padanya — pikir
  dua kali.
- **Debloat yang salah juga bisa bikin bootloop.** Karena itu final
  check (`kitchen final-check` / tab Mock Location) **memperingatkan**
  kalau ada aplikasi kritis yang dihapus, walau sudah dikonfirmasi.
  Peringatan ini tidak memblokir flash (pengguna sudah konfirmasi
  eksplisit), tapi risikonya tetap dilaporkan.
- **Daftar kritis di atas panduan umum** — nama APK bisa beda antar
  vendor (Samsung/MIUI/HyperOS). Selalu cek per ROM: kalau ragu,
  jangan hapus. Kalau ROM tidak bisa boot setelah debloat, kembalikan
  APK dari folder backup lalu repack ulang.

## Umumnya aman vs jangan dihapus (panduan umum, cek per ROM)

| Kategori | Contoh | Keterangan |
|---|---|---|
| Umumnya aman dihapus | YouTube, Chrome, Maps, Gmail, Drive, Photos, aplikasi game/vendor bawaan, Facebook bawaan | Aplikasi pengguna biasa yang bisa di-install ulang dari Play Store |
| Hati-hati | WebView, Launcher bawaan, SetupWizard, Google Play Services, Play Store | Banyak aplikasi bergantung; hapus hanya kalau tahu penggantinya |
| **JANGAN dihapus** | SystemUI, Settings, Telecom, TelephonyProvider, PackageInstaller, framework-res, DownloadProvider, MediaProvider, ContactsProvider, KeyChain | Dibutuhkan sistem untuk boot / telepon / install paket |

## Status implementasi (v1)

- ✅ List APK sistem dari ROM hasil unpack — diimplementasi + dites.
- ✅ Remove + backup + laporan JSON — diimplementasi + dites.
- ✅ Perlindungan aplikasi kritis (tolak tanpa konfirmasi, atomic) —
  diimplementasi + dites.
- ✅ Dry-run — diimplementasi + dites.
- ✅ CLI (`debloat list` / `debloat remove`) + tab GUI Debloat dengan
  daftar centang — diimplementasi; GUI dites smoke di Linux (xvfb).
- ✅ Peringatan debloat kritis di final check — diimplementasi + dites.
- ❌ Belum di v1: debloat langsung dari image `.img`/super tanpa unpack
  dulu (harus unpack dulu — sesuai alur kitchen), dan daftar kritis
  per-vendor otomatis (masih daftar umum + cek manual per ROM).
