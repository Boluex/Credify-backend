#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

HOST="127.0.0.1"
PORT="8000"
WITH_FINERACT="false"
ENABLE_WEB_CORS="false"
FORCE_SYNC="false"
STOP_ONLY="false"

usage() {
  cat <<'EOF'
Usage: ./scripts/start_backend.sh [OPTIONS]

Start Credify backend services (PostgreSQL, Redis, migrations, optional Fineract,
ADB port forwarding if a USB Android device is attached, and FastAPI on 127.0.0.1:8000).

Options:
  --with-fineract   Also start the isolated local Fineract stack and wait until healthy
  --web             Allow Flutter web dev origin http://localhost:3000 via CORS
  --host HOST       Bind host for uvicorn (default: 127.0.0.1)
  --port PORT       Bind port for uvicorn (default: 8000)
  --sync            Run uv sync --locked before starting
  --stop            Stop Credify Docker Compose services and exit
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-fineract)
      WITH_FINERACT="true"
      shift
      ;;
    --web)
      ENABLE_WEB_CORS="true"
      shift
      ;;
    --host)
      [[ $# -ge 2 ]] || { echo "Error: --host requires a value" >&2; exit 2; }
      HOST="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || { echo "Error: --port requires a value" >&2; exit 2; }
      PORT="$2"
      shift 2
      ;;
    --sync)
      FORCE_SYNC="true"
      shift
      ;;
    --stop)
      STOP_ONLY="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1 || PORT > 65535 )); then
  echo "Error: invalid port '$PORT'" >&2
  exit 2
fi

for cmd in docker uv python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command '$cmd' was not found in PATH." >&2
    exit 1
  fi
done

if ! docker info >/dev/null 2>&1; then
  echo "Error: Docker daemon is not running or is not accessible to the current user." >&2
  exit 1
fi

cd "$BACKEND_DIR"

if [[ "$STOP_ONLY" == "true" ]]; then
  echo "Stopping Credify PostgreSQL and Redis containers..."
  docker compose stop
  if [[ -f ".env.fineract" && -f "infrastructure/fineract/compose.yml" ]]; then
    echo "Stopping Credify isolated Fineract containers..."
    docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml stop
  fi
  echo "Done."
  exit 0
fi

if [[ "$FORCE_SYNC" == "true" || ! -d ".venv" ]]; then
  echo "Syncing Python dependencies..."
  uv sync --locked
fi

if [[ ! -f ".env" ]]; then
  echo "Initializing local backend configuration..."
  python3 scripts/init_local_env.py
fi

echo "Starting Credify PostgreSQL and Redis..."
docker compose up -d --wait postgres redis

echo "Running database migrations..."
uv run --locked alembic upgrade head

echo "Checking the pinned liveness model..."
uv run --locked python scripts/init_liveness_model.py

if [[ "$WITH_FINERACT" == "true" ]]; then
  if [[ ! -f ".env.fineract" || ! -f ".local/fineract/server.p12" ]]; then
    echo "Error: Fineract local environment is not initialized." >&2
    echo "Run from backend/:" >&2
    echo "  uv run python scripts/init_fineract_env.py" >&2
    echo "  docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml up -d" >&2
    echo "  uv run python scripts/check_fineract.py --wait 180" >&2
    echo "  uv run python scripts/setup_fineract_demo.py --rotate-initial-password --seed-demo" >&2
    exit 1
  fi
  echo "Starting isolated local Fineract stack..."
  docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml up -d
  uv run --locked python scripts/check_fineract.py --wait 180
fi

if command -v adb >/dev/null 2>&1; then
  mapfile -t ADB_DEVICES < <(adb devices | awk '$2=="device" {print $1}')
  if (( ${#ADB_DEVICES[@]} > 0 )); then
    for serial in "${ADB_DEVICES[@]}"; do
      if adb -s "$serial" reverse "tcp:${PORT}" "tcp:${PORT}" >/dev/null 2>&1; then
        echo "ADB reverse active for device $serial: tcp:${PORT} -> tcp:${PORT}"
      else
        echo "Warning: could not set adb reverse on device $serial." >&2
      fi
    done
  else
    echo "Note: no authorized USB/emulator ADB device detected."
    echo "      After connecting your phone via USB debugging, run: adb reverse tcp:${PORT} tcp:${PORT}"
  fi
else
  echo "Note: adb not found in PATH. If testing on a physical Android phone over USB,"
  echo "      run: adb reverse tcp:${PORT} tcp:${PORT}"
fi

if [[ "$ENABLE_WEB_CORS" == "true" && -z "${CREDIFY_CORS_ORIGINS:-}" ]]; then
  export CREDIFY_CORS_ORIGINS='["http://localhost:3000"]'
fi

echo ""
echo "Credify backend starting on http://${HOST}:${PORT}"
echo "  API base URL (phone via adb reverse): http://127.0.0.1:${PORT}/api/v1"
echo "  API base URL (Android emulator):      http://10.0.2.2:${PORT}/api/v1"
echo "  Readiness probe:                      http://${HOST}:${PORT}/api/v1/health/ready"
echo "  Swagger docs (development):           http://${HOST}:${PORT}/docs"
if [[ "$ENABLE_WEB_CORS" == "true" ]]; then
  echo "  Flutter web CORS enabled for:         http://localhost:3000"
fi
if [[ "$WITH_FINERACT" != "true" && -f ".env.fineract" ]]; then
  echo "  Fineract core:                        stopped (pass --with-fineract to start it)"
fi
echo "Press Ctrl+C to stop the API; run './scripts/start_backend.sh --stop' to stop containers."
echo ""

exec uv run --locked uvicorn app.main:create_app --factory --host "$HOST" --port "$PORT" --no-access-log
