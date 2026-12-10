"""Generate isolated development credentials and locally trusted TLS material."""

import os
import secrets
import string
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env.fineract"
directory = root / ".local" / "fineract"
if target.exists():
    raise SystemExit("Existing .env.fineract retained; no keys or credentials changed.")
directory.mkdir(parents=True, exist_ok=True, mode=0o700)
if any(directory.iterdir()):
    raise SystemExit(
        "TLS directory is not empty. Review existing material before generating config."
    )

keystore_password = secrets.token_hex(24)
environment = {**os.environ, "CREDIFY_DEV_KEYSTORE_PASSWORD": keystore_password}


def openssl(*arguments: str) -> None:
    result = subprocess.run(
        ["openssl", *arguments],
        cwd=directory,
        env=environment,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise SystemExit(
            "TLS generation failed. Review local material; no configuration was saved."
        )


openssl(
    "req",
    "-x509",
    "-newkey",
    "rsa:2048",
    "-nodes",
    "-days",
    "365",
    "-subj",
    "/CN=Credify local development CA",
    "-keyout",
    "ca.key",
    "-out",
    "ca.crt",
    "-addext",
    "basicConstraints=critical,CA:TRUE",
    "-addext",
    "keyUsage=critical,keyCertSign,cRLSign",
)
openssl(
    "req",
    "-newkey",
    "rsa:2048",
    "-nodes",
    "-subj",
    "/CN=localhost",
    "-keyout",
    "server.key",
    "-out",
    "server.csr",
)
extensions = directory / "server.ext"
extensions.write_text(
    "subjectAltName=DNS:localhost,DNS:fineract,IP:127.0.0.1\n"
    "basicConstraints=critical,CA:FALSE\n"
    "keyUsage=critical,digitalSignature,keyEncipherment\n"
    "extendedKeyUsage=serverAuth\n"
)
openssl(
    "x509",
    "-req",
    "-in",
    "server.csr",
    "-CA",
    "ca.crt",
    "-CAkey",
    "ca.key",
    "-CAcreateserial",
    "-days",
    "180",
    "-out",
    "server.crt",
    "-extfile",
    "server.ext",
)
openssl(
    "pkcs12",
    "-export",
    "-in",
    "server.crt",
    "-inkey",
    "server.key",
    "-certfile",
    "ca.crt",
    "-name",
    "credify-fineract",
    "-out",
    "server.p12",
    "-passout",
    "env:CREDIFY_DEV_KEYSTORE_PASSWORD",
)
for path in directory.iterdir():
    path.chmod(0o600)

api_password = list("Cr3d!")
for _ in range(32):
    alphabet = string.ascii_letters + string.digits
    api_password.append(secrets.choice(alphabet.replace(api_password[-1], "")))

content = (
    f"FINERACT_RUNTIME_UID={os.getuid()}\n"
    f"FINERACT_RUNTIME_GID={os.getgid()}\n"
    f"FINERACT_DATABASE_PASSWORD={secrets.token_hex(24)}\n"
    f"FINERACT_TENANT_MASTER_PASSWORD={secrets.token_hex(24)}\n"
    f"FINERACT_KEYSTORE_PASSWORD={keystore_password}\n"
    "CREDIFY_FINERACT_BASE_URL=https://127.0.0.1:58443/fineract-provider/api/v1/\n"
    "CREDIFY_FINERACT_TENANT=default\n"
    "CREDIFY_FINERACT_USERNAME=mifos\n"
    f"CREDIFY_FINERACT_PASSWORD={''.join(api_password)}\n"
    f"CREDIFY_FINERACT_CA_CERT={directory / 'ca.crt'}\n"
)
descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(descriptor, "w") as file:
    file.write(content)
print("Created local Fineract configuration and TLS material. No secrets displayed.")
print("API credentials require the documented initial password-rotation step before use.")
