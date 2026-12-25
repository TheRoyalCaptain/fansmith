"""Read the translatable strings and compile po/*.po to .mo (no gettext tools needed).

usage: python3 tools/i18n.py compile OUTPUT_LOCALE_DIR
"""

import ast
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def source_strings():
    """Every literal passed to _() in the app."""
    found = set()
    for path in sorted((ROOT / "fansmith" / "app").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_" and node.args \
                    and isinstance(node.args[0], ast.Constant):
                found.add(node.args[0].value)
    return found


def read_po(path):
    """Parse the simple po subset we use: msgid/msgstr with continuation lines."""
    entries, key, value, current = {}, None, None, None
    for line in [*path.read_text(encoding="utf-8").splitlines(), 'msgid ""']:
        line = line.strip()
        if line.startswith("msgid "):
            if key is not None and value:
                entries[key] = value
            key, value, current = ast.literal_eval(line[6:]), None, "id"
        elif line.startswith("msgstr "):
            value, current = ast.literal_eval(line[7:]), "str"
        elif line.startswith('"'):
            if current == "id":
                key += ast.literal_eval(line)
            else:
                value += ast.literal_eval(line)
    entries.setdefault("", "Content-Type: text/plain; charset=UTF-8\n")
    return entries


def write_mo(entries, path):
    keys = sorted(entries)
    ids = [k.encode() for k in keys]
    strs = [entries[k].encode() for k in keys]
    count = len(keys)
    offset = 28 + 16 * count
    tables, data = [], b""
    for blobs in (ids, strs):
        for blob in blobs:
            tables.append(struct.pack("<II", len(blob), offset + len(data)))
            data += blob + b"\0"
    header = struct.pack("<7I", 0x950412DE, 0, count, 28, 28 + 8 * count, 0, offset)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b"".join(tables) + data)


def compile_all(out):
    for po in (ROOT / "po").glob("*.po"):
        write_mo(read_po(po), pathlib.Path(out) / po.stem / "LC_MESSAGES" / "fansmith.mo")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "compile":
        sys.exit(__doc__)
    compile_all(sys.argv[2])
