"""CLI Julia Kitchen — antarmuka baris perintah (otomatisasi / scripting).

GUI (``kitchen gui``) memanggil lapisan layanan yang sama (``kitchen.py``),
jadi hasil CLI dan GUI identik.

Exit code:
* 0 — sukses
* 1 — error umum / patch gagal keras
* 2 — argumen salah (argparse)
* 3 — tool eksternal belum terpasang
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import __version__, images, rom as rom_mod
from .apk import apktool_build, apktool_decode, apksigner_sign, apksigner_verify, jadx_decompile
from .detect import detect, inspect_jar
from .errors import KitchenError, PatchFailed, ToolMissing
from .flash import build_flash_plan
from .kitchen import (
    final_check,
    mark_magisk_patched,
    mark_patched,
    patch_boot_file,
    patch_services_jar,
    patch_smali_folder,
    patch_vbmeta_file,
    require_safe_or_confirm,
    run_pipeline,
    verify_path,
)
from .project import ProjectStore
from .smali_patch import patch_smali_dir
from .tools import check_tools


def _out(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    elif isinstance(data, dict):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(data)


def _fail(message: str, hint: str = "", code: int = 1) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    if hint:
        print(f"Petunjuk: {hint}", file=sys.stderr)
    return code


def _patches_arg(value: str) -> tuple[str, ...]:
    parts = tuple(p.strip().upper() for p in value.split(",") if p.strip())
    for part in parts:
        if part not in ("A", "B", "C"):
            raise argparse.ArgumentTypeError(
                f"patch tidak dikenal: {part} (pilih A, B, dan/atau C)"
            )
    return parts or ("A",)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kitchen",
        description=(
            "Julia Kitchen v1 — kitchen ROM Android ala MIO-KITCHEN + "
            "patch mock location (level sistem via ROM, tanpa root)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"Julia Kitchen {__version__}")
    parser.add_argument("--json", action="store_true", help="Keluaran dalam format JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("gui", help="Buka antarmuka grafis (Tkinter)")
    sub.add_parser("tools", help="Cek tool eksternal yang terpasang / belum")

    p = sub.add_parser("project", help="Kelola project kitchen")
    p.add_argument("action", choices=["create", "list", "delete"])
    p.add_argument("name", nargs="?")
    p.add_argument("--base", default=None, help="Folder dasar project")

    p = sub.add_parser("unpack", help="Unpack ROM (zip/tar/folder) ke folder kerja")
    p.add_argument("source")
    p.add_argument("dest")

    p = sub.add_parser("detect", help="Deteksi versi Android + layout mock dari ROM/smali")
    p.add_argument("path")

    p = sub.add_parser("patch", help="Patch mock location (Patch A/B/C)")
    p.add_argument("target", help="Folder .smali ATAU services.jar")
    p.add_argument("--out", default=None, help="services.jar hasil (mode jar)")
    p.add_argument("--patches", type=_patches_arg, default=("A",),
                   help="Patch yang dipakai, dipisah koma (default: A)")
    p.add_argument("--project", default=None, help="Folder project (untuk manifest)")

    p = sub.add_parser("verify", help="Verifikasi hasil patch (gagal keras kalau belum ter-patch)")
    p.add_argument("target", help="Folder .smali ATAU services.jar")

    p = sub.add_parser("boot", help="Boot image: info / unpack / repack / patch")
    p.add_argument("action", choices=["info", "unpack", "repack", "patch"])
    p.add_argument("path")
    p.add_argument("--out", default=None)
    p.add_argument("--project", default=None)

    p = sub.add_parser("dtbo", help="DTBO image: info / unpack / repack")
    p.add_argument("action", choices=["info", "unpack", "repack"])
    p.add_argument("path")
    p.add_argument("--out", default=None)

    p = sub.add_parser("vbmeta", help="VBMeta: info / patch (disable verity+verification)")
    p.add_argument("action", choices=["info", "patch"])
    p.add_argument("path")
    p.add_argument("--out", default=None)
    p.add_argument("--project", default=None)

    p = sub.add_parser("super", help="Super image: unpack / build (butuh lpunpack/lpmake)")
    p.add_argument("action", choices=["unpack", "build"])
    p.add_argument("path")
    p.add_argument("--out", default=None)
    p.add_argument("--size", type=int, default=0, help="Ukuran super image (byte, untuk build)")

    p = sub.add_parser("image", help="Image lain: type / convert / repack-all")
    p.add_argument("action", choices=["type", "convert", "repack-all"])
    p.add_argument("path")
    p.add_argument("--to", default="ext4", help="Filesystem tujuan convert")
    p.add_argument("--from", dest="from_fs", default="auto",
                   help="Filesystem sumber (auto/dir/ext4/erofs/f2fs, default auto)")
    p.add_argument("--dry-run", action="store_true",
                   help="Hanya tampilkan perintah yang akan dijalankan, tanpa convert")
    p.add_argument("--out", default=None)

    p = sub.add_parser("debloat", help="Remove bloatware: list / remove APK sistem")
    p.add_argument("action", choices=["list", "remove"])
    p.add_argument("system_dir", help="Root ROM hasil unpack (atau folder system)")
    p.add_argument("apk", nargs="*", help="Nama APK yang dihapus (untuk remove)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force-critical", action="store_true",
                   help="Izinkan hapus aplikasi KRITIS (berisiko bootloop!)")
    p.add_argument("--backup-dir", default=None, help="Folder backup APK yang dihapus")
    p.add_argument("--project", default=None, help="Folder project (catat ke manifest)")

    p = sub.add_parser("tar", help="Manajer file TAR (list/extract/create)")
    p.add_argument("action", choices=["list", "extract", "create"])
    p.add_argument("path")
    p.add_argument("--out", default=None)

    p = sub.add_parser(
        "magisk",
        help="Magisk (ROOT, OPSIONAL — dipisah total dari alur utama no-root)",
        description="Magisk opsional buat yang mau root. Alur utama ROM "
                    "tidak pernah memanggil subcommand ini.",
    )
    p.add_argument("action", choices=["check", "use-patched", "patch"],
                   help="check: cek magiskboot + risiko | use-patched: "
                        "verifikasi magisk_patched.img dari aplikasi Magisk "
                        "(Jalur A) | patch: langkah magiskboot sebagian "
                        "(Jalur B, bukan patch penuh)")
    p.add_argument("boot_img", nargs="?",
                   help="boot.img stok (use-patched) / boot.img yang mau "
                        "di-unpack (patch)")
    p.add_argument("patched_img", nargs="?",
                   help="magisk_patched.img dari aplikasi Magisk (use-patched)")
    p.add_argument("--apk", default=None, help="APK Magisk (patch)")
    p.add_argument("--work-dir", default=None, help="Folder kerja unpack (patch)")
    p.add_argument("--project", default=None,
                   help="Folder project — catat hasil verifikasi ke manifest")
    p.add_argument("--i-understand-root-risk", action="store_true",
                   help="Konfirmasi eksplisit: saya paham Magisk = root "
                        "(wajib untuk use-patched dan patch)")

    p = sub.add_parser("apk", help="APK: decode / build (apktool)")
    p.add_argument("action", choices=["decode", "build"])
    p.add_argument("path")
    p.add_argument("--out", default=None)

    p = sub.add_parser("jadx", help="Decompile APK/DEX ke Java (jadx, hanya baca)")
    p.add_argument("apk")
    p.add_argument("--out", default=None)

    p = sub.add_parser("plugin", help="Plugin: jalankan script .py/.sh di project")
    p.add_argument("action", choices=["run", "list"])
    p.add_argument("project")
    p.add_argument("script", nargs="?")

    p = sub.add_parser("flash-plan", help="Cetak rencana flash + checklist keselamatan")
    p.add_argument("--device", default="HP target (generik)")
    p.add_argument("--partition", action="append", default=[],
                   help="partisi=file (bisa diulang), mis. --partition boot=boot.img")
    p.add_argument("--project", default=None, help="Folder project (baca manifest)")
    p.add_argument("--magisk-boot", default=None,
                   help="OPSIONAL (root): magisk_patched.img yang sudah "
                        "terverifikasi — perintah flash boot diganti image "
                        "ini + peringatan root ditampilkan")

    p = sub.add_parser("final-check", help="Verifikasi akhir boot+vbmeta sebelum repack")
    p.add_argument("project")

    p = sub.add_parser("pipeline", help="Alur end-to-end sejauh tanpa HP (unpack->patch->verify->flash-plan)")
    p.add_argument("rom")
    p.add_argument("workdir")
    p.add_argument("--patches", type=_patches_arg, default=("A",))
    p.add_argument("--i-understand-bootloop-risk", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = args.json

    try:
        if args.command == "gui":
            from .gui import main as gui_main

            return gui_main()

        if args.command == "tools":
            _out({"tools": check_tools()}, as_json)
            return 0

        if args.command == "project":
            store = ProjectStore(args.base)
            if args.action == "create":
                _out(store.create(args.name).to_dict(), as_json)
            elif args.action == "list":
                _out({"projects": [p.to_dict() for p in store.list()]}, as_json)
            elif args.action == "delete":
                store.delete(args.name)
                print(f"Project dihapus: {args.name}")
            return 0

        if args.command == "unpack":
            info = rom_mod.unpack_rom(args.source, args.dest)
            _out(info.to_dict(), as_json)
            return 0

        if args.command == "detect":
            path = Path(args.path)
            if path.is_file() and path.suffix == ".jar":
                _out(inspect_jar(path), as_json)
            else:
                _out(detect(path).to_dict(), as_json)
            return 0

        if args.command == "patch":
            target = Path(args.target)
            if target.is_dir():
                result = patch_smali_folder(target, args.patches, args.project)
                _out(result, as_json)
            elif target.is_file():
                if not args.out:
                    return _fail("--out wajib diisi untuk mode services.jar")
                result = patch_services_jar(
                    target, args.out, args.patches, project_dir=args.project
                )
                _out(result, as_json)
            else:
                return _fail(f"Target tidak ditemukan: {target}")
            return 0

        if args.command == "verify":
            result = verify_path(args.target)
            _out(result, as_json)
            return 0 if result.get("ok") else 1

        if args.command == "boot":
            path = Path(args.path)
            if args.action == "info":
                _out(images.parse_boot_image(path).to_dict(), as_json)
            elif args.action == "unpack":
                out = Path(args.out) if args.out else path.parent / (path.stem + ".unpacked")
                _out(images.unpack_boot_image(path, out).to_dict(), as_json)
            elif args.action == "repack":
                out = Path(args.out) if args.out else path.parent / (path.stem + ".repacked.img")
                _out(images.repack_boot_image(path, out).to_dict(), as_json)
            elif args.action == "patch":
                _out(patch_boot_file(path, args.out, args.project), as_json)
            return 0

        if args.command == "dtbo":
            path = Path(args.path)
            if args.action == "info":
                _out(images.parse_dtbo_image(path).to_dict(), as_json)
            elif args.action == "unpack":
                out = Path(args.out) if args.out else path.parent / (path.stem + ".unpacked")
                _out(images.unpack_dtbo_image(path, out).to_dict(), as_json)
            elif args.action == "repack":
                out = Path(args.out) if args.out else path.parent / (path.stem + ".repacked.img")
                _out(images.repack_dtbo_image(path, out).to_dict(), as_json)
            return 0

        if args.command == "vbmeta":
            path = Path(args.path)
            if args.action == "info":
                _out(images.parse_vbmeta_image(path).to_dict(), as_json)
            elif args.action == "patch":
                _out(patch_vbmeta_file(path, args.out, args.project), as_json)
            return 0

        if args.command == "super":
            if args.action == "unpack":
                _out(images.super_unpack(args.path, args.out or "super.unpacked"), as_json)
            elif args.action == "build":
                if not args.size:
                    return _fail("--size wajib diisi untuk build super (byte)")
                _out(images.super_build({}, args.size, args.out or "super.img"), as_json)
            return 0

        if args.command == "image":
            if args.action == "type":
                print(f"{args.path}: {rom_mod.detect_file_type(args.path)}")
            elif args.action == "convert":
                out = args.out or "out.img"
                if args.dry_run:
                    plan = images.convert_plan(args.path, args.from_fs, args.to, out)
                    print("Rencana konversi (dry-run — tidak ada yang dijalankan):")
                    for cmd in plan:
                        print("  " + " ".join(cmd))
                else:
                    _out(images.convert_image(args.path, args.from_fs, args.to, out), as_json)
            elif args.action == "repack-all":
                results = repack_all(Path(args.path))
                _out(results, as_json)
            return 0

        if args.command == "debloat":
            from .debloat import list_system_apps, remove_apps
            from .kitchen import mark_debloated

            if args.action == "list":
                apps = list_system_apps(args.system_dir)
                _out({"apps": [a.to_dict() for a in apps],
                      "total": len(apps),
                      "critical": sum(1 for a in apps if a.critical)}, as_json)
            elif args.action == "remove":
                if not args.apk:
                    return _fail("Sebutkan minimal satu nama APK untuk dihapus")
                report = remove_apps(
                    args.system_dir, args.apk,
                    backup_dir=args.backup_dir,
                    force_critical=args.force_critical,
                    dry_run=args.dry_run,
                )
                if args.project and not args.dry_run:
                    mark_debloated(
                        args.project,
                        [r["name"] for r in report.removed],
                        report.critical_removed,
                    )
                _out(report.to_dict(), as_json)
            return 0

        if args.command == "tar":
            if args.action == "list":
                _out({"entries": images.tar_list(args.path)}, as_json)
            elif args.action == "extract":
                _out({"extracted": images.tar_extract(args.path, args.out or ".")}, as_json)
            elif args.action == "create":
                _out({"added": images.tar_create(args.path, args.out or "out.tar")}, as_json)
            return 0

        if args.command == "magisk":
            from .magisk import (
                MAGISK_CONFIRM_TEXT,
                check_magisk,
                patch_with_magiskboot,
                verify_magisk_patched,
            )

            print(images.MAGISK_WARNING)
            if args.action == "check":
                result = check_magisk()
                if args.boot_img:
                    result["boot_info"] = images.parse_boot_image(
                        args.boot_img).to_dict()
                _out(result, as_json)
                return 0
            if not args.i_understand_root_risk:
                return _fail(
                    "Magisk = root — aksi ini butuh konfirmasi eksplisit. "
                    "Jalankan lagi dengan --i-understand-root-risk.\n"
                    + MAGISK_CONFIRM_TEXT
                )
            if args.action == "use-patched":
                if not args.boot_img or not args.patched_img:
                    return _fail(
                        "use-patched butuh dua file: "
                        "kitchen magisk use-patched <boot.img stok> "
                        "<magisk_patched.img> [--project DIR]"
                    )
                result = verify_magisk_patched(args.boot_img, args.patched_img)
                if args.project:
                    mark_magisk_patched(
                        args.project, args.boot_img, args.patched_img, result)
                _out(result, as_json)
                if not result["valid"]:
                    print("HASIL: magisk_patched.img TIDAK VALID — "
                          "jangan flash file ini.", file=sys.stderr)
                    return 1
                print("HASIL: magisk_patched.img valid — dicatat ke "
                      "manifest (opsional, root)." if args.project else
                      "HASIL: magisk_patched.img valid.")
                return 0
            if args.action == "patch":
                if not args.boot_img or not args.apk:
                    return _fail(
                        "patch butuh --boot dan --apk: kitchen magisk patch "
                        "<boot.img> --apk <Magisk.apk> [--work-dir DIR]"
                    )
                work_dir = args.work_dir or "magisk-work"
                result = patch_with_magiskboot(
                    args.boot_img, args.apk, work_dir)
                _out(result, as_json)
                print("HASIL: HANYA SEBAGIAN — ini BUKAN patch Magisk penuh. "
                      "Lanjutkan lewat aplikasi Magisk di HP (lihat "
                      "still_needed).", file=sys.stderr)
                return 0
            return 2

        if args.command == "apk":
            if args.action == "decode":
                _out(apktool_decode(args.path, args.out or (Path(args.path).stem + ".decoded")), as_json)
            elif args.action == "build":
                _out(apktool_build(args.path, args.out or "out.apk"), as_json)
            return 0

        if args.command == "jadx":
            _out(jadx_decompile(args.apk, args.out or (Path(args.apk).stem + ".jadx")), as_json)
            return 0

        if args.command == "plugin":
            project = Path(args.project)
            plugins_dir = project / "plugins"
            if args.action == "list":
                files = sorted(p.name for p in plugins_dir.glob("*")) if plugins_dir.is_dir() else []
                _out({"plugins": files}, as_json)
            elif args.action == "run":
                if not args.script:
                    return _fail("Nama script wajib diisi untuk plugin run")
                _out(run_plugin(project, args.script), as_json)
            return 0

        if args.command == "flash-plan":
            partitions: dict[str, str] = {}
            for item in args.partition:
                if "=" not in item:
                    return _fail(f"Format --partition salah: {item} (pakai nama=file)")
                name, value = item.split("=", 1)
                partitions[name.strip()] = value.strip()
            manifest = None
            if args.project:
                from .kitchen import load_manifest

                manifest = load_manifest(args.project)
            magisk_boot = args.magisk_boot
            if not magisk_boot and manifest and manifest.magisk_patched.get("verified"):
                magisk_boot = manifest.magisk_patched.get("patched_boot", "")
            if magisk_boot:
                print(images.MAGISK_WARNING)
            plan = build_flash_plan(
                partitions,
                device=args.device,
                boot_patched=bool(manifest and manifest.boot_patched),
                vbmeta_patched=bool(manifest and manifest.vbmeta_patched),
                services_patched=bool(manifest and manifest.services_patched),
                magisk_boot=magisk_boot or "",
            )
            print(plan.text())
            return 0 if plan.safe_to_flash else 1

        if args.command == "final-check":
            check = final_check(args.project)
            _out(check.to_dict(), as_json)
            if not check.safe_to_flash:
                print("HASIL: TIDAK AMAN DI-FLASH", file=sys.stderr)
                return 1
            print("HASIL: aman di-flash (sesuai checklist manifest)")
            return 0

        if args.command == "pipeline":
            result = run_pipeline(args.rom, args.workdir, args.patches,
                                  args.i_understand_bootloop_risk)
            _out(result, as_json)
            return 0 if result.get("safe_to_flash") else 1

        parser.error(f"Perintah tidak dikenal: {args.command}")
        return 2

    except ToolMissing as exc:
        return _fail(exc.message, exc.hint, code=3)
    except PatchFailed as exc:
        return _fail(str(exc), exc.hint, code=1)
    except KitchenError as exc:
        return _fail(exc.message, exc.hint, code=1)
    except (ValueError, FileNotFoundError) as exc:
        return _fail(str(exc), code=1)


def repack_all(root: str | Path) -> dict:
    """Repack semua folder unpack (boot/dtbo) di bawah root — bulk repack."""
    root = Path(root)
    results: list[dict] = []
    for header in sorted(root.rglob("header.json")):
        folder = header.parent
        meta = json.loads(header.read_text(encoding="utf-8"))
        try:
            if "kernel_size" in meta:
                out = folder.parent / (folder.name + ".repacked.img")
                info = images.repack_boot_image(folder, out)
                results.append({"folder": str(folder), "type": "boot",
                                "out": str(out), "ok": True,
                                "header_version": info.header_version})
            elif "entry_count" in meta:
                out = folder.parent / (folder.name + ".repacked.img")
                info = images.repack_dtbo_image(folder, out)
                results.append({"folder": str(folder), "type": "dtbo",
                                "out": str(out), "ok": True,
                                "entries": len(info.entries)})
            else:
                results.append({"folder": str(folder), "type": "unknown",
                                "ok": False, "error": "header.json tidak dikenal"})
        except KitchenError as exc:
            results.append({"folder": str(folder), "ok": False, "error": str(exc)})
    return {"repacked": results}


def run_plugin(project: Path, script: str) -> dict:
    """Jalankan script plugin .py/.sh di folder project/plugins/."""
    script_path = project / "plugins" / script
    if not script_path.is_file():
        raise KitchenError(f"Plugin tidak ditemukan: {script_path}")
    env = dict(os.environ)
    env["JULIA_KITCHEN_PROJECT"] = str(project)
    if script_path.suffix == ".py":
        cmd = [sys.executable, str(script_path)]
    elif script_path.suffix == ".sh":
        cmd = ["bash", str(script_path)]
    else:
        raise KitchenError("Plugin harus .py atau .sh")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=project)
    if proc.returncode != 0:
        raise KitchenError(
            f"Plugin gagal (exit {proc.returncode}):\n{proc.stderr.strip()}"
        )
    return {"plugin": script, "stdout": proc.stdout.strip()}


if __name__ == "__main__":
    raise SystemExit(main())
