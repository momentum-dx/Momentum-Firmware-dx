#!/usr/bin/env python3
"""Resolve merge conflicts that a line-by-line three-way merge settles.

Git reports a conflict when both sides change adjacent lines. When a conflict
block has the same number of lines on all three sides and no line is changed
on both sides, each line takes whichever side changed it. In api_symbols.csv a
block of only Version lines keeps ours: the sync pins the API version.

Takes the paths to try (default: every unmerged path). Prints each path it
resolves and stages it. Exits 1 while any path stays unmerged.
"""

import os
import pathlib
import re
import subprocess
import sys
import tempfile


MARKERS = ("<<<<<<< ours", "||||||| base", "=======", ">>>>>>> theirs")


def git(*args):
    env = dict(os.environ, GIT_LITERAL_PATHSPECS="1")
    return subprocess.run(["git", *args], capture_output=True, check=False, env=env)


def marker(line):
    return line.rstrip("\r\n")


def unmerged(paths):
    out = git("diff", "--name-only", "--diff-filter=U", "-z", "--", *paths).stdout
    return [p for p in out.decode().split("\0") if p]


def stage_blobs(path):
    blobs = {}
    for entry in git("ls-files", "-u", "-z", "--", path).stdout.split(b"\0"):
        if entry:
            mode, sha, stage = entry.split(b"\t")[0].split()
            if mode == b"160000":
                return None
            blobs[int(stage)] = git("cat-file", "blob", sha.decode()).stdout
    return blobs if len(blobs) == 3 else None


def merge_block(ours, base, theirs, path):
    if path.endswith("api_symbols.csv") and all(
        line.startswith("Version,") for line in ours + theirs
    ):
        return ours
    if len(ours) == len(base) == len(theirs):
        merged = []
        for o, b, t in zip(ours, base, theirs):
            if o == b:
                merged.append(t)
            elif t in (b, o):
                merged.append(o)
            else:
                return None
        return merged
    return None


def resolve_text(text, path):
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    out = []
    i = 0
    while i < len(lines):
        if marker(lines[i]) != MARKERS[0]:
            out.append(lines[i])
            i += 1
            continue
        sides = {"ours": [], "base": [], "theirs": []}
        side = "ours"
        i += 1
        while marker(lines[i]) != MARKERS[3]:
            if side == "ours" and marker(lines[i]) == MARKERS[1]:
                side = "base"
            elif side == "base" and marker(lines[i]) == MARKERS[2]:
                side = "theirs"
            else:
                sides[side].append(lines[i])
            i += 1
        i += 1
        merged = merge_block(sides["ours"], sides["base"], sides["theirs"], path)
        if merged is None:
            return None
        out += merged
    if any(marker(line) in MARKERS for line in out):
        return None
    return "".join(out)


def resolve(path):
    blobs = stage_blobs(path)
    if blobs is None:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for stage, name in ((2, "ours"), (1, "base"), (3, "theirs")):
            f = pathlib.Path(tmp, name)
            f.write_bytes(blobs[stage])
            files.append(str(f))
        merge = git(
            "merge-file", "-p", "--diff3", "-L", "ours", "-L", "base", "-L", "theirs", *files
        )
    if merge.returncode < 0 or merge.returncode > 127:
        return False
    try:
        text = resolve_text(merge.stdout.decode(), path)
    except (UnicodeDecodeError, IndexError):
        return False
    if text is None:
        return False
    pathlib.Path(path).write_bytes(text.encode())
    return git("add", "--", path).returncode == 0


def main():
    paths = sys.argv[1:]
    for path in unmerged(paths):
        if resolve(path):
            print(path)
    return 1 if unmerged(paths) else 0


if __name__ == "__main__":
    sys.exit(main())
