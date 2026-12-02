#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
import argparse
import pathlib
import posixpath
import re
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description="Validate or render release operator guides")
parser.add_argument("commit")
parser.add_argument("--output", type=pathlib.Path)
args = parser.parse_args()
output = args.output
commit = args.commit
if not re.fullmatch(r"[0-9a-f]{40}", commit):
    parser.error("expected a full source commit")
exports = {
    "docs/release-install.md": "INSTALL.md",
    "docs/release-verification.md": "VERIFY.md",
    "docs/server-management.md": "MANAGE.md",
}
aliases = dict(exports, **{"LICENSE": "LICENSE"})
current = "https://github.com/AChWorks/rixa/blob/HEAD/"
pinned = "https://github.com/AChWorks/rixa/blob/" + commit + "/"
for source, destination in exports.items():
    entry = pathlib.Path(source)
    if entry.is_symlink() or not entry.is_file():
        raise SystemExit("invalid packaged guide source: " + source)
    def rewrite(match):
        target = match.group(1)
        if target.startswith("#"):
            return match.group(0)
        if target.startswith(current):
            relative = target[len(current):]
            parts = urlsplit(relative)
            path = posixpath.normpath(parts.path)
        else:
            parts = urlsplit(target)
            if parts.scheme or parts.netloc:
                return match.group(0)
            path = posixpath.normpath(posixpath.join(posixpath.dirname(source), parts.path))
        entry = pathlib.Path(path)
        if path.startswith(("/", "../")) or path == ".." or entry.is_symlink() or not entry.is_file():
            raise SystemExit("invalid packaged guide source link: " + source + " -> " + target)
        address = aliases.get(path, pinned + path)
        if parts.query:
            address += "?" + parts.query
        if parts.fragment:
            address += "#" + parts.fragment
        return "](" + address + ")"
    text = re.sub(r"\]\(([^)\s]+)\)", rewrite, pathlib.Path(source).read_text(encoding="utf-8"))
    if not text or current in text:
        raise SystemExit("empty or mutable packaged guide: " + source)
    if output is not None:
        (output / destination).write_text(text, encoding="utf-8")
        (output / destination).chmod(0o644)
