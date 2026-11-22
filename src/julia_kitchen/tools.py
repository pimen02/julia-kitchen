"""Deteksi tool eksternal + petunjuk install (Windows & Linux).

Julia Kitchen v1 sengaja hanya memakai Python stdlib untuk engine intinya.
Tool berat (baksmali, apktool, magiskboot, ...) dipanggil kalau terpasang;
kalau tidak, tool memberi pesan jelas cara memasangnya — tidak pernah
berpura-pura tool itu ada.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field

from .errors import ToolMissing

# ---------------------------------------------------------------------------
# Registry tool eksternal
# ---------------------------------------------------------------------------


@dataclass
class ToolSpec:
    """Satu tool eksternal yang bisa dipanggil Julia Kitchen."""

    name: str
    binaries: list[str]
    purpose: str
    windows_hint: str
    linux_hint: str
    url: str = ""
    optional: bool = True


TOOLS: dict[str, ToolSpec] = {
    "java": ToolSpec(
        name="java",
        binaries=["java"],
        purpose="Runtime untuk baksmali/smali/apktool/jadx (semua berbasis Java)",
        windows_hint="Install Temurin/OpenJDK 17 dari adoptium.net, lalu tambahkan ke PATH",
        linux_hint="sudo apt install -y openjdk-17-jre-headless",
        url="https://adoptium.net/",
    ),
    "baksmali": ToolSpec(
        name="baksmali",
        binaries=["baksmali"],
        purpose="Disassemble classes.dex dari services.jar menjadi file .smali",
        windows_hint="Unduh baksmali.jar dari github.com/JesusFreke/smali, jalankan: java -jar baksmali.jar d services.jar -o smali_out",
        linux_hint="Unduh baksmali.jar dari github.com/JesusFreke/smali; buat alias: alias baksmali='java -jar /opt/baksmali.jar'",
        url="https://github.com/JesusFreke/smali",
    ),
    "smali": ToolSpec(
        name="smali",
        binaries=["smali"],
        purpose="Assemble file .smali kembali menjadi classes.dex",
        windows_hint="Unduh smali.jar dari github.com/JesusFreke/smali, jalankan: java -jar smali.jar a smali_out -o classes.dex",
        linux_hint="Unduh smali.jar dari github.com/JesusFreke/smali; buat alias: alias smali='java -jar /opt/smali.jar'",
        url="https://github.com/JesusFreke/smali",
    ),
    "apktool": ToolSpec(
        name="apktool",
        binaries=["apktool"],
        purpose="Decode APK ke smali/resources dan rebuild lagi (versi 3.0.3)",
        windows_hint="Unduh apktool.bat + apktool.jar dari apktool.org, taruh di satu folder yang ada di PATH",
        linux_hint="Unduh apktool dari apktool.org (script wrapper + apktool.jar) ke /usr/local/bin",
        url="https://apktool.org/",
    ),
    "jadx": ToolSpec(
        name="jadx",
        binaries=["jadx"],
        purpose="Decompile DEX menjadi Java yang enak dibaca (hanya baca, tidak bisa rebuild)",
        windows_hint="Unduh jadx 1.5.6 dari github.com/skylot/jadx/releases, tambahkan bin/ ke PATH",
        linux_hint="Unduh jadx 1.5.6 dari github.com/skylot/jadx/releases, tambahkan bin/ ke PATH",
        url="https://github.com/skylot/jadx",
    ),
    "apksigner": ToolSpec(
        name="apksigner",
        binaries=["apksigner"],
        purpose="Tanda tangan / verifikasi APK hasil rebuild",
        windows_hint="Ikut Android SDK build-tools; jalankan dari folder build-tools atau tambahkan ke PATH",
        linux_hint="Install Android SDK build-tools, atau: sudo apt install -y apksigner",
        url="https://developer.android.com/tools/apksigner",
    ),
    "magiskboot": ToolSpec(
        name="magiskboot",
        binaries=["magiskboot"],
        purpose="Unpack/repack boot.img, patch kernel/dtb, dan (di luar konsep no-root ini) patch Magisk",
        windows_hint="Ambil dari rilis Magisk (github.com/topjohnwu/Magisk) atau dari paket MIO-KITCHEN",
        linux_hint="Ambil dari rilis Magisk (github.com/topjohnwu/Magisk) atau dari paket MIO-KITCHEN",
        url="https://github.com/topjohnwu/Magisk",
    ),
    "lpunpack": ToolSpec(
        name="lpunpack",
        binaries=["lpunpack"],
        purpose="Unpack dan parse Android Super Image",
        windows_hint="Ambil dari android-tools (github.com/nmeum/android-tools) atau paket MIO-KITCHEN",
        linux_hint="sudo apt install -y android-sdk-libsparse-utils; atau build android-tools dari github.com/nmeum/android-tools",
        url="https://github.com/nmeum/android-tools",
    ),
    "lpmake": ToolSpec(
        name="lpmake",
        binaries=["lpmake"],
        purpose="Build ulang Android Super Image",
        windows_hint="Ambil dari android-tools (github.com/nmeum/android-tools) atau paket MIO-KITCHEN",
        linux_hint="sudo apt install -y android-sdk-libsparse-utils; atau build android-tools dari github.com/nmeum/android-tools",
        url="https://github.com/nmeum/android-tools",
    ),
    "avbtool": ToolSpec(
        name="avbtool",
        binaries=["avbtool"],
        purpose="Tool VBMeta (Android Verified Boot): baca / patch vbmeta.img",
        windows_hint="Ikut Android SDK platform-tools / AOSP; atau pakai fastboot untuk disable verity (lihat flash-plan)",
        linux_hint="sudo apt install -y android-sdk-platform-tools; avbtool biasanya ikut paket AOSP",
        url="https://source.android.com/docs/security/features/verifiedboot",
    ),
    "fastboot": ToolSpec(
        name="fastboot",
        binaries=["fastboot"],
        purpose="Flash image hasil build ke HP target (bootloader sudah unlock)",
        windows_hint="Install Android SDK platform-tools dari developer.android.com, tambahkan ke PATH",
        linux_hint="sudo apt install -y android-sdk-platform-tools",
        url="https://developer.android.com/tools/adb",
    ),
    "adb": ToolSpec(
        name="adb",
        binaries=["adb"],
        purpose="Cek perangkat dan ambil framework dari HP (opsional)",
        windows_hint="Install Android SDK platform-tools dari developer.android.com, tambahkan ke PATH",
        linux_hint="sudo apt install -y android-sdk-platform-tools",
        url="https://developer.android.com/tools/adb",
    ),
    "erofs": ToolSpec(
        name="erofs",
        binaries=["dump.erofs", "mkfs.erofs"],
        purpose="Unpack dan repack image EroFS",
        windows_hint="Pakai binary erofs-utils dari paket MIO-KITCHEN (github.com/sekaiacg/erofs-utils)",
        linux_hint="Build erofs-utils dari github.com/sekaiacg/erofs-utils, atau: sudo apt install -y erofs-utils",
        url="https://github.com/sekaiacg/erofs-utils",
    ),
    "make_ext4fs": ToolSpec(
        name="make_ext4fs",
        binaries=["make_ext4fs"],
        purpose="Bangun image ext4 dari folder hasil unpack (dipakai konversi filesystem)",
        windows_hint="Ambil dari paket MIO-KITCHEN atau android-tools (github.com/nmeum/android-tools)",
        linux_hint="Ikut android-tools: build dari github.com/nmeum/android-tools, atau ambil dari paket MIO-KITCHEN",
        url="https://github.com/nmeum/android-tools",
    ),
    "mkfs.erofs": ToolSpec(
        name="mkfs.erofs",
        binaries=["mkfs.erofs"],
        purpose="Bangun image EroFS dari folder hasil unpack (dipakai konversi filesystem)",
        windows_hint="Pakai binary erofs-utils dari paket MIO-KITCHEN (github.com/sekaiacg/erofs-utils)",
        linux_hint="sudo apt install -y erofs-utils",
        url="https://github.com/sekaiacg/erofs-utils",
    ),
    "mkfs.f2fs": ToolSpec(
        name="mkfs.f2fs",
        binaries=["mkfs.f2fs"],
        purpose="Format image F2FS kosong — isinya dimuat sesudahnya oleh sload.f2fs (dipakai konversi filesystem)",
        windows_hint="f2fs-tools tidak tersedia resmi untuk Windows — jalankan dari Linux/WSL, atau ambil binary dari paket MIO-KITCHEN",
        linux_hint="sudo apt install -y f2fs-tools",
        url="https://git.kernel.org/pub/scm/linux/kernel/git/jaegeuk/f2fs-tools.git",
    ),
    "sload.f2fs": ToolSpec(
        name="sload.f2fs",
        binaries=["sload.f2fs"],
        purpose="Muat isi folder ke dalam image F2FS yang sudah diformat mkfs.f2fs",
        windows_hint="f2fs-tools tidak tersedia resmi untuk Windows — jalankan dari Linux/WSL, atau ambil binary dari paket MIO-KITCHEN",
        linux_hint="sudo apt install -y f2fs-tools",
        url="https://git.kernel.org/pub/scm/linux/kernel/git/jaegeuk/f2fs-tools.git",
    ),
    "debugfs": ToolSpec(
        name="debugfs",
        binaries=["debugfs"],
        purpose="Ekstrak isi image ext4 tanpa mount (rdump) — dipakai konversi dari image ext4",
        windows_hint="Tidak tersedia di Windows — jalankan dari Linux/WSL",
        linux_hint="sudo apt install -y e2fsprogs (biasanya sudah terpasang)",
        url="https://e2fsprogs.sourceforge.net/",
    ),
    "fsck.erofs": ToolSpec(
        name="fsck.erofs",
        binaries=["fsck.erofs"],
        purpose="Cek dan ekstrak image EroFS (--extract) — dipakai konversi dari image erofs",
        windows_hint="Pakai binary erofs-utils dari paket MIO-KITCHEN (github.com/sekaiacg/erofs-utils)",
        linux_hint="sudo apt install -y erofs-utils",
        url="https://github.com/sekaiacg/erofs-utils",
    ),
    "payload-dumper": ToolSpec(
        name="payload-dumper",
        binaries=["payload-dumper-go", "payload_dumper"],
        purpose="Unpack payload.bin (OTA A/B) menjadi image per partisi",
        windows_hint="Unduh payload-dumper-go dari github.com/ssut/payload-dumper-go/releases",
        linux_hint="Unduh payload-dumper-go dari github.com/ssut/payload-dumper-go/releases",
        url="https://github.com/ssut/payload-dumper-go",
    ),
}


def find_tool(name: str) -> str | None:
    """Kembalikan path binary tool kalau ada di PATH, kalau tidak None."""
    spec = TOOLS.get(name)
    if spec is None:
        return shutil.which(name)
    for binary in spec.binaries:
        found = shutil.which(binary)
        if found:
            return found
    return None


def require_tool(name: str) -> str:
    """Kembalikan path tool, atau raise ToolMissing dengan petunjuk install."""
    found = find_tool(name)
    if found:
        return found
    spec = TOOLS.get(name)
    if spec is None:
        raise ToolMissing(name, "Tool tidak dikenal — cek penulisan namanya.")
    hint = (
        f"{spec.purpose}.\n"
        f"Windows: {spec.windows_hint}\n"
        f"Linux: {spec.linux_hint}"
    )
    if spec.url:
        hint += f"\nSumber: {spec.url}"
    raise ToolMissing(name, hint)


def check_tools() -> list[dict]:
    """Status semua tool eksternal yang dikenal: nama, ada/tidak, path, guna."""
    out: list[dict] = []
    for name, spec in TOOLS.items():
        found = find_tool(name)
        out.append(
            {
                "name": name,
                "found": found is not None,
                "path": found or "",
                "purpose": spec.purpose,
                "windows_hint": spec.windows_hint,
                "linux_hint": spec.linux_hint,
                "url": spec.url,
            }
        )
    return out


def run_external(argv: list[str], cwd=None) -> subprocess.CompletedProcess:
    """Jalankan perintah eksternal; raise ToolMissing kalau binary-nya tidak ada."""
    binary = shutil.which(argv[0])
    if binary is None:
        # argv[0] mungkin path langsung atau nama tool yang dikenal
        spec = TOOLS.get(argv[0])
        hint = ""
        if spec is not None:
            hint = f"Windows: {spec.windows_hint}\nLinux: {spec.linux_hint}"
        raise ToolMissing(argv[0], hint)
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
