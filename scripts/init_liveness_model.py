"""Download the reviewed, pinned demo model into ignored local storage."""

from hashlib import sha384
from urllib.request import urlopen

from app.modules.liveness.model_manifest import DEST, SHA384, SIZE, URL, valid


def main() -> None:
    if valid(DEST):
        print(f"Verified model: {DEST}")
        return
    DEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = DEST.with_suffix(".download")
    digest = sha384()
    count = 0
    try:
        with urlopen(URL, timeout=30) as response, temporary.open("wb") as target:
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > SIZE:
                    raise ValueError("Model download exceeds pinned size")
                digest.update(chunk)
                target.write(chunk)
        if count != SIZE or digest.hexdigest() != SHA384:
            raise ValueError("Model size or checksum did not match reviewed manifest")
        temporary.replace(DEST)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Verified model: {DEST}")


if __name__ == "__main__":
    main()
