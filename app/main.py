"""Application startup for Sirius Focus."""

from app.cli import run
from app.core.lifecycle import AssistantLifecycle


def main():
    """Initialize SIRIUS storage and start the command-line interface."""
    lifecycle = AssistantLifecycle()
    lifecycle.start()
    try:
        run()
    finally:
        lifecycle.stop()


if __name__ == "__main__":
    main()
