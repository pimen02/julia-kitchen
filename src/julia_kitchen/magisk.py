"""Magisk (ROOT) — OPSIONAL, terpisah total dari alur utama tanpa root.

Alur utama Julia Kitchen TIDAK PERNAH memanggil modul ini. Magisk hanya
jalan kalau pengguna memilihnya secara eksplisit (subcommand ``kitchen
magisk`` / tombol khusus di GUI + dialog konfirmasi + peringatan root).

Dua jalur yang disediakan — keduanya jujur soal batasnya:

* Jalur A (``use-patched``): pengguna sudah punya ``magisk_patched.img``
  dari aplikasi Magisk di HP. Kitchen hanya MEMVERIFIKASI file itu
  (header boot valid, kernel tidak berubah, ramdisk berubah, file beda
  dari stok) lalu mencatatnya di manifest project. Ini jalur yang
  benar-benar bisa jalan hari ini.
* Jalur B (``patch``): pengguna memberi APK Magisk + boot.img stok.
  Kitchen menjalankan langkah yang MEMANG BISA dilakukan ``magiskboot``
  (unpack boot.img) dan menjelaskan dengan jujur langkah yang TETAP
  butuh aplikasi Magisk. Patch Magisk penuh TIDAK PERNAH diklaim —
  ``magiskboot`` saja tidak bisa melakukannya.

Magisk = root. Beda dari patch boot/vbmeta (verifikasi) di alur utama,
yang hanya mematikan AVB/dm-verity supaya ROM oprek bisa boot.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

from .errors import KitchenError, ToolMissing
from .images import MAGISK_WARNING, parse_boot_image
from .tools import require_tool, run_external

MAGISK_RISKS = (
    "RISIKO MAGISK (ROOT) — baca sebelum lanjut:\n"
    "- HP jadi ter-root: aplikasi yang mendeteksi root (perbankan, "
    "e-wallet, game tertentu) bisa menolak jalan; SafetyNet / Play "
    "Integrity bisa gagal sehingga Play Store, GPay, dan sejenisnya "
    "bermasalah.\n"
    "- Garansi HP bisa hangus; update OTA resmi bisa gagal.\n"
    "- Kalau image Magisk yang di-flash salah / bukan dari boot.img "
    "model ini, HP bisa bootloop — selalu pegang boot.img STOK untuk "
    "balik lagi (fastboot flash boot boot.img).\n"
    "- Patch Magisk penuh HANYA bisa lewat aplikasi Magisk di HP. "
    "Tool ini tidak pernah berpura-pura sudah me-root hanya dengan "
    "magiskboot."
)

MAGISK_FLASH_WARNING = (
    "LANGKAH OPSIONAL — ROOT (Magisk): perintah flash boot di bawah ini "
    "memakai magisk_patched.img, jadi HP AKAN TER-ROOT setelah boot. "
    "Jangan flash kalau tidak mau root. Untuk kembali tanpa root, flash "
    "ulang boot.img STOK: fastboot flash boot boot.img"
)

MAGISK_CONFIRM_TEXT = (
    "Saya paham: Magisk = root. HP akan ter-root, aplikasi bank / "
    "Play Integrity bisa bermasalah, dan saya sudah memegang boot.img "
    "STOK untuk balik lagi kalau bootloop."
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_magisk_patched(
    stock_boot: str | Path, patched_boot: str | Path
) -> dict:
    """Verifikasi magisk_patched.img dari aplikasi Magisk.

    Pemeriksaan (parser boot klasik ANDROID! v0-v2, pure Python):
    * kedua file harus boot.img valid (magic + payload lengkap);
    * file hasil patch harus BEDA dari stok (byte tidak identik);
    * kernel TIDAK BOLEH berubah (Magisk tidak mengubah kernel —
      kalau kernel berubah, file itu mencurigakan / bukan hasil patch
      Magisk yang normal);
    * ramdisk HARUS berubah (Magisk menyuntikkan init ke ramdisk —
      kalau ramdisk sama persis, file itu bukan hasil patch);
    * page_size harus sama dengan stok; ukuran total harus masuk akal.

    Mengembalikan dict dengan ``valid`` + daftar check. Kalau file
    bukan boot.img klasik (mis. header v3/v4), raise KitchenError
    dengan penjelasan — bukan ditebak-tebak.
    """
    stock = Path(stock_boot)
    patched = Path(patched_boot)
    if not stock.is_file():
        raise KitchenError(f"boot.img stok tidak ditemukan: {stock}")
    if not patched.is_file():
        raise KitchenError(f"magisk_patched.img tidak ditemukan: {patched}")
    if _sha256(stock) == _sha256(patched):
        return {
            "valid": False,
            "stock": str(stock),
            "patched": str(patched),
            "reason": "File hasil patch SAMA PERSIS dengan boot.img stok "
                      "(sha256 identik) — ini bukan hasil patch Magisk.",
            "checks": [{"name": "beda-dari-stok", "ok": False,
                        "detail": "sha256 stok dan hasil patch identik"}],
            "warnings": [],
        }

    stock_info = parse_boot_image(stock)
    patched_info = parse_boot_image(patched)

    checks: list[dict] = []
    warnings: list[str] = []

    def _check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    _check("header-valid", True,
           f"boot.img valid (header v{patched_info.header_version}, "
           f"page_size {patched_info.page_size})")
    _check("beda-dari-stok", True, "sha256 hasil patch berbeda dari stok")

    kernel_same = (
        stock_info.payloads.get("kernel") == patched_info.payloads.get("kernel")
        and stock_info.kernel_size == patched_info.kernel_size
    )
    _check("kernel-tidak-berubah", kernel_same,
           "kernel sama dengan stok" if kernel_same else
           f"kernel BERUBAH (stok {stock_info.kernel_size} byte -> "
           f"{patched_info.kernel_size} byte) — Magisk tidak mengubah "
           "kernel, file ini mencurigakan")
    ramdisk_changed = (
        stock_info.payloads.get("ramdisk") != patched_info.payloads.get("ramdisk")
    )
    _check("ramdisk-berubah", ramdisk_changed,
           f"ramdisk berubah (stok {stock_info.ramdisk_size} byte -> "
           f"{patched_info.ramdisk_size} byte)" if ramdisk_changed else
           "ramdisk SAMA PERSIS dengan stok — Magisk selalu menyuntikkan "
           "init ke ramdisk, jadi file ini kemungkinan bukan hasil patch")
    page_same = stock_info.page_size == patched_info.page_size
    _check("page-size-sama", page_same,
           f"page_size {patched_info.page_size}" if page_same else
           f"page_size berubah ({stock_info.page_size} -> "
           f"{patched_info.page_size}) — tidak normal untuk hasil patch")

    stock_size = stock.stat().st_size
    patched_size = patched.stat().st_size
    ratio_ok = 0.25 * stock_size <= patched_size <= 8 * stock_size
    _check("ukuran-masuk-akal", ratio_ok,
           f"ukuran hasil {patched_size} byte (stok {stock_size} byte)")
    if not ratio_ok:
        warnings.append(
            "Ukuran hasil patch jauh dari ukuran stok — periksa lagi "
            "apakah file ini benar magisk_patched.img dari boot.img ini."
        )
    if patched_info.header_version != stock_info.header_version:
        warnings.append(
            f"header_version berubah (v{stock_info.header_version} -> "
            f"v{patched_info.header_version}) — pastikan file ini dari "
            "boot.img yang sama."
        )

    valid = all(c["ok"] for c in checks)
    return {
        "valid": valid,
        "stock": str(stock),
        "patched": str(patched),
        "stock_info": stock_info.to_dict(),
        "patched_info": patched_info.to_dict(),
        "checks": checks,
        "warnings": warnings,
        "reason": "" if valid else "Ada check yang gagal — lihat daftar checks.",
    }


def check_magisk() -> dict:
    """Cek ketersediaan magiskboot + tampilkan risiko (tanpa mengubah apa pun)."""
    from .tools import find_tool

    found = find_tool("magiskboot")
    return {
        "magiskboot": found,
        "magiskboot_installed": bool(found),
        "warning": MAGISK_WARNING,
        "risks": MAGISK_RISKS,
        "note": "Patch Magisk penuh hanya lewat aplikasi Magisk di HP. "
                "Tool ini hanya bisa: verifikasi magisk_patched.img "
                "(Jalur A) dan unpack boot.img via magiskboot (Jalur B, "
                "sebagian).",
    }


def patch_with_magiskboot(
    boot_img: str | Path,
    magisk_apk: str | Path,
    work_dir: str | Path,
) -> dict:
    """Jalur B — langkah yang MEMANG BISA dilakukan magiskboot.

    1. Periksa magiskboot terpasang (kalau tidak, ToolMissing dengan
       petunjuk install Windows + Linux).
    2. Periksa boot.img valid (parser klasik).
    3. Periksa APK Magisk: harus file ZIP valid berisi AndroidManifest.
       JUJUR: isi APK tidak bisa dipastikan Magisk asli tanpa install —
       hasil cek ini hanya "ZIP valid", bukan "Magisk terverifikasi".
    4. Jalankan ``magiskboot unpack <boot.img>`` di work_dir — ini
       membuktikan tool jalan dan menyiapkan area kerja (kernel,
       ramdisk.cpio, dst).

    Hasilnya SELALU ``patched: False`` — patch penuh tetap butuh
    aplikasi Magisk di HP (patch ramdisk + repack lewat aplikasi),
    dan fungsi ini tidak pernah mengklaim sebaliknya.
    """
    require_tool("magiskboot")
    boot = Path(boot_img)
    apk = Path(magisk_apk)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    info = parse_boot_image(boot)

    if not apk.is_file():
        raise KitchenError(f"APK Magisk tidak ditemukan: {apk}")
    try:
        with zipfile.ZipFile(apk) as zf:
            names = zf.namelist()
    except zipfile.BadZipFile:
        raise KitchenError(
            f"APK Magisk bukan file ZIP valid: {apk} — periksa lagi "
            "apakah file ini benar APK Magisk."
        )
    if "AndroidManifest.xml" not in names:
        raise KitchenError(
            f"APK tidak berisi AndroidManifest.xml: {apk} — file ini "
            "kemungkinan bukan APK Android."
        )

    tool = require_tool("magiskboot")
    proc = run_external([tool, "unpack", str(boot)], cwd=str(work))
    if proc.returncode != 0:
        raise KitchenError(
            f"magiskboot unpack gagal (exit {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    unpacked = sorted(p.name for p in work.iterdir()) if work.is_dir() else []
    return {
        "patched": False,
        "status": "partial",
        "boot": str(boot),
        "boot_info": info.to_dict(),
        "apk": str(apk),
        "apk_check": "ZIP valid + berisi AndroidManifest.xml "
                     "(isi Magisk tidak bisa dipastikan tanpa install)",
        "work_dir": str(work),
        "unpacked_files": unpacked,
        "done": [
            "magiskboot tersedia dan bisa dijalankan",
            "boot.img valid (header klasik v0-v2)",
            "APK Magisk dicek sebagai ZIP valid",
            "magiskboot unpack selesai — area kerja siap di work_dir",
        ],
        "still_needed": (
            "Patch Magisk PENUH tetap butuh aplikasi Magisk di HP: "
            "buka aplikasi Magisk -> Install -> Select and Patch a File "
            "-> pilih boot.img stok -> ambil magisk_patched.img yang "
            "dihasilkan. Setelah itu pakai 'kitchen magisk use-patched' "
            "untuk verifikasi + catat ke project. "
            + MAGISK_WARNING
        ),
    }


def magisk_flash_command(patched_img: str | Path, slot: str = "") -> str:
    """Perintah fastboot untuk flash magisk_patched.img (langkah opsional)."""
    slot_arg = f" --slot {slot}" if slot else ""
    return f"fastboot flash boot{slot_arg} {patched_img}  # OPSIONAL — Magisk (ROOT)"
