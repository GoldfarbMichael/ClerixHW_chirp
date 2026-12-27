"""Our own cursor: the search and Chirp's position in it, packed into one string.

It is readable by anyone, so it must never hold the key or anything about a proxy.
"""

import base64
import binascii
import json
from typing import Any

from app.errors import InvalidRequest

VERSION = 1


def pack(params: dict[str, Any], chirp_cursor: str) -> str:
    content = {"v": VERSION, "params": params, "chirp_cursor": chirp_cursor}
    raw = json.dumps(content, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unpack(cursor: str) -> tuple[dict[str, Any], str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        content = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        params, chirp_cursor = content["params"], content["chirp_cursor"]
        valid = content["v"] == VERSION and isinstance(params, dict)
        if not (valid and isinstance(chirp_cursor, str) and chirp_cursor):
            raise ValueError
    except (binascii.Error, ValueError, KeyError, TypeError, RecursionError):
        raise InvalidRequest("cursor: not a cursor this API created") from None
    return params, chirp_cursor
