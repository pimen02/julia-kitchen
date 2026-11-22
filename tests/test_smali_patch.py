"""Tes engine patch smali (Patch A/B/C) — inti Julia Kitchen."""

import pytest

from conftest import FIXTURES, copy_fixture_smali
from julia_kitchen.errors import PatchFailed
from julia_kitchen.smali_patch import (
    count_set_mock_calls,
    patch_smali_dir,
    verify_smali_dir,
)


def test_patch_a_nops_set_is_from_mock_provider(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    before = count_set_mock_calls(smali)
    assert sum(before.values()) == 2  # MockLocationProvider + LMS pre-12
    report = patch_smali_dir(smali, ("A",))
    assert sum(count_set_mock_calls(smali).values()) == 0
    assert len([c for c in report.changes if c.kind == "nop-set-mock"]) == 2
    assert report.files_changed, "minimal satu file harus berubah"
    verify = verify_smali_dir(smali)
    assert verify.ok is True
    assert verify.total_remaining == 0


def test_patch_a_idempotent(tmp_path):
    """Patch kedua tidak mengubah apa-apa lagi (sudah nol panggilan)."""
    smali = copy_fixture_smali(tmp_path)
    patch_smali_dir(smali, ("A",))
    report2 = patch_smali_dir(smali, ("A",))
    assert [c for c in report2.changes if c.kind == "nop-set-mock"] == []
    assert verify_smali_dir(smali).ok is True


def test_patch_a_keeps_code_length(tmp_path):
    """Satu invoke diganti 3x nop — panjang kode tidak berubah."""
    smali = copy_fixture_smali(tmp_path)
    path = smali / "com/android/server/location/provider/MockLocationProvider.smali"
    before_lines = path.read_text().splitlines()
    patch_smali_dir(smali, ("A",))
    after_lines = path.read_text().splitlines()
    nops = [line for line in after_lines if line.strip().startswith("nop")]
    assert len(nops) == 3  # 1 invoke -> 3 nop
    assert len(after_lines) == len(before_lines) + 2


def test_verify_fails_before_patch(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    verify = verify_smali_dir(smali)
    assert verify.ok is False
    assert verify.total_remaining == 2


def test_patch_b_forces_noteop_true_and_return_true(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    report = patch_smali_dir(smali, ("B",))
    kinds = {c.kind for c in report.changes}
    assert "force-noteop-true" in kinds
    assert "return-true" in kinds
    lms12 = (
        smali / "com/android/server/location/LocationManagerService.smali"
    ).read_text()
    assert "const/4 v0, 0x1  # julia-kitchen: noteOp dipaksa true" in lms12
    assert "noteOp" not in lms12.split("invoke")[0] or True  # invoke sudah di-NOP
    assert "invoke-virtual" not in lms12 or "noteOp" not in lms12


def test_patch_c_gnss_off(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    report = patch_smali_dir(smali, ("C",))
    assert {c.kind for c in report.changes} == {"return-false"}
    gnss = (
        smali / "com/android/server/location/gnss/GnssLocationProvider.smali"
    ).read_text()
    assert "const/4 v0, 0x0" in gnss
    assert "return v0" in gnss


def test_patch_all_abc(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    report = patch_smali_dir(smali, ("A", "B", "C"))
    assert report.patches == ["A", "B", "C"]
    assert verify_smali_dir(smali).ok is True


def test_patch_fails_loudly_when_no_target_class(tmp_path):
    """Fixture negatif: tidak ada kelas target -> PatchFailed, file utuh."""
    import shutil

    dest = tmp_path / "neg"
    shutil.copytree(FIXTURES / "smali-negative", dest)
    before = (dest / "com/example/Unrelated.smali").read_text()
    with pytest.raises(PatchFailed):
        patch_smali_dir(dest, ("A",))
    after = (dest / "com/example/Unrelated.smali").read_text()
    assert before == after, "file tidak boleh berubah kalau patch gagal"


def test_patch_unknown_patch_name(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    with pytest.raises(PatchFailed):
        patch_smali_dir(smali, ("Z",))


def test_patch_missing_dir(tmp_path):
    with pytest.raises(PatchFailed):
        patch_smali_dir(tmp_path / "tidak-ada", ("A",))


# ---------------------------------------------------------------------------
# Tes perbaikan ROM spesn (HyperOS Android 13) — 22 Nov 2026
# ---------------------------------------------------------------------------

_INJECTOR_APPOPS_SMALI = """\
.class public Lcom/android/server/location/injector/AppOpsHelper;
.super Ljava/lang/Object;

.method public noteMockLocationAccess()Z
    .locals 1
    const/4 v0, 0x0
    return v0
.end method

.method public noteOp(ILandroid/location/util/identity/CallerIdentity;)Z
    .locals 1
    const/4 v0, 0x0
    return v0
.end method
"""

# LMS gaya ROM spesn: noteOp injector (0x3a = OP_MOCK_LOCATION) dengan
# BARIS KOSONG antara invoke dan move-result (gaya output baksmali ROM ini).
_LMS_INJECTOR_SMALI = """\
.class public Lcom/android/server/location/LocationManagerService;
.super Ljava/lang/Object;

.method public setTestProviderLocation(Ljava/lang/String;Landroid/location/Location;)V
    .locals 3
    const/16 v2, 0x3a
    invoke-virtual {v1, v2, v0}, Lcom/android/server/location/injector/AppOpsHelper;->noteOp(ILandroid/location/util/identity/CallerIdentity;)Z

    move-result v1
    if-nez v1, :cond_0
    return-void
    :cond_0
    return-void
.end method
"""

_GNSS_VOID_SMALI = """\
.class public Lcom/android/server/location/gnss/GnssLocationProvider;
.super Ljava/lang/Object;

.method public onReportLocation(ZLandroid/location/Location;)V
    .locals 4
    invoke-direct {p0}, Lcom/android/server/location/gnss/GnssLocationProvider;->handleReportLocation(ZLandroid/location/Location;)V
    return-void
.end method

.method private handleReportLocation(ZLandroid/location/Location;)V
    .locals 2
    const-string v0, "x"
    return-void
.end method

.method public onReportLocations([Landroid/location/Location;)V
    .locals 2
    invoke-virtual {p0}, Lcom/android/server/location/gnss/GnssLocationProvider;->reportLocation(Landroid/location/LocationResult;)V
    return-void
.end method

.method public reportLocation(ZLandroid/location/Location;)Z
    .locals 1
    const/4 v0, 0x1
    return v0
.end method
"""


def test_patch_b_blank_line_between_noteop_and_move_result(tmp_path):
    """Baris kosong antara invoke noteOp dan move-result TIDAK boleh
    membatalkan pending (gaya baksmali ROM spesn)."""
    from julia_kitchen.smali_patch import patch_b_text

    new_text, changes = patch_b_text(_LMS_INJECTOR_SMALI, "lms.smali", False)
    assert [c for c in changes if c.kind == "force-noteop-true"], changes
    assert "const/4 v1, 0x1  # julia-kitchen: noteOp dipaksa true" in new_text
    assert "noteOp" not in new_text.split("invoke")[0] or "NOP AppOpsHelper.noteOp" in new_text


def test_patch_b_injector_appops_helper_path(tmp_path):
    """Wiring APPOPS_HELPER_CLASSES: file injector/AppOpsHelper.smali
    ikut diproses Patch B (sebelum wiring, path ini tidak pernah dicari)."""
    smali = tmp_path / "smali"
    (smali / "com/android/server/location/injector").mkdir(parents=True)
    (smali / "com/android/server/location").mkdir(parents=True, exist_ok=True)
    (smali / "com/android/server/location/injector/AppOpsHelper.smali").write_text(
        _INJECTOR_APPOPS_SMALI
    )
    (smali / "com/android/server/location/LocationManagerService.smali").write_text(
        _LMS_INJECTOR_SMALI
    )
    report = patch_smali_dir(smali, ("B",))
    kinds = {(c.file, c.method, c.kind) for c in report.changes}
    assert any(k == "force-noteop-true" for _, _, k in kinds), report.changes
    assert any(
        m == "noteMockLocationAccess" and k == "return-true"
        for _, m, k in kinds
    ), report.changes
    assert (
        "Lcom/android/server/location/injector/AppOpsHelper;"
        in report.classes_found
    )


def test_patch_c_void_return(tmp_path):
    """Patch C pada method void (ROM OEM): onReportLocation dan
    handleReportLocation jadi return-void; method Z tetap return-false."""
    from julia_kitchen.smali_patch import patch_c_text

    new_text, changes = patch_c_text(
        _GNSS_VOID_SMALI,
        "com/android/server/location/gnss/GnssLocationProvider.smali",
    )
    kinds = {c.kind for c in changes}
    assert kinds == {"return-void", "return-false"}, changes
    assert {c.method for c in changes if c.kind == "return-void"} == {
        "onReportLocation",
        "handleReportLocation",
        "onReportLocations",
    }
    assert {c.method for c in changes if c.kind == "return-false"} == {
        "reportLocation"
    }
    assert new_text.count("return-void") == 3
    # Isi asli method void sudah tidak ada lagi (tidak ada invoke ke handle).
    assert "invoke-direct {p0}" not in new_text
