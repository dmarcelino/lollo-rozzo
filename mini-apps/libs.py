"""Fetches the libraries Mini Apps inline into app documents, at image build
only (the Dockerfile's `libs` stage): each npm tarball, checked against the
SHA-512 the Dockerfile pins (the registry's `dist.integrity`), then the one
file the service serves from it. Renovate moves the versions, and
`scripts/renovate-post-upgrade.sh mini-apps-libs` writes the matching hashes.

    python libs.py OUT_DIR NAME VERSION SHA512 MEMBER TARGET [...]
"""

from __future__ import annotations

import hashlib
import io
import re
import sys
import tarfile
import urllib.request

PACKAGE = re.compile(r"(@[a-z0-9-]+/)?[a-z0-9][a-z0-9._-]*")
VERSION = re.compile(r"[0-9]+(\.[0-9]+){1,3}")
SHA512 = re.compile(r"[0-9a-f]{128}")
FILE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")


def fetch(out: str, name: str, version: str, sha512: str, member: str, target: str) -> None:
    for value, pattern, what in (
        (name, PACKAGE, "package"),
        (version, VERSION, "version"),
        (sha512, SHA512, "SHA-512"),
        (member, FILE, "file"),
        (target, FILE, "target"),
    ):
        if not pattern.fullmatch(value) or ".." in value:
            sys.exit(f"libs.py: not a {what}: {value!r}")
    base = name.rsplit("/", 1)[-1]
    url = f"https://registry.npmjs.org/{name}/-/{base}-{version}.tgz"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read(50 * 1024 * 1024)
    got = hashlib.sha512(data).hexdigest()
    if got != sha512:
        sys.exit(f"libs.py: {name} {version}: SHA-512 {got} is not the pinned {sha512}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        f = tar.extractfile(f"package/{member}")
        if f is None:
            sys.exit(f"libs.py: {name} {version} has no file {member}")
        body = f.read()
    with open(f"{out}/{target}", "wb") as w:
        w.write(body)
    print(f"{target}: {name} {version}, {len(body)} bytes")


def main(argv: list[str]) -> None:
    if len(argv) < 7 or (len(argv) - 2) % 5:
        sys.exit(__doc__)
    out = argv[1]
    for i in range(2, len(argv), 5):
        fetch(out, *argv[i : i + 5])


if __name__ == "__main__":
    main(sys.argv)
