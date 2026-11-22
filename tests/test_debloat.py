"""Tes fitur remove bloatware / debloat — fixture ROM sintetis."""

import json

import pytest

from julia_kitchen.debloat import list_system_apps, remove_apps
from julia_kitchen.errors import KitchenError
from julia_kitchen.kitchen import final_check, mark_debloated


def build_fake_rom(tmp_path):
    """ROM sintetis: beberapa APK sistem tiruan (bukan APK beneran)."""
    rom = tmp_path / "rom"
    entries = {
        "system/app/YouTube/YouTube.apk": b"fake-youtube",
        "system/app/Chrome/Chrome.apk": b"fake-chrome",
        "system/priv-app/Settings/Settings.apk": b"fake-settings",
        "system/priv-app/SystemUI/SystemUI.apk": b"fake-systemui",
        "product/app/Maps/Maps.apk": b"fake-maps",
        "vendor/app/Calculator/Calculator.apk": b"fake-calc",
    }
    for rel, data in entries.items():
        target = rom / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return rom


def test_list_finds_all_system_apps(tmp_path):
    rom = build_fake_rom(tmp_path)
    apps = list_system_apps(rom)
    names = {a.name for a in apps}
    assert names == {"YouTube", "Chrome", "Settings", "SystemUI", "Maps", "Calculator"}
    critical = {a.name for a in apps if a.critical}
    assert critical == {"Settings", "SystemUI"}
    youtube = next(a for a in apps if a.name == "YouTube")
    assert youtube.rel_path == "system/app/YouTube/YouTube.apk"
    assert youtube.size == len(b"fake-youtube")


def test_list_from_system_dir_directly(tmp_path):
    rom = build_fake_rom(tmp_path)
    apps = list_system_apps(rom / "system")
    names = {a.name for a in apps}
    assert {"YouTube", "Chrome", "Settings", "SystemUI"} <= names


def test_remove_non_critical_removes_and_backs_up(tmp_path):
    rom = build_fake_rom(tmp_path)
    backup = tmp_path / "backup"
    report = remove_apps(rom, ["YouTube", "Chrome"], backup_dir=backup)
    assert not (rom / "system/app/YouTube/YouTube.apk").exists()
    assert not (rom / "system/app/Chrome/Chrome.apk").exists()
    # APK lain tetap ada.
    assert (rom / "system/priv-app/Settings/Settings.apk").exists()
    assert (rom / "product/app/Maps/Maps.apk").exists()
    # Backup ada + laporan JSON.
    assert (backup / "YouTube.apk").read_bytes() == b"fake-youtube"
    assert (backup / "Chrome.apk").read_bytes() == b"fake-chrome"
    report_json = json.loads((backup / "report.json").read_text())
    assert {r["name"] for r in report_json["removed"]} == {"YouTube", "Chrome"}
    assert report_json["critical_removed"] is False
    assert report.freed_bytes == len(b"fake-youtube") + len(b"fake-chrome")


def test_remove_critical_without_force_is_refused_and_nothing_changes(tmp_path):
    rom = build_fake_rom(tmp_path)
    with pytest.raises(KitchenError, match="KRITIS"):
        remove_apps(rom, ["Settings"])
    # Tidak ada file yang diubah.
    assert (rom / "system/priv-app/Settings/Settings.apk").exists()
    assert not (rom / ".julia-kitchen").exists()


def test_remove_critical_with_force_works_and_is_flagged(tmp_path):
    rom = build_fake_rom(tmp_path)
    backup = tmp_path / "backup"
    report = remove_apps(rom, ["SystemUI"], backup_dir=backup, force_critical=True)
    assert not (rom / "system/priv-app/SystemUI/SystemUI.apk").exists()
    assert report.critical_removed is True
    assert report.removed[0]["critical"] is True
    assert (backup / "SystemUI.apk").exists()


def test_dry_run_removes_nothing(tmp_path):
    rom = build_fake_rom(tmp_path)
    report = remove_apps(rom, ["YouTube"], dry_run=True)
    assert (rom / "system/app/YouTube/YouTube.apk").exists()
    assert report.dry_run is True
    assert len(report.removed) == 1


def test_remove_unknown_name_fails(tmp_path):
    rom = build_fake_rom(tmp_path)
    with pytest.raises(KitchenError, match="tidak ditemukan"):
        remove_apps(rom, ["TidakAda"])


def test_final_check_warns_after_critical_debloat(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    mark_debloated(project, ["SystemUI"], critical_removed=True)
    check = final_check(project)
    assert check.safe_to_flash is True  # hanya peringatan, bukan blokir
    assert any("DEBLOAT" in w for w in check.warnings)
    assert any("SystemUI" in w for w in check.warnings)


def test_cli_debloat_list_and_remove(tmp_path, capsys):
    from julia_kitchen.cli import main

    rom = build_fake_rom(tmp_path)
    assert main(["debloat", "list", str(rom)]) == 0
    out = capsys.readouterr().out
    assert "YouTube" in out and "Settings" in out
    backup = tmp_path / "backup"
    assert main(["debloat", "remove", str(rom), "Maps",
                 "--backup-dir", str(backup)]) == 0
    assert not (rom / "product/app/Maps/Maps.apk").exists()
    # CLI menolak hapus kritis tanpa --force-critical (exit 1).
    assert main(["debloat", "remove", str(rom), "Settings"]) == 1
    assert (rom / "system/priv-app/Settings/Settings.apk").exists()
