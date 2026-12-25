"""Build dist/fansmith_VERSION_all.deb with only the standard library and dpkg-deb."""

import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import i18n  # noqa: E402

from fansmith import APP_ID, __version__  # noqa: E402

CONTROL = """Package: fansmith
Version: {version}
Architecture: all
Maintainer: TheRoyalCaptain <85480540+TheRoyalCaptain@users.noreply.github.com>
Installed-Size: {size}
Depends: python3 (>= 3.12), python3-gi (>= 3.48), gir1.2-gtk-4.0 (>= 4.14), gir1.2-adw-1 (>= 1.5), polkitd, systemd, dbus, apt
Section: utils
Priority: optional
Homepage: https://github.com/TheRoyalCaptain/fansmith
Description: fan profiles for Linux desktops
 Live temperatures and fan speeds, built-in and custom profiles and a curve
 per fan. A root service controls the fans and gives them back to the BIOS
 when it stops; the app runs as a normal user.
"""

FILES = {
    f"data/{APP_ID}.desktop": f"usr/share/applications/{APP_ID}.desktop",
    f"data/{APP_ID}.svg": f"usr/share/icons/hicolor/scalable/apps/{APP_ID}.svg",
    f"data/{APP_ID}.metainfo.xml": f"usr/share/metainfo/{APP_ID}.metainfo.xml",
    "data/dbus.conf": f"usr/share/dbus-1/system.d/{APP_ID}.conf",
    "data/polkit.policy": "usr/share/polkit-1/actions/io.github.theroyalcaptain.fansmith.policy",
    "data/fansmith.service": "usr/lib/systemd/system/fansmith.service",
    "data/fansmith-update@.service": "usr/lib/systemd/system/fansmith-update@.service",
    "data/fansmith-update.timer": "usr/lib/systemd/system/fansmith-update.timer",
    "data/fansmith.sources": "etc/apt/sources.list.d/fansmith.sources",
    "data/fansmith-archive-keyring.gpg": "usr/share/keyrings/fansmith-archive-keyring.gpg",
    "data/fansmith.sh": "usr/bin/fansmith",
    "data/fansmith-ctl.sh": "usr/bin/fansmith-ctl",
    "data/fansmith-autostart.desktop": "etc/xdg/autostart/fansmith-autostart.desktop",
    "LICENSE": "usr/share/doc/fansmith/copyright",
}


def build(output_dir=ROOT / "dist"):
    with tempfile.TemporaryDirectory() as tmp:
        stage = pathlib.Path(tmp) / "pkg"
        for source, target in FILES.items():
            (stage / target).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, stage / target)
        package = stage / "usr/lib/python3/dist-packages/fansmith"
        shutil.copytree(ROOT / "fansmith", package, ignore=shutil.ignore_patterns("__pycache__"))
        i18n.compile_all(stage / "usr/share/locale")
        size = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) // 1024
        debian = stage / "DEBIAN"
        debian.mkdir()
        (debian / "control").write_text(CONTROL.format(version=__version__, size=size))
        (debian / "conffiles").write_text("/etc/apt/sources.list.d/fansmith.sources\n"
                                          "/etc/xdg/autostart/fansmith-autostart.desktop\n")
        for script in ("postinst", "prerm", "postrm"):
            shutil.copyfile(ROOT / "data/debian" / script, debian / script)
        executables = {stage / "usr/bin/fansmith", stage / "usr/bin/fansmith-ctl", debian / "postinst", debian / "prerm",
                       debian / "postrm"}
        for path in [stage, *stage.rglob("*")]:
            path.chmod(0o755 if path.is_dir() or path in executables else 0o644)
        output_dir = pathlib.Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        # GitHub renames assets containing "~", which would break SHA256SUMS.
        target = output_dir / f"fansmith_{__version__.replace('~', '-')}_all.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(stage), str(target)],
                       check=True, stdout=subprocess.DEVNULL)
        return target


if __name__ == "__main__":
    print(build())
