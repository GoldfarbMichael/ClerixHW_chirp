"""Decodes Chirp's binary answers (protobuf).

Chirp numbers the fields differently for every session. The numbers, their names and the date
offset are listed in the script that the session downloads, so we read them from there.
"""

import json
import re
import struct
from dataclasses import dataclass
from typing import Any

LOOKUP, SEARCH = "TA", "Resp"  # Chirp's names for its two kinds of answer


@dataclass(frozen=True)
class Schema:
    messages: dict[str, dict[str, list[str]]]  # message → field number → [name, kind]
    date_offset: int

    @classmethod
    def from_script(cls, script: str) -> "Schema":
        start = script.find('{"Resp":')
        offset = re.search(r"\bPT=(\d+)", script)
        if start < 0 or not offset:
            raise ValueError("The session script does not describe the answers.")
        return cls(json.JSONDecoder().raw_decode(script, start)[0], int(offset[1]))

    def decode(self, data: bytes, message: str) -> dict[str, Any]:
        fields = self.messages[message]
        # A kind ending in "*", or "S", is a list.
        out: dict[str, Any] = {n: [] if k == "S" or k[-1] == "*" else None for n, k in fields.values()}
        at = 0
        while at < len(data):
            tag, at = _varint(data, at)
            wire_type = tag & 7
            if wire_type == 0:
                value, at = _varint(data, at)
            elif wire_type == 1:
                if at + 8 > len(data):
                    raise ValueError("The answer is cut off.")
                (value,) = struct.unpack_from("<d", data, at)
                at += 8
            elif wire_type == 2:
                size, at = _varint(data, at)
                if at + size > len(data):
                    raise ValueError("The answer is cut off.")
                value = data[at : at + size]
                at += size
            else:
                raise ValueError(f"Unknown wire type {wire_type}.")
            if str(tag >> 3) not in fields:
                continue
            name, kind = fields[str(tag >> 3)]
            if kind.startswith("M:"):
                value = self.decode(value, kind[2:].rstrip("*"))
            elif isinstance(value, bytes):
                value = value.decode()
            elif kind == "t":
                value = (value >> 1 ^ -(value & 1)) + self.date_offset
            if isinstance(out[name], list):
                out[name].append(value)
            else:
                out[name] = value
        return out


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if at >= len(data):
            raise ValueError("The answer is cut off.")
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, at
        shift += 7
