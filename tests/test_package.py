"""The .deb has what it needs, and APT accepts our signed repository (no root needed)."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


@unittest.skipUnless(shutil.which("dpkg-deb") and shutil.which("gpg"), "needs dpkg-deb and gpg")
class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import build_deb
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.deb = build_deb.build(cls.tmp / "repo")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_contents(self):
        listing = subprocess.run(["dpkg-deb", "-c", self.deb], check=True, capture_output=True,
                                 text=True).stdout
        for path in ("usr/bin/fansmith", "usr/bin/fansmith-ctl", "xdg/autostart", "fansmith.service", "fansmith-archive-keyring.gpg",
                     "locale/nl/LC_MESSAGES/fansmith.mo", "fansmith/restore.py",
                     "polkit-1/actions", "applications/", "apps/"):
            self.assertIn(path, listing)
        self.assertNotIn("__pycache__", listing)

    def test_apt_accepts_the_signed_repository_and_rejects_tampering(self):
        import apt_repo
        home = self.tmp / "gpg"
        home.mkdir(mode=0o700)
        env = {**os.environ, "GNUPGHOME": str(home), "LC_ALL": "C"}
        subprocess.run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", "test@invalid",
                        "ed25519", "sign", "1d"], env=env, check=True, capture_output=True)
        os.environ["GNUPGHOME"] = str(home)
        try:
            apt_repo.build(self.tmp / "repo", "test@invalid")
        finally:
            del os.environ["GNUPGHOME"]
        key = self.tmp / "key.gpg"
        subprocess.run(["gpg", "--batch", "--output", str(key), "--export"], env=env, check=True)
        source = self.tmp / "test.sources"
        source.write_text(f"Types: deb\nURIs: file://{self.tmp}/repo\nSuites: ./\n"
                          f"Signed-By: {key}\n")
        state, cache = self.tmp / "state", self.tmp / "cache"
        (state / "lists/partial").mkdir(parents=True)
        (cache / "archives/partial").mkdir(parents=True)
        options = ["-o", f"Dir::Etc::sourcelist={source}", "-o", "Dir::Etc::sourceparts=-",
                   "-o", f"Dir::State={state}", "-o", f"Dir::Cache={cache}",
                   "-o", "Debug::NoLocking=1", "-o", "APT::Update::Error-Mode=any"]

        def apt(*args):
            return subprocess.run([args[0], *options, *args[1:]], env=env, capture_output=True,
                                  text=True)

        result = apt("apt-get", "update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Candidate: 0.1.0~", apt("apt-cache", "policy", "fansmith").stdout)
        signed = self.tmp / "repo/InRelease"
        signed.write_text(signed.read_text().replace("Origin: Fansmith", "Origin: Evil"))
        shutil.rmtree(state / "lists")
        (state / "lists/partial").mkdir(parents=True)
        self.assertNotEqual(apt("apt-get", "update").returncode, 0)
