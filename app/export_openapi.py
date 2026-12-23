# Writes the API's OpenAPI document to a file, without starting the server or
# touching the database. The frontend generates its API types from it.
# Run with: python -m app.export_openapi --out ../fe-rollsync/openapi/openapi.json

import argparse
import json
import sys
from pathlib import Path

from app.main import createApp

JSON_INDENT = 2


def parseArgs(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.export_openapi")
    parser.add_argument("--out", required=True, type=Path, help="file to write the JSON to")
    return parser.parse_args(argv)


# The document as text: keys in route order, two-space indent, ending in a newline.
def openapiText() -> str:
    return json.dumps(createApp().openapi(), indent=JSON_INDENT, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    target: Path = parseArgs(argv).out
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(openapiText(), encoding="utf-8")
    print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
