"""Rencana flash (flash-plan): perintah fastboot + checklist keselamatan.

Tool ini TIDAK me-flash apa pun sendiri — ia mencetak perintah yang
harus dijalankan pengguna, beserta checklist keselamatan. Flash beneran
tetap keputusan pengguna di depan HP-nya sendiri.

ATURAN KERAS: ROM yang sudah dioprek WAJIB sudah di-patch boot + vbmeta.
Kalau belum, rencana flash ditandai TIDAK AMAN DI-FLASH (berisiko bootloop).
"""

from __future__ import annotations

from dataclasses import dataclass, field

SAFETY_CHECKLIST = [
    "Firmware STOK dengan model persis sudah dipegang (untuk balik lagi kalau gagal).",
    "HP yang di-flash adalah HP TES, bukan HP harian.",
    "Bootloader sudah unlock (cek: fastboot flashing unlock).",
    "Backup data HP sudah dibuat — flash bisa menghapus data.",
    "Baterai HP di atas 50% dan kabel USB bagus.",
    "services.jar sudah di-patch + diverifikasi (nol panggilan setIsFromMockProvider tersisa).",
    "boot.img sudah di-patch/unpack-repack + vbmeta sudah di-patch (disable verity + verification).",
    "File odex/vdex basi untuk services.jar sudah dihapus dari image ROM.",
]

BOOTLOOP_WARNING = (
    "PERINGATAN BOOTLOOP: ROM ini sudah dioprek tapi boot dan/atau vbmeta "
    "BELUM di-patch. Kalau tetap di-flash, HP hampir pasti bootloop karena "
    "sistem yang diubah ditolak verifikasi AVB/dm-verity saat boot. "
    "Patch dulu boot + vbmeta (kitchen boot patch / vbmeta patch), "
    "baru flash."
)


@dataclass
class FlashPlan:
    device: str
    commands: list[str] = field(default_factory=list)
    checklist: list[str] = field(default_factory=list)
    safe_to_flash: bool = False
    warnings: list[str] = field(default_factory=list)

    def text(self) -> str:
        lines = [f"Rencana flash — {self.device}", "=" * 50, ""]
        lines.append("Status: " + ("AMAN DI-FLASH (sesuai checklist)"
                                   if self.safe_to_flash
                                   else "TIDAK AMAN DI-FLASH — lihat peringatan"))
        lines.append("")
        for warning in self.warnings:
            lines.append("! " + warning)
            lines.append("")
        lines.append("Perintah fastboot (jalankan berurutan):")
        for command in self.commands:
            lines.append(f"  {command}")
        lines.append("")
        lines.append("Checklist keselamatan (centang semua sebelum flash):")
        for item in self.checklist:
            lines.append(f"  [ ] {item}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "device": self.device,
            "commands": self.commands,
            "checklist": self.checklist,
            "safe_to_flash": self.safe_to_flash,
            "warnings": self.warnings,
        }


def build_flash_plan(
    partitions: dict[str, str],
    device: str = "HP target (generik)",
    boot_patched: bool = False,
    vbmeta_patched: bool = False,
    services_patched: bool = False,
    slot: str = "",
    magisk_boot: str = "",
) -> FlashPlan:
    """Bangun rencana flash dari partisi yang ada.

    ``partitions`` memetakan nama partisi -> path file image
    (mis. {"vbmeta": "vbmeta.img", "boot": "boot.img", "super": "super.img"}).

    ``magisk_boot`` (opsional, eksplisit): path magisk_patched.img yang
    sudah terverifikasi. Kalau diisi, perintah flash boot diganti dengan
    image Magisk itu — sebagai LANGKAH OPSIONAL TERPISAH dengan peringatan
    root sendiri. Tanpa parameter ini, rencana flash tidak pernah
    menyentuh Magisk.
    """
    from .magisk import MAGISK_FLASH_WARNING, magisk_flash_command

    plan = FlashPlan(device=device, checklist=list(SAFETY_CHECKLIST))
    modified = services_patched or "system" in partitions or "super" in partitions
    if modified and not (boot_patched and vbmeta_patched):
        plan.warnings.append(BOOTLOOP_WARNING)
        if not boot_patched:
            plan.warnings.append("boot.img BELUM di-patch.")
        if not vbmeta_patched:
            plan.warnings.append("vbmeta.img BELUM di-patch.")
        plan.safe_to_flash = False
    else:
        plan.safe_to_flash = True

    if magisk_boot:
        plan.warnings.append(MAGISK_FLASH_WARNING)
        plan.checklist.append(
            "Magisk (ROOT, opsional): boot.img STOK sudah dipegang untuk "
            "balik lagi — flash magisk_patched.img membuat HP ter-root."
        )

    slot_arg = f" --slot {slot}" if slot else ""
    # vbmeta dulu: matikan verifikasi sebelum partisi lain di-flash.
    if "vbmeta" in partitions:
        plan.commands.append(
            "fastboot flash vbmeta "
            f"{partitions['vbmeta']} --disable-verity --disable-verification"
        )
    elif "vbmeta_a" in partitions:
        plan.commands.append(
            "fastboot flash vbmeta_a "
            f"{partitions['vbmeta_a']} --disable-verity --disable-verification"
        )
    for name in ("boot", "vendor_boot", "recovery", "dtbo", "super", "system", "vendor"):
        if name not in partitions:
            continue
        if name == "boot" and magisk_boot:
            plan.commands.append(magisk_flash_command(magisk_boot, slot))
        else:
            plan.commands.append(f"fastboot flash {name}{slot_arg} {partitions[name]}")
    if magisk_boot and "boot" not in partitions:
        plan.commands.append(magisk_flash_command(magisk_boot, slot))
    plan.commands.append("fastboot reboot")
    return plan
