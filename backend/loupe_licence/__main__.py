"""Entry for ``python -m loupe_licence``."""
import sys

from loupe_licence.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
