"""Update Fansmith from its own signed APT repository, as far as the user allows.

Modes: auto (install), download (fetch only), off (do nothing). Unset counts as off.
"""

import os
import subprocess
import sys

from . import __version__, store

STATE_DIR = "/var/lib/fansmith"
STATUS = os.path.join(STATE_DIR, "update.json")
CONFIG = os.path.join(STATE_DIR, "config.json")
SOURCE = "/etc/apt/sources.list.d/fansmith.sources"
ONLY_OURS = [
    "-o", f"Dir::Etc::sourcelist={SOURCE}",
    "-o", "Dir::Etc::sourceparts=-",
    "-o", "APT::Get::List-Cleanup=0",
]


def apt(*args, run=subprocess.run):
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C"}
    return run(["/usr/bin/apt-get", "-o", "DPkg::Lock::Timeout=300", *args], env=env,
               capture_output=True, text=True, check=True)


def candidate(run=subprocess.run):
    out = run(["/usr/bin/apt-cache", "policy", "fansmith"], env={"LC_ALL": "C"},
              capture_output=True, text=True, check=True).stdout
    values = dict(line.strip().split(": ", 1) for line in out.splitlines() if ": " in line)
    newest, installed = values.get("Candidate"), values.get("Installed")
    return newest if newest not in (None, installed, "(none)") else ""


def previous(run=subprocess.run):
    """The newest version in our repository that is older than the installed one, or ""."""
    env = {"LC_ALL": "C"}
    listed = run(["/usr/bin/apt-cache", "madison", "fansmith"], env=env, capture_output=True,
                 text=True, check=True).stdout
    installed = run(["/usr/bin/dpkg-query", "-W", "-f", "${Version}", "fansmith"], env=env,
                    capture_output=True, text=True, check=True).stdout.strip()

    def older(a, b):
        return run(["/usr/bin/dpkg", "--compare-versions", a, "lt", b], env=env,
                   capture_output=True, check=False).returncode == 0

    best = ""
    for line in listed.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) > 1 and older(parts[1], installed) and (not best or older(best, parts[1])):
            best = parts[1]
    return best


def mode():
    try:
        return store.read_json(CONFIG).get("update_mode", "")
    except (OSError, ValueError, AttributeError):
        return ""


def rollback(run=subprocess.run):
    apt("update", *ONLY_OURS, run=run)
    version = previous(run=run)
    if not version:
        return {"available": candidate(run=run), "downloaded": False, "error": "no_previous"}
    apt("install", "-y", "--allow-downgrades", f"fansmith={version}", run=run)
    return {"available": candidate(run=run), "downloaded": False, "error": ""}


def stop_automatic_installs():
    """Otherwise the daily check would undo going back at once."""
    try:
        config = store.read_json(CONFIG)
        if config.get("update_mode") == "auto":
            store.write_json(CONFIG, {**config, "update_mode": "download"})
    except (OSError, ValueError, AttributeError):
        pass


def perform(action, chosen, run=subprocess.run):
    """action: check | timer | install | rollback. Returns the status to record."""
    if action == "rollback":
        return rollback(run=run)
    if action == "timer" and chosen not in ("auto", "download"):
        return None
    apt("update", *ONLY_OURS, run=run)
    available = candidate(run=run)
    downloaded = False
    if available and action == "install" or available and action == "timer" and chosen == "auto":
        apt("install", "--only-upgrade", "-y", "fansmith", run=run)
        available = ""
    elif available and action == "timer":
        apt("install", "--only-upgrade", "--download-only", "-y", "fansmith", run=run)
        downloaded = True
    return {"available": available, "downloaded": downloaded, "error": ""}


def main(argv):
    if len(argv) != 2 or argv[1] not in ("check", "timer", "install", "rollback"):
        print("usage: updater check|timer|install|rollback", file=sys.stderr)
        return 2
    try:
        if argv[1] == "rollback":
            # Before the downgrade, so that the restarted service reads the new mode.
            stop_automatic_installs()
        status = perform(argv[1], mode())
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", "") or str(error)
        print(detail, file=sys.stderr)
        store.write_json(STATUS, {"available": "", "downloaded": False, "error": "failed",
                                  "version": __version__})
        return 1
    if status is not None:
        store.write_json(STATUS, {**status, "version": __version__})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
