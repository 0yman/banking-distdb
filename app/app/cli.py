"""python -m app.cli init-db | serve"""
import sys
from pathlib import Path

from . import db


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "init-db":
        db.init_schema(Path(__file__).resolve().parent.parent / "db" / "schema.sql")
        print("schema applied")
    elif cmd == "serve":
        from .main import app
        app.run(host="0.0.0.0", port=8000, threaded=True)
    else:
        sys.exit("usage: python -m app.cli [init-db|serve]")


if __name__ == "__main__":
    main()
