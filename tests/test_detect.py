"""Tes deteksi: build.prop, API level, layout smali, inspeksi jar."""

import zipfile

from conftest import copy_fixture_smali
from julia_kitchen.detect import (
    api_from_build_prop,
    detect,
    detect_smali_layout,
    inspect_jar,
    parse_build_prop,
)


def test_parse_build_prop():
    text = (
        "# komentar\n"
        "ro.build.version.sdk=31\n"
        "ro.build.version.release=12\n"
        "ro.product.model=Pixel 6\n"
        "\n"
        "baris-tanpa-sama-dengan\n"
    )
    props = parse_build_prop(text)
    assert props["ro.build.version.sdk"] == "31"
    assert props["ro.build.version.release"] == "12"
    assert props["ro.product.model"] == "Pixel 6"
    assert len(props) == 3


def test_api_from_build_prop():
    api, version = api_from_build_prop(
        {"ro.build.version.sdk": "34", "ro.build.version.release": "14"}
    )
    assert api == 34
    assert version == "14"
    api, version = api_from_build_prop({})
    assert api is None and version is None


def test_detect_smali_layout_12_plus(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    result = detect_smali_layout(smali)
    assert result.layout == "12+"
    assert result.mock_provider_class == (
        "Lcom/android/server/location/provider/MockLocationProvider;"
    )
    assert result.mock_provider_class in result.classes_found


def test_detect_from_unpacked_dir(tmp_path):
    smali = copy_fixture_smali(tmp_path)
    system = tmp_path / "system"
    (system / "framework").mkdir(parents=True)
    (system / "build.prop").write_text(
        "ro.build.version.sdk=33\nro.build.version.release=13\n"
    )
    # Pindahkan folder smali ke bawah system/ agar mirip struktur ROM.
    import shutil

    shutil.move(str(smali), str(tmp_path / "smali"))
    result = detect(tmp_path)
    assert result.api_level == 33
    assert result.android_version == "13"
    assert result.layout == "12+"


def test_inspect_jar_reports_stripped(tmp_path):
    jar = tmp_path / "services.jar"
    with zipfile.ZipFile(jar, "w") as zf:
        zf.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
    info = inspect_jar(jar)
    assert info["stripped"] is True
    assert info["has_classes_dex"] is False


def test_inspect_jar_with_dex(tmp_path):
    jar = tmp_path / "services.jar"
    with zipfile.ZipFile(jar, "w") as zf:
        zf.writestr("classes.dex", b"\x64\x65\x78\x0a" + b"\x00" * 100)
        zf.writestr("classes2.dex", b"\x64\x65\x78\x0a" + b"\x00" * 10)
    info = inspect_jar(jar)
    assert info["stripped"] is False
    assert info["has_classes_dex"] is True
    assert info["dex_entries"] == ["classes.dex", "classes2.dex"]


def test_inspect_jar_missing_file(tmp_path):
    info = inspect_jar(tmp_path / "tidak-ada.jar")
    assert "error" in info
