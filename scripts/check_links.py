"""Check every relative Markdown link and #anchor in the repository's documentation.

Run from anywhere: `uv run python scripts/check_links.py`. It reads README.md, CONTRIBUTING.md,
CHANGELOG.md and docs/**/*.md, and checks each inline link and reference definition:

- a relative path must exist (a file or a directory);
- a #fragment on a Markdown file (or on the same file) must match a heading, using GitHub's slug
  rules: lower case, punctuation dropped, spaces to hyphens, repeated headings numbered -1, -2.

Links with a URL scheme (http://, https://, mailto:, ...) are skipped, as are links and headings
inside code fences and inline code. It prints one line per broken link and exits 1 if there is
any; it uses only the standard library.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TOP_LEVEL = ("README.md", "CONTRIBUTING.md", "CHANGELOG.md")

FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
INLINE_CODE = re.compile(r"(`+)(.+?)\1")
INLINE_LINK = re.compile(r"(?<!\\)!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*(<[^>]*>|[^)\s]*)(?:\s+[^)]*)?\)")
REFERENCE_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def slugify(heading: str) -> str:
    """GitHub's anchor for a heading's text."""
    text = INLINE_CODE.sub(lambda m: m.group(2), heading)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(?<![\w])[*_]+|[*_]+(?![\w])", "", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def split_lines(text: str) -> list[tuple[int, str]]:
    """(line number, line) for every line outside a code fence."""
    out: list[tuple[int, str]] = []
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        m = FENCE.match(line)
        if m:
            mark = m.group(1)
            if fence is None:
                fence = mark[0] * 3
            elif mark[0] * 3 == fence:
                fence = None
            continue
        if fence is None:
            out.append((number, line))
    return out


def anchors(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path not in cache:
        seen: dict[str, int] = {}
        found: set[str] = set()
        for _, line in split_lines(path.read_text(encoding="utf-8")):
            m = HEADING.match(line)
            if not m:
                continue
            slug = slugify(m.group(2))
            count = seen.get(slug, 0)
            seen[slug] = count + 1
            found.add(slug if count == 0 else f"{slug}-{count}")
        cache[path] = found
    return cache[path]


def targets(line: str) -> list[str]:
    stripped = INLINE_CODE.sub("", line)
    found = [m.group(1) for m in INLINE_LINK.finditer(stripped)]
    ref = REFERENCE_DEF.match(stripped)
    if ref:
        found.append(ref.group(1))
    return [t[1:-1] if t.startswith("<") and t.endswith(">") else t for t in found]


def check_file(path: Path, cache: dict[Path, set[str]]) -> tuple[int, list[str]]:
    problems: list[str] = []
    count = 0
    shown = path.relative_to(ROOT).as_posix()
    for number, line in split_lines(path.read_text(encoding="utf-8")):
        for target in targets(line):
            if not target or SCHEME.match(target):
                continue
            count += 1
            raw_path, _, fragment = target.partition("#")
            dest = path if not raw_path else (path.parent / unquote(raw_path)).resolve()
            if raw_path and not dest.exists():
                problems.append(f"{shown}:{number}: missing file: {target}")
                continue
            is_markdown = dest.is_file() and dest.suffix.lower() == ".md"
            if fragment and is_markdown and unquote(fragment).lower() not in anchors(dest, cache):
                problems.append(f"{shown}:{number}: missing anchor: {target}")
    return count, problems


def markdown_files() -> list[Path]:
    files = [ROOT / name for name in TOP_LEVEL if (ROOT / name).is_file()]
    return files + sorted((ROOT / "docs").rglob("*.md"))


def main() -> int:
    cache: dict[Path, set[str]] = {}
    total = 0
    problems: list[str] = []
    files = markdown_files()
    for path in files:
        count, found = check_file(path, cache)
        total += count
        problems += found
    for line in problems:
        print(line)
    if problems:
        return 1
    print(f"checked {total} relative links in {len(files)} files: all resolve")
    return 0


if __name__ == "__main__":
    sys.exit(main())
