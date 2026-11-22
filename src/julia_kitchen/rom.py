"""Unpack / repack ROM dan services.jar (pure Python, stdlib saja).

Bagian yang benar-benar jalan tanpa tool eksternal:
* unpack arsip ROM (zip / tar / folder) dan cari services.jar + build.prop
* deteksi jenis image dari magic bytes
* repack services.jar (ganti classes.dex, pertahankan entri lain)
* daftar file odex/vdex basi yang wajib dihapus dari image ROM setelah
  services.jar di-patch

Bagian yang butuh tool eksternal (magiskboot, lpunpack, ...) ada di
``images.py`` sebagai wrapper — bukan di sini.
"""

from __future__ import annotations

import shutil
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .errors import KitchenError

# Magic bytes untuk deteksi jenis image.
MAGIC = {
    "boot": b"ANDROID!",
    "vendor_boot": b"VNDRBOOT",
    "dtbo": b"DTBO",
    "vbmeta": b"AVB0",
    "sparse": bytes.fromhex("3aff26ed"),
    "ext4": None,  # magic 0x53EF di offset 1080
    "erofs": bytes.fromhex("e0f5e1e2"),
    "payload": b"CrAU",  # payload.bin (delta update) — awalan umum
    "zip": b"PK\x03\x04",
    "tar": None,  # dideteksi lewat tarfile
    "gzip": b"\x1f\x8b",
    "zstd": bytes.fromhex("28b52ffd"),
    "lz4": bytes.fromhex("04224d18"),
    "brotli": None,
}


def detect_file_type(path: str | Path) -> str:
    """Tebak jenis file dari magic bytes. Kembalikan 'unknown' kalau tidak kenal."""
    path = Path(path)
    if not path.is_file():
        return "missing"
    with open(path, "rb") as fh:
        head = fh.read(2048)
    for name, magic in MAGIC.items():
        if magic and head.startswith(magic):
            return name
    if len(head) >= 1082 and head[1080:1082] == bytes.fromhex("53ef"):
        return "ext4"
    if len(head) >= 1028 and head[1024:1028] == bytes.fromhex("e0f5e1e2"):
        return "erofs"
    if len(head) >= 1028 and head[1024:1028] == bytes.fromhex("1020f5f2"):
        return "f2fs"  # magic 0xF2F52010 di offset 1024 (little-endian)
    if tarfile.is_tarfile(path):
        return "tar"
    return "unknown"


@dataclass
class RomInfo:
    root: Path
    services_jar: Path | None = None
    build_prop: Path | None = None
    images: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "root": str(self.root),
            "services_jar": str(self.services_jar) if self.services_jar else None,
            "build_prop": str(self.build_prop) if self.build_prop else None,
            "images": [str(p) for p in self.images],
            "notes": self.notes,
        }


def _find_first(root: Path, name: str) -> Path | None:
    found = sorted(root.rglob(name))
    return found[0] if found else None


def scan_rom(root: str | Path) -> RomInfo:
    """Pindai folder ROM yang sudah di-unpack: cari services.jar, build.prop, image."""
    root = Path(root)
    if not root.is_dir():
        raise KitchenError(f"Folder ROM tidak ditemukan: {root}")
    info = RomInfo(root=root)
    info.services_jar = _find_first(root, "services.jar")
    info.build_prop = _find_first(root, "build.prop")
    if info.services_jar is None:
        info.notes.append("services.jar tidak ditemukan di ROM ini")
    if info.build_prop is None:
        info.notes.append("build.prop tidak ditemukan di ROM ini")
    for ext in ("*.img", "*.bin"):
        info.images.extend(sorted(root.rglob(ext)))
    return info


def unpack_rom(source: str | Path, dest: str | Path) -> RomInfo:
    """Unpack ROM dari file zip/tar atau folder ke folder tujuan.

    Kembalikan RomInfo hasil pemindaian folder tujuan.
    """
    source = Path(source)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, dest, dirs_exist_ok=True)
    elif zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as zf:
            zf.extractall(dest)
    elif tarfile.is_tarfile(source):
        with tarfile.open(source) as tf:
            tf.extractall(dest)
    else:
        raise KitchenError(
            f"Format ROM tidak dikenal: {source} "
            "(didukung: folder, .zip, .tar / .tar.gz)"
        )
    return scan_rom(dest)


def repack_services_jar(
    original_jar: str | Path,
    new_dex: dict[str, bytes],
    out_jar: str | Path,
) -> list[str]:
    """Rakit ulang services.jar dengan classes.dex baru.

    ``new_dex`` memetakan nama entri dex (mis. ``classes.dex``) ke isi
    byte barunya. Semua entri lain dipertahankan byte-identik (kompresi
    dan isi sama). Kembalikan daftar entri yang dipertahankan.
    """
    original_jar = Path(original_jar)
    out_jar = Path(out_jar)
    if not zipfile.is_zipfile(original_jar):
        raise KitchenError(f"Bukan file jar yang valid: {original_jar}")
    kept: list[str] = []
    with zipfile.ZipFile(original_jar) as zin, zipfile.ZipFile(
        out_jar, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            if item.filename in new_dex:
                zout.writestr(item.filename, new_dex[item.filename])
            else:
                zout.writestr(item.filename, zin.read(item.filename))
                kept.append(item.filename)
        for name, data in new_dex.items():
            if name not in zin.namelist():
                zout.writestr(name, data)
                kept.append(name + " (baru)")
    return kept


def list_stale_oat(framework_dir: str | Path) -> list[Path]:
    """Daftar file odex/vdex/art basi untuk services.jar yang sudah di-patch.

    Kalau file-file ini tidak dihapus/diperbarui dari image ROM, runtime
    akan tetap memakai kode lama hasil kompilasi — patch jadi tidak
    berpengaruh. Fungsi ini hanya MENDATA; penghapusan dilakukan oleh
    pemanggil setelah konfirmasi.
    """
    framework_dir = Path(framework_dir)
    stale: list[Path] = []
    if not framework_dir.is_dir():
        return stale
    patterns = (
        "services.odex", "services.vdex", "services.art",
        "services--*.odex", "services--*.vdex",
    )
    for pattern in patterns:
        stale.extend(sorted(framework_dir.glob(pattern)))
        stale.extend(sorted(framework_dir.glob("oat/*/" + pattern)))
        stale.extend(sorted(framework_dir.glob("arm64/" + pattern)))
        stale.extend(sorted(framework_dir.glob("arm/" + pattern)))
    return sorted(set(stale))
