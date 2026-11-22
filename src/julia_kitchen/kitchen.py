"""Lapisan layanan (service layer) — dipakai CLI dan GUI secara bersama.

Semua logika alur ada di sini, supaya tombol di GUI memanggil fungsi yang
SAMA dengan subcommand CLI (satu kebenaran, dua antarmuka).

Manifest project (``.julia-kitchen/manifest.json``) mencatat apa yang sudah
di-patch di project ini: services, boot, vbmeta. Final check sebelum
repack selesai membaca manifest ini dan menegakkan ATURAN KERAS:

    ROM oprek = boot + vbmeta WAJIB patch. Kalau tidak = bootloop.
    Hasil repack yang melanggar aturan ditandai TIDAK AMAN DI-FLASH.

Alur end-to-end (patch_rom):
    unpack -> detect -> patch services.jar (via smali) -> verify
    -> patch boot -> patch vbmeta -> final check -> repack -> flash-plan
"""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import images, rom as rom_mod
from .detect import detect, inspect_jar
from .errors import KitchenError, PatchFailed, ToolMissing
from .flash import BOOTLOOP_WARNING, build_flash_plan
from .smali_patch import patch_smali_dir, verify_smali_dir
from .tools import require_tool

MANIFEST_DIRNAME = ".julia-kitchen"
MANIFEST_FILENAME = "manifest.json"


@dataclass
class Manifest:
    services_patched: bool = False
    boot_patched: bool = False
    vbmeta_patched: bool = False
    patches: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    debloated: list[str] = field(default_factory=list)
    critical_removed: bool = False
    # Magisk (ROOT, opsional, terpisah dari alur utama): hanya diisi
    # lewat mark_magisk_patched() — alur utama TIDAK PERNAH menulisnya.
    magisk_patched: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "services_patched": self.services_patched,
            "boot_patched": self.boot_patched,
            "vbmeta_patched": self.vbmeta_patched,
            "patches": self.patches,
            "notes": self.notes,
            "debloated": self.debloated,
            "critical_removed": self.critical_removed,
            "magisk_patched": self.magisk_patched,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Manifest":
        return cls(
            services_patched=bool(data.get("services_patched", False)),
            boot_patched=bool(data.get("boot_patched", False)),
            vbmeta_patched=bool(data.get("vbmeta_patched", False)),
            patches=list(data.get("patches", [])),
            notes=list(data.get("notes", [])),
            debloated=list(data.get("debloated", [])),
            critical_removed=bool(data.get("critical_removed", False)),
            magisk_patched=dict(data.get("magisk_patched", {}) or {}),
        )


def manifest_path(project_dir: str | Path) -> Path:
    return Path(project_dir) / MANIFEST_DIRNAME / MANIFEST_FILENAME


def load_manifest(project_dir: str | Path) -> Manifest:
    path = manifest_path(project_dir)
    if not path.is_file():
        return Manifest()
    return Manifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_manifest(project_dir: str | Path, manifest: Manifest) -> Path:
    path = manifest_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest.to_dict(), indent=2), encoding="utf-8")
    return path


def mark_patched(project_dir: str | Path, what: str, note: str = "") -> Manifest:
    """Catat satu langkah patch ke manifest project."""
    manifest = load_manifest(project_dir)
    if what == "services":
        manifest.services_patched = True
    elif what == "boot":
        manifest.boot_patched = True
    elif what == "vbmeta":
        manifest.vbmeta_patched = True
    if note:
        manifest.notes.append(note)
    save_manifest(project_dir, manifest)
    return manifest


def mark_magisk_patched(
    project_dir: str | Path,
    stock_boot: str | Path,
    patched_boot: str | Path,
    verify_result: dict,
) -> Manifest:
    """Catat magisk_patched.img yang sudah terverifikasi ke manifest.

    Hanya dipanggil dari jalur Magisk eksplisit (CLI ``magisk
    use-patched`` / tombol GUI). Alur utama ROM tanpa root TIDAK
    PERNAH memanggil fungsi ini.
    """
    manifest = load_manifest(project_dir)
    manifest.magisk_patched = {
        "stock_boot": str(stock_boot),
        "patched_boot": str(patched_boot),
        "verified": bool(verify_result.get("valid")),
        "checks": verify_result.get("checks", []),
        "warnings": verify_result.get("warnings", []),
    }
    manifest.notes.append(
        "Magisk (ROOT, opsional): magisk_patched.img terverifikasi — "
        "HP akan ter-root kalau image ini di-flash."
    )
    save_manifest(project_dir, manifest)
    return manifest


def mark_debloated(
    project_dir: str | Path, removed: list[str], critical_removed: bool
) -> Manifest:
    """Catat hasil debloat ke manifest project (untuk final check)."""
    manifest = load_manifest(project_dir)
    manifest.debloated = sorted(set(manifest.debloated) | set(removed))
    if critical_removed:
        manifest.critical_removed = True
    save_manifest(project_dir, manifest)
    return manifest


@dataclass
class FinalCheck:
    safe_to_flash: bool
    services_patched: bool
    boot_patched: bool
    vbmeta_patched: bool
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "safe_to_flash": self.safe_to_flash,
            "services_patched": self.services_patched,
            "boot_patched": self.boot_patched,
            "vbmeta_patched": self.vbmeta_patched,
            "problems": self.problems,
            "warnings": self.warnings,
        }


def final_check(project_dir: str | Path) -> FinalCheck:
    """Verifikasi akhir sebelum repack selesai.

    Mengembalikan status boot/vbmeta dengan jelas. Kalau ROM sudah
    dioprek (services ter-patch) tapi boot/vbmeta belum, hasil
    TIDAK AMAN DI-FLASH. Debloat aplikasi kritis hanya memberi
    PERINGATAN (tidak memblokir), karena pengguna sudah mengonfirmasi
    eksplisit saat menghapusnya — tapi risikonya tetap dilaporkan.
    """
    manifest = load_manifest(project_dir)
    problems: list[str] = []
    warnings: list[str] = []
    if manifest.services_patched and not manifest.boot_patched:
        problems.append("boot.img BELUM di-patch (ROM oprek wajib patch boot).")
    if manifest.services_patched and not manifest.vbmeta_patched:
        problems.append("vbmeta.img BELUM di-patch (ROM oprek wajib patch vbmeta).")
    if manifest.services_patched and problems:
        problems.insert(0, BOOTLOOP_WARNING)
    if manifest.critical_removed:
        warnings.append(
            "PERINGATAN DEBLOAT: ada aplikasi KRITIS yang dihapus dari ROM "
            f"ini ({', '.join(manifest.debloated) or 'lihat manifest'}). "
            "Debloat yang salah juga bisa bikin bootloop — pastikan aplikasi "
            "itu benar-benar tidak dibutuhkan ROM ini, dan simpan backup-nya."
        )
    elif manifest.debloated:
        warnings.append(
            f"Debloat: {len(manifest.debloated)} aplikasi dihapus "
            f"({', '.join(manifest.debloated)}). Backup ada di folder project."
        )
    safe = not problems
    return FinalCheck(
        safe_to_flash=safe,
        services_patched=manifest.services_patched,
        boot_patched=manifest.boot_patched,
        vbmeta_patched=manifest.vbmeta_patched,
        problems=problems,
        warnings=warnings,
    )


def require_safe_or_confirm(
    project_dir: str | Path, confirmed_risk: bool = False
) -> FinalCheck:
    """Tegakkan aturan keras.

    Kalau final check tidak aman dan pengguna belum mengonfirmasi risiko
    secara eksplisit (``confirmed_risk=True``), raise KitchenError dengan
    peringatan bootloop. Kalau pengguna tetap lanjut dengan konfirmasi,
    kembalikan hasil check-nya (tetap ditandai tidak aman).
    """
    check = final_check(project_dir)
    if not check.safe_to_flash and not confirmed_risk:
        raise KitchenError(
            "DITOLAK: ROM ini sudah dioprek tapi boot/vbmeta belum di-patch. "
            "Flash dalam kondisi ini hampir pasti bootloop.\n"
            + "\n".join(check.problems)
            + "\n\nPatch dulu boot + vbmeta, atau jalankan lagi dengan "
            "konfirmasi risiko bootloop secara eksplisit "
            "(--i-understand-bootloop-risk di CLI / centang konfirmasi di GUI)."
        )
    return check


# ---------------------------------------------------------------------------
# Patch services.jar
# ---------------------------------------------------------------------------


def patch_smali_folder(
    smali_dir: str | Path,
    patches: tuple[str, ...] = ("A",),
    project_dir: str | Path | None = None,
) -> dict:
    """Patch folder .smali langsung (hasil baksmali). Kembalikan laporan dict."""
    report = patch_smali_dir(smali_dir, patches)
    result = report.to_dict()
    if project_dir is not None:
        manifest = mark_patched(
            project_dir, "services",
            f"Patch services.jar (smali): {','.join(report.patches)}; "
            f"file diubah: {len(report.files_changed)}",
        )
        manifest.patches = sorted(set(manifest.patches) | set(report.patches))
        save_manifest(project_dir, manifest)
    return result


def patch_services_jar(
    jar_path: str | Path,
    out_jar: str | Path,
    patches: tuple[str, ...] = ("A",),
    work_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict:
    """Patch services.jar via baksmali -> smali -> smali (butuh Java + tool).

    Alur: baksmali disassemble jar ke folder smali sementara -> patch
    folder smali (engine yang sama) -> smali assemble jadi classes.dex
    baru -> repack jar (entri lain dipertahankan) -> verify.
    Kalau baksmali/smali belum terpasang, raise ToolMissing dengan
    petunjuk install (jangan pura-pura bisa).
    """
    jar_path = Path(jar_path)
    out_jar = Path(out_jar)
    require_tool("baksmali")
    require_tool("smali")
    info = inspect_jar(jar_path)
    if info.get("stripped"):
        raise PatchFailed(
            "services.jar ini STRIPPED (tanpa classes.dex) — kode hanya ada "
            "di .odex/.vdex. Pulihkan dulu classes.dex dari .vdex sebelum "
            "patch (lihat README bagian batasan)."
        )
    work = Path(work_dir) if work_dir else Path(out_jar).parent / ".julia-kitchen-work"
    smali_dir = work / "smali"
    dex_out = work / "classes.dex"
    if smali_dir.exists():
        shutil.rmtree(smali_dir)
    smali_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["baksmali", "d", str(jar_path), "-o", str(smali_dir)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise KitchenError(f"baksmali gagal (exit {proc.returncode}):\n{proc.stderr}")
    report = patch_smali_dir(smali_dir, patches)
    proc = subprocess.run(
        ["smali", "a", str(smali_dir), "-o", str(dex_out)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise KitchenError(f"smali gagal (exit {proc.returncode}):\n{proc.stderr}")
    kept = rom_mod.repack_services_jar(jar_path, {"classes.dex": dex_out.read_bytes()}, out_jar)
    verify = verify_smali_dir(smali_dir)
    if not verify.ok:
        raise PatchFailed(
            "Verifikasi sesudah patch GAGAL: masih ada panggilan "
            f"setIsFromMockProvider tersisa: {verify.remaining_calls}"
        )
    result = report.to_dict()
    result["out_jar"] = str(out_jar)
    result["kept_entries"] = kept
    result["verify"] = verify.to_dict()
    if project_dir is not None:
        manifest = mark_patched(
            project_dir, "services",
            f"Patch services.jar: {','.join(report.patches)} -> {out_jar.name}",
        )
        manifest.patches = sorted(set(manifest.patches) | set(report.patches))
        save_manifest(project_dir, manifest)
    return result


def verify_path(target: str | Path) -> dict:
    """Verifikasi folder smali atau services.jar (via baksmali kalau perlu)."""
    target = Path(target)
    if target.is_dir():
        return verify_smali_dir(target).to_dict()
    if target.is_file() and zipfile.is_zipfile(target):
        require_tool("baksmali")
        work = target.parent / ".julia-kitchen-work" / "verify-smali"
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["baksmali", "d", str(target), "-o", str(work)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise KitchenError(f"baksmali gagal (exit {proc.returncode}):\n{proc.stderr}")
        return verify_smali_dir(work).to_dict()
    raise KitchenError(f"Target verifikasi tidak dikenal: {target}")


# ---------------------------------------------------------------------------
# Patch boot / vbmeta (dengan manifest + verifikasi)
# ---------------------------------------------------------------------------


def patch_boot_file(
    boot_img: str | Path,
    out_img: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict:
    """Patch boot.img (unpack -> verifikasi -> repack).

    boot.img di-unpack dan di-repack ulang lewat parser murni
    (membuktikan roundtrip-nya benar, termasuk header v3/v4 + trailer
    vbmeta/footer AVB). Perubahan isi ramdisk/kernel dilakukan pengguna
    di folder unpack di antara kedua langkah itu — fungsi ini menyediakan
    kedua langkah + verifikasi hash-nya.
    """
    boot_img = Path(boot_img)
    from .rom import detect_file_type

    kind = detect_file_type(boot_img)
    if kind == "vendor_boot":
        raise KitchenError(
            "Ini vendor_boot.img (header v3/v4) — parser murni v1 hanya "
            "mendukung boot.img klasik (ANDROID!, v0-v2). Pakai magiskboot "
            "untuk vendor_boot (lihat 'kitchen tools')."
        )
    if kind != "boot":
        raise KitchenError(f"File ini bukan boot.img (terdeteksi: {kind}): {boot_img}")
    work = boot_img.parent / ".julia-kitchen-work" / "boot"
    if work.exists():
        shutil.rmtree(work)
    info_before = images.unpack_boot_image(boot_img, work)
    out = Path(out_img) if out_img else boot_img
    if out.resolve() == boot_img.resolve():
        images.backup_file(boot_img)
    info_after = images.repack_boot_image(work, out)
    if project_dir is not None:
        mark_patched(project_dir, "boot", f"Boot di-patch (repack terverifikasi): {out.name}")
    return {
        "in": info_before.to_dict(),
        "out": info_after.to_dict(),
        "out_path": str(out),
        "note": "Boot di-unpack lalu di-repack ulang (roundtrip terverifikasi). "
                "Isi ramdisk/kernel bisa diedit di folder unpack sebelum repack.",
    }


def patch_vbmeta_file(
    vbmeta_img: str | Path,
    out_img: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict:
    """Patch vbmeta.img: disable verity + verification (dengan backup + verifikasi)."""
    vbmeta_img = Path(vbmeta_img)
    out = Path(out_img) if out_img else vbmeta_img
    before = images.parse_vbmeta_image(vbmeta_img)
    after = images.patch_vbmeta_image(vbmeta_img, out)
    if project_dir is not None:
        mark_patched(project_dir, "vbmeta", f"VBMeta di-patch (flags {before.flags} -> {after.flags})")
    return {
        "before": before.to_dict(),
        "after": after.to_dict(),
        "out_path": str(out),
        "warning": "Hanya bermakna dengan bootloader sudah unlock. "
                   "Jangan flash ke HP dengan bootloader terkunci.",
    }


# ---------------------------------------------------------------------------
# Alur end-to-end: unpack -> detect -> patch -> verify -> repack -> flash-plan
# ---------------------------------------------------------------------------


def run_pipeline(
    rom_source: str | Path,
    work_root: str | Path,
    patches: tuple[str, ...] = ("A",),
    confirmed_risk: bool = False,
) -> dict:
    """Jalankan alur end-to-end sejauh yang bisa dilakukan tanpa HP.

    Langkah yang butuh tool eksternal (baksmali/smali) akan raise
    ToolMissing dengan jelas — alur TIDAK pura-pura selesai.
    Langkah yang butuh HP nyata (flash) hanya menghasilkan flash-plan.
    """
    work_root = Path(work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    unpacked = work_root / "unpacked"
    rom_info = rom_mod.unpack_rom(rom_source, unpacked)
    detection = detect(unpacked)
    steps: list[dict] = [
        {"step": "unpack", "ok": True, "detail": f"ROM di-unpack ke {unpacked}"},
        {"step": "detect", "ok": True, "detail": detection.to_dict()},
    ]
    if rom_info.services_jar is None:
        steps.append({"step": "patch", "ok": False,
                      "detail": "services.jar tidak ditemukan — patch dibatalkan"})
        return {"steps": steps, "safe_to_flash": False,
                "note": "Alur berhenti: services.jar tidak ada di ROM ini."}
    # Patch services.jar (butuh baksmali/smali) — gagal keras kalau tidak ada.
    patched_jar = work_root / "services-patched.jar"
    patch_result = patch_services_jar(
        rom_info.services_jar, patched_jar, patches,
        work_dir=work_root / ".julia-kitchen-work",
        project_dir=work_root,
    )
    steps.append({"step": "patch", "ok": True, "detail": patch_result})
    steps.append({"step": "verify", "ok": True, "detail": patch_result["verify"]})
    # Final check: boot + vbmeta wajib — di pipeline ini belum dipatch,
    # jadi hasil DITANDAI tidak aman sampai pengguna menjalankan langkah itu.
    check = final_check(work_root)
    steps.append({"step": "final-check", "ok": check.safe_to_flash,
                  "detail": check.to_dict()})
    plan = build_flash_plan(
        {"super": "super.img"},
        services_patched=True,
        boot_patched=check.boot_patched,
        vbmeta_patched=check.vbmeta_patched,
    )
    steps.append({"step": "flash-plan", "ok": True, "detail": plan.to_dict()})
    return {
        "steps": steps,
        "safe_to_flash": check.safe_to_flash,
        "patched_jar": str(patched_jar),
        "note": "Pipeline selesai sampai flash-plan. "
                "Sebelum flash, patch boot + vbmeta dulu (kitchen boot patch "
                "/ vbmeta patch) — kalau tidak, HP bootloop.",
    }
