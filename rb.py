"""Compatibility entry point for the Research Box rb module."""
import sys

from src.research_box import rb


if __name__ == "__main__":
    rb.cli(rb.main)
else:
    sys.modules[__name__] = rb
