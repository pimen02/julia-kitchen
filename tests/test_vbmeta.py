"""Tes patch vbmeta (AVB) — Julia Kitchen.

AVB menyimpan semua field multi-byte dalam BIG-ENDIAN. Tes ini
mengunci perilaku itu: flag disable harus tertulis sebagai byte
00 00 00 03 di offset 120, bukan 03 00 00 00 (bug little-endian yang
ditemukan 22 Nov 2026 saat memeriksa vbmeta.img spesn).
"""

import struct

from julia_kitchen import images


def _make_vbmeta(flags=0, rollback=1719792000):
    data = bytearray(4096)
    data[0:4] = b"AVB0"
    struct.pack_into(">II", data, 4, 1, 0)          # libavb 1.0
    struct.pack_into(">Q", data, 12, 320)           # auth block size
    struct.pack_into(">Q", data, 20, 2432)          # aux block size
    struct.pack_into(">I", data, 28, 1)             # algo SHA256_RSA4096
    struct.pack_into(">Q", data, 112, rollback)
    struct.pack_into(">I", data, 120, flags)
    data[128:128 + len(b"avbtool 1.2.0")] = b"avbtool 1.2.0"
    return bytes(data)


def test_parse_vbmeta_big_endian(tmp_path):
    img = tmp_path / "vbmeta.img"
    img.write_bytes(_make_vbmeta())
    info = images.parse_vbmeta_image(img)
    assert info.libavb_major == 1
    assert info.libavb_minor == 0
    assert info.algorithm == 1
    assert info.rollback_index == 1719792000
    assert info.flags == 0
    assert info.release_string == "avbtool 1.2.0"
    assert info.verification_disabled is False
    assert info.hashtree_disabled is False


def test_patch_vbmeta_writes_big_endian_flags(tmp_path):
    img = tmp_path / "vbmeta.img"
    original = _make_vbmeta()
    img.write_bytes(original)
    out = tmp_path / "vbmeta-patched.img"
    after = images.patch_vbmeta_image(img, out)
    raw = out.read_bytes()
    # Flag harus big-endian: 00 00 00 03 — bootloader membaca begitu.
    assert raw[120:124] == b"\x00\x00\x00\x03", raw[120:124].hex()
    assert after.flags == 3
    assert after.verification_disabled is True
    assert after.hashtree_disabled is True
    # Selain 4 byte flag, isi file TIDAK berubah.
    assert raw[:120] == original[:120]
    assert raw[124:] == original[124:]
    # Rollback index dan field lain tetap terbaca benar sesudah patch.
    assert after.rollback_index == 1719792000


def test_patch_vbmeta_idempotent(tmp_path):
    img = tmp_path / "vbmeta.img"
    img.write_bytes(_make_vbmeta())
    out = tmp_path / "vbmeta-patched.img"
    images.patch_vbmeta_image(img, out)
    again = images.patch_vbmeta_image(out, out)
    assert again.flags == 3


def test_patch_vbmeta_already_disabled(tmp_path):
    img = tmp_path / "vbmeta.img"
    img.write_bytes(_make_vbmeta(flags=3))
    info = images.parse_vbmeta_image(img)
    assert info.verification_disabled is True
    assert info.hashtree_disabled is True
