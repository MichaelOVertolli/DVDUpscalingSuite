"""dvdup: a non-AI, cadence-aware DVD to 1080p restoration pipeline."""

__version__ = "0.1.0"


def main() -> None:
    """Console entry point: the typer app in dvdup.cli."""
    from dvdup.cli import app

    app()
