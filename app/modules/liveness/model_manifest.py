"""Pinned Intel Open Model Zoo model manifest for the local demo."""

from hashlib import sha384
from pathlib import Path

URL = (
    "https://storage.openvinotoolkit.org/repositories/open_model_zoo/public/"
    "2022.1/anti-spoof-mn3/anti-spoof-mn3.onnx"
)
SIZE = 12_270_179
SHA384 = (
    "6de4534964b723397b3e8c995cadcf43bc007cc2f9930b95ae25f76adccece"
    "5d1d4d058d0b15117b9e4a9f758424f92a"
)
DEST = Path(__file__).resolve().parents[3] / ".local/liveness/anti-spoof-mn3.onnx"


def valid(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size != SIZE:
        return False
    digest = sha384()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == SHA384
