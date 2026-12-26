"""Compatibility entry point for the Research Box service module."""
import sys

from src.research_box import service


if __name__ == "__main__":
    try:
        service.main()
    except service.rb.Rejected as exc:
        sys.exit(str(exc))
else:
    sys.modules[__name__] = service
