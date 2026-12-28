"""Our own cursor: the search and its position on Chirp, packed into one string.

It is readable by anyone, so it must never hold the key, a session token or a proxy address.
"""

import base64
import binascii
import json
from typing import Any

from app.chirp.client import Position
from app.errors import InvalidRequest

VERSION = 2


def pack(params: dict[str, Any], at: Position) -> str:
    raw = json.dumps({"v": VERSION, "params": params, "at": at}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unpack(cursor: str) -> tuple[dict[str, Any], Position]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        content = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        params, at = content["params"], Position(*content["at"])
        valid = content["v"] == VERSION and isinstance(params, dict)
        if not (valid and all(isinstance(part, str) and part for part in at)):
            raise ValueError
    except (binascii.Error, ValueError, KeyError, TypeError, RecursionError):
        raise InvalidRequest("cursor: not a cursor this API created") from None
    return params, at
