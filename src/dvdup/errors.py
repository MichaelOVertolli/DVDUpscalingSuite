"""Exceptions that the CLI maps to exit codes (Design -> Package and CLI)."""

from __future__ import annotations

from pydantic import ValidationError


class DvdupError(Exception):
    """A stage failed. Exit code 1."""

    exit_code = 1


class NeedsHumanError(DvdupError):
    """The pipeline stopped because a human must decide (ambiguous or mixed cadence, unlabeled
    titles, a `manual` recipe, a QC hard fail). Exit code 2."""

    exit_code = 2


class ContainmentError(DvdupError):
    """A path would be written outside the work or output directory."""


EXPECTED_FAILURES = (ValidationError, KeyError, OSError)
"""Failures a user can cause (a hand-edited recipe, a missing file, an unknown key) that end as
`error: ...` with exit code 1, never a traceback."""


def failure_text(exc: BaseException) -> str:
    """One readable message for a DvdupError or an EXPECTED_FAILURES exception."""
    if isinstance(exc, ValidationError):
        errors = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                           for e in exc.errors())
        return f"{exc.error_count()} validation error(s) in {exc.title}: {errors}"
    if isinstance(exc, KeyError):
        return f"missing key {exc}"
    return str(exc)
