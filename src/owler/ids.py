"""Time-sortable identifiers (ULID-style, Crockford base32). No autoincrement keys."""

import os
import time

_C = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id(prefix: str = "") -> str:
    t = int(time.time() * 1000)
    ts = ""
    for _ in range(10):
        ts = _C[t % 32] + ts
        t //= 32
    r = int.from_bytes(os.urandom(10), "big")
    rs = ""
    for _ in range(16):
        rs = _C[r % 32] + rs
        r //= 32
    return f"{prefix}{ts}{rs}"
