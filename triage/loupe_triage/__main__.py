import sys

from .cli import main

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Stopped. The same command continues the run.", file=sys.stderr)
        raise SystemExit(130)
