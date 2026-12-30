"""Base62 encoding and decoding.

Base62 uses 62 URL-safe characters: 0-9, a-z, A-Z.
  6 chars -> 62^6 = ~56.8 billion URLs
  7 chars -> 62^7 = ~3.52 trillion URLs
"""

import secrets

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
BASE = len(ALPHABET)
CHAR_TO_VALUE = {char: idx for idx, char in enumerate(ALPHABET)}

# Paths owned by the API/framework that can never be used as short codes.
RESERVED_CODES = {"api", "health", "docs", "redoc", "openapi.json"}


def encode_base62(num: int) -> str:
    """Convert a non-negative integer to its Base62 string representation."""
    if num < 0:
        raise ValueError("Base62 encoding only supports non-negative integers")
    if num == 0:
        return ALPHABET[0]

    chars: list[str] = []
    while num > 0:
        num, remainder = divmod(num, BASE)
        chars.append(ALPHABET[remainder])
    return "".join(reversed(chars))


def decode_base62(code: str) -> int:
    """Convert a Base62 string back to its integer value (raises ValueError on bad input)."""
    if not code:
        raise ValueError("Code cannot be empty")

    value = 0
    for char in code:
        if char not in CHAR_TO_VALUE:
            raise ValueError(f"Invalid Base62 character: {char!r}")
        value = value * BASE + CHAR_TO_VALUE[char]
    return value


def random_code(length: int = 6) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))
