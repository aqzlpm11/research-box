"""Compatibility entry point for the Research Box service module."""
import sys

from src.research_box import service


if __name__ == "__main__":
    service.main()
else:
    sys.modules[__name__] = service
