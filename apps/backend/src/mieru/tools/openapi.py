"""
uv run python -m mieru.tools.openapi > openapi.json

Prints the api's OpenAPI schema as JSON. The web app generates its client types from it
(`pnpm --dir apps/web api:types`). Builds the app without starting it, so it connects to
nothing: no database, Redis or ClickHouse is needed, only ENV.
"""

import json
import sys

from mieru.api.app import create_app
from mieru.core.config import get_settings


def schema_json() -> str:
  """The schema of every api route, as indented JSON with a final newline.

  `app.openapi()` builds the schema from the routes even where the docs URL is off
  (prod), so every env prints the same schema.
  """
  app = create_app(get_settings())
  return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
  sys.stdout.write(schema_json())
  return 0


if __name__ == "__main__":
  sys.exit(main())
