"""Jinja2 environment for the generated scripts. Templates take parameters and make no
decisions; every value is rendered as a Python literal by the caller (repr)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jinja2

TEMPLATES = Path(__file__).parent / "templates"
_ENV = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES),
                          undefined=jinja2.StrictUndefined, keep_trailing_newline=True,
                          autoescape=False)


def render(name: str, **params: Any) -> str:
    return _ENV.get_template(name).render(**params)


def vs_env() -> dict[str, str]:
    """PYTHONPATH for scripts run under DVDUP_VS_PYTHON, so they can import dvdup.vs."""
    return {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}
