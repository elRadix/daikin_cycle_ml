"""Protect the packaged Home Assistant brand image dimensions."""
from pathlib import Path
from struct import unpack

BRAND = Path(__file__).resolve().parents[1] / "custom_components" / "daikin_cycle_ml" / "brand"


def _png_size(name: str) -> tuple[int, int]:
    data = (BRAND / name).read_bytes()
    assert data[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    return unpack(">II", data[16:24])


def test_packaged_logo_and_icon_match_home_assistant_brand_sizes() -> None:
    assert _png_size("icon.png") == (256, 256)
    assert _png_size("icon@2x.png") == (512, 512)
    width, height = _png_size("logo.png")
    large = _png_size("logo@2x.png")
    assert width >= height
    assert 128 <= min(width, height) <= 256
    assert 256 <= min(large) <= 512
    assert large == (width * 2, height * 2)
