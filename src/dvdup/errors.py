"""Exceptions that the CLI maps to exit codes (Design -> Package and CLI)."""

from __future__ import annotations


class DvdupError(Exception):
    """A stage failed. Exit code 1."""

    exit_code = 1


class NeedsHumanError(DvdupError):
    """The pipeline stopped because a human must decide (ambiguous or mixed cadence, unlabeled
    titles, a `manual` recipe, a QC hard fail). Exit code 2."""

    exit_code = 2


class ContainmentError(DvdupError):
    """A path would be written outside the work or output directory."""
