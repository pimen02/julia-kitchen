# Daftar Fitur — Julia Kitchen v1 vs MIO-KITCHEN

Dokumen ini membandingkan Julia Kitchen v1 dengan MIO-KITCHEN, fitur per fitur, dengan sumber. Status ditulis jujur berdasarkan kode di repo ini (dicek 22 Nov 2026) — bukan dari klaim pemasaran.

## Sumber perbandingan

- Tabel fitur MIO-KITCHEN: thread XDA **"MIO-KITCHEN-[GUI-Android-Rom-Tool]-[V4.1.5]"** (https://xdaforums.com/t/mio-kitchen-windows-linux-macos-android-free-android-rom-tool-v3-2-0.4642850/) dan update V4.2.0 di thread yang sama. Status Mio di bawah memakai tabel V4.1.5; kalau V4.2.0 berbeda, dicatat.
- Repo MIO-KITCHEN: https://github.com/ColdWindScholar/MIO-KITCHEN-SOURCE (rilis: https://github.com/ColdWindScholar/MIO-KITCHEN-SOURCE/releases).
- Status Julia Kitchen: dicek langsung dari `src/julia_kitchen/*.py`, `tests/`, dan hasil `pytest` (86 passed).

## Arti status

| Simbol | Arti |
|---|---|
| ✅ | Diimplementasi **+ dites** (ada tes pytest yang lolos) |
| 🟡 | Diimplementasi, **belum ada tes pytest khusus** (jalan dari kode, belum dibuktikan tes otomatis) |
| ⚠️ | **Wrapper / sebagian** — butuh tool eksternal, atau hanya menyiapkan perintah |
| ❌ | **Belum di v1** |

## 1. Fitur ala MIO-KITCHEN (tabel XDA)

| Fitur (nama di tabel XDA) | MIO-KITCHEN | Julia Kitchen v1 | Keterangan |
|---|---|---|---|
| Multiple project support | ✓ | 🟡 | `kitchen project create/list/delete` + tab Proyek & ROM. Ada di CLI+GUI, belum ada tes pytest khusus. |
| Delete single project | ✓ | 🟡 | `kitchen project delete <nama>`. Sama seperti di atas. |
| Delete single partition | ✓ | ❌ | Tidak ada perintah hapus partisi tunggal di v1. |
| ROM extraction automatically | ✓ | 🟡 | `kitchen unpack <zip/tar/folder> <dest>` + `scan_rom`. Ada di CLI+GUI, belum ada tes pytest khusus. |
| Customizable bash scripts | ✓ (bahkan support python script) | 🟡 | `kitchen plugin run <project> <script.py/.sh>` + `plugin list`. Ada, belum ada tes pytest khusus. |
| Debloater | "Supporting" (v4.1.5) / ✓ (v4.2.0) | ✅ | `kitchen debloat list/remove` + tab Debloat. **9 tes lolos**: list, remove, backup, perlindungan kritis (atomic), dry-run, final-check warning. Tambahan dari Mio: daftar kritis + backup + laporan JSON + peringatan final-check. |
| Unpack/Repack boot.img | ✓ | ✅ | Pure Python (header `ANDROID!` v0–v4 + trailer vbmeta/footer AVB): `kitchen boot info/unpack/repack/patch`. **6 tes lolos** (roundtrip v3/v4 sintetis byte-identik + tolak payload berubah + regresi v0); roundtrip boot.img v3 asli (Redmi Note 11, spesn) terverifikasi byte-identik 22 Nov 2026. |
| Dtb extraction | "Supporting" | ❌ | Tidak ada ekstraksi DTB di v1 (yang ada: DTBO, lihat bawah). |
| Unpack/Repack dtbo.img | ✓ (di CRB; di tabel Mio tercakup "Build image") | 🟡 | Pure Python: `kitchen dtbo info/unpack/repack`. Ada, belum ada tes pytest khusus. |
| SAMSUNG ROM DISARM | "Supporting" | ❌ | Hanya disebut di docstring `images.py` sebagai rencana wrapper — **tidak ada fungsi / CLI-nya di v1**. |
| Build image | ✓ | ⚠️ | Sebagian: `super build` via `lpmake` (wrapper) + `image repack-all` (repack boot/dtbo). Build image ext4/erofs/f2fs kini **dijalankan beneran** (`kitchen image convert` → `convert_image()`: folder → make_ext4fs / mkfs.erofs / mkfs.f2fs + sload.f2fs; image → ekstrak dulu via debugfs / fsck.erofs) — **dites** (26 tes stub + ekstraksi ext4 asli debugfs). |
| Unpack super | ✓ | ⚠️ | `kitchen super unpack` via `lpunpack` (butuh tool eksternal). |
| Support Android 10/11/12/13 | ✓ | ✅ | Julia mendeteksi **API 28–37 (Android 9–17)** dari `build.prop` + layout mock 12+ vs pra-12. **7 tes deteksi lolos.** Catatan: ini deteksi + patch fixture, bukan tes ROM nyata (lihat README → Batasan). |
| Deodexer | "Supporting" | ❌ | Tidak ada deodexer di v1. |
| Build super image | ✓ | ⚠️ | `kitchen super build` via `lpmake` (butuh tool eksternal, perintah dibuat oleh `super_build_command`). |
| Build image bulk | "Supporting" (v4.1.5) / ✓ (v4.2.0) | ⚠️ | Sebagian: `kitchen image repack-all` me-repack semua folder boot/dtbo sekaligus (bulk repack). Bukan build image bulk ala CRB. |
| AMLogic unpack/repack | Unpack ✓, Repack "Supporting" | ❌ | Tidak ada di v1. |
| RockChip second image | ✓ | ❌ | Tidak ada di v1. |
| Pac image unpack | ✓ | ❌ | Tidak ada di v1. |
| Magisk patch | ✓ (di CRB) | ✅ | **Opsional, dipisah total dari alur utama.** Jalur A (`kitchen magisk use-patched`): verifikasi `magisk_patched.img` dari aplikasi Magisk (header valid, kernel tidak berubah, ramdisk berubah) + catat ke manifest — **dites** (valid/invalid/identik/kernel berubah/ramdisk sama/file rusak/v3). Jalur B (`kitchen magisk patch`): jalankan `magiskboot unpack` + cek APK ZIP — **dites pakai stub magiskboot**; hasilnya selalu `patched: false` (jujur: patch penuh tetap butuh aplikasi Magisk). Flash-plan `--magisk-boot` menampilkan langkah root terpisah + peringatan — **dites**. Penjaga di tes: alur utama (pipeline/final-check) tidak menyebut Magisk. **Belum dites di HP nyata.** |
| VBMeta tool | ✓ (di CRB) | ✅ | Pure Python: `kitchen vbmeta info/patch` (flag disable verity + verification, big-endian — bug little-endian diperbaiki 22 Nov 2026). **4 tes lolos** (parse big-endian + tulis flag + idempotent). |
| TAR file manager | ✓ (di CRB) | 🟡 | `kitchen tar list/extract/create` (pure Python). Ada, belum ada tes pytest khusus. |
| Log untuk semua task | ✓ (di CRB) | 🟡 | Panel Log di GUI + keluaran JSON di CLI. Ada, belum ada tes pytest khusus. |
| Support Ext4 / F2FS / EroFS | ✓ (di CRB) | ✅ | `kitchen image convert` **menjalankan konversi beneran** (folder → image; image → ekstrak dulu via debugfs/fsck.erofs, lalu build; f2fs dua langkah mkfs.f2fs + sload.f2fs supaya isinya ikut masuk). **26 tes lolos** (tool stub + image tiruan; ekstraksi ext4 teruji dengan debugfs asli). Batasan jujur: tool asli (make_ext4fs/mkfs.erofs/mkfs.f2fs) tidak ada di VM ini — kalau tidak terpasang, gagal jelas (ToolMissing + cara install); ekstraksi image f2fs butuh mount root (belum di v1); belum dites di image ROM nyata. |
| Output formats (img / new.dat / new.dat.br / lz4.tar) | ✓ (di CRB) | ❌ | Tidak ada pilihan format output di v1. |
| Format khusus lain (kdz, ozip/ofp, PAC, MTK port, sdat, dtc, logo, payload) | ✓ (di CRB/Mio, sebagian) | ❌ | Hanya disebut di docstring `images.py` — **tidak ada fungsi / CLI-nya di v1**. |

## 2. Fitur yang HANYA ada di Julia Kitchen (tidak ada di Mio)

| Fitur | Status v1 | Keterangan |
|---|---|---|
| **Patch mock location A/B/C di `services.jar`** | ✅ | **13 tes lolos.** Patch A (NOP `setIsFromMockProvider`), B (paksa `noteOp(OP_MOCK_LOCATION)` true + `return true`), C (gnss-off). Mode folder `.smali` (pure Python) dan mode `services.jar` (butuh baksmali/smali). Mengikuti Smali Patcher Reborn (`Catalog.java`). Catatan: di CRB, patch mock location ada sebagai fitur premium/berbayar (bos pernah pakai) — jadi pembeda ini berlaku terhadap Mio, bukan terhadap CRB. |
| **Verifikasi patch gagal keras** | ✅ | `kitchen verify` menghitung sisa panggilan `setIsFromMockProvider` — harus nol setelah Patch A. Kalau kelas target tidak ditemukan, patch gagal (`PatchFailed`), tidak pernah silent no-op. Dites (termasuk fixture negatif + fixture pra-12). |
| **Final check — aturan keras boot+vbmeta** | 🟡 | `kitchen final-check` / `pipeline` menolak lanjut kalau ROM oprek belum dipatch boot + vbmeta (hasil ditandai **TIDAK AMAN DI-FLASH**). Logikanya ada; yang dites pytest baru jalur peringatan debloat kritis — jalur boot/vbmeta belum ada tes pytest khusus. |
| **Rencana flash + checklist keselamatan** | 🟡 | `kitchen flash-plan` mencetak perintah fastboot (`--disable-verity --disable-verification`) + checklist (firmware stok, HP tes, bootloader unlock, baterai >50%, dst). Tool **tidak me-flash sendiri**. Ada, belum ada tes pytest khusus. |
| **Cek tool eksternal** | 🟡 | `kitchen tools` memeriksa java, baksmali, smali, apktool, jadx, apksigner, magiskboot, lpunpack, lpmake, avbtool, fastboot, adb, erofs, payload-dumper — dengan petunjuk install Windows + Linux kalau belum ada. Ada, belum ada tes pytest khusus. |
| **APK decode / build / decompile / sign** | ⚠️ | `kitchen apk decode/build` (apktool), `kitchen jadx` (decompile, baca saja). Wrapper — butuh tool eksternal. `apksigner sign/verify` ada di `apk.py` tapi **belum ada subcommand CLI-nya di v1**. |
| **GUI 8 tab (Tkinter)** | 🟡 | Tab: Proyek & ROM, Mock Location, Boot & VBMeta, Images, Debloat, APK, Flash, Tools. GUI memanggil lapisan layanan yang sama dengan CLI. Smoke test di Linux (`xvfb-run`): 8 tab tampil tanpa crash. Windows belum dites. |

## 3. Ringkasan vs Mio

**Yang sudah menyamai Mio di v1:** project, unpack ROM, plugin, boot/dtbo unpack-repack, super unpack/build (wrapper), vbmeta tool, tar manager, log, debloat.

**Yang melebihi Mio di v1 (dengan bukti tes):** patch mock location A/B/C + verifikasi gagal-keras (tidak ada di Mio), debloat dengan perlindungan kritis + backup + laporan JSON (9 tes), deteksi Android sampai API 37 (7 tes).

**Yang melebihi Mio di v1 (tanpa tes pytest khusus):** aturan keras boot+vbmeta di final-check/flash-plan, cek tool eksternal dengan petunjuk install.

**Yang belum menyamai Mio di v1:** delete single partition, deodexer, dtb extraction, Samsung DISARM, AMLogic/RockChip/Pac, format khusus (kdz/ozip/ofp/sdat/dtc/logo), build image bulk, output format new.dat/lz4.tar, dan dukungan Android 14/15+ di **ROM nyata** (baru fixture).

## 4. Cara membaca dokumen ini

- Kalau sebuah fitur bertanda ✅, ada tes pytest yang membuktikannya — jalankan `python3 -m pytest -q` untuk melihat sendiri (v1: **26 passed**).
- Kalau bertanda 🟡/⚠️, fiturnya ada di kode tapi belum dibuktikan tes otomatis / butuh tool eksternal — jangan dianggap setara dengan ✅.
- Kalau bertanda ❌, jangan cari fiturnya di v1 — rencananya ada di README bagian Batasan, bukan di kode.
