"""Compile Django .po catalogs to .mo without requiring gettext.

Compiled catalogs are committed so a fresh clone works on machines that do not
have ``msgfmt`` installed. Run this script after editing any ``.po`` file.
"""

from __future__ import annotations

import ast
import struct
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOCALE_DIR = BASE_DIR / "locale"
MO_MAGIC = 0x950412DE  # little-endian GNU .mo magic number


def _quoted_value(fragment: str) -> str:
    """Decode a quoted PO fragment, including multiline continuations."""
    value = ast.literal_eval(fragment.strip())
    if not isinstance(value, str):
        raise ValueError(f"Expected a quoted string, got {fragment!r}")
    return value


def parse_po(text: str) -> dict[str, str]:
    """Return the translated entries from a PO file (empty msgstr skipped)."""
    messages: dict[str, str] = {}
    msgid: str | None = None
    msgstr: str | None = None
    field: str | None = None

    def store() -> None:
        if msgid is not None and msgstr:
            messages[msgid] = msgstr

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("msgid "):
            store()
            msgid = _quoted_value(stripped[6:])
            msgstr = None
            field = "id"
        elif stripped.startswith("msgstr "):
            msgstr = _quoted_value(stripped[7:])
            field = "str"
        elif stripped.startswith('"'):
            value = _quoted_value(stripped)
            if field == "id" and msgid is not None:
                msgid += value
            elif field == "str" and msgstr is not None:
                msgstr += value
        elif not stripped:
            store()
            msgid = None
            msgstr = None
            field = None
    store()
    return messages


def compile_catalog(messages: dict[str, str]) -> bytes:
    """Build a Mozilla .mo binary from translated messages."""
    keys = sorted(messages)
    ids = bytearray()
    strings = bytearray()
    offsets: list[tuple[int, int, int, int]] = []
    for key in keys:
        encoded_key = key.encode("utf-8")
        encoded_value = messages[key].encode("utf-8")
        offsets.append(
            (len(ids), len(encoded_key), len(strings), len(encoded_value))
        )
        ids.extend(encoded_key)
        ids.append(0)
        strings.extend(encoded_value)
        strings.append(0)

    # Two (length, offset) tables follow the 28-byte header: msgids and msgstrs.
    # Their offsets point into the string pools that follow both tables.
    id_table_start = 7 * 4
    value_table_start = id_table_start + len(keys) * 8
    key_start = value_table_start + len(keys) * 8
    value_start = key_start + len(ids)
    output = bytearray(
        struct.pack(
            "<7I",
            MO_MAGIC,
            0,
            len(keys),
            id_table_start,
            value_table_start,
            0,
            0,
        )
    )
    for id_offset, id_length, _, _ in offsets:
        output.extend(struct.pack("<2I", id_length, key_start + id_offset))
    for _, _, value_offset, value_length in offsets:
        output.extend(struct.pack("<2I", value_length, value_start + value_offset))
    output.extend(ids)
    output.extend(strings)
    return bytes(output)


def main() -> None:
    for po_path in sorted(LOCALE_DIR.glob("*/LC_MESSAGES/django.po")):
        messages = parse_po(po_path.read_text(encoding="utf-8"))
        mo_path = po_path.with_suffix(".mo")
        mo_path.write_bytes(compile_catalog(messages))
        print(f"{mo_path.relative_to(BASE_DIR)}: {len(messages)} messages")


if __name__ == "__main__":
    main()
