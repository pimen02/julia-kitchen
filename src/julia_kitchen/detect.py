"""Deteksi versi Android dan layout mock location dari ROM / folder smali.

Sumber kebenaran: riset 13 Nov 2026 — perubahan pemecah HANYA di
Android 12 (API 31): ``LocationManagerService`` dipecah menjadi
``LocationProviderManager`` + ``MockableLocationProvider`` +
``MockLocationProvider``. Android 13/14/15 tidak mengubah kontrak mock.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .smali_patch import (
    LOCATION_MANAGER_SERVICE_CLASSES,
    MOCK_PROVIDER_CLASSES,
    find_class_file,
)

API_TO_ANDROID = {
    28: "9",
    29: "10",
    30: "11",
    31: "12",
    32: "12L",
    33: "13",
    34: "14",
    35: "15",
    36: "16",
    37: "17",
}


@dataclass
class DetectResult:
    api_level: int | None = None
    android_version: str | None = None
    build_prop: dict = field(default_factory=dict)
    layout: str = "unknown"  # "12+" | "pre-12" | "unknown"
    mock_provider_class: str | None = None
    classes_found: list[str] = field(default_factory=list)
    classes_missing: list[str] = field(default_factory=list)
    jar_info: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "api_level": self.api_level,
            "android_version": self.android_version,
            "build_prop": self.build_prop,
            "layout": self.layout,
            "mock_provider_class": self.mock_provider_class,
            "classes_found": self.classes_found,
            "classes_missing": self.classes_missing,
            "jar_info": self.jar_info,
            "warnings": self.warnings,
        }


def parse_build_prop(text: str) -> dict:
    """Parse isi build.prop menjadi dict (abaikan komentar dan baris kosong)."""
    out: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def api_from_build_prop(props: dict) -> tuple[int | None, str | None]:
    """Ambil (api_level, android_version) dari dict build.prop."""
    api = props.get("ro.build.version.sdk")
    version = props.get("ro.build.version.release")
    try:
        api_int = int(api) if api is not None else None
    except ValueError:
        api_int = None
    return api_int, version


def find_build_prop(root: str | Path) -> Path | None:
    """Cari build.prop di bawah root (system/build.prop paling umum)."""
    root = Path(root)
    candidates = [
        root / "system" / "build.prop",
        root / "build.prop",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = sorted(root.rglob("build.prop"))
    return found[0] if found else None


def inspect_jar(jar_path: str | Path) -> dict:
    """Periksa services.jar: entri dex, stripped atau tidak, dll.

    Jujur soal batas: dari daftar entri zip kita TIDAK bisa tahu nama
    kelas di dalam classes.dex tanpa parser dex — itu butuh baksmali
    atau dexlib2. Jadi info ini hanya soal struktur jar.
    """
    jar_path = Path(jar_path)
    info: dict = {"path": str(jar_path), "entries": [], "dex_entries": [],
                  "has_classes_dex": False, "stripped": False,
                  "odex_vdex_siblings": []}
    if not jar_path.is_file():
        info["error"] = f"File tidak ditemukan: {jar_path}"
        return info
    if not zipfile.is_zipfile(jar_path):
        info["error"] = "Bukan file zip/jar yang valid"
        return info
    with zipfile.ZipFile(jar_path) as zf:
        names = zf.namelist()
    info["entries"] = names
    dex = [n for n in names if n.endswith(".dex")]
    info["dex_entries"] = dex
    info["has_classes_dex"] = bool(dex)
    # Stripped: tidak ada classes*.dex -> kode hanya ada di .odex/.vdex.
    info["stripped"] = not dex
    for suffix in (".odex", ".vdex", ".art"):
        sibling = jar_path.with_suffix(suffix)
        if sibling.is_file():
            info["odex_vdex_siblings"].append(str(sibling))
    return info


def detect_smali_layout(smali_dir: str | Path) -> DetectResult:
    """Deteksi layout dari folder .smali hasil baksmali."""
    smali_dir = Path(smali_dir)
    result = DetectResult()
    for descriptor in MOCK_PROVIDER_CLASSES + LOCATION_MANAGER_SERVICE_CLASSES:
        if find_class_file(smali_dir, descriptor) is not None:
            result.classes_found.append(descriptor)
        else:
            result.classes_missing.append(descriptor)
    # Layout 12+: MockLocationProvider di subpackage provider/.
    if find_class_file(
        smali_dir, "Lcom/android/server/location/provider/MockLocationProvider;"
    ) is not None:
        result.layout = "12+"
        result.mock_provider_class = (
            "Lcom/android/server/location/provider/MockLocationProvider;"
        )
    elif find_class_file(
        smali_dir, "Lcom/android/server/LocationManagerService;"
    ) is not None:
        result.layout = "pre-12"
        result.mock_provider_class = "Lcom/android/server/LocationManagerService;"
    else:
        result.layout = "unknown"
        result.warnings.append(
            "Tidak ada kelas MockLocationProvider maupun "
            "LocationManagerService lama di folder ini — periksa lagi "
            "apakah ini folder smali dari services.jar."
        )
    return result


def detect(root: str | Path) -> DetectResult:
    """Deteksi lengkap dari sebuah folder project/ROM yang sudah di-unpack.

    Mencari build.prop dan folder smali / services.jar di bawah root.
    """
    root = Path(root)
    result = DetectResult()

    prop_path = find_build_prop(root)
    if prop_path is not None:
        result.build_prop = parse_build_prop(
            prop_path.read_text(encoding="utf-8", errors="replace")
        )
        api, version = api_from_build_prop(result.build_prop)
        result.api_level = api
        result.android_version = version or (
            API_TO_ANDROID.get(api) if api is not None else None
        )
    else:
        result.warnings.append("build.prop tidak ditemukan — API level tidak diketahui")

    # Folder smali (kalau ada) memberi info layout yang paling pasti.
    smali_dirs = [p for p in root.rglob("*.smali")]
    if smali_dirs:
        # Root folder smali = parent bersama dari file-file .smali.
        smali_root = smali_dirs[0]
        while smali_root.parent != root and (smali_root.parent / "com").exists():
            smali_root = smali_root.parent
        # Pendekatan sederhana: cari folder yang mengandung com/android/...
        for candidate in [root / "smali", root / "services" / "smali", root]:
            if (candidate / "com" / "android" / "server").exists():
                layout = detect_smali_layout(candidate)
                result.layout = layout.layout
                result.mock_provider_class = layout.mock_provider_class
                result.classes_found = layout.classes_found
                result.classes_missing = layout.classes_missing
                result.warnings.extend(layout.warnings)
                break
        else:
            # Fallback: pakai folder file smali pertama sebagai root.
            parent = smali_dirs[0].parent
            while parent.parent != root and parent.name != "com":
                parent = parent.parent
            layout = detect_smali_layout(parent.parent if parent.name == "com" else parent)
            result.layout = layout.layout
            result.mock_provider_class = layout.mock_provider_class
            result.classes_found = layout.classes_found
            result.classes_missing = layout.classes_missing
            result.warnings.extend(layout.warnings)
    else:
        result.warnings.append(
            "Tidak ada file .smali — jalankan baksmali dulu untuk deteksi layout "
            "yang pasti (lihat 'kitchen tools')"
        )

    # services.jar kalau ada.
    jar_candidates = list(root.rglob("services.jar"))
    if jar_candidates:
        result.jar_info = inspect_jar(jar_candidates[0])
        if result.jar_info.get("stripped"):
            result.warnings.append(
                "services.jar STRIPPED (tanpa classes.dex) — kode hanya ada di "
                ".odex/.vdex. Pulihkan dulu classes.dex dari .vdex sebelum patch."
            )
    return result
