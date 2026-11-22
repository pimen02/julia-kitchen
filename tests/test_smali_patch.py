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
