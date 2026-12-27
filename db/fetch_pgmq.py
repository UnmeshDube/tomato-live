"""Verify the uncompressed upstream SQL and control files before installing them."""

from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen

SOURCE = "https://raw.githubusercontent.com/pgmq/pgmq/v1.13.2/pgmq-extension/"
FILES = {
    "pgmq.control": (
        "pgmq.control",
        "1da1dd91302f34c233894ff4325c2e7a50c179ebe5f30221dffef9dfb5d20dfe",
    ),
    "sql/pgmq.sql": (
        "pgmq--1.13.2.sql",
        "35917a3c256ff13bbeced16852f92cbbc81531529a7ca611bef4376093d593bf",
    ),
}


def fetch(directory: Path) -> None:
    directory.mkdir(exist_ok=True)
    for path, (name, expected) in FILES.items():
        request = Request(SOURCE + path, headers={"Accept-Encoding": "identity"})
        with urlopen(request, timeout=30) as response:
            content = response.read()
        if sha256(content).hexdigest() != expected:
            raise ValueError(f"Checksum failed for {path}")
        (directory / name).write_bytes(content)


if __name__ == "__main__":
    fetch(Path("extensions"))
