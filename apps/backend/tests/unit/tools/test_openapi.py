"""python -m mieru.tools.openapi: the api's OpenAPI JSON on stdout, connecting to nothing."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from mieru.core.config import Settings

SETTINGS_ENV_VARS = [name.upper() for name in Settings.model_fields]

# Port 1 has nothing listening: a tool that opened a connection would fail
UNREACHABLE = {
  "DATABASE_URL": "postgresql+asyncpg://mieru:mieru@localhost:1/mieru",
  "REDIS_URL": "redis://localhost:1/15",
  "CLICKHOUSE_URL": "http://mieru:mieru@localhost:1/mieru",
}


def run_tool(cwd: Path, env_name: str) -> subprocess.CompletedProcess[str]:
  """Run the tool in a fresh Python, with only the settings given here and no .env to find."""
  env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_VARS}
  env.update(UNREACHABLE, ENV=env_name, GIT_SHA="test-sha")
  return subprocess.run(
    [sys.executable, "-m", "mieru.tools.openapi"],
    cwd=cwd,
    env=env,
    capture_output=True,
    text=True,
    timeout=60,
    check=False,
  )


def schema_from(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
  assert result.returncode == 0, result.stderr
  parsed: dict[str, Any] = json.loads(result.stdout)
  return parsed


def test_the_tool_prints_the_api_schema_with_no_store_running(tmp_path: Path) -> None:
  schema = schema_from(run_tool(tmp_path, "test"))

  assert schema["openapi"].startswith("3.")
  assert "post" in schema["paths"]["/api/v1/auth/login"]
  assert {"get", "post"} <= set(schema["paths"]["/api/v1/sites"])
  assert "Me" in schema["components"]["schemas"]


@pytest.mark.parametrize("env_name", ["local", "prod"])
def test_the_schema_is_the_same_in_every_env(tmp_path: Path, env_name: str) -> None:
  # prod turns the docs URL off; the printed schema must not change with it
  assert schema_from(run_tool(tmp_path, env_name)) == schema_from(run_tool(tmp_path, "test"))
