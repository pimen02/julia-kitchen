# Julia Kitchen v1

**Kitchen ROM Android untuk PC (Linux + Windows) — versi sempurna dari MIO-KITCHEN, ditambah patch mock location.**

Julia Kitchen adalah aplikasi desktop untuk membongkar, mengoprek, dan membangun ulang ROM Android — ala MIO-KITCHEN / CRB Android Kitchen — dengan satu pembeda utama dari MIO-KITCHEN: **patch mock location di level sistem, lewat ROM, tanpa root** (di CRB, fitur ini ada sebagai fitur premium/berbayar — bos pernah pakai).

Konsepnya (sesuai keputusan 13 Nov 2026): edit `/system/framework/services.jar` di dalam ROM, build ulang, lalu flash ROM hasil build ke HP target. **Tanpa root, tanpa Magisk di alur utama.** Patch boot/vbmeta hanya untuk mematikan verifikasi supaya `services.jar` hasil edit mau di-load.

> ⚠️ **ATURAN KERAS — baca dulu sebelum flash apa pun:**
> **ROM yang dioprek WAJIB di-patch boot + vbmeta-nya. Kalau tidak, HP bootloop.**
> Sistem yang diubah akan ditolak verifikasi AVB/dm-verity saat boot. Julia Kitchen menegakkan aturan ini otomatis: `final-check` dan `pipeline` menolak lanjut (atau menandai hasil **TIDAK AMAN DI-FLASH**) kalau boot/vbmeta belum di-patch, kecuali pengguna mengonfirmasi risiko bootloop secara eksplisit.

## Daftar isi

- [Fitur](#fitur)
- [Yang dibutuhkan](#yang-dibutuhkan)
- [Install & jalanin di Linux](#install--jalanin-di-linux)
- [Install & jalanin di Windows](#install--jalanin-di-windows)
- [Cara pakai — alur kerja lengkap](#cara-pakai--alur-kerja-lengkap)
- [Patch mock location (A/B/C)](#patch-mock-location-abc)
- [Patch boot & vbmeta](#patch-boot--vbmeta)
- [Remove bloatware / debloat](#remove-bloatware--debloat)
- [Apa yang Julia Kitchen perbaiki dari Mio](#apa-yang-julia-kitchen-perbaiki-dari-mio)
- [Batasan yang jujur (baca sebelum dipakai)](#batasan-yang-jujur-baca-sebelum-dipakai)
- [Tes](#tes)
- [Lisensi](#lisensi)

## Fitur

| Fitur | Status v1 |
|---|---|
| Project kitchen (bikin / list / hapus project) | ✅ |
| Unpack ROM (zip / tar / folder) + deteksi jenis image | ✅ |
| Deteksi versi Android (API 28–37 → Android 9–17) + layout mock (12+ / pra-12) | ✅ |
| **Patch mock location A/B/C di `services.jar`** (mode smali & mode jar) | ✅ |
| Verifikasi patch — **gagal keras** kalau tidak ada kelas target (tidak pernah silent no-op) | ✅ |
| Unpack / repack `boot.img` (header `ANDROID!` v0–v4, pure Python) | ✅ |
| Unpack / repack `dtbo.img` (pure Python) | ✅ |
| Patch `vbmeta.img` (disable verity + verification, pure Python) | ✅ |
| **Final check: ROM oprek wajib boot + vbmeta, kalau tidak = TIDAK AMAN DI-FLASH** | ✅ |
| Rencana flash (`flash-plan`) + checklist keselamatan, tanpa me-flash sendiri | ✅ |
| **Remove bloatware / debloat** (list, hapus, backup, perlindungan aplikasi kritis) | ✅ |
| Unpack / build super image (butuh `lpunpack` / `lpmake`) | ⚠️ wrapper |
| Vendor boot unpack (butuh `magiskboot`) | ⚠️ wrapper |
| APK decode / build (`apktool`), decompile (`jadx`), sign / verify (`apksigner`) | ⚠️ wrapper |
| Konversi filesystem image (ext4 / f2fs / erofs) — jalan beneran via tool eksternal, dites (stub + ekstraksi ext4 asli) | ✅ |
| Manajer file TAR (list / extract / create) | ✅ |
| Plugin: jalankan script `.py` / `.sh` di project | ✅ |
| GUI desktop (Tkinter, 8 tab) + CLI — keduanya memanggil lapisan layanan yang sama | ✅ |
| Cek tool eksternal (`kitchen tools`) dengan petunjuk install Windows + Linux | ✅ |
| Magisk patch boot (ROOT) | ⚠️ dipisah, hanya peringatan + penolakan jujur (lihat bawah) |

Daftar lengkap per fitur, termasuk perbandingan dengan MIO-KITCHEN: lihat [docs/FEATURES.md](docs/FEATURES.md).

## Yang dibutuhkan

**Wajib (engine inti):**

- Python 3.10+ — engine inti Julia Kitchen murni Python stdlib, **tanpa dependensi runtime apa pun**.
- Tkinter — untuk GUI (biasanya sudah termasuk di installer Python).

**Opsional (hanya untuk langkah tertentu — kalau tidak ada, tool memberi pesan jelas, bukan gagal diam-diam):**

| Tool | Untuk | Cek |
|---|---|---|
| Java (JDK 17+) | Runtime baksmali / smali / apktool / jadx | `kitchen tools` |
| baksmali / smali | Bongkar `services.jar` jadi `.smali` dan rakit lagi | `kitchen tools` |
| apktool 3.0.3 | Decode / rebuild APK | `kitchen tools` |
| jadx | Decompile DEX jadi Java (baca saja) | `kitchen tools` |
| apksigner | Tanda tangan / verifikasi APK hasil rebuild | `kitchen tools` |
| magiskboot | Unpack vendor_boot (v3/v4) | `kitchen tools` |
| lpunpack / lpmake | Unpack / build super image | `kitchen tools` |
| avbtool | Tool VBMeta alternatif (patch vbmeta inti sudah pure Python) | `kitchen tools` |
| fastboot / adb | Flash ke HP + cek perangkat | `kitchen tools` |
| erofs-utils | Unpack / repack image EroFS | `kitchen tools` |

## Install & jalanin di Linux

> Status: **dites di Linux** (VM ini, Python 3.12). Lihat [Batasan](#batasan-yang-jujur-baca-sebelum-dipakai).

```bash
# 1. Masuk ke folder repo
cd julia-kitchen

# 2. (Opsional, disarankan) install supaya perintah `kitchen` tersedia
pip install -e .

# 3. Cek tool eksternal yang sudah / belum terpasang
kitchen tools
# Kalau belum install (langkah 2), pakai:
PYTHONPATH=src python3 -m julia_kitchen tools
```

**Jalankan GUI di Linux:**

```bash
./run-gui.sh
# atau:
PYTHONPATH=src python3 -m julia_kitchen gui
```

**Jalankan CLI di Linux:**

```bash
kitchen --help
kitchen detect rom-unpack/
# Kalau belum `pip install -e .`, awali dengan PYTHONPATH=src:
PYTHONPATH=src python3 -m julia_kitchen --help
```

> Catatan: menjalankan `python3 -m julia_kitchen` dari root repo **butuh `PYTHONPATH=src`** atau `pip install -e .` dulu. Ini bukan bug — layout repo memakai `src/`.

## Install & jalanin di Windows

> ⚠️ Status: **Windows BELUM dites** — instruksi di bawah ini ditulis dari struktur kode (Python + Tkinter + script `run-gui.bat`), bukan dari hasil jalan di Windows beneran. Kalau ada yang tidak jalan di Windows, laporkan — jangan dianggap sudah terbukti.

```bat
:: 1. Install Python 3.10+ dari python.org — CENTANG "Add Python to PATH" saat install.
::    (Tkinter sudah termasuk di installer resmi python.org.)
:: 2. Install Java JDK 17+ kalau mau pakai baksmali / smali / apktool / jadx.
:: 3. Buka Command Prompt di folder repo, lalu:
cd julia-kitchen
pip install -e .
kitchen tools
```

**Jalankan GUI di Windows:**

```bat
:: Klik dua kali run-gui.bat, atau dari Command Prompt:
run-gui.bat
:: atau:
python -m julia_kitchen gui
```

**Jalankan CLI di Windows:**

```bat
kitchen --help
kitchen detect rom-unpack\
:: Kalau belum `pip install -e .`, set PYTHONPATH dulu:
set PYTHONPATH=%CD%\src
python -m julia_kitchen --help
```

## Cara pakai — alur kerja lengkap

Alur end-to-end: **unpack → deteksi → patch mock location → verifikasi → debloat → patch boot + vbmeta → final check → repack → flash-plan**.

### Cara cepat: pipeline (satu perintah, berhenti sebelum flash)

```bash
kitchen pipeline rom.zip kerja/
# Pipeline menjalankan: unpack -> detect -> patch services.jar (butuh baksmali/smali)
#   -> verify -> final-check -> flash-plan.
# Hasil pipeline DITANDAI tidak aman di-flash sampai boot + vbmeta dipatch.
```

### Cara manual langkah per langkah

```bash
# 1. Buat project
kitchen project create proyek-ku

# 2. Unpack ROM
kitchen unpack rom.zip kerja/unpacked

# 3. Deteksi versi Android + layout mock location
kitchen detect kerja/unpacked
#    Laporan: api_level, versi Android, layout "12+" atau "pre-12",
#    kelas mock yang ditemukan / hilang.

# 4. Patch mock location (lihat bagian Patch A/B/C di bawah)
kitchen patch kerja/unpacked --patches A,B --project kerja/
#    ...atau langsung dari services.jar (butuh baksmali/smali):
kitchen patch kerja/unpacked/system/framework/services.jar \
    --out kerja/services-patched.jar --patches A,B --project kerja/

# 5. Verifikasi hasil patch (gagal keras kalau belum ter-patch)
kitchen verify kerja/unpacked
#    Exit code 1 + pesan jelas kalau patch belum nempel.

# 6. Debloat (opsional) — lihat bagian Debloat di bawah
kitchen debloat list kerja/unpacked
kitchen debloat remove kerja/unpacked YouTube Chrome --project kerja/

# 7. Patch boot + vbmeta — WAJIB untuk ROM oprek (lihat bagian bawah)
kitchen boot patch boot.img --out boot-patched.img --project kerja/
kitchen vbmeta patch vbmeta.img --out vbmeta-patched.img --project kerja/

# 8. Final check — memastikan boot + vbmeta sudah dipatch
kitchen final-check kerja/
#    Kalau boot/vbmeta belum dipatch: HASIL: TIDAK AMAN DI-FLASH (exit 1).

# 9. Repack + rencana flash
kitchen image repack-all kerja/unpacked
kitchen flash-plan --device "HP tes" --partition boot=boot-patched.img \
    --partition vbmeta=vbmeta-patched.img --project kerja/
#    flash-plan HANYA mencetak perintah fastboot + checklist — tool ini
#    TIDAK me-flash apa pun sendiri. Flash tetap keputusan pengguna.
```

### GUI

GUI (Tkinter) punya 8 tab dan memanggil **lapisan layanan yang sama** dengan CLI, jadi hasilnya identik:

| Tab | Isi |
|---|---|
| Proyek & ROM | Buat project, unpack ROM, deteksi versi + layout |
| Mock Location | Pilih patch A/B/C, jalankan patch, verifikasi, final check, repack final |
| Boot & VBMeta | Info / unpack / repack / patch boot.img dan vbmeta.img |
| Images | Deteksi jenis image, unpack super, repack semua image, debloat |
| Debloat | Daftar aplikasi sistem + centang, hapus yang dipilih |
| APK | Decode / build APK (apktool), decompile (jadx) |
| Flash | Tampilkan rencana flash + checklist keselamatan |
| Tools | Cek semua tool eksternal + log |

## Patch mock location (A/B/C)

Patch bekerja pada file `.smali` hasil `baksmali` dari `services.jar`. Logikanya mengikuti Smali Patcher Reborn (saadnahid7, `Catalog.java`, dari riset 13 Nov 2026) — menargetkan *descriptor* method, bukan pencarian pola teks bebas seperti fOmey (yang mati di Android 12+).

| Patch | Nama | Cara kerja | Status |
|---|---|---|---|
| **A** | mock-hide (**wajib**, default) | NOP setiap panggilan `Location.setIsFromMockProvider(Z)V` di `MockLocationProvider` (+ `LocationManagerService` sebagai cadangan). Satu `invoke-virtual` = 3 code unit, diganti 3 `nop` supaya panjang kode tidak berubah. | ✅ |
| **B** | mock-permission | Di method test-provider, paksa hasil `AppOpsHelper.noteOp(OP_MOCK_LOCATION)` jadi `true`; method `canCallerAccessMockLocation` dan `noteMockLocationAccess` diubah jadi `return true`. | ✅ |
| **C** | gnss-off (opsional) | Method `reportLocation` / `onReportLocation` di `GnssLocationProvider` diubah jadi `return false` (matikan update GPS asli). | ✅ |

Kenapa patch yang sama berlaku untuk Android 12–15: perubahan pemecah **hanya terjadi di Android 12 (API 31)** — `LocationManagerService` dipecah jadi `LocationProviderManager` + `MockableLocationProvider` + `MockLocationProvider`, dan tanda mock sekarang dicap di `MockLocationProvider.setProviderLocation()`. Android 13, 14, 15 **tidak mengubah kontrak mock location**; kerusakan di versi itu dari sisi tool patching, bukan API baru. `Location.java` (`isMock()` / `setMock()`) ada di `framework.jar`, **bukan** `services.jar` — engine ini tidak menyentuhnya.

**Kejujuran engine:**

- Patch hanya bekerja pada file `.smali` (hasil `baksmali`). Engine ini tidak mengarang `classes.dex` dan tidak mengklaim bisa membongkar dex tanpa baksmali/smali.
- Kalau kelas target tidak ditemukan sama sekali, patch **GAGAL KERAS** (`PatchFailed`) — tidak pernah silent no-op.
- Verifikasi (`kitchen verify`) menghitung sisa panggilan `setIsFromMockProvider` — harus nol setelah Patch A.

## Patch boot & vbmeta

Patch boot/vbmeta di sini adalah **patch VERIFIKASI, BUKAN patch Magisk buat root**. Tujuannya satu: mematikan AVB/dm-verity supaya ROM yang sudah dioprek mau di-load dan bisa booting normal.

```bash
# Info + unpack / repack boot.img (pure Python, header ANDROID! v0–v4)
kitchen boot info boot.img
kitchen boot unpack boot.img --out boot.unpacked
kitchen boot repack boot.unpacked --out boot-repacked.img
kitchen boot patch boot.img --out boot-patched.img --project kerja/

# DTBO (pure Python)
kitchen dtbo info dtbo.img
kitchen dtbo unpack dtbo.img --out dtbo.unpacked
kitchen dtbo repack dtbo.unpacked --out dtbo-repacked.img

# VBMeta (pure Python): baca header + patch flag disable verity + verification
kitchen vbmeta info vbmeta.img
kitchen vbmeta patch vbmeta.img --out vbmeta-patched.img --project kerja/

# Vendor boot (butuh magiskboot — format VNDRBOOT, bukan boot.img)
# -> lewat tab Images / fungsi vendor_boot_unpack
```

Perintah flash yang dihasilkan `flash-plan` memakai cara yang sama seperti fastboot resmi:

```bash
fastboot flash vbmeta --disable-verity --disable-verification vbmeta-patched.img
fastboot flash boot boot-patched.img
```

**Catatan jujur soal vbmeta:** mengubah flag pada vbmeta yang ditandatangani akan merusak tanda tangannya — cara ini hanya bermakna dengan **bootloader sudah unlock** (saat itulah verifikasi dilewati). Belum teruji di HP nyata.

**Magisk (ROOT) — OPSIONAL, dipisah total dari alur utama.** Alur utama ROM **tidak pernah** memanggil Magisk — Magisk hanya jalan kalau pengguna memilihnya eksplisit (`kitchen magisk` / tombol khusus di tab Boot & VBMeta + dialog konfirmasi + peringatan root).

- **Jalur A — `kitchen magisk use-patched <boot.img stok> <magisk_patched.img> [--project DIR]`:** untuk yang sudah punya `magisk_patched.img` dari aplikasi Magisk di HP. Kitchen memverifikasi file itu (header boot valid, kernel tidak berubah, ramdisk berubah, beda dari stok) lalu mencatatnya di manifest. Ini jalur yang benar-benar bisa jalan hari ini.
- **Jalur B — `kitchen magisk patch <boot.img> --apk <Magisk.apk>`:** hanya menjalankan langkah yang memang bisa dilakukan `magiskboot` (unpack boot.img). Patch Magisk PENUH tetap butuh aplikasi Magisk di HP — tool ini tidak pernah mengklaim sebaliknya. Kalau `magiskboot` belum terpasang, gagal dengan pesan jelas + cara install.
- **Flash:** `kitchen flash-plan --magisk-boot <magisk_patched.img>` (atau isi kolom Boot Magisk di tab Flash) mengganti perintah flash boot dengan image Magisk itu, sebagai langkah opsional terpisah dengan peringatan root sendiri.

**Risiko root (baca sebelum pakai):** HP jadi ter-root — aplikasi bank/e-wallet/game bisa menolak jalan, SafetyNet/Play Integrity bisa gagal, garansi bisa hangus, update OTA bisa gagal. Kalau image-nya salah, HP bisa bootloop — selalu pegang `boot.img` STOK untuk balik lagi: `fastboot flash boot boot.img`. Jangan campur patch verifikasi (no-root) dengan patch Magisk (root).

## Remove bloatware / debloat

Debloat bekerja di **level ROM, bukan di HP yang sudah nyala**: dari ROM hasil unpack, APK sistem dipindai di `system/app`, `system/priv-app`, `product/app`, `product/priv-app`, `vendor/app`, `vendor/priv-app`, `system_ext/app`, `system_ext/priv-app`, `odm/app`, `odm/priv-app`. Pengguna memilih yang dihapus; saat repack, APK itu tidak ikut disertakan (file `.apk` + saudara `.odex`/`.vdex` dihapus dari folder unpack).

### Cara pakai — CLI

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

### Cara pakai — GUI

Tab **Debloat**: isi "Root ROM / folder system" (dan "Folder project" kalau mau hasilnya dicatat ke manifest) → **Muat Daftar Aplikasi Sistem** → centang aplikasi yang mau dihapus → **Hapus yang Dipilih**. Daftar aplikasi yang sudah dihapus tampil di bawah daftar centang, dan detailnya (termasuk lokasi backup) ada di log.

### Keamanan — WAJIB dibaca

- **Backup dulu, baru hapus.** Setiap APK yang dihapus disalin dulu ke folder backup (`<root>/.julia-kitchen/debloat-backup/<waktu>/` atau `--backup-dir`), beserta laporan `report.json` berisi daftar yang dihapus, ukuran, dan apakah ada yang kritis.
- **Aplikasi KRITIS tidak bisa dihapus diam-diam.** Daftar kritis: `SystemUI`, `Settings`, `SettingsProvider`, `Telecom`, `TelephonyProvider`, `PackageInstaller`, `framework-res`, `DownloadProvider`, `MediaProvider`, `ContactsProvider`, `KeyChain`, `CertInstaller`, `CellBroadcastReceiver`, `EmergencyInfo`. Menghapusnya hampir pasti bikin ROM tidak bisa boot. Tanpa konfirmasi eksplisit (`--force-critical` di CLI / dialog konfirmasi di GUI), penghapusan **DITOLAK dan tidak ada file yang diubah sama sekali** (dicek dulu, baru dihapus).
- **Aplikasi "hati-hati"** (`WebView`, `Launcher`, `SetupWizard`, `GooglePlayServices`, `Play Store`, `MMS`, `Contacts`, `Dialer`): boleh dihapus, tapi banyak aplikasi lain bergantung padanya — pikir dua kali.
- **Debloat yang salah juga bisa bikin bootloop.** Karena itu final check **memperingatkan** kalau ada aplikasi kritis yang dihapus, walau sudah dikonfirmasi. Peringatan ini tidak memblokir flash (pengguna sudah konfirmasi eksplisit), tapi risikonya tetap dilaporkan.
- **Daftar kritis di atas panduan umum** — nama APK bisa beda antar vendor (Samsung/MIUI/HyperOS). Selalu cek per ROM: kalau ragu, jangan hapus. Kalau ROM tidak bisa boot setelah debloat, kembalikan APK dari folder backup lalu repack ulang.

### Umumnya aman vs jangan dihapus (panduan umum, cek per ROM)

| Kategori | Contoh | Keterangan |
|---|---|---|
| Umumnya aman dihapus | YouTube, Chrome, Maps, Gmail, Drive, Photos, aplikasi game/vendor bawaan, Facebook bawaan | Aplikasi pengguna biasa yang bisa di-install ulang dari Play Store |
| Hati-hati | WebView, Launcher bawaan, SetupWizard, Google Play Services, Play Store | Banyak aplikasi bergantung; hapus hanya kalau tahu penggantinya |
| **JANGAN dihapus** | SystemUI, Settings, Telecom, TelephonyProvider, PackageInstaller, framework-res, DownloadProvider, MediaProvider, ContactsProvider, KeyChain | Dibutuhkan sistem untuk boot / telepon / install paket |

### Status debloat di v1

- ✅ List APK sistem dari ROM hasil unpack — diimplementasi + dites.
- ✅ Remove + backup + laporan JSON — diimplementasi + dites.
- ✅ Perlindungan aplikasi kritis (tolak tanpa konfirmasi, atomic) — diimplementasi + dites.
- ✅ Dry-run — diimplementasi + dites.
- ✅ CLI (`debloat list` / `debloat remove`) + tab GUI Debloat — diimplementasi; GUI dites smoke di Linux (xvfb).
- ✅ Peringatan debloat kritis di final check — diimplementasi + dites.
- ❌ Belum di v1: debloat langsung dari image `.img`/super tanpa unpack dulu (harus unpack dulu — sesuai alur kitchen), dan daftar kritis per-vendor otomatis (masih daftar umum + cek manual per ROM).

Dokumen debloat lengkap: [docs/DEBLOAT.md](docs/DEBLOAT.md).

## Apa yang Julia Kitchen perbaiki dari Mio

Perbandingan lengkap ada di [docs/FEATURES.md](docs/FEATURES.md). Yang di bawah ini **hanya klaim yang benar-benar ada implementasi + tesnya di v1** — selebihnya tidak diklaim.

1. **Patch mock location A/B/C — tidak ada di MIO-KITCHEN; di CRB ada sebagai fitur premium/berbayar (bos pernah pakai).** Ini pembeda utama Julia Kitchen dari Mio: patch `services.jar` level sistem (tanpa root) untuk Android 12–15, dengan verifikasi gagal-keras. Di Mio, fitur ini tidak ada sama sekali.
2. **Aturan keras boot + vbmeta ditegakkan otomatis.** Di Mio/CRB, patch boot/vbmeta adalah tool manual yang bisa kelewat. Di Julia Kitchen, `final-check` dan `pipeline` menolak lanjut dan `flash-plan` menandai hasil **TIDAK AMAN DI-FLASH** kalau ROM oprek belum dipatch boot + vbmeta — mencegah bootloop karena langkah kelewat.
3. **Deteksi versi lebih luas.** Tabel XDA MIO-KITCHEN tertulis support Android 10–13. Julia Kitchen mendeteksi API 28–37 (Android 9–17) dari `build.prop` dan membedakan layout mock 12+ vs pra-12 — dites lewat fixture (bukan ROM nyata, lihat Batasan).
4. **Debloat yang dites + aman.** Pada tabel XDA MIO-KITCHEN v4.1.5, debloat masih berstatus "Supporting" (belum selesai); di v4.2.0 tertulis ✓. Julia Kitchen menyamainya **dengan tambahan yang dites**: perlindungan aplikasi kritis (tolak tanpa konfirmasi, atomic), backup + laporan JSON, dry-run, dan peringatan debloat kritis di final check.
5. **Engine inti murni Python stdlib, tanpa dependensi runtime** — semua fitur inti (patch smali, boot/dtbo/vbmeta, debloat, tar, deteksi) jalan dan dites tanpa tool eksternal. Tool eksternal hanya dibutuhkan untuk langkah yang memang tidak bisa dilakukan murni Python (baksmali/smali, apktool, lpunpack/lpmake, dst), dan kalau tidak ada, tool memberi pesan install yang jelas — bukan gagal diam-diam.
6. **Verifikasi yang gagal keras, bukan silent no-op.** Patch yang tidak menemukan kelas target, dan verify sebelum patch, sama-sama gagal dengan pesan jelas (exit code 1). Ini pelajaran langsung dari kegagalan fOmey Smali Patcher di Android 12+ (silent no-op / bootloop).

Yang **tidak** diklaim sebagai perbaikan (karena belum ada di v1): deodexer, ekstraksi DTB, Samsung DISARM, unpack/pack format khusus (kdz, ozip/ofp, PAC, AMLogic, RockChip), dan build image bulk ala CRB — lihat [docs/FEATURES.md](docs/FEATURES.md).

## Batasan yang jujur (baca sebelum dipakai)

- **Belum dites di HP nyata atau flash nyata.** Tes otomatis (86 tes) memakai fixture sintetis di Linux — kecuali ekstraksi ext4 yang memakai image ext4 asli + `debugfs` asli. Pekerjaan ROM spesn 22 Nov 2026 memakai firmware asli untuk verifikasi manual (patch A/B/C di services.jar asli + roundtrip boot.img v3 byte-identik + vbmeta big-endian), tapi tetap: tidak ada satu pun klaim "sudah terbukti boot di HP" di repo ini — kalau ada yang mengklaim begitu, itu salah.
- **Odex/vdex cleanup di ROM nyata sudah dilakukan manual sekali (spesn, 22 Nov 2026).** `services.{odex,vdex,art}` basi dihapus dari system image asli via `debugfs`, terverifikasi hilang + `e2fsck` bersih. Tapi jalur otomatis kitchen (`list_stale_oat`) sendiri belum dites di ROM beneran (termasuk jar yang ter-strip, kodenya hanya ada di `.vdex`).
- **GMS FusedLocationProvider belum teruji.** Patch menyasar `services.jar` (AOSP). Apakah lokasi dari Google Play Services (FusedLocationProvider) ikut bersih dari tanda mock, belum dites.
- **Variasi OEM belum teruji.** Nama/posisi kelas bisa beda di Samsung (One UI), MIUI/HyperOS, dan ROM vendor lain. Patch gagal keras kalau kelas target tidak ditemukan — itu disengaja, supaya tidak silent no-op.
- **Windows belum dites.** GUI/CLI Windows hanya ditulis dari struktur kode + `run-gui.bat`; yang dites hanya Linux + smoke test GUI di bawah `xvfb-run`.
- **Boot img v0–v4 (pure Python).** Parser boot murni mendukung header `ANDROID!` v0–v4, termasuk trailer (vbmeta tertanam + footer AVB) yang dikembalikan byte-identik saat repack; roundtrip boot.img v3 asli (spesn) terverifikasi byte-identik. `vendor_boot` (format `VNDRBOOT`, beda dari `boot.img`) tetap hanya lewat wrapper `magiskboot`. Super image hanya lewat wrapper `lpunpack`/`lpmake`. Konversi filesystem (ext4/f2fs/erofs) dijalankan beneran (`kitchen image convert`): folder hasil unpack di-build ke image tujuan; image diekstrak dulu (ext4 via `debugfs rdump`, erofs via `fsck.erofs --extract`). Ekstraksi image f2fs belum didukung (butuh mount root). Dites dengan tool stub + image tiruan; tool asli (make_ext4fs/mkfs.erofs/mkfs.f2fs) tidak ada di VM ini, jadi kalau belum terpasang tool gagal jelas dengan cara install.
- **Magisk patch penuh tidak bisa dilakukan tool ini.** `kitchen magisk patch` (Jalur B) hanya menjalankan `magiskboot unpack` — patch penuh butuh aplikasi Magisk di HP; yang tool ini bisa verifikasi adalah `magisk_patched.img` hasil aplikasi itu (Jalur A).
- **Patch mock location bisa disalahgunakan untuk fake GPS** (misalnya di aplikasi ojol) — itu melanggar aturan Gojek/Grab dan akun driver bisa kena suspend/putus. Pengguna sudah diperingatkan; risiko pemakaian ada di pengguna.
- **Selalu pegang firmware STOK dengan model persis sebelum flash, dan tes pertama di HP TES, bukan HP harian.** Flash bisa menghapus data dan — kalau langkah dilewati — membuat HP bootloop.

## Tes

```bash
# Dari root repo (butuh pytest — satu-satunya dependensi pengembangan):
pip install pytest
python3 -m pytest -q
# Hasil v1: 26 passed (10 patch smali, 7 deteksi, 9 debloat).
# Smoke test GUI di Linux (xvfb-run): 8 tab tampil tanpa crash.
```

## Lisensi

MIT — lihat [LICENSE](LICENSE). Dibangun 22 Nov 2026 sebagai kitchen ROM PC (Linux + Windows), versi sempurna dari MIO-KITCHEN + patch mock location.
