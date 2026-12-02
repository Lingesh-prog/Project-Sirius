"""Explicit installer for the official lightweight English Vosk model."""

import hashlib
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import HTTPRedirectHandler, build_opener


NAME = "vosk-model-small-en-us-0.15"
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
MODELS = Path(__file__).resolve().parents[2] / "models"
MAX_DOWNLOAD = 48 * 1024 * 1024
MAX_UNPACKED = 120 * 1024 * 1024


class FixedSource(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise OSError("The model host redirected the download.")


def install():
    destination = MODELS / NAME
    if destination.exists():
        print("Existing Vosk model preserved:", destination)
        return
    MODELS.mkdir(exist_ok=True)
    digest = hashlib.sha256()
    count = 0
    with tempfile.TemporaryDirectory(prefix=".model-", dir=MODELS) as staging:
        staging = Path(staging)
        archive = staging / "model.zip"
        with build_opener(FixedSource()).open(URL, timeout=35) as response, archive.open("xb") as output:
            while chunk := response.read(128 * 1024):
                count += len(chunk)
                if count > MAX_DOWNLOAD:
                    raise ValueError("The model download exceeded its size limit.")
                digest.update(chunk)
                output.write(chunk)
        with zipfile.ZipFile(archive) as contents:
            members = contents.infolist()
            if len(members) > 200 or sum(member.file_size for member in members) > MAX_UNPACKED:
                raise ValueError("The model archive exceeded its extraction limits.")
            for member in members:
                parts = PurePosixPath(member.filename).parts
                if (not parts or parts[0] != NAME or any(
                    part in {".", ".."} or not re.fullmatch(r"[a-zA-Z0-9_.-]+", part) for part in parts
                ) or stat.S_ISLNK(member.external_attr >> 16)):
                    raise ValueError("The model archive contains an unsupported path.")
            contents.extractall(staging)
        extracted = staging / NAME
        if not (extracted / "am" / "final.mdl").is_file() or not (extracted / "conf" / "model.conf").is_file():
            raise ValueError("The official model archive was incomplete.")
        if destination.exists():
            raise FileExistsError("A model already exists at the destination.")
        os.rename(extracted, destination)
    print(f"Installed {NAME}: {count:,} bytes.")
    print(f"Archive SHA-256: {digest.hexdigest()}")


if __name__ == "__main__":
    install()
