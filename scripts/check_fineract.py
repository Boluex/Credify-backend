"""Check the dedicated local core with verified TLS; optionally wait for startup."""

import argparse
import ssl
import time

import httpx

from app.integrations.fineract.config import FineractSettings

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--wait", type=int, default=0, choices=range(0, 301), metavar="0..300")
args = parser.parse_args()
settings = FineractSettings()
deadline = time.monotonic() + args.wait
url = settings.base_url.split("/api/v1/")[0] + "/actuator/health"
previous = None
with httpx.Client(
    verify=ssl.create_default_context(cafile=settings.ca_cert),
    timeout=httpx.Timeout(3, connect=1),
    trust_env=False,
) as client:
    while True:
        try:
            response = client.get(url)
            healthy = response.status_code == 200 and response.json().get("status") == "UP"
            state = "UP (TLS verified)" if healthy else f"not ready (HTTP {response.status_code})"
        except (httpx.HTTPError, ValueError):
            healthy, state = False, "not ready (connection or response unavailable)"
        if state != previous:
            print(state, flush=True)
            previous = state
        if healthy:
            break
        if time.monotonic() >= deadline:
            raise SystemExit(1)
        time.sleep(2)
