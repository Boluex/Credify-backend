"""Explicitly run live tests only against Credify's synthetic local core."""

import os
import subprocess
import sys

result = subprocess.run(
    ["uv", "run", "--locked", "pytest", "-m", "fineract", *sys.argv[1:]],
    env={**os.environ, "CREDIFY_RUN_FINERACT_TESTS": "1"},
    check=False,
)
sys.exit(result.returncode)
