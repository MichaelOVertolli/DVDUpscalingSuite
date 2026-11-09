"""Safe output names for disc-derived strings (Design -> Security constraints)."""

from __future__ import annotations

import re

from dvdup.errors import DvdupError

MAX_LEN = 200
_DISALLOWED = re.compile(r"[^A-Za-z0-9 ._'()&,-]")
_SPACES = re.compile(r" {2,}")


def safe_name(raw: str) -> str:
    """Return `raw` reduced to the whitelist ``[A-Za-z0-9 ._'()&,-]``.

    Any other character becomes a space; runs of spaces collapse to one; leading ``-``, ``.`` and
    spaces are stripped (no option-like or hidden names), as are trailing spaces; the result is cut
    to 200 characters. Raises DvdupError when nothing is left: a name is never empty.
    """
    name = _DISALLOWED.sub(" ", raw)
    name = _SPACES.sub(" ", name).strip(" ")
    name = name.lstrip("-. ")
    name = name[:MAX_LEN].rstrip(" ")
    if not name:
        raise DvdupError(f"name {raw!r} has no usable characters after sanitizing")
    return name
