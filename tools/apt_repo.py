"""Make a signed flat APT repository from .deb files.

usage: python3 tools/apt_repo.py DIRECTORY_WITH_DEBS KEY_ID
GNUPGHOME selects the keyring that holds the signing key.
"""

import email.utils
import gzip
import hashlib
import pathlib
import subprocess
import sys


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def build(directory, key):
    directory = pathlib.Path(directory)
    stanzas = []
    for deb in sorted(directory.glob("*.deb")):
        control = subprocess.run(["dpkg-deb", "-f", str(deb)], check=True, capture_output=True,
                                 text=True).stdout.rstrip("\n")
        data = deb.read_bytes()
        stanzas.append(f"{control}\nFilename: ./{deb.name}\nSize: {len(data)}\n"
                       f"SHA256: {sha256(data)}\n")
    packages = "\n".join(stanzas).encode()
    files = {"Packages": packages, "Packages.gz": gzip.compress(packages, mtime=0)}
    for name, data in files.items():
        (directory / name).write_bytes(data)
    release = ("Origin: Fansmith\nLabel: Fansmith\nArchitectures: all\n"
               f"Date: {email.utils.formatdate(usegmt=True)}\nSHA256:\n")
    release += "".join(f" {sha256(d)} {len(d)} {n}\n" for n, d in files.items())
    (directory / "Release").write_text(release)
    for option, name in (("--clearsign", "InRelease"), ("--detach-sign", "Release.gpg")):
        subprocess.run(["gpg", "--batch", "--yes", "--local-user", key, "--armor", option,
                        "--output", str(directory / name), str(directory / "Release")], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
