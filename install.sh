#!/bin/sh
# Install Fansmith from its signed APT repository.
#   wget -qO- https://raw.githubusercontent.com/TheRoyalCaptain/fansmith/main/install.sh | sudo sh
set -eu

# Everything is inside a function so that a half-downloaded script does nothing.
main() {
    base=https://raw.githubusercontent.com/TheRoyalCaptain/fansmith/main/data
    if [ "$(id -u)" -ne 0 ]; then
        echo "Run this with sudo." >&2
        exit 1
    fi
    if ! command -v apt-get >/dev/null; then
        echo "Fansmith needs Ubuntu 24.04 or newer." >&2
        exit 1
    fi
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    wget -q --https-only -O "$tmp/key" "$base/fansmith-archive-keyring.gpg"
    wget -q --https-only -O "$tmp/sources" "$base/fansmith.sources"
    install -m 0644 "$tmp/key" /usr/share/keyrings/fansmith-archive-keyring.gpg
    # Identical to the file in the package, so dpkg has nothing to ask.
    install -m 0644 "$tmp/sources" /etc/apt/sources.list.d/fansmith.sources
    apt-get update </dev/null
    apt-get install -y fansmith </dev/null
    echo "Done. Open Fansmith from the app menu."
}

main
