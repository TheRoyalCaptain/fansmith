"""Refuse to push personal data. Checks tracked files and the authors of all commits."""

import re
import subprocess
import sys

NOREPLY = re.compile(r"(@users\.noreply\.github\.com|^noreply@github\.com)$")
FORBIDDEN = {
    "e-mail address": re.compile(r"[\w.+-]+@(?!users\.noreply\.github\.com|github\.com)"
                                 r"[\w-]+\.(com|net|org|nl|io)\b"),
    "home path": re.compile(r"/home/(?!<)[a-z_][\w-]*"),
    "token": re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}"),
    "private key": re.compile(r"BEGIN (PGP|OPENSSH|RSA|EC) PRIVATE KEY"),
}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def main():
    problems = []
    for line in git("log", "--all", "--format=%h %ae %ce").decode().splitlines():
        commit, *addresses = line.split()
        if not all(NOREPLY.search(a) for a in addresses):
            problems.append(f"commit {commit}: author or committer is not a noreply address")
    for name in git("ls-files", "-z").decode().split("\0"):
        if not name or name in ("LICENSE", "tools/check_repo.py"):
            continue
        text = open(name, "rb").read().decode("utf-8", "ignore")
        problems += [f"{name}: {what}" for what, rx in FORBIDDEN.items() if rx.search(text)]
    print("\n".join(problems) or "repository check passed")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
