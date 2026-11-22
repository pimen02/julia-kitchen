"""Remove bloatware / debloat — dari ROM yang sudah di-unpack.

Cara kerja (level ROM, bukan HP yang sudah nyala): dari ROM hasil unpack,
daftarkan APK sistem di ``/system/app``, ``/system/priv-app``,
``/product/app``, ``/vendor/app``, dan sejenisnya; pengguna memilih mana
yang dihapus; saat repack, APK itu tidak ikut disertakan.

KEAMANAN — WAJIB dibaca sebelum memakai:
* Setiap APK yang dihapus di-backup dulu (file .apk + saudara .odex/.vdex)
  ke folder backup, plus laporan JSON berisi daftar yang dihapus.
* Aplikasi KRITIS (dibutuhkan sistem untuk boot / telepon / install
  paket) TIDAK BOLEH dihapus tanpa konfirmasi eksplisit
  (``force_critical=True`` di layanan, ``--force-critical`` di CLI,
  dialog konfirmasi di GUI). Tanpa itu, penghapusan DITOLAK dan tidak
  ada file yang diubah sama sekali (atomic: dicek dulu, baru dihapus).
* Debloat yang salah JUGA bisa bikin bootloop — final check memperingatkan
  kalau ada aplikasi kritis yang dihapus, walau sudah dikonfirmasi.
* Daftar kritis di bawah ini panduan umum — tetap cek per ROM, karena
  nama APK bisa beda antar vendor (Samsung/MIUI/HyperOS).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .errors import KitchenError

# Direktori aplikasi sistem yang dipindai (relatif terhadap root ROM,
# atau terhadap folder system itu sendiri).
APP_DIRS = [
    "system/app",
    "system/priv-app",
    "product/app",
    "product/priv-app",
    "vendor/app",
    "vendor/priv-app",
    "system_ext/app",
    "system_ext/priv-app",
    "odm/app",
    "odm/priv-app",
]

# Aplikasi yang dibutuhkan sistem untuk boot / telepon / install paket.
# Menghapusnya hampir pasti bikin ROM tidak bisa boot normal.
CRITICAL_STEMS = {
    "systemui",
    "settings",
    "settingsprovider",
    "telecom",
    "telephonyprovider",
    "packageinstaller",
    "framework-res",
    "downloadprovider",
    "mediaprovider",
    "contactsprovider",
    "keychain",
    "certinstaller",
    "system",
    "services",
    "inputdevices",
    "cellbroadcastreceiver",
    "emergencyinfo",
}

# Aplikasi yang sebaiknya jangan dihapus sembarangan (bukan boot-kritis,
# tapi banyak aplikasi lain bergantung padanya) — dihapus boleh, tapi
# dengan peringatan.
CAUTION_STEMS = {
    "webview",
    "launcher",
    "setupwizard",
    "gms",
    "googleplayservices",
    "playstore",
    "phonesky",
    "mms",
    "contacts",
    "dialer",
}


@dataclass
class SystemApp:
    path: Path  # path absolut file .apk
    rel_path: str  # path relatif terhadap root ROM/system
    name: str  # nama file tanpa .apk
    size: int
    critical: bool = False
    caution: bool = False

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "rel_path": self.rel_path,
            "name": self.name,
            "size": self.size,
            "critical": self.critical,
            "caution": self.caution,
        }


def _resolve_roots(root: str | Path) -> tuple[Path, list[Path]]:
    """Tentukan root ROM dan daftar folder aplikasi yang ada.

    ``root`` boleh berupa root ROM (berisi ``system/``) atau folder
    ``system`` itu sendiri.
    """
    root = Path(root)
    if not root.is_dir():
        raise KitchenError(f"Folder tidak ditemukan: {root}")
    bases = [root]
    if (root / "system").is_dir():
        bases.append(root / "system")
    app_dirs: list[Path] = []
    for base in bases:
        for rel in APP_DIRS:
            # APP_DIRS sudah mengandung awalan system/…; untuk base=system,
            # potong awalan "system/"-nya.
            if base.name == "system" and rel.startswith("system/"):
                candidate = base / rel[len("system/"):]
            else:
                candidate = base / rel
            if candidate.is_dir():
                app_dirs.append(candidate)
    # Hapus duplikat (system/app bisa ketemu dua kali).
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in app_dirs:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    return root, unique


def list_system_apps(root: str | Path) -> list[SystemApp]:
    """Daftarkan semua APK sistem di ROM hasil unpack, beserta statusnya."""
    root, app_dirs = _resolve_roots(root)
    apps: list[SystemApp] = []
    for app_dir in app_dirs:
        for apk in sorted(app_dir.rglob("*.apk")):
            stem = apk.stem.lower()
            apps.append(
                SystemApp(
                    path=apk,
                    rel_path=str(apk.relative_to(root)),
                    name=apk.stem,
                    size=apk.stat().st_size,
                    critical=stem in CRITICAL_STEMS,
                    caution=stem in CAUTION_STEMS,
                )
            )
    return apps


@dataclass
class DebloatReport:
    removed: list[dict] = field(default_factory=list)
    skipped_critical: list[str] = field(default_factory=list)
    critical_removed: bool = False
    freed_bytes: int = 0
    backup_dir: str = ""
    dry_run: bool = False
    timestamp: str = ""

    def to_dict(self) -> dict:
        return {
            "removed": self.removed,
            "skipped_critical": self.skipped_critical,
            "critical_removed": self.critical_removed,
            "freed_bytes": self.freed_bytes,
            "backup_dir": self.backup_dir,
            "dry_run": self.dry_run,
            "timestamp": self.timestamp,
        }


def remove_apps(
    root: str | Path,
    names: list[str],
    backup_dir: str | Path | None = None,
    force_critical: bool = False,
    dry_run: bool = False,
) -> DebloatReport:
    """Hapus APK sistem yang dipilih.

    ``names`` berisi nama APK (tanpa .apk) atau path relatif APK.
    Langkah: (1) cocokkan semua nama dulu; (2) kalau ada yang kritis
    dan ``force_critical`` False -> TOLAK SEMUA, tidak ada file diubah;
    (3) backup tiap APK (+ saudara .odex/.vdex); (4) hapus; (5) tulis
    laporan JSON di folder backup.
    """
    root = Path(root)
    apps = {app.name.lower(): app for app in list_system_apps(root)}
    apps_by_rel = {app.rel_path.lower(): app for app in list_system_apps(root)}
    targets: list[SystemApp] = []
    missing: list[str] = []
    for name in names:
        key = name.strip().lower()
        key = key[:-4] if key.endswith(".apk") else key
        app = apps.get(key) or apps_by_rel.get(key)
        if app is None:
            # Cocokkan juga dengan path relatif yang mengandung nama itu.
            matches = [a for a in apps.values() if key in a.rel_path.lower()]
            if len(matches) == 1:
                app = matches[0]
        if app is None:
            missing.append(name)
        else:
            targets.append(app)
    if missing:
        raise KitchenError(
            "APK tidak ditemukan di ROM ini: " + ", ".join(missing)
            + ". Jalankan 'kitchen debloat list' untuk melihat daftar yang ada."
        )
    critical = [a for a in targets if a.critical]
    if critical and not force_critical:
        raise KitchenError(
            "DITOLAK: aplikasi berikut KRITIS untuk boot/telepon/install "
            "paket — menghapusnya hampir pasti bikin ROM tidak bisa boot: "
            + ", ".join(a.name for a in critical)
            + ". Kalau kamu tetap mau menghapusnya, jalankan lagi dengan "
            "--force-critical (CLI) / konfirmasi eksplisit (GUI). "
            "TIDAK ada file yang diubah."
        )
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = (
        Path(backup_dir)
        if backup_dir
        else root / ".julia-kitchen" / "debloat-backup" / timestamp
    )
    report = DebloatReport(
        backup_dir=str(backup), dry_run=dry_run, timestamp=timestamp,
        critical_removed=bool(critical),
    )
    for app in targets:
        # Backup: file .apk + saudara .odex/.vdex dengan stem yang sama.
        siblings = [app.path]
        for suffix in (".odex", ".vdex"):
            sibling = app.path.with_suffix(suffix)
            if sibling.is_file():
                siblings.append(sibling)
        if not dry_run:
            backup.mkdir(parents=True, exist_ok=True)
            for sibling in siblings:
                dest = backup / sibling.name
                shutil.copy2(sibling, dest)
        report.removed.append(
            {
                "name": app.name,
                "rel_path": app.rel_path,
                "size": app.size,
                "critical": app.critical,
                "backed_up": [s.name for s in siblings] if not dry_run else [],
            }
        )
        report.freed_bytes += app.size
        if not dry_run:
            app.path.unlink()
            for sibling in siblings[1:]:
                sibling.unlink(missing_ok=True)
    if not dry_run:
        (backup / "report.json").write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8"
        )
    return report
