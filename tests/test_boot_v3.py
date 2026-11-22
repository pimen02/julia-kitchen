"""Tes parser boot.img header v3/v4 (Android 12+) — Julia Kitchen.

Header v3/v4 punya layout berbeda total dari v0-v2 (tidak ada field
alamat/page_size; page_size tetap 4096). Semua tes memakai image
sintetis yang dibangun di memori — TIDAK butuh firmware asli.
"""

import struct

import pytest

from julia_kitchen import images
from julia_kitchen.errors import KitchenError

PAGE = 4096


def _make_boot_v3(kernel=b"K" * 1000, ramdisk=b"R" * 5000,
                  trailer=b"AVBf" + b"\x00" * 60, version=3,
                  signature=b""):
    """Bangun boot.img sintetis v3/v4: header + kernel + ramdisk +
    (signature v4) + trailer (vbmeta/footer AVB palsu)."""
    header_size = 1580 if version == 3 else 1584
    header = bytearray(PAGE)
    struct.pack_into(
        "<8sIIII", header, 0, b"ANDROID!",
        len(kernel), len(ramdisk), 0x18000187, header_size,
    )
    struct.pack_into("<I", header, 40, version)
    if version == 4:
        struct.pack_into("<I", header, 1580, len(signature))
    blob = bytes(header)
    for payload in (kernel, ramdisk, signature):
        blob += payload
        blob += b"\x00" * ((PAGE - len(payload) % PAGE) % PAGE)
    blob += trailer
    return blob


def test_parse_boot_v3(tmp_path):
    img = tmp_path / "boot.img"
    img.write_bytes(_make_boot_v3())
    info = images.parse_boot_image(img)
    assert info.header_version == 3
    assert info.page_size == 4096
    assert info.kernel_size == 1000
    assert info.ramdisk_size == 5000
    assert info.os_version == 0x18000187
    assert info.trailer_size == 64
    assert info.payloads["kernel"] and info.payloads["ramdisk"]


def test_boot_v3_roundtrip_byte_identical(tmp_path):
    """Unpack -> repack tanpa perubahan = byte-identik (termasuk trailer)."""
    img = tmp_path / "boot.img"
    original = _make_boot_v3()
    img.write_bytes(original)
    out_dir = tmp_path / "unpacked"
    images.unpack_boot_image(img, out_dir)
    assert (out_dir / "trailer").is_file()
    assert (out_dir / "trailer").read_bytes()[:4] == b"AVBf"
    repacked = tmp_path / "boot-repacked.img"
    images.repack_boot_image(out_dir, repacked)
    assert repacked.read_bytes() == original


def test_boot_v3_repack_rejects_changed_payload_with_trailer(tmp_path):
    """Payload berubah + trailer ada (footer AVB berisi offset absolut)
    = gagal keras, bukan hasil yang kelihatannya jadi."""
    img = tmp_path / "boot.img"
    img.write_bytes(_make_boot_v3())
    out_dir = tmp_path / "unpacked"
    images.unpack_boot_image(img, out_dir)
    (out_dir / "ramdisk").write_bytes(b"R" * 6000)  # ukuran berubah
    with pytest.raises(KitchenError):
        images.repack_boot_image(out_dir, tmp_path / "out.img")


def test_boot_v4_roundtrip_byte_identical(tmp_path):
    img = tmp_path / "boot.img"
    original = _make_boot_v3(version=4, signature=b"S" * 256)
    img.write_bytes(original)
    out_dir = tmp_path / "unpacked"
    info = images.unpack_boot_image(img, out_dir)
    assert info.header_version == 4
    assert info.signature_size == 256
    assert (out_dir / "signature").is_file()
    repacked = tmp_path / "boot-repacked.img"
    images.repack_boot_image(out_dir, repacked)
    assert repacked.read_bytes() == original


def test_boot_v3_rejects_garbage(tmp_path):
    img = tmp_path / "boot.img"
    img.write_bytes(b"ANDROID!" + b"\x00" * 4096)
    with pytest.raises(KitchenError):
        images.parse_boot_image(img)


def test_boot_v0_still_works(tmp_path):
    """Regresi: header v0/v1 tetap ter-parse seperti dulu."""
    header = bytearray(PAGE)
    struct.pack_into(
        "<8s10I16s512s32s", header, 0, b"ANDROID!",
        100, 0x1000, 200, 0x2000, 0, 0, 0, PAGE, 0, 0,
        b"test", b"", bytes(32),
    )
    blob = bytes(header) + b"K" * 100 + b"\x00" * (PAGE - 100)
    blob += b"R" * 200 + b"\x00" * (PAGE - 200)
    img = tmp_path / "boot.img"
    img.write_bytes(blob)
    info = images.parse_boot_image(img)
    assert info.header_version == 0
    assert info.page_size == PAGE
    assert info.kernel_size == 100
    assert info.ramdisk_size == 200
    out_dir = tmp_path / "unpacked"
    images.unpack_boot_image(img, out_dir)
    repacked = tmp_path / "boot-repacked.img"
    images.repack_boot_image(out_dir, repacked)
    assert repacked.read_bytes() == blob
