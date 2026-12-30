import pytest

from app.shortener import decode_base62, encode_base62


@pytest.mark.parametrize("num", [0, 1, 10, 61, 62, 63, 3843, 100_000, 10_000_000, 2**53])
def test_base62_roundtrip(num: int):
    encoded = encode_base62(num)
    assert decode_base62(encoded) == num


def test_known_values():
    assert encode_base62(0) == "0"
    assert encode_base62(61) == "Z"
    assert encode_base62(62) == "10"
    assert decode_base62("Z") == 61


def test_encode_negative_raises():
    with pytest.raises(ValueError):
        encode_base62(-5)


def test_decode_invalid_character_raises():
    with pytest.raises(ValueError):
        decode_base62("abc$")
