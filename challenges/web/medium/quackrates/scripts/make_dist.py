#!/usr/bin/env python3
"""Generate ./dist: the player-facing challenge source drop.

Pipeline (run via `just dist`):
  1. Mirror src/ -> dist/, excluding tests/ and solve/ (and Python caches).
  2. Replace the authoring Dockerfile with the committed Dockerfile.dist
     (self-buildable: no `COPY tests/`).
  3. Strip comments:
       * .py  -> comments removed via the tokenize module (docstrings kept)
       * any other text file -> lines starting (column 0) with a removable
         marker `#R#`, `--R#`, or `//R#` are deleted
  4. Copy the committed .dockerignore into dist/ so the player build context
     honors it.
"""
from __future__ import annotations

import io
import re
import shutil
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
DIST = ROOT / "dist"
ASSETS = ROOT / "assets"
# Pre-rendered DECOY flag image shipped to players (the real flag lives in
# assets/flag.jpg and is overlaid onto the backend image only, by build.sh).
DECOY_FLAG = ASSETS / "flag.decoy.jpg"

# Directory names anywhere in the tree that are excluded wholesale.
EXCLUDE_DIRS = {"tests", "solve", "__pycache__", ".pytest_cache"}
# File suffixes never copied.
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}
# Files handled specially / never copied verbatim.
SKIP_NAMES = {"Dockerfile", "Dockerfile.dist"}

MARKER_RE = re.compile(r"^(#R#|--R#|//R#)")

# Redact the real flag from the player drop. Matches any CTF{...} literal EXCEPT
# the doc placeholder `CTF{...}` (three literal dots), so README usage examples
# stay readable while the hardcoded default flag is scrubbed. Each successive
# redaction across the whole run gets a different number of HE, so the fakes are
# visibly distinct from one another.
FLAG_RE = re.compile(r"CTF\{(?!\.\.\.\})[^}]*\}")
_flag_hits = {"n": 0}


def redact_flag(text: str) -> str:
    def repl(_match: "re.Match[str]") -> str:
        _flag_hits["n"] += 1
        return "WPCTF{" + "HE" * (_flag_hits["n"] + 4) + "_no}"

    return FLAG_RE.sub(repl, text)


def strip_python_comments(source: str) -> str:
    """Remove `#` comments from Python source, preserving docstrings, code, and
    a leading shebang. String-safe (driven by the tokenizer, not regex)."""
    if not source.endswith("\n"):
        source += "\n"
    lines = source.splitlines(keepends=True)
    comments: list[tuple[int, int, int]] = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            (srow, scol), (_erow, ecol) = tok.start, tok.end
            comments.append((srow, scol, ecol))
    # Apply from the bottom up so earlier offsets stay valid.
    for srow, scol, ecol in sorted(comments, reverse=True):
        idx = srow - 1
        line = lines[idx]
        before, after = line[:scol], line[ecol:]
        if before.strip() == "":
            if srow == 1 and line.startswith("#!"):
                continue  # keep shebang
            del lines[idx]  # comment-only line: drop entirely
        else:
            lines[idx] = before.rstrip() + (after if after else "\n")
    return "".join(lines)


def strip_marker_lines(source: str) -> str:
    """Delete every line that begins with a removable comment marker."""
    return "".join(
        ln for ln in source.splitlines(keepends=True) if not MARKER_RE.match(ln)
    )


def transform(path: Path, text: str) -> str:
    text = strip_python_comments(text) if path.suffix == ".py" else strip_marker_lines(text)
    return redact_flag(text)


def main() -> None:
    if not SRC.is_dir():
        raise SystemExit(f"source dir not found: {SRC}")
    dockerfile_dist = SRC / "Dockerfile.dist"
    if not dockerfile_dist.is_file():
        raise SystemExit(
            f"missing {dockerfile_dist} (committed template for the self-buildable dist)"
        )

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)

    files = 0
    for path in sorted(SRC.rglob("*")):
        rel = path.relative_to(SRC)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if path.is_dir():
            continue
        if path.name in SKIP_NAMES:
            continue
        if path.suffix in EXCLUDE_SUFFIXES:
            continue
        dest = DIST / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            shutil.copy2(path, dest)  # binary asset: copy verbatim
            files += 1
            continue
        dest.write_text(transform(path, text), encoding="utf-8")
        files += 1

    # Emit the self-buildable Dockerfile from the committed template.
    (DIST / "Dockerfile").write_text(
        redact_flag(strip_marker_lines(dockerfile_dist.read_text(encoding="utf-8"))),
        encoding="utf-8",
    )
    files += 1

    # Carry the committed .dockerignore into the dist build context (if present).
    dockerignore = ROOT / ".dockerignore"
    if dockerignore.is_file():
        shutil.copy2(dockerignore, DIST / ".dockerignore")
        files += 1

    # Stage the pre-rendered DECOY flag as the single served JPG. The render
    # tool + template (assets/) are organizer-only and never ship; the real
    # flag never enters the dist/ drop.
    if not DECOY_FLAG.is_file():
        raise SystemExit(f"missing decoy flag image: {DECOY_FLAG} (run `just render-flags`)")
    shutil.copy2(DECOY_FLAG, DIST / "flag.jpg")
    files += 1

    print(f"dist generated at {DIST} ({files} files; tests/ and solve/ excluded)")


if __name__ == "__main__":
    main()
