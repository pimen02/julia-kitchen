"""Tes konversi filesystem Julia Kitchen — BENAR-BENAR menjalankan tool.

Tool asli (make_ext4fs / mkfs.erofs / mkfs.f2fs / sload.f2fs /
fsck.erofs) tidak ada di VM ini, jadi tes memakai tool PALSU: script
Python yang ditaruh di PATH sementara, mencatat argumen yang diterima,
lalu membuat file output tiruan. Itu membuktikan runner memanggil tool
yang benar dengan argumen yang benar untuk tiap arah konversi.

Satu jalur diuji dengan tool ASLI: ekstraksi image ext4 memakai
``debugfs`` beneran (ada di VM) terhadap image ext4 asli dari
``mkfs.ext4`` — jadi ekstraksi ext4 bukan sekadar stub.

Tidak ada tes yang menyentuh file di luar tmp_path, ROM nyata, atau HP.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path

import pytest

from julia_kitchen import images
from julia_kitchen.cli import main as cli_main
from julia_kitchen.errors import KitchenError, ToolMissing
from julia_kitchen.rom import detect_file_type

# Satu stub untuk semua nama tool palsu. Perilakunya dipilih dari nama
# file-nya sendiri (argv[0]) + variabel lingkungan tes:
#   FAKE_LOG            : file tempat semua pemanggilan dicatat
#   FAKE_OUT            : path output yang harus dibuat (mode build)
#   FAKE_FAIL_TOOL      : nama tool yang harus gagal (exit 1)
#   FAKE_EMPTY_TOOL     : nama tool yang sukses tapi tidak membuat output
#   FAKE_EXTRACT_FILES  : daftar file (dipisah koma) yang dibuat saat ekstrak
STUB = '''#!/usr/bin/env python3
import os
import sys
from pathlib import Path

name = Path(sys.argv[0]).name
log = Path(os.environ["FAKE_LOG"])
with log.open("a") as fh:
    fh.write(" ".join(sys.argv) + "\\n")

fail_tool = os.environ.get("FAKE_FAIL_TOOL", "")
if fail_tool and name == fail_tool:
    print("fake tool error: boom", file=sys.stderr)
    sys.exit(1)

empty_tool = os.environ.get("FAKE_EMPTY_TOOL", "")
if empty_tool and name == empty_tool:
    sys.exit(0)

if name == "debugfs":
    # argv: debugfs -R "rdump / DEST" IMAGE
    req = sys.argv[2]
    dest = req.split("rdump / ", 1)[1].strip()
    d = Path(dest)
    d.mkdir(parents=True, exist_ok=True)
    for fname in os.environ.get("FAKE_EXTRACT_FILES", "a.txt").split(","):
        p = d / fname
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("isi-" + fname)
    sys.exit(0)

if name == "fsck.erofs":
    dest = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--extract="))
    d = Path(dest)
    d.mkdir(parents=True, exist_ok=True)
    for fname in os.environ.get("FAKE_EXTRACT_FILES", "a.txt").split(","):
        p = d / fname
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("isi-" + fname)
    sys.exit(0)

out = os.environ.get("FAKE_OUT", "")
if out:
    Path(out).write_bytes(b"fake-image-data")
# Bukti isi sumber: kalau argumen terakhir adalah folder, catat daftar
# file di dalamnya (dipakai tes ekstraksi asli untuk membuktikan folder
# hasil ekstrak berisi file yang benar).
src_dir = sys.argv[-1]
if os.path.isdir(src_dir):
    with log.open("a") as fh:
        for root, _dirs, files in os.walk(src_dir):
            for f in files:
                fh.write("SRCDIR:" + os.path.relpath(os.path.join(root, f), src_dir) + "\\n")
sys.exit(0)
'''


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    """Folder PATH berisi semua tool palsu + env FAKE_LOG/FAKE_OUT."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("make_ext4fs", "mkfs.erofs", "mkfs.f2fs", "sload.f2fs",
                 "debugfs", "fsck.erofs"):
        script = bin_dir / tool
        script.write_text(STUB)
        script.chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_OUT", "")
    monkeypatch.setenv("FAKE_FAIL_TOOL", "")
    monkeypatch.setenv("FAKE_EMPTY_TOOL", "")
    monkeypatch.setenv("FAKE_EXTRACT_FILES", "a.txt")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + "/usr/bin:/bin")
    return {"bin": bin_dir, "log": log}


def _calls(log: Path) -> list[str]:
    return [line for line in log.read_text().splitlines() if line.strip()]


def _cmd_calls(log: Path) -> list[str]:
    """Hanya baris perintah (bukan baris bukti SRCDIR: dari stub)."""
    return [c for c in _calls(log) if not c.startswith("SRCDIR:")]


def _source_dir(tmp_path: Path, name: str = "src") -> Path:
    src = tmp_path / name
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("hello")
    (src / "sub" / "b.txt").write_text("world")
    return src


def _fake_image(tmp_path: Path, name: str, kind: str) -> Path:
    """Image tiruan dengan magic bytes filesystem yang benar."""
    path = tmp_path / name
    data = bytearray(4096)
    if kind == "ext4":
        data[1080:1082] = bytes.fromhex("53ef")
    elif kind == "erofs":
        data[1024:1028] = bytes.fromhex("e0f5e1e2")
    elif kind == "f2fs":
        data[1024:1028] = bytes.fromhex("1020f5f2")
    path.write_bytes(bytes(data))
    return path


# --- arah konversi dari folder -------------------------------------------

def test_convert_dir_to_ext4_runs_make_ext4fs(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    report = images.convert_image(src, "auto", "ext4", out)
    assert report["from_fs"] == "dir"
    assert report["to_fs"] == "ext4"
    assert report["tools"] == ["make_ext4fs"]
    assert report["out_size"] == len(b"fake-image-data")
    assert report["duration_s"] >= 0
    assert out.is_file()
    calls = _cmd_calls(fake_bin["log"])
    assert len(calls) == 1
    # argv[0] adalah path absolut hasil require_tool — cek nama tool + argumennya.
    assert "make_ext4fs -s -l 0 -a system" in calls[0]
    assert str(out) in calls[0] and str(src) in calls[0]
    assert calls[0].split()[-2] == str(out) and calls[0].split()[-1] == str(src)


def test_convert_dir_to_erofs_runs_mkfs_erofs(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    report = images.convert_image(src, "auto", "erofs", out)
    assert report["to_fs"] == "erofs"
    assert report["tools"] == ["mkfs.erofs"]
    calls = _cmd_calls(fake_bin["log"])
    assert len(calls) == 1
    assert "mkfs.erofs -zlz4" in calls[0]
    assert calls[0].split()[-2] == str(out) and calls[0].split()[-1] == str(src)
    assert str(out) in calls[0] and str(src) in calls[0]


def test_convert_dir_to_f2fs_runs_mkfs_then_sload(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    report = images.convert_image(src, "auto", "f2fs", out)
    assert report["to_fs"] == "f2fs"
    assert report["tools"] == ["mkfs.f2fs", "sload.f2fs"]
    calls = _cmd_calls(fake_bin["log"])
    assert len(calls) == 2, calls
    assert Path(calls[0].split()[0]).name == "mkfs.f2fs"
    assert " -O extra_attr " in calls[0]
    assert str(out) in calls[0]
    # sload memuat isi folder ke image — mkfs.f2fs saja hanya membuat image kosong.
    assert Path(calls[1].split()[0]).name == "sload.f2fs"
    assert str(src) in calls[1] and "-t /" in calls[1] and str(out) in calls[1]


def test_convert_explicit_from_dir(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    report = images.convert_image(src, "dir", "erofs", out)
    assert report["from_fs"] == "dir"
    assert "mkfs.erofs" in _calls(fake_bin["log"])[0]


# --- konversi dari file image (ekstraksi dulu, lalu build) ----------------

def test_convert_ext4_image_extracts_with_debugfs(tmp_path, fake_bin, monkeypatch):
    img = _fake_image(tmp_path, "system.img", "ext4")
    out = tmp_path / "system.erofs"
    monkeypatch.setenv("FAKE_OUT", str(out))
    monkeypatch.setenv("FAKE_EXTRACT_FILES", "a.txt,sub/b.txt")
    report = images.convert_image(img, "auto", "erofs", out)
    assert report["from_fs"] == "ext4"
    assert report["tools"] == ["debugfs", "mkfs.erofs"]
    assert report["extraction"]["tool"] == "debugfs"
    calls = _cmd_calls(fake_bin["log"])
    assert len(calls) == 2
    assert "debugfs -R" in calls[0] and "rdump / " in calls[0]
    assert str(img) in calls[0]
    # build memakai folder hasil ekstrak (berisi file dari image), bukan image-nya.
    assert Path(calls[1].split()[0]).name == "mkfs.erofs"
    assert str(img) not in calls[1]
    assert out.is_file()


def test_convert_erofs_image_extracts_with_fsck(tmp_path, fake_bin, monkeypatch):
    img = _fake_image(tmp_path, "system.img", "erofs")
    out = tmp_path / "system.img.ext4"
    monkeypatch.setenv("FAKE_OUT", str(out))
    report = images.convert_image(img, "auto", "ext4", out)
    assert report["from_fs"] == "erofs"
    assert report["tools"] == ["fsck.erofs", "make_ext4fs"]
    calls = _cmd_calls(fake_bin["log"])
    assert "--extract=" in calls[0] and "--force" in calls[0]
    assert str(img) in calls[0]
    assert Path(calls[1].split()[0]).name == "make_ext4fs"


def test_convert_f2fs_image_fails_clearly_no_mount(tmp_path, fake_bin):
    img = _fake_image(tmp_path, "system.img", "f2fs")
    out = tmp_path / "out.img"
    with pytest.raises(KitchenError, match="mount"):
        images.convert_image(img, "auto", "ext4", out)
    assert not out.exists()
    assert _calls(fake_bin["log"]) == []


def test_detect_f2fs_magic(tmp_path):
    assert detect_file_type(_fake_image(tmp_path, "a.img", "f2fs")) == "f2fs"
    assert detect_file_type(_fake_image(tmp_path, "b.img", "ext4")) == "ext4"
    assert detect_file_type(_fake_image(tmp_path, "c.img", "erofs")) == "erofs"


# --- jalur gagal: semua harus gagal dengan pesan jelas --------------------

def test_convert_missing_tool_fails_with_install_hint(tmp_path, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    # PATH tanpa tool apa pun (bahkan tanpa /usr/bin) — tool pasti tidak ada.
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ToolMissing) as excinfo:
        images.convert_image(src, "auto", "ext4", out)
    assert "make_ext4fs" in str(excinfo.value)
    assert "Windows" in excinfo.value.hint and "Linux" in excinfo.value.hint
    assert not out.exists()


def test_convert_missing_tool_erofs_names_tool(tmp_path, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ToolMissing, match="mkfs.erofs"):
        images.convert_image(src, "auto", "erofs", out)


def test_convert_tool_failure_reports_exit_code(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_FAIL_TOOL", "make_ext4fs")
    with pytest.raises(KitchenError, match="exit 1"):
        images.convert_image(src, "auto", "ext4", out)
    assert not out.exists()


def test_convert_empty_result_fails(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_EMPTY_TOOL", "mkfs.erofs")
    with pytest.raises(KitchenError, match="tidak ada atau kosong"):
        images.convert_image(src, "auto", "erofs", out)


def test_convert_same_fs_fails(tmp_path, fake_bin):
    img = _fake_image(tmp_path, "system.img", "ext4")
    with pytest.raises(KitchenError, match="sudah filesystem ext4"):
        images.convert_image(img, "auto", "ext4", tmp_path / "out.img")


def test_convert_unknown_target_fails(tmp_path):
    src = _source_dir(tmp_path)
    with pytest.raises(KitchenError, match="tidak didukung"):
        images.convert_image(src, "auto", "ntfs", tmp_path / "out.img")


def test_convert_unknown_source_fails(tmp_path, fake_bin):
    blob = tmp_path / "random.bin"
    blob.write_bytes(b"\x00" * 4096)
    with pytest.raises(KitchenError, match="Tidak bisa mendeteksi"):
        images.convert_image(blob, "auto", "ext4", tmp_path / "out.img")
    assert _calls(fake_bin["log"]) == []


def test_convert_missing_source_fails(tmp_path):
    with pytest.raises(KitchenError, match="tidak ditemukan"):
        images.convert_image(tmp_path / "tidak-ada.img", "auto", "ext4",
                             tmp_path / "out.img")


def test_convert_dir_with_explicit_image_from_fails(tmp_path, fake_bin):
    src = _source_dir(tmp_path)
    with pytest.raises(KitchenError, match="adalah folder"):
        images.convert_image(src, "ext4", "erofs", tmp_path / "out.img")


# --- dry-run: rencana saja, tidak ada yang dijalankan ---------------------

def test_convert_plan_lists_all_commands_no_run(tmp_path, fake_bin):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    plan = images.convert_plan(src, "auto", "f2fs", out)
    assert len(plan) == 2
    assert plan[0][0] == "mkfs.f2fs"
    assert plan[1][0] == "sload.f2fs"
    assert not out.exists()
    assert _calls(fake_bin["log"]) == []


def test_convert_plan_image_source_includes_extraction(tmp_path):
    img = _fake_image(tmp_path, "system.img", "ext4")
    plan = images.convert_plan(img, "auto", "erofs", tmp_path / "out.img")
    assert plan[0][0] == "debugfs"
    assert plan[1][0] == "mkfs.erofs"


def test_convert_plan_f2fs_source_fails_clearly(tmp_path):
    img = _fake_image(tmp_path, "system.img", "f2fs")
    with pytest.raises(KitchenError, match="mount"):
        images.convert_plan(img, "auto", "ext4", tmp_path / "out.img")


# --- CLI ------------------------------------------------------------------

def test_cli_convert_runs_and_reports(tmp_path, fake_bin, monkeypatch, capsys):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    monkeypatch.chdir(tmp_path)
    rc = cli_main(["image", "convert", str(src), "--to", "erofs",
                   "--out", str(out)])
    assert rc == 0
    printed = capsys.readouterr().out
    data = json.loads(printed)
    assert data["to_fs"] == "erofs" and data["out_size"] > 0
    assert out.is_file()


def test_cli_convert_dry_run_prints_only(tmp_path, fake_bin, monkeypatch, capsys):
    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.chdir(tmp_path)
    rc = cli_main(["image", "convert", str(src), "--to", "f2fs",
                   "--out", str(out), "--dry-run"])
    assert rc == 0
    printed = capsys.readouterr().out
    assert "mkfs.f2fs" in printed and "sload.f2fs" in printed
    assert not out.exists()
    assert _calls(fake_bin["log"]) == []


def test_cli_convert_missing_tool_exit_3(tmp_path, monkeypatch, capsys):
    src = _source_dir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    rc = cli_main(["image", "convert", str(src), "--to", "ext4",
                   "--out", str(tmp_path / "out.img")])
    assert rc == 3
    err = capsys.readouterr().err
    assert "make_ext4fs" in err


# --- tool asli: ekstraksi ext4 dengan debugfs beneran ---------------------

@pytest.mark.skipif(not shutil.which("debugfs") or not shutil.which("mkfs.ext4"),
                    reason="butuh debugfs + mkfs.ext4 asli")
def test_extract_real_ext4_image_with_real_debugfs(tmp_path, fake_bin, monkeypatch):
    src = _source_dir(tmp_path)
    real_img = tmp_path / "real.img"
    subprocess.run(["/usr/sbin/mkfs.ext4", "-q", "-d", str(src), str(real_img), "16M"],
                   check=True)
    assert detect_file_type(real_img) == "ext4"
    out = tmp_path / "real.erofs"
    monkeypatch.setenv("FAKE_OUT", str(out))
    # PATH: /usr/sbin DULU supaya debugfs ASLI yang dipakai (bukan stub
    # debugfs palsu di bin_dir); bin_dir palsu SEBELUM /usr/bin supaya
    # stub mkfs.erofs menang atas mkfs.erofs ASLI (erofs-utils kini
    # terpasang di VM ini — dulu tidak ada).
    monkeypatch.setenv(
        "PATH", "/usr/sbin" + os.pathsep + str(fake_bin["bin"]) + os.pathsep + "/usr/bin:/bin")
    report = images.convert_image(real_img, "auto", "erofs", out)
    assert report["tools"] == ["debugfs", "mkfs.erofs"]
    calls = _calls(fake_bin["log"])
    # Hanya mkfs.erofs palsu yang tercatat di log; debugfs asli tidak pakai log.
    build_calls = _cmd_calls(fake_bin["log"])
    assert len(build_calls) == 1 and Path(build_calls[0].split()[0]).name == "mkfs.erofs"
    # Bukti ekstraksi asli bekerja: folder sumber yang diterima mkfs.erofs
    # palsu berisi file asli dari image ext4 (a.txt + sub/b.txt).
    # (Folder sementaranya sudah dihapus convert_image sesudah selesai,
    # jadi buktinya dibaca dari daftar SRCDIR: yang dicatat stub.)
    srcdir_lines = sorted(c for c in calls if c.startswith("SRCDIR:"))
    assert srcdir_lines == ["SRCDIR:a.txt", "SRCDIR:sub/b.txt"], calls
    assert out.is_file()


# --- GUI: tombol convert memanggil fungsi yang sama ------------------------

@pytest.mark.skipif(os.environ.get("DISPLAY") is None,
                    reason="butuh DISPLAY (jalan di bawah xvfb-run)")
def test_gui_convert_button_runs_same_function(tmp_path, fake_bin, monkeypatch):
    import tkinter as tk

    from julia_kitchen.gui import KitchenApp

    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    monkeypatch.setenv("FAKE_OUT", str(out))
    app = KitchenApp()
    try:
        app.img_path.set(str(src))
        app.img_out.set(str(out))
        app.img_to_fs.set("erofs")
        app.img_dry_run.set(False)
        app._on_convert_image()
        deadline = time.time() + 10
        while time.time() < deadline:
            app.update()
            if "Convert filesystem" in app.log_text.get("1.0", tk.END):
                break
            time.sleep(0.05)
        log = app.log_text.get("1.0", tk.END)
        assert "[OK] Convert filesystem ke erofs" in log, log
        assert out.is_file()
        cmd = _cmd_calls(fake_bin["log"])[0]
        assert Path(cmd.split()[0]).name == "mkfs.erofs"
    finally:
        app.destroy()


@pytest.mark.skipif(os.environ.get("DISPLAY") is None,
                    reason="butuh DISPLAY (jalan di bawah xvfb-run)")
def test_gui_convert_dry_run_shows_plan_only(tmp_path, fake_bin):
    import tkinter as tk

    from julia_kitchen.gui import KitchenApp

    src = _source_dir(tmp_path)
    out = tmp_path / "system.img"
    app = KitchenApp()
    try:
        app.img_path.set(str(src))
        app.img_out.set(str(out))
        app.img_to_fs.set("f2fs")
        app.img_dry_run.set(True)
        app._on_convert_image()
        log = app.log_text.get("1.0", tk.END)
        assert "mkfs.f2fs" in log and "sload.f2fs" in log
        assert not out.exists()
        assert _calls(fake_bin["log"]) == []
    finally:
        app.destroy()
