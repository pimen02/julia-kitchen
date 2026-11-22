"""Wrapper APK: apktool decode/rebuild, jadx, apksigner.

Semua fungsi di sini memanggil tool eksternal. Kalau tool belum
terpasang, raise ToolMissing dengan petunjuk install Windows + Linux.
Tidak ada yang pura-pura jalan tanpa tool-nya.
"""

from __future__ import annotations

from pathlib import Path

from .errors import KitchenError
from .tools import require_tool, run_external


def _run(tool: str, argv: list[str]) -> dict:
    require_tool(tool)
    proc = run_external(argv)
    if proc.returncode != 0:
        raise KitchenError(
            f"Perintah gagal (exit {proc.returncode}): {' '.join(argv)}\n"
            f"{proc.stderr.strip()}"
        )
    return {"command": " ".join(argv), "stdout": proc.stdout.strip()}


def apktool_decode(apk: str | Path, out_dir: str | Path) -> dict:
    """Decode APK ke smali + resource (apktool d)."""
    apk = Path(apk)
    out_dir = Path(out_dir)
    if not apk.is_file():
        raise KitchenError(f"APK tidak ditemukan: {apk}")
    return _run("apktool", ["apktool", "d", str(apk), "-o", str(out_dir), "-f"])


def apktool_build(decoded_dir: str | Path, out_apk: str | Path) -> dict:
    """Rebuild APK dari folder hasil decode (apktool b)."""
    decoded_dir = Path(decoded_dir)
    if not (decoded_dir / "AndroidManifest.xml").exists() and not (
        decoded_dir / "apktool.yml"
    ).exists():
        raise KitchenError(
            f"Folder {decoded_dir} bukan hasil apktool decode "
            "(tidak ada AndroidManifest.xml / apktool.yml)"
        )
    return _run("apktool", ["apktool", "b", str(decoded_dir), "-o", str(out_apk)])


def jadx_decompile(apk: str | Path, out_dir: str | Path) -> dict:
    """Decompile APK/Dex ke Java (jadx, hanya untuk dibaca)."""
    apk = Path(apk)
    if not apk.is_file():
        raise KitchenError(f"File tidak ditemukan: {apk}")
    return _run("jadx", ["jadx", "-d", str(out_dir), str(apk)])


def apksigner_verify(apk: str | Path) -> dict:
    """Verifikasi tanda tangan APK (apksigner verify)."""
    return _run("apksigner", ["apksigner", "verify", str(apk)])


def apksigner_sign(apk: str | Path, keystore: str | Path, alias: str,
                   storepass: str = "", keypass: str = "") -> dict:
    """Tanda tangani APK (apksigner sign). Password jangan ditulis di log."""
    argv = ["apksigner", "sign", "--ks", str(keystore), "--ks-key-alias", alias]
    if storepass:
        argv += ["--ks-pass", f"pass:{storepass}"]
    if keypass:
        argv += ["--key-pass", f"pass:{keypass}"]
    argv.append(str(apk))
    result = _run("apksigner", argv)
    result["command"] = "apksigner sign --ks <keystore> --ks-key-alias <alias> <apk>"
    return result
