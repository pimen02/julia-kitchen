"""Image ROM: boot/dtbo/vbmeta (pure Python) + wrapper tool eksternal.

ATURAN KERAS (bos, 22 Nov 2026): kalau ROM dioprek, WAJIB patch boot +
vbmeta, supaya bisa di-flash dan booting normal. Kalau boot dan vbmeta
TIDAK di-patch, HP bootloop — karena sistem yang diubah ditolak verifikasi
AVB/dm-verity saat boot. Aturan ini ditegakkan di ``kitchen.py`` (final
check sebelum repack selesai) dan di README.

Patch boot/vbmeta di sini adalah patch VERIFIKASI, BUKAN patch Magisk
buat root. Magisk dipisahkan di ``magisk_patch_boot()`` dan tidak pernah
dipanggil oleh alur utama ROM tanpa root.

Bagian pure Python (jalan tanpa tool eksternal, bisa dites):
* boot.img klasik (magic ``ANDROID!``, header v0-v2): parse, unpack,
  repack, verifikasi roundtrip (hash payload + field header).
* dtbo.img (magic ``DTBO``): parse, unpack, repack.
* vbmeta.img (magic ``AVB0``): baca header, patch flag disable verity +
  verification, verifikasi flag sesudah patch. Offset flag = 120
  (``AvbVBMetaImageHeader`` AOSP: ``HASHTREE_DISABLED = 1<<0``,
  ``VERIFICATION_DISABLED = 1<<1``, header 256 byte).
  CATATAN JUJUR: mengubah flag pada vbmeta yang ditandatangani akan
  merusak tanda tangannya — cara ini hanya bermakna dengan bootloader
  sudah unlock (saat itulah verifikasi dilewati). Ini cara yang sama
  dipakai ``fastboot flash vbmeta --disable-verity --disable-verification``.
  Belum teruji di HP nyata (UNVERIFIED).

Bagian wrapper (butuh tool eksternal, kalau tidak ada -> ToolMissing
dengan petunjuk install): vendor_boot via magiskboot, super via
lpunpack/lpmake, ext4/erofs/f2fs, payload, logo, kdz, ozip/ofp, PAC,
Samsung DISARM, MTK port, sdat, dtc.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from .errors import KitchenError, ToolMissing
from .tools import require_tool, run_external

# ---------------------------------------------------------------------------
# Backup (dipakai semua fungsi patch di modul ini)
# ---------------------------------------------------------------------------


def backup_file(path: str | Path) -> Path:
    """Salin file asli ke ``<nama>.orig`` sebelum di-patch.

    Backup pertama yang menang: kalau ``.orig`` sudah ada, backup lama
    dipertahankan (file asli yang pertama) dan tidak ditimpa.
    """
    path = Path(path)
    backup = path.with_name(path.name + ".orig")
    if backup.exists():
        return backup
    shutil.copy2(path, backup)
    return backup


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# boot.img klasik (ANDROID!, header v0-v2)
# ---------------------------------------------------------------------------

BOOT_MAGIC = b"ANDROID!"
BOOT_HEADER_FMT = "<8s10I16s512s32s"  # sampai id (608 byte); extra_cmdline sesudahnya
BOOT_HEADER_SIZE_V0 = 608


@dataclass
class BootInfo:
    path: Path
    header_version: int
    page_size: int
    kernel_size: int
    ramdisk_size: int
    second_size: int
    dtb_size: int = 0
    recovery_dtbo_size: int = 0
    os_version: int = 0
    name: str = ""
    cmdline: str = ""
    payloads: dict = field(default_factory=dict)  # nama -> sha256

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "header_version": self.header_version,
            "page_size": self.page_size,
            "kernel_size": self.kernel_size,
            "ramdisk_size": self.ramdisk_size,
            "second_size": self.second_size,
            "dtb_size": self.dtb_size,
            "recovery_dtbo_size": self.recovery_dtbo_size,
            "os_version": self.os_version,
            "name": self.name,
            "cmdline": self.cmdline,
            "payloads": self.payloads,
        }


def _parse_boot_header(data: bytes) -> dict:
    if len(data) < BOOT_HEADER_SIZE_V0 or data[:8] != BOOT_MAGIC:
        raise KitchenError("Bukan boot.img klasik (magic ANDROID! tidak ditemukan)")
    fields = struct.unpack_from(BOOT_HEADER_FMT, data, 0)
    (magic, kernel_size, kernel_addr, ramdisk_size, ramdisk_addr,
     second_size, second_addr, tags_addr, page_size, header_version,
     os_version_field, name_b, cmdline_b, _id) = fields
    name = name_b.split(b"\x00")[0].decode("utf-8", "replace")
    cmdline = cmdline_b.split(b"\x00")[0].decode("utf-8", "replace")
    if page_size == 0 or page_size & (page_size - 1):
        raise KitchenError(f"page_size boot.img tidak valid: {page_size}")
    if header_version > 2:
        raise KitchenError(
            f"boot.img header v{header_version} (v3/v4, mis. vendor_boot) "
            "tidak didukung parser pure-Python v1 — pakai magiskboot "
            "(lihat 'kitchen tools')"
        )
    extra_cmdline = ""
    recovery_dtbo_size = 0
    dtb_size = 0
    os_version = 0
    if header_version >= 1:
        os_version = struct.unpack_from("<I", data, 44)[0]
        extra_cmdline = data[608:1632].split(b"\x00")[0].decode("utf-8", "replace")
        if len(data) >= 1644:
            recovery_dtbo_size = struct.unpack_from("<I", data, 1632)[0]
    if header_version >= 2 and len(data) >= 1652:
        dtb_size = struct.unpack_from("<I", data, 1648)[0]
    return {
        "kernel_size": kernel_size, "kernel_addr": kernel_addr,
        "ramdisk_size": ramdisk_size, "ramdisk_addr": ramdisk_addr,
        "second_size": second_size, "second_addr": second_addr,
        "tags_addr": tags_addr, "page_size": page_size,
        "header_version": header_version, "os_version": os_version,
        "name": name, "cmdline": cmdline,
        "extra_cmdline": extra_cmdline,
        "recovery_dtbo_size": recovery_dtbo_size, "dtb_size": dtb_size,
    }


def parse_boot_image(path: str | Path) -> BootInfo:
    """Baca header boot.img dan laporkan isinya (tanpa mengubah file)."""
    path = Path(path)
    data = path.read_bytes()
    header = _parse_boot_header(data)
    info = BootInfo(
        path=path,
        header_version=header["header_version"],
        page_size=header["page_size"],
        kernel_size=header["kernel_size"],
        ramdisk_size=header["ramdisk_size"],
        second_size=header["second_size"],
        dtb_size=header["dtb_size"],
        recovery_dtbo_size=header["recovery_dtbo_size"],
        os_version=header["os_version"],
        name=header["name"],
        cmdline=(header["cmdline"] + " " + header["extra_cmdline"]).strip(),
    )
    # Verifikasi payload bisa dibaca sesuai ukuran header.
    offset = header["page_size"]
    for key, size in (
        ("kernel", header["kernel_size"]),
        ("ramdisk", header["ramdisk_size"]),
        ("second", header["second_size"]),
    ):
        if size:
            chunk = data[offset:offset + size]
            if len(chunk) != size:
                raise KitchenError(
                    f"boot.img rusak: payload {key} terpotong "
                    f"(minta {size} byte, ada {len(chunk)})"
                )
            info.payloads[key] = _sha256(chunk)
        offset += _align(size, header["page_size"])
    return info


def unpack_boot_image(path: str | Path, out_dir: str | Path) -> BootInfo:
    """Unpack boot.img ke folder: kernel, ramdisk, second + header.json."""
    path = Path(path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = path.read_bytes()
    header = _parse_boot_header(data)
    info = parse_boot_image(path)
    offset = header["page_size"]
    for key, size in (
        ("kernel", header["kernel_size"]),
        ("ramdisk", header["ramdisk_size"]),
        ("second", header["second_size"]),
    ):
        if size:
            (out_dir / key).write_bytes(data[offset:offset + size])
        offset += _align(size, header["page_size"])
    (out_dir / "header.json").write_text(
        json.dumps(header, indent=2, sort_keys=True), encoding="utf-8"
    )
    return info


def repack_boot_image(unpacked_dir: str | Path, out_path: str | Path) -> BootInfo:
    """Repack folder hasil unpack_boot_image menjadi boot.img baru.

    Header dibangun ulang dari header.json dengan ukuran payload yang
    baru (payload boleh berubah ukuran, mis. ramdisk hasil edit).
    Sesudah repack, hasil langsung diverifikasi ulang (parse + hash).
    """
    unpacked_dir = Path(unpacked_dir)
    out_path = Path(out_path)
    header_path = unpacked_dir / "header.json"
    if not header_path.is_file():
        raise KitchenError(
            f"header.json tidak ditemukan di {unpacked_dir} — "
            "folder ini bukan hasil 'kitchen boot unpack'"
        )
    header = json.loads(header_path.read_text(encoding="utf-8"))
    page = int(header["page_size"])
    payloads: dict[str, bytes] = {}
    for key in ("kernel", "ramdisk", "second"):
        file = unpacked_dir / key
        payloads[key] = file.read_bytes() if file.is_file() else b""
    # Header v0-v2: 608 byte + extra_cmdline 1024 byte (v1+).
    header_bytes = bytearray(page)
    struct.pack_into(
        BOOT_HEADER_FMT, header_bytes, 0,
        BOOT_MAGIC,
        len(payloads["kernel"]), int(header["kernel_addr"]),
        len(payloads["ramdisk"]), int(header["ramdisk_addr"]),
        len(payloads["second"]), int(header["second_addr"]),
        int(header["tags_addr"]), page, int(header["header_version"]),
        int(header.get("os_version", 0)),
        header.get("name", "").encode("utf-8")[:15].ljust(16, b"\x00"),
        header.get("cmdline", "").encode("utf-8")[:511].ljust(512, b"\x00"),
        bytes(32),
    )
    if int(header["header_version"]) >= 1:
        extra = header.get("extra_cmdline", "").encode("utf-8")[:1023]
        header_bytes[608:608 + len(extra)] = extra
        struct.pack_into("<I", header_bytes, 1632,
                         int(header.get("recovery_dtbo_size", 0)))
    if int(header["header_version"]) >= 2:
        struct.pack_into("<I", header_bytes, 1648, int(header.get("dtb_size", 0)))
    blob = bytes(header_bytes)
    for key in ("kernel", "ramdisk", "second"):
        blob += payloads[key]
        blob += b"\x00" * (_align(len(payloads[key]), page) - len(payloads[key]))
    out_path.write_bytes(blob)
    # Verifikasi: parse ulang + cocokkan hash payload.
    info = parse_boot_image(out_path)
    for key, data in payloads.items():
        if data and info.payloads.get(key) != _sha256(data):
            raise KitchenError(f"Verifikasi repack gagal: payload {key} berubah")
    return info


# ---------------------------------------------------------------------------
# dtbo.img (magic DTBO)
# ---------------------------------------------------------------------------

DTBO_MAGIC = b"DTBO"


@dataclass
class DtboEntry:
    index: int
    id: int
    rev: int
    size: int
    sha256: str


@dataclass
class DtboInfo:
    path: Path
    version: int
    page_size: int
    entries: list[DtboEntry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "version": self.version,
            "page_size": self.page_size,
            "entries": [e.__dict__ for e in self.entries],
        }


def parse_dtbo_image(path: str | Path) -> DtboInfo:
    path = Path(path)
    data = path.read_bytes()
    if len(data) < 32 or data[:4] != DTBO_MAGIC:
        raise KitchenError("Bukan dtbo.img (magic DTBO tidak ditemukan)")
    (total_size, header_size, entry_size, entry_count,
     entries_offset, page_size, version) = struct.unpack_from("<7I", data, 4)
    info = DtboInfo(path=path, version=version, page_size=page_size)
    for i in range(entry_count):
        off = entries_offset + i * entry_size
        dt_size, dt_offset, dt_id, rev = struct.unpack_from("<4I", data, off)
        blob = data[dt_offset:dt_offset + dt_size]
        if len(blob) != dt_size:
            raise KitchenError(f"dtbo.img rusak: entry {i} terpotong")
        info.entries.append(
            DtboEntry(index=i, id=dt_id, rev=rev, size=dt_size, sha256=_sha256(blob))
        )
    return info


def unpack_dtbo_image(path: str | Path, out_dir: str | Path) -> DtboInfo:
    path = Path(path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = path.read_bytes()
    info = parse_dtbo_image(path)
    (total_size, header_size, entry_size, entry_count,
     entries_offset, page_size, version) = struct.unpack_from("<7I", data, 4)
    for entry in info.entries:
        off = entries_offset + entry.index * entry_size
        dt_size, dt_offset, dt_id, rev = struct.unpack_from("<4I", data, off)
        (out_dir / f"dtbo_{entry.index}_id{dt_id}.dtb").write_bytes(
            data[dt_offset:dt_offset + dt_size]
        )
    (out_dir / "header.json").write_text(
        json.dumps(
            {"version": version, "page_size": page_size,
             "entry_count": entry_count, "header_size": header_size},
            indent=2,
        ),
        encoding="utf-8",
    )
    return info


def repack_dtbo_image(unpacked_dir: str | Path, out_path: str | Path) -> DtboInfo:
    unpacked_dir = Path(unpacked_dir)
    out_path = Path(out_path)
    header_path = unpacked_dir / "header.json"
    if not header_path.is_file():
        raise KitchenError("header.json tidak ditemukan — bukan hasil 'kitchen dtbo unpack'")
    meta = json.loads(header_path.read_text(encoding="utf-8"))
    page = int(meta["page_size"])
    version = int(meta["version"])
    blobs = sorted(unpacked_dir.glob("dtbo_*.dtb"))
    if not blobs:
        raise KitchenError("Tidak ada file dtbo_*.dtb di folder unpack")
    entry_size = 32
    header_size = 32
    entries_offset = header_size
    # Entri dtb diletakkan sesudah tabel entri, sejajar page_size.
    data_offset = _align(entries_offset + entry_size * len(blobs), page)
    header = struct.pack(
        "<4s7I", DTBO_MAGIC, 0, header_size, entry_size,
        len(blobs), entries_offset, page, version,
    )
    table = b""
    body = b""
    offset = data_offset
    for i, blob_path in enumerate(blobs):
        blob = blob_path.read_bytes()
        # id diambil dari nama file dtbo_<idx>_id<ID>.dtb
        try:
            dt_id = int(blob_path.stem.split("_id")[1])
        except (IndexError, ValueError):
            dt_id = i
        table += struct.pack("<4I4I", len(blob), offset, dt_id, 0, 0, 0, 0, 0)
        body += blob
        body += b"\x00" * (_align(len(blob), page) - len(blob))
        offset += _align(len(blob), page)
    total = data_offset + len(body)
    header = struct.pack(
        "<4s7I", DTBO_MAGIC, total, header_size, entry_size,
        len(blobs), entries_offset, page, version,
    )
    blob_out = header + table
    blob_out += b"\x00" * (data_offset - len(blob_out)) + body
    out_path.write_bytes(blob_out)
    return parse_dtbo_image(out_path)


# ---------------------------------------------------------------------------
# vbmeta.img (AVB) — patch flag disable verity + verification
# ---------------------------------------------------------------------------

VBMETA_MAGIC = b"AVB0"
VBMETA_HEADER_SIZE = 256
VBMETA_FLAGS_OFFSET = 120  # dari AvbVBMetaImageHeader (AOSP libavb)
FLAG_HASHTREE_DISABLED = 1 << 0      # --disable-verity
FLAG_VERIFICATION_DISABLED = 1 << 1  # --disable-verification


@dataclass
class VbmetaInfo:
    path: Path
    libavb_major: int
    libavb_minor: int
    algorithm: int
    rollback_index: int
    flags: int
    release_string: str
    verification_disabled: bool = False
    hashtree_disabled: bool = False

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "libavb_major": self.libavb_major,
            "libavb_minor": self.libavb_minor,
            "algorithm": self.algorithm,
            "rollback_index": self.rollback_index,
            "flags": self.flags,
            "release_string": self.release_string,
            "verification_disabled": self.verification_disabled,
            "hashtree_disabled": self.hashtree_disabled,
        }


def parse_vbmeta_image(path: str | Path) -> VbmetaInfo:
    path = Path(path)
    data = path.read_bytes()
    if len(data) < VBMETA_HEADER_SIZE or data[:4] != VBMETA_MAGIC:
        raise KitchenError("Bukan vbmeta.img (magic AVB0 tidak ditemukan)")
    major, minor = struct.unpack_from("<II", data, 4)
    algorithm = struct.unpack_from("<I", data, 28)[0]
    rollback_index = struct.unpack_from("<Q", data, 112)[0]
    flags = struct.unpack_from("<I", data, VBMETA_FLAGS_OFFSET)[0]
    release = data[128:176].split(b"\x00")[0].decode("utf-8", "replace")
    return VbmetaInfo(
        path=path,
        libavb_major=major, libavb_minor=minor,
        algorithm=algorithm, rollback_index=rollback_index,
        flags=flags, release_string=release,
        verification_disabled=bool(flags & FLAG_VERIFICATION_DISABLED),
        hashtree_disabled=bool(flags & FLAG_HASHTREE_DISABLED),
    )


def patch_vbmeta_image(
    path: str | Path,
    out_path: str | Path | None = None,
    disable_verity: bool = True,
    disable_verification: bool = True,
) -> VbmetaInfo:
    """Patch vbmeta: set flag disable verity dan/atau verification.

    Langkah: backup file asli (``.orig``) -> ubah flag di offset 120 ->
    tulis -> baca ulang dan verifikasi flag benar-benar berubah.
    Kalau flag sudah set sebelumnya, tetap dilaporkan (tidak error).

    PERINGATAN: cara ini hanya bermakna dengan bootloader sudah unlock.
    Mengubah flag pada vbmeta bertanda tangan merusak tanda tangannya —
    bootloader yang terkunci akan menolak image ini. Jangan flash ke HP
    dengan bootloader terkunci.
    """
    path = Path(path)
    info_before = parse_vbmeta_image(path)
    backup_file(path)
    new_flags = info_before.flags
    if disable_verity:
        new_flags |= FLAG_HASHTREE_DISABLED
    if disable_verification:
        new_flags |= FLAG_VERIFICATION_DISABLED
    data = bytearray(path.read_bytes())
    struct.pack_into("<I", data, VBMETA_FLAGS_OFFSET, new_flags)
    target = Path(out_path) if out_path else path
    target.write_bytes(bytes(data))
    # Verifikasi sesudah patch: baca ulang dari file hasil.
    info_after = parse_vbmeta_image(target)
    if disable_verity and not info_after.hashtree_disabled:
        raise KitchenError("Verifikasi patch vbmeta gagal: flag hashtree tidak berubah")
    if disable_verification and not info_after.verification_disabled:
        raise KitchenError("Verifikasi patch vbmeta gagal: flag verification tidak berubah")
    return info_after


# ---------------------------------------------------------------------------
# Magisk — DIPISAH dari alur utama tanpa root
# ---------------------------------------------------------------------------

MAGISK_WARNING = (
    "PERINGATAN: Magisk patch boot adalah patch ROOT — boot.img hasil "
    "patch Magisk membuat HP ter-root. Ini BERBEDA dari patch boot/vbmeta "
    "verifikasi di alur utama Julia Kitchen (yang hanya mematikan AVB/"
    "dm-verity supaya ROM oprek bisa boot, tanpa root). Jangan campur "
    "keduanya: alur utama TIDAK PERNAH memanggil fungsi ini."
)


def magisk_patch_boot(boot_img: str | Path, out_path: str | Path) -> dict:
    """Patch boot.img dengan Magisk — wrapper, HANYA lewat tool eksternal.

    Membutuhkan binary ``magiskboot`` (dan image Magisk lengkap — cara
    resmi Magisk patch adalah lewat aplikasi Magisk di HP). Kalau tool
    tidak ada, raise ToolMissing dengan petunjuk install. Fungsi ini
    tidak pernah dipanggil oleh alur patch ROM utama.
    """
    require_tool("magiskboot")
    # magiskboot sendiri hanya unpack/repack; patch Magisk penuh butuh
    # aplikasi Magisk. Di sini kita jujur: wrapper ini hanya menyiapkan
    # perintahnya dan menolak berpura-pura sudah me-root.
    raise KitchenError(
        "Magisk patch penuh tidak bisa dilakukan hanya dengan magiskboot — "
        "butuh aplikasi Magisk (patch lewat aplikasi, lalu ambil "
        "magisk_patched.img-nya). " + MAGISK_WARNING
    )


# ---------------------------------------------------------------------------
# Wrapper image lain (butuh tool eksternal) — perintah dibuat, lalu dijalankan
# ---------------------------------------------------------------------------


def _run_or_missing(tool: str, argv: list[str]) -> dict:
    """Jalankan tool eksternal; kembalikan ringkasan hasil."""
    require_tool(tool)
    proc = run_external(argv)
    if proc.returncode != 0:
        raise KitchenError(
            f"Perintah gagal (exit {proc.returncode}): {' '.join(argv)}\n"
            f"{proc.stderr.strip()}"
        )
    return {"command": " ".join(argv), "stdout": proc.stdout.strip()}


def super_unpack(super_img: str | Path, out_dir: str | Path) -> dict:
    """Unpack super image via lpunpack (butuh tool eksternal)."""
    require_tool("lpunpack")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    return _run_or_missing("lpunpack", ["lpunpack", str(super_img), str(out_dir)])


def super_build_command(partitions: dict[str, str], size: int, out_path: str) -> list[str]:
    """Bangun perintah lpmake untuk build super image (tanpa menjalankannya).

    ``partitions`` memetakan nama partisi -> path image. Perintah yang
    dihasilkan bisa dicek dulu sebelum dijalankan — ini yang dites.
    """
    cmd = ["lpmake", "--metadata-size", "65536", "--super-name", "super",
           "--metadata-slots", "2", "--device", f"super:{size}",
           "--group", f"main:{size}"]
    for name, image in partitions.items():
        cmd += ["--partition", f"{name}:readonly:{Path(image).stat().st_size}:main",
                "--image", f"{name}={image}"]
    cmd += ["--output", out_path]
    return cmd


def super_build(partitions: dict[str, str], size: int, out_path: str) -> dict:
    """Build super image via lpmake (butuh tool eksternal)."""
    require_tool("lpmake")
    cmd = super_build_command(partitions, size, out_path)
    return _run_or_missing("lpmake", cmd)


def vendor_boot_unpack(image: str | Path, out_dir: str | Path) -> dict:
    """Unpack vendor_boot.img via magiskboot (format v3/v4 tidak didukung parser murni)."""
    require_tool("magiskboot")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    return _run_or_missing(
        "magiskboot", ["magiskboot", "unpack", str(image)]
    )


def fs_convert_command(image: str | Path, from_fs: str, to_fs: str, out_path: str) -> list[str]:
    """Perintah konversi filesystem (ext4/f2fs/erofs) — dibuat, belum dijalankan.

    Konversi beneran butuh tool eksternal (make_ext4fs / mkfs.f2fs /
    mkfs.erofs) dan image hasil unpack; v1 hanya menyiapkan perintahnya.
    """
    from_fs = from_fs.lower()
    to_fs = to_fs.lower()
    if to_fs == "ext4":
        return ["make_ext4fs", "-s", "-l", "0", "-a", "system", str(out_path), str(image)]
    if to_fs == "erofs":
        return ["mkfs.erofs", "-zlz4", str(out_path), str(image)]
    if to_fs == "f2fs":
        return ["mkfs.f2fs", "-O", "extra_attr", str(out_path)]
    raise KitchenError(f"Konversi ke filesystem {to_fs} tidak didukung (pilih ext4/erofs/f2fs)")


# ---------------------------------------------------------------------------
# Debloat + TAR (pure Python, bisa dites)
# ---------------------------------------------------------------------------


def debloat(
    system_dir: str | Path,
    apk_names: list[str],
    dry_run: bool = False,
) -> dict:
    """Hapus aplikasi sistem — wrapper kompatibilitas ke ``debloat.py``.

    Implementasi beneran (daftar, backup, perlindungan aplikasi kritis)
    ada di :mod:`julia_kitchen.debloat`. Wrapper ini tetap menolak
    penghapusan aplikasi kritis tanpa konfirmasi (``force_critical=False``).
    """
    from .debloat import remove_apps

    return remove_apps(system_dir, apk_names, dry_run=dry_run).to_dict()


def tar_list(archive: str | Path) -> list[str]:
    with tarfile.open(archive) as tf:
        return tf.getnames()


def tar_extract(archive: str | Path, dest: str | Path) -> list[str]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tf:
        tf.extractall(dest)
        return tf.getnames()


def tar_create(source_dir: str | Path, out_path: str | Path) -> list[str]:
    source_dir = Path(source_dir)
    added: list[str] = []
    with tarfile.open(out_path, "w") as tf:
        for path in sorted(source_dir.rglob("*")):
            tf.add(path, arcname=path.relative_to(source_dir))
            added.append(str(path.relative_to(source_dir)))
    return added
