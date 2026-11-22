"""Engine patch smali untuk mock location — inti Julia Kitchen.

Logika patch mengikuti Smali Patcher Reborn (saadnahid7, Catalog.java,
dibaca dari riset 13 Nov 2026), yang menargetkan *descriptor* method,
bukan pencarian pola teks bebas seperti fOmey:

* Patch A (mock-hide, wajib): NOP setiap panggilan
  ``Landroid/location/Location;->setIsFromMockProvider(Z)V`` di kelas
  MockLocationProvider dan LocationManagerService. Satu instruksi
  ``invoke-virtual`` menempati 3 code unit, jadi diganti 3 baris ``nop``
  supaya panjang kode tidak berubah (tidak perlu re-layout).
* Patch B (mock-permission): di method test-provider, paksa hasil
  ``AppOpsHelper.noteOp(OP_MOCK_LOCATION)`` menjadi ``true``; method
  ``canCallerAccessMockLocation`` dan ``noteMockLocationAccess`` diubah
  menjadi ``return true``.
* Patch C (gnss-off, opsional): method ``reportLocation`` /
  ``onReportLocation`` / ``handleReportLocation`` di GnssLocationProvider
  diubah menjadi ``return false`` (atau ``return-void`` kalau method-nya
  void, seperti di ROM OEM HyperOS).

PENTING — kejujuran engine:
* Patch HANYA bekerja pada file ``.smali`` (hasil ``baksmali``). Engine
  ini tidak mengarang classes.dex dan tidak mengklaim bisa membongkar
  dex tanpa baksmali/smali.
* Kalau kelas target tidak ditemukan sama sekali, patch GAGAL KERAS
  (``PatchFailed``) — tidak pernah silent no-op.
* ``Location.java`` (``isMock()``/``setMock()``) ada di ``framework.jar``,
  BUKAN di ``services.jar`` — engine ini tidak menyentuh framework.jar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .errors import PatchFailed

SET_MOCK = "Landroid/location/Location;->setIsFromMockProvider(Z)V"
SET_MOCK_SHORT = "setIsFromMockProvider"

# Kelas target Patch A — urutan sesuai Reborn Catalog.java.
MOCK_PROVIDER_CLASSES = [
    "Lcom/android/server/location/provider/MockLocationProvider;",  # Android 12+
    "Lcom/android/server/location/MockProvider;",  # layout transisi / lama
    "Lcom/android/server/location/MockLocationProvider;",  # layout lama
]
LOCATION_MANAGER_SERVICE_CLASSES = [
    "Lcom/android/server/location/LocationManagerService;",  # Android 12+
    "Lcom/android/server/LocationManagerService;",  # Android <= 11
]
PATCH_A_CLASSES = MOCK_PROVIDER_CLASSES + LOCATION_MANAGER_SERVICE_CLASSES

APPOPS_HELPER_CLASS = "Lcom/android/server/location/AppOpsHelper;"
# Android 12+: AppOpsHelper pindah ke subpaket injector (AOSP). Kedua path
# dicoba — ROM QTI/HyperOS (mis. spesn Android 13) memakai yang injector.
APPOPS_HELPER_CLASSES = [
    "Lcom/android/server/location/injector/AppOpsHelper;",
    APPOPS_HELPER_CLASS,
]
APPOPS_NOTEOP = "AppOpsHelper;->noteOp("
TEST_PROVIDER_METHODS = {
    "addTestProvider",
    "removeTestProvider",
    "setTestProviderEnabled",
    "setTestProviderLocation",
}

GNSS_CLASSES = [
    "Lcom/android/server/location/gnss/GnssLocationProvider;",
    "Lcom/android/server/location/GnssLocationProvider;",
]
# Android 12+ (AOSP): reportLocation/onReportLocation mengembalikan Z.
# ROM OEM (HyperOS spesn, Android 13): onReportLocation dan
# handleReportLocation mengembalikan V (void) — onReportLocation hanya
# mem-posting lambda yang memanggil handleReportLocation, jadi keduanya
# di-patch supaya laporan GNSS benar-benar berhenti di kedua pintu masuk.
# onReportLocations (batch, V) juga di-patch: jalurnya memanggil
# reportLocation(LocationResult) di AbstractLocationProvider yang langsung
# meneruskan ke listener — TIDAK melewati handleReportLocation, jadi tanpa
# ini laporan batch GNSS masih lolos.
GNSS_METHODS = {"reportLocation", "onReportLocation", "handleReportLocation", "onReportLocations"}

_METHOD_RE = re.compile(r"^\s*\.method\s+(?:\S+\s+)*?(\w+)\((.*?)\)(\S*)\s*$")
_INVOKE_SET_MOCK_RE = re.compile(
    r"^\s*invoke-\w+\s+\{[^}]*\},\s*Landroid/location/Location;->setIsFromMockProvider\(Z\)V\s*$"
)
_INVOKE_NOTEOP_RE = re.compile(
    r"^\s*invoke-\w+\s+\{[^}]*\},\s*\S*AppOpsHelper;->noteOp\(.*\)Z\s*$"
)
_MOVE_RESULT_RE = re.compile(r"^(\s*)move-result\s+(v\d+)\s*$")


# ---------------------------------------------------------------------------
# Struktur hasil
# ---------------------------------------------------------------------------


@dataclass
class PatchChange:
    file: str
    method: str
    kind: str  # "nop-set-mock" | "force-noteop-true" | "return-true" | "return-false" | "return-void"
    detail: str


@dataclass
class PatchReport:
    patches: list[str] = field(default_factory=list)
    classes_found: list[str] = field(default_factory=list)
    classes_missing: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    changes: list[PatchChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "patches": self.patches,
            "classes_found": self.classes_found,
            "classes_missing": self.classes_missing,
            "files_changed": self.files_changed,
            "changes": [
                {
                    "file": c.file,
                    "method": c.method,
                    "kind": c.kind,
                    "detail": c.detail,
                }
                for c in self.changes
            ],
            "warnings": self.warnings,
        }


@dataclass
class VerifyResult:
    ok: bool
    classes_found: list[str]
    classes_missing: list[str]
    remaining_calls: dict[str, int]  # nama file -> jumlah panggilan tersisa
    total_remaining: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "classes_found": self.classes_found,
            "classes_missing": self.classes_missing,
            "remaining_calls": self.remaining_calls,
            "total_remaining": self.total_remaining,
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------------------
# Helper pemetaan kelas -> file smali
# ---------------------------------------------------------------------------


def class_to_relpath(descriptor: str) -> Path:
    """Ubah descriptor kelas menjadi path relatif file .smali.

    Contoh: ``Lcom/android/server/location/LocationManagerService;``
    -> ``com/android/server/location/LocationManagerService.smali``.
    """
    body = descriptor.lstrip("L").rstrip(";")
    return Path(body + ".smali")


def find_class_file(smali_dir: Path, descriptor: str) -> Path | None:
    path = Path(smali_dir) / class_to_relpath(descriptor)
    return path if path.is_file() else None


def find_all_class_files(smali_dir: Path) -> list[Path]:
    return sorted(Path(smali_dir).rglob("*.smali"))


def current_method_name(line: str) -> str | None:
    match = _METHOD_RE.match(line)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Patch A — NOP setIsFromMockProvider
# ---------------------------------------------------------------------------


def _nop_invoke_lines(indent: str) -> list[str]:
    # Satu instruksi invoke-* menempati 3 code unit -> 3x nop, supaya
    # panjang kode tidak berubah (cara yang sama dipakai Reborn di level dex).
    return [
        f"{indent}nop  # julia-kitchen: NOP setIsFromMockProvider (dulu invoke)",
        f"{indent}nop",
        f"{indent}nop",
    ]


def patch_a_text(text: str, rel_name: str) -> tuple[str, list[PatchChange]]:
    """Terapkan Patch A pada teks satu file .smali."""
    lines = text.splitlines()
    out: list[str] = []
    changes: list[PatchChange] = []
    method = "<unknown>"
    for line in lines:
        name = current_method_name(line)
        if name is not None:
            method = name
        if line.strip() == ".end method":
            method = "<unknown>"
        if _INVOKE_SET_MOCK_RE.match(line):
            indent = line[: len(line) - len(line.lstrip())]
            out.extend(_nop_invoke_lines(indent))
            changes.append(
                PatchChange(
                    file=rel_name,
                    method=method,
                    kind="nop-set-mock",
                    detail="invoke setIsFromMockProvider(Z)V diganti 3x nop",
                )
            )
        else:
            out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else ""), changes


# ---------------------------------------------------------------------------
# Patch B — mock-permission
# ---------------------------------------------------------------------------


def _replace_method_body(lines: list[str], new_body: list[str]) -> list[str]:
    """Ganti isi satu method dengan body baru.

    ``lines`` adalah blok penuh dari ``.method`` sampai ``.end method``.
    Baris ``.method`` dan ``.end method`` dipertahankan; sisanya diganti
    dengan ``.locals 1`` + body baru.
    """
    return [lines[0], "    .locals 1", *new_body, ".end method"]


def _split_methods(lines: list[str]) -> list[tuple[int, int, str, str]]:
    """Pecah file menjadi blok method: (start, end, nama, return-type)."""
    blocks: list[tuple[int, int, str, str]] = []
    i = 0
    while i < len(lines):
        match = _METHOD_RE.match(lines[i])
        if match:
            start = i
            j = i + 1
            while j < len(lines) and lines[j].strip() != ".end method":
                j += 1
            end = min(j, len(lines) - 1)
            blocks.append((start, end, match.group(1), match.group(3)))
            i = end + 1
        else:
            i += 1
    return blocks


def patch_b_text(text: str, rel_name: str, is_appops_helper: bool) -> tuple[str, list[PatchChange]]:
    """Terapkan Patch B pada teks satu file .smali (LMS / AppOpsHelper)."""
    lines = text.splitlines()
    changes: list[PatchChange] = []
    out: list[str] = []
    i = 0
    blocks = _split_methods(lines)
    block_by_start = {start: (end, name, ret) for start, end, name, ret in blocks}

    while i < len(lines):
        if i in block_by_start:
            end, name, ret = block_by_start[i]
            block = lines[i : end + 1]
            # Method yang diubah total menjadi return true (hanya kalau
            # return type-nya Z — kalau bukan, jangan disentuh).
            if name == "canCallerAccessMockLocation" and ret == "Z":
                out.extend(
                    _replace_method_body(
                        block, ["    const/4 v0, 0x1", "    return v0"]
                    )
                )
                changes.append(
                    PatchChange(rel_name, name, "return-true",
                                "canCallerAccessMockLocation diubah jadi return true")
                )
                i = end + 1
                continue
            if is_appops_helper and name == "noteMockLocationAccess" and ret == "Z":
                out.extend(
                    _replace_method_body(
                        block, ["    const/4 v0, 0x1", "    return v0"]
                    )
                )
                changes.append(
                    PatchChange(rel_name, name, "return-true",
                                "noteMockLocationAccess diubah jadi return true")
                )
                i = end + 1
                continue
            # Method test-provider: paksa hasil noteOp menjadi true.
            if name in TEST_PROVIDER_METHODS:
                new_block, method_changes = _force_noteop_true(block, rel_name, name)
                out.extend(new_block)
                changes.extend(method_changes)
                i = end + 1
                continue
            out.extend(block)
            i = end + 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out) + ("\n" if text.endswith("\n") else ""), changes


def _force_noteop_true(
    block: list[str], rel_name: str, method: str
) -> tuple[list[str], list[PatchChange]]:
    """Dalam satu method, NOP pemanggilan noteOp dan paksa move-result = 1."""
    out: list[str] = []
    changes: list[PatchChange] = []
    pending = False
    for line in block:
        if _INVOKE_NOTEOP_RE.match(line):
            indent = line[: len(line) - len(line.lstrip())]
            out.extend(
                [
                    f"{indent}nop  # julia-kitchen: NOP AppOpsHelper.noteOp",
                    f"{indent}nop",
                    f"{indent}nop",
                ]
            )
            pending = True
            continue
        move = _MOVE_RESULT_RE.match(line)
        if pending and move:
            indent, reg = move.group(1), move.group(2)
            out.append(f"{indent}const/4 {reg}, 0x1  # julia-kitchen: noteOp dipaksa true")
            changes.append(
                PatchChange(
                    rel_name, method, "force-noteop-true",
                    f"hasil noteOp di {method} dipaksa true ({reg})",
                )
            )
            pending = False
            continue
        # Baris kosong di output baksmali TIDAK boleh membatalkan pending:
        # move-result sering terpisah dari invoke oleh baris kosong.
        if pending and line.strip() == "":
            out.append(line)
            continue
        pending = False
        out.append(line)
    return out, changes


# ---------------------------------------------------------------------------
# Patch C — gnss-off
# ---------------------------------------------------------------------------


def patch_c_text(text: str, rel_name: str) -> tuple[str, list[PatchChange]]:
    """Terapkan Patch C pada teks satu file .smali (GnssLocationProvider)."""
    lines = text.splitlines()
    changes: list[PatchChange] = []
    out: list[str] = []
    i = 0
    blocks = {start: (end, name, ret) for start, end, name, ret in _split_methods(lines)}
    while i < len(lines):
        if i in blocks:
            end, name, ret = blocks[i]
            block = lines[i : end + 1]
            if name in GNSS_METHODS and ret in ("Z", "V"):
                if ret == "V":
                    # Method void (ROM OEM): tidak ada nilai kembali — cukup
                    # return-void di baris pertama supaya isi method tidak jalan.
                    new_body = ["    return-void"]
                    kind = "return-void"
                    detail = f"{name} diubah jadi return-void (GNSS off)"
                else:
                    new_body = ["    const/4 v0, 0x0", "    return v0"]
                    kind = "return-false"
                    detail = f"{name} diubah jadi return false (GNSS off)"
                out.extend(_replace_method_body(block, new_body))
                changes.append(PatchChange(rel_name, name, kind, detail))
                i = end + 1
                continue
            out.extend(block)
            i = end + 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out) + ("\n" if text.endswith("\n") else ""), changes


# ---------------------------------------------------------------------------
# Orkestrasi di level folder smali
# ---------------------------------------------------------------------------


def _read_write(path: Path, new_text: str) -> None:
    path.write_text(new_text, encoding="utf-8")


def patch_smali_dir(
    smali_dir: str | Path, patches: tuple[str, ...] | list[str] = ("A",)
) -> PatchReport:
    """Terapkan patch pada folder .smali. Kembalikan laporan perubahan.

    ``patches`` berisi subset dari ``("A", "B", "C")``. Patch A wajib
    menemukan minimal satu kelas target — kalau tidak, raise PatchFailed.
    """
    smali_dir = Path(smali_dir)
    if not smali_dir.is_dir():
        raise PatchFailed(f"Folder smali tidak ditemukan: {smali_dir}")
    wanted = [p.upper() for p in patches]
    for p in wanted:
        if p not in ("A", "B", "C"):
            raise PatchFailed(f"Patch tidak dikenal: {p} (pilih A, B, dan/atau C)")

    report = PatchReport(patches=wanted)
    changed_files: set[str] = set()

    # -- Patch A ------------------------------------------------------------
    if "A" in wanted:
        found_any = False
        for descriptor in PATCH_A_CLASSES:
            path = find_class_file(smali_dir, descriptor)
            if path is None:
                report.classes_missing.append(descriptor)
                continue
            found_any = True
            report.classes_found.append(descriptor)
            rel = str(path.relative_to(smali_dir))
            new_text, changes = patch_a_text(path.read_text(encoding="utf-8"), rel)
            if changes:
                _read_write(path, new_text)
                changed_files.add(rel)
                report.changes.extend(changes)
            else:
                report.warnings.append(
                    f"{rel}: kelas ditemukan tapi tidak ada panggilan "
                    "setIsFromMockProvider di dalamnya"
                )
        if not found_any:
            raise PatchFailed(
                "Patch A gagal keras: tidak satu pun kelas target ditemukan di "
                "folder smali ini. Kelas yang dicari: "
                + ", ".join(PATCH_A_CLASSES)
                + ". Kemungkinan: ini bukan services.jar, folder smali-nya salah, "
                "atau ROM OEM memakai nama kelas lain — periksa dengan "
                "'kitchen detect' dulu. TIDAK ada file yang diubah."
            )

    # -- Patch B ------------------------------------------------------------
    if "B" in wanted:
        targets = LOCATION_MANAGER_SERVICE_CLASSES + APPOPS_HELPER_CLASSES
        for descriptor in targets:
            path = find_class_file(smali_dir, descriptor)
            if path is None:
                report.classes_missing.append(descriptor)
                continue
            report.classes_found.append(descriptor)
            rel = str(path.relative_to(smali_dir))
            new_text, changes = patch_b_text(
                path.read_text(encoding="utf-8"),
                rel,
                is_appops_helper=(descriptor in APPOPS_HELPER_CLASSES),
            )
            if changes:
                _read_write(path, new_text)
                changed_files.add(rel)
                report.changes.extend(changes)
            else:
                report.warnings.append(
                    f"{rel}: tidak ada method test-provider / noteOp yang cocok "
                    "untuk Patch B (mungkin ROM ini memakai layout AppOps lain)"
                )

    # -- Patch C ------------------------------------------------------------
    if "C" in wanted:
        found_any = False
        for descriptor in GNSS_CLASSES:
            path = find_class_file(smali_dir, descriptor)
            if path is None:
                report.classes_missing.append(descriptor)
                continue
            found_any = True
            report.classes_found.append(descriptor)
            rel = str(path.relative_to(smali_dir))
            new_text, changes = patch_c_text(path.read_text(encoding="utf-8"), rel)
            if changes:
                _read_write(path, new_text)
                changed_files.add(rel)
                report.changes.extend(changes)
        if not found_any:
            report.warnings.append(
                "Patch C dilewati: kelas GnssLocationProvider tidak ditemukan "
                "(opsional — patch A/B tetap jalan)"
            )

    report.files_changed = sorted(changed_files)
    return report


def count_set_mock_calls(smali_dir: str | Path) -> dict[str, int]:
    """Hitung sisa panggilan setIsFromMockProvider per file .smali target."""
    smali_dir = Path(smali_dir)
    remaining: dict[str, int] = {}
    for descriptor in PATCH_A_CLASSES:
        path = find_class_file(smali_dir, descriptor)
        if path is None:
            continue
        count = sum(
            1 for line in path.read_text(encoding="utf-8").splitlines()
            if SET_MOCK_SHORT in line and "invoke-" in line
        )
        remaining[str(path.relative_to(smali_dir))] = count
    return remaining


def verify_smali_dir(smali_dir: str | Path) -> VerifyResult:
    """Verifikasi folder smali sudah ter-patch.

    OK kalau: minimal satu kelas target ditemukan DAN nol panggilan
    setIsFromMockProvider tersisa di kelas-kelas itu.
    """
    smali_dir = Path(smali_dir)
    found = []
    missing = []
    for descriptor in PATCH_A_CLASSES:
        if find_class_file(smali_dir, descriptor) is not None:
            found.append(descriptor)
        else:
            missing.append(descriptor)
    remaining = count_set_mock_calls(smali_dir)
    total = sum(remaining.values())
    warnings = []
    if not found:
        warnings.append("Tidak ada kelas target di folder ini — bukan services.jar?")
    ok = bool(found) and total == 0
    return VerifyResult(
        ok=ok,
        classes_found=found,
        classes_missing=missing,
        remaining_calls=remaining,
        total_remaining=total,
        warnings=warnings,
    )
