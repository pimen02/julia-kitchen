"""Tes Magisk opsional (ROOT) — terpisah total dari alur utama no-root.

Semua tes pakai file tiruan di tmp_path: boot.img klasik palsu,
stub magiskboot, dan APK ZIP palsu. Tidak ada yang menyentuh ROM
nyata, HP, atau tool eksternal beneran.
"""

import inspect
import os
import stat
import struct
import zipfile
from pathlib import Path

import pytest

from julia_kitchen import magisk as magisk_mod
from julia_kitchen.cli import main as cli_main
from julia_kitchen.errors import KitchenError, ToolMissing
from julia_kitchen.flash import build_flash_plan
from julia_kitchen.kitchen import (
    load_manifest,
    mark_magisk_patched,
    run_pipeline,
)
from julia_kitchen.magisk import (
    check_magisk,
    patch_with_magiskboot,
    verify_magisk_patched,
)


def make_boot_img(path, kernel=b"K" * 64, ramdisk=b"R" * 128,
                  header_version=0, page_size=2048):
    """Tulis boot.img klasik palsu yang valid (ANDROID! v0-v2)."""
    path = Path(path)
    header = struct.pack(
        "<8s10I16s512s32s",
        b"ANDROID!",
        len(kernel), 0x10008000,
        len(ramdisk), 0x11000000,
        0, 0, 0,
        page_size, header_version, 0,
        b"test-boot", b"", b"\x00" * 32,
    )
    assert len(header) == 608
    data = bytearray(header)
    data += b"\x00" * (page_size - len(data))
    data += kernel
    data += b"\x00" * ((-len(kernel)) % page_size)
    data += ramdisk
    data += b"\x00" * ((-len(ramdisk)) % page_size)
    path.write_bytes(bytes(data))
    return path


def make_magisk_apk(path):
    """APK palsu: ZIP valid berisi AndroidManifest.xml."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"<?xml fake manifest ?>")
        zf.writestr("classes.dex", b"dex palsu")
    return Path(path)


def make_stub_magiskboot(bin_dir, exit_code=0):
    """Stub magiskboot: `unpack <img>` membuat file tiruan, lalu exit."""
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / "magiskboot"
    stub.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"unpack\" ]; then\n"
        "  echo \"stub kernel\" > kernel\n"
        "  echo \"stub ramdisk\" > ramdisk.cpio\n"
        "  echo \"stub second\" > second\n"
        "fi\n"
        f"exit {exit_code}\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return stub


@pytest.fixture()
def stock_and_patched(tmp_path):
    stock = make_boot_img(tmp_path / "boot.img")
    # Hasil patch Magisk: kernel sama, ramdisk berubah (lebih besar).
    patched = make_boot_img(
        tmp_path / "magisk_patched.img",
        kernel=b"K" * 64,
        ramdisk=b"R" * 128 + b"MAGISK-INIT" * 20,
    )
    return stock, patched


# --- Jalur A: verifikasi magisk_patched.img -------------------------------

def test_verify_valid_patched(stock_and_patched):
    stock, patched = stock_and_patched
    result = verify_magisk_patched(stock, patched)
    assert result["valid"] is True
    assert result["reason"] == ""
    by_name = {c["name"]: c["ok"] for c in result["checks"]}
    assert by_name == {
        "header-valid": True,
        "beda-dari-stok": True,
        "kernel-tidak-berubah": True,
        "ramdisk-berubah": True,
        "page-size-sama": True,
        "ukuran-masuk-akal": True,
    }


def test_verify_identical_file_rejected(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    copy = tmp_path / "salinan.img"
    copy.write_bytes(stock.read_bytes())
    result = verify_magisk_patched(stock, copy)
    assert result["valid"] is False
    assert "SAMA PERSIS" in result["reason"]


def test_verify_garbage_rejected(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    garbage = tmp_path / "bukan-boot.img"
    garbage.write_bytes(b"ini bukan boot image sama sekali" * 10)
    with pytest.raises(KitchenError, match="Bukan boot.img"):
        verify_magisk_patched(stock, garbage)


def test_verify_kernel_changed_rejected(stock_and_patched):
    stock, _ = stock_and_patched
    bad = make_boot_img(
        stock.parent / "kernel-ubah.img",
        kernel=b"X" * 64,  # kernel berubah -> mencurigakan
        ramdisk=b"R" * 128 + b"MAGISK-INIT" * 20,
    )
    result = verify_magisk_patched(stock, bad)
    assert result["valid"] is False
    by_name = {c["name"]: c["ok"] for c in result["checks"]}
    assert by_name["kernel-tidak-berubah"] is False


def test_verify_ramdisk_unchanged_rejected(stock_and_patched):
    stock, _ = stock_and_patched
    # Ramdisk sama persis, hanya nama file beda -> bukan hasil patch.
    same_ramdisk = make_boot_img(
        stock.parent / "ramdisk-sama.img",
        kernel=b"K" * 64,
        ramdisk=b"R" * 128,
    )
    # Bedakan file dengan byte tambahan di akhir (di luar payload).
    data = bytearray(same_ramdisk.read_bytes()) + b"\x00" * 2048
    same_ramdisk.write_bytes(bytes(data))
    result = verify_magisk_patched(stock, same_ramdisk)
    assert result["valid"] is False
    by_name = {c["name"]: c["ok"] for c in result["checks"]}
    assert by_name["ramdisk-berubah"] is False


def test_verify_truncated_payload_rejected(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    truncated = tmp_path / "terpotong.img"
    truncated.write_bytes(stock.read_bytes()[:2500])  # payload terpotong
    with pytest.raises(KitchenError, match="terpotong"):
        verify_magisk_patched(stock, truncated)


def test_verify_header_v3_rejected(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    v3 = make_boot_img(tmp_path / "v3.img", header_version=3)
    with pytest.raises(KitchenError, match="v3"):
        verify_magisk_patched(stock, v3)


def test_verify_missing_file_rejected(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    with pytest.raises(KitchenError, match="tidak ditemukan"):
        verify_magisk_patched(stock, tmp_path / "tidak-ada.img")


# --- Manifest: hanya jalur eksplisit yang mencatat Magisk ---------------

def test_mark_magisk_patched_manifest(tmp_path, stock_and_patched):
    stock, patched = stock_and_patched
    project = tmp_path / "project"
    result = verify_magisk_patched(stock, patched)
    manifest = mark_magisk_patched(project, stock, patched, result)
    assert manifest.magisk_patched["verified"] is True
    assert manifest.magisk_patched["patched_boot"] == str(patched)
    reloaded = load_manifest(project)
    assert reloaded.magisk_patched["verified"] is True
    assert reloaded.magisk_patched["stock_boot"] == str(stock)


def test_pipeline_never_touches_magisk():
    """Penjaga: alur utama (pipeline + final check) tidak menyebut Magisk."""
    for func in (run_pipeline,):
        assert "magisk" not in inspect.getsource(func).lower()
    import julia_kitchen.kitchen as kitchen_mod

    assert "magisk" not in inspect.getsource(kitchen_mod.final_check).lower()
    assert "magisk" not in inspect.getsource(kitchen_mod.run_pipeline).lower()


# --- Flash plan: Magisk hanya sebagai langkah opsional terpisah -----------

def test_flash_plan_without_magisk_has_no_root_command():
    plan = build_flash_plan({"vbmeta": "vbmeta.img", "boot": "boot.img"},
                            boot_patched=True, vbmeta_patched=True)
    assert all("Magisk" not in c for c in plan.commands)
    assert all("Magisk" not in w for w in plan.warnings)
    assert plan.safe_to_flash is True


def test_flash_plan_with_magisk_boot(stock_and_patched):
    _, patched = stock_and_patched
    plan = build_flash_plan(
        {"vbmeta": "vbmeta.img", "boot": "boot.img"},
        boot_patched=True, vbmeta_patched=True,
        magisk_boot=str(patched),
    )
    boot_cmds = [c for c in plan.commands if "flash boot" in c]
    assert len(boot_cmds) == 1
    assert str(patched) in boot_cmds[0]
    assert "Magisk (ROOT)" in boot_cmds[0]
    assert any("ROOT" in w for w in plan.warnings)
    assert any("Magisk" in item for item in plan.checklist)


# --- Jalur B: magiskboot ---------------------------------------------------

def test_check_magisk_reports_missing_tool(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))  # PATH kosong dari tool
    result = check_magisk()
    assert result["magiskboot_installed"] is False
    assert "ROOT" in result["warning"]


def test_patch_with_magiskboot_missing_tool(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    apk = make_magisk_apk(tmp_path / "Magisk.apk")
    monkeypatch_path = tmp_path / "empty-bin"
    monkeypatch_path.mkdir()
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(monkeypatch_path)
    try:
        with pytest.raises(ToolMissing, match="magiskboot"):
            patch_with_magiskboot(stock, apk, tmp_path / "work")
    finally:
        os.environ["PATH"] = old_path


def test_patch_with_magiskboot_stub_partial(tmp_path, stock_and_patched,
                                           monkeypatch):
    stock, _ = stock_and_patched
    apk = make_magisk_apk(tmp_path / "Magisk.apk")
    bin_dir = tmp_path / "bin"
    make_stub_magiskboot(bin_dir)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    result = patch_with_magiskboot(stock, apk, tmp_path / "work")
    assert result["patched"] is False
    assert result["status"] == "partial"
    assert "kernel" in result["unpacked_files"]
    assert "ramdisk.cpio" in result["unpacked_files"]
    assert "aplikasi Magisk" in result["still_needed"]


def test_patch_with_magiskboot_stub_failure(tmp_path, stock_and_patched,
                                           monkeypatch):
    stock, _ = stock_and_patched
    apk = make_magisk_apk(tmp_path / "Magisk.apk")
    bin_dir = tmp_path / "bin"
    make_stub_magiskboot(bin_dir, exit_code=1)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    with pytest.raises(KitchenError, match="magiskboot unpack gagal"):
        patch_with_magiskboot(stock, apk, tmp_path / "work")


def test_patch_with_bad_apk_rejected(tmp_path, stock_and_patched, monkeypatch):
    stock, _ = stock_and_patched
    bad_apk = tmp_path / "bukan-apk.apk"
    bad_apk.write_bytes(b"bukan zip sama sekali")
    bin_dir = tmp_path / "bin"
    make_stub_magiskboot(bin_dir)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    with pytest.raises(KitchenError, match="bukan file ZIP valid"):
        patch_with_magiskboot(stock, bad_apk, tmp_path / "work")


# --- CLI -------------------------------------------------------------------

def test_cli_magisk_check_ok():
    assert cli_main(["magisk", "check"]) == 0


def test_cli_use_patched_requires_confirmation(stock_and_patched, capsys):
    stock, patched = stock_and_patched
    code = cli_main(["magisk", "use-patched", str(stock), str(patched)])
    assert code == 1
    assert "root" in capsys.readouterr().err.lower()


def test_cli_use_patched_with_confirmation_and_project(
        tmp_path, stock_and_patched):
    stock, patched = stock_and_patched
    project = tmp_path / "project"
    code = cli_main([
        "magisk", "use-patched", str(stock), str(patched),
        "--project", str(project), "--i-understand-root-risk",
    ])
    assert code == 0
    assert load_manifest(project).magisk_patched["verified"] is True


def test_cli_use_patched_invalid_file(tmp_path, stock_and_patched):
    stock, _ = stock_and_patched
    code = cli_main([
        "magisk", "use-patched", str(stock), str(stock),
        "--i-understand-root-risk",
    ])
    assert code == 1


def test_cli_patch_requires_magiskboot(tmp_path, stock_and_patched, monkeypatch):
    stock, _ = stock_and_patched
    apk = make_magisk_apk(tmp_path / "Magisk.apk")
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))
    code = cli_main([
        "magisk", "patch", str(stock), "--apk", str(apk),
        "--i-understand-root-risk",
    ])
    assert code == 3  # ToolMissing


def test_cli_flash_plan_magisk_flag(tmp_path, stock_and_patched, capsys):
    _, patched = stock_and_patched
    code = cli_main([
        "flash-plan", "--partition", "boot=boot.img",
        "--magisk-boot", str(patched),
    ])
    out = capsys.readouterr().out
    assert str(patched) in out
    assert "Magisk (ROOT)" in out


# --- GUI (hanya kalau ada DISPLAY; kalau tidak, skip) ----------------------

def test_gui_magisk_handlers_exist():
    import os

    if not os.environ.get("DISPLAY"):
        pytest.skip("Tidak ada DISPLAY — smoke test GUI dilewati")
    import tkinter as tk

    from julia_kitchen.gui import KitchenApp

    app = KitchenApp()
    try:
        assert hasattr(app, "_on_magisk_verify")
        assert hasattr(app, "_on_magisk_patch")
        assert hasattr(app, "_on_magisk_info")
        assert hasattr(app, "magisk_patched")
        assert hasattr(app, "flash_magisk")
        tabs = [app.notebook.tab(i, "text") for i in range(app.notebook.index("end"))]
        assert "Boot & VBMeta" in tabs
        assert "Flash" in tabs
    finally:
        app.destroy()
