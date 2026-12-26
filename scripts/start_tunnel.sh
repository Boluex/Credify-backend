#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
TUNNEL_CONTAINER="credify-cloudflared"
NETWORK_NAME="credify-dev_default"

usage() {
  cat <<'EOF'
Usage: ./scripts/start_tunnel.sh [OPTIONS]

Start Credify's full local stack (Fineract + PostgreSQL + Redis + FastAPI)
and expose FastAPI over the internet via a free Cloudflare Quick Tunnel
(no account or domain needed).

Automatically updates CREDIFY_PUBLIC_BASE_URL in backend/.env so Event
Ticketing checkout links (/pay/event/{code}) open over HTTPS on any phone.

Options:
  --stop       Stop the Cloudflare Tunnel container (leaves backend running)
  --stop-all   Stop the tunnel, Credify backend, and Fineract containers
  --url        Print the currently active Cloudflare Tunnel URL and exit
  -h, --help   Show this help message
EOF
}

extract_tunnel_url() {
  docker logs "$TUNNEL_CONTAINER" 2>&1 \
    | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' \
    | tail -n 1 || true
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stop)
      docker rm -f "$TUNNEL_CONTAINER" >/dev/null 2>&1 || true
      echo "Stopped Cloudflare Tunnel ($TUNNEL_CONTAINER)."
      exit 0
      ;;
    --stop-all)
      docker rm -f "$TUNNEL_CONTAINER" >/dev/null 2>&1 || true
      cd "$BACKEND_DIR"
      docker compose stop
      if [[ -f ".env.fineract" && -f "infrastructure/fineract/compose.yml" ]]; then
        docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml stop
      fi
      echo "Stopped Cloudflare Tunnel, Credify backend, and Fineract."
      exit 0
      ;;
    --url)
      url="$(extract_tunnel_url)"
      if [[ -n "$url" ]]; then
        echo "$url"
        exit 0
      fi
      echo "No active Cloudflare Tunnel URL found. Run ./scripts/start_tunnel.sh first." >&2
      exit 1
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

for cmd in docker python3 curl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command '$cmd' was not found in PATH." >&2
    exit 1
  fi
done

cd "$BACKEND_DIR"

if [[ ! -f ".env" ]]; then
  echo "Initializing local backend configuration..."
  python3 scripts/init_local_env.py
fi

if [[ -f ".env.fineract" && -f "infrastructure/fineract/compose.yml" ]]; then
  echo "1/4 Starting isolated Apache Fineract stack..."
  docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml up -d
  if command -v uv >/dev/null 2>&1 && [[ -d ".venv" ]]; then
    uv run --locked python scripts/check_fineract.py --wait 180
  fi
fi

echo "2/4 Starting Credify PostgreSQL, Redis, and FastAPI..."
docker compose up -d postgres redis backend

echo "    Waiting for local FastAPI readiness..."
for _ in $(seq 1 45); do
  if curl -sf http://127.0.0.1:8000/api/v1/health/ready >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
curl -sf http://127.0.0.1:8000/api/v1/health/ready >/dev/null

echo "3/4 Starting Cloudflare Quick Tunnel container ($TUNNEL_CONTAINER)..."
docker rm -f "$TUNNEL_CONTAINER" >/dev/null 2>&1 || true
docker run -d \
  --name "$TUNNEL_CONTAINER" \
  --restart unless-stopped \
  --network "$NETWORK_NAME" \
  cloudflare/cloudflared:latest \
  tunnel --no-autoupdate --url http://backend:8000 >/dev/null

TUNNEL_URL=""
for _ in $(seq 1 30); do
  TUNNEL_URL="$(extract_tunnel_url)"
  if [[ -n "$TUNNEL_URL" ]]; then
    break
  fi
  sleep 1
done

if [[ -z "$TUNNEL_URL" ]]; then
  echo "Error: Cloudflare Tunnel did not produce a URL in time. Recent logs:" >&2
  docker logs --tail 30 "$TUNNEL_CONTAINER" >&2 || true
  exit 1
fi

echo "4/4 Updating CREDIFY_PUBLIC_BASE_URL in backend/.env and refreshing backend..."
python3 - "$BACKEND_DIR/.env" "$TUNNEL_URL" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
url = sys.argv[2].rstrip("/")
lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
updated = False
out = []
for line in lines:
    if line.startswith("CREDIFY_PUBLIC_BASE_URL="):
        out.append(f"CREDIFY_PUBLIC_BASE_URL={url}")
        updated = True
    else:
        out.append(line)
if not updated:
    out.append(f"CREDIFY_PUBLIC_BASE_URL={url}")
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY

docker compose up -d backend

echo "    Verifying public HTTPS tunnel endpoint..."
TUNNEL_HOST="${TUNNEL_URL#https://}"
sleep 5
VERIFIED="false"
for _ in $(seq 1 20); do
  if curl -sf -m 8 "${TUNNEL_URL}/api/v1/health/ready" >/dev/null 2>&1; then
    VERIFIED="true"
    break
  fi
  if command -v dig >/dev/null 2>&1; then
    CF_IP="$(dig +short @1.1.1.1 "$TUNNEL_HOST" | grep -E '^[0-9.]+$' | head -n 1 || true)"
    if [[ -n "$CF_IP" ]] && curl -sf -m 8 --resolve "${TUNNEL_HOST}:443:${CF_IP}" "${TUNNEL_URL}/api/v1/health/ready" >/dev/null 2>&1; then
      VERIFIED="true"
      break
    fi
  fi
  sleep 2
done
if [[ "$VERIFIED" != "true" ]]; then
  echo "Warning: tunnel started at ${TUNNEL_URL}, but public health probe timed out (DNS may still be propagating)." >&2
fi

echo ""
echo "=================================================================="
echo " Credify is LIVE over the internet (Cloudflare Quick Tunnel)"
echo "=================================================================="
echo " Public Base URL:   ${TUNNEL_URL}"
echo " API Base URL:      ${TUNNEL_URL}/api/v1"
echo " Health Check:      ${TUNNEL_URL}/api/v1/health/ready"
echo " Swagger Docs:      ${TUNNEL_URL}/docs"
echo ""
echo " In the Credify mobile app (no USB needed):"
echo "   Tap the cloud icon on Log in, or Profile -> Server connection,"
echo "   and paste: ${TUNNEL_URL}"
echo ""
echo " Commands:"
echo "   Print current URL:   ./scripts/start_tunnel.sh --url"
echo "   Stop tunnel only:    ./scripts/start_tunnel.sh --stop"
echo "   Stop entire stack:   ./scripts/start_tunnel.sh --stop-all"
echo "=================================================================="
