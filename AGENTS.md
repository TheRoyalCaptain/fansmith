# Fansmith: notes for agents

Fan control app for Ubuntu (24.04+). GPL-3.0-or-later. Chat with the maintainer in Dutch; code,
commits and docs in English (README also has a Dutch version).

## Decisions
- Own project instead of forking FanPilot or CoolerControl (GNOME look, Dutch, APT auto-update).
  Ideas only, no code copied. If that changes, credit the source.
- Python 3.12+, GTK4 + libadwaita (>= 1.5), no python3-gi-cairo (curve editor uses Gtk.Snapshot).
- Root service `fansmith.service` on the D-Bus system bus, authorised by polkit. The app never
  runs as root and the service never accepts file paths.
- Updates: signed flat APT repository on GitHub Pages. User picks auto / download only / off.
  Unset means off until the first-run dialog is answered.
- No build dependencies beyond the stdlib and dpkg-deb (own .mo compiler and APT index writer).

- Supported fans are controlled without testing them first (maintainer's choice, replaces the
  original "enable and test first" rule). The default profile stays Automatic (BIOS).

## Rules
- Every sudo command, driver install, first real fan write and every release needs the
  maintainer's approval.
- Never use force_id, fix_pwm_polarity, ignore_resource_conflict or acpi_enforce_resources=lax.
- Commits use the GitHub noreply address. Run `tools/check_repo.py` before every push.
- Never run code from other people's pull requests; never merge them without approval.
- Develop and test against simulated hardware (`fansmith/demo.py`).

## Test PC
- Gigabyte B550 GAMING X (IT8688E, `it87` DKMS already installed), AMD Ryzen, R9 270X (SI).
- The graphics card's own fan is broken; a case fan cools it (role "gpu"). 8 case fans + that
  one + 2 CPU fans are spread over 5 headers.
- SI quirk: amdgpu `pwm1_enable` 0 means automatic; writing 2 does NOT. Always restore the exact
  value read, and use enable=1 + pwm=255 for full speed.

## Status
- [x] Core, service, app, tests (simulated hardware)
- [x] .deb, APT repository, CI, release workflow
- [ ] Install and verify on the test PC. Approved: installing from the release and driving the real
      fans. Still to check: every fan responds, BIOS switch-back, suspend, polkit dialogs.
- [x] v0.1.0-beta.1 released 2026-12-25; download, checksum and APT repository verified.
- [x] v0.1.0-beta.2 released 2026-12-25.
- [x] Update through the app verified on the test PC (beta1 -> beta2).
- [x] v0.1.0-beta.3 released 2026-12-25 (restart and quit buttons).
- [x] v0.1.0-beta.4 released 2026-12-25 (more controls and the features from user reports).
- [ ] On the test PC: Automatic (BIOS) switch-back, suspend, role "gpu" on pwm4.
- [ ] README "Verified on real hardware" once those are done.
- [x] Real fan control confirmed on all 5 board headers (beta1). pwm4 is most likely the case fan
      that cools the graphics card: it needs role "gpu".

## Layout and commands
- `fansmith/`: hardware, controller (safety), service (D-Bus), restore, updater, app/.
- `pytest`; `python3 -m fansmith.app.main --demo [--screenshot DIR]`; `python3 tools/build_deb.py`.
- Merge pull requests locally (`git merge --no-ff`) so merge commits carry the noreply address.
- Signing key: `~/.local/share/fansmith-signing` (GNUPGHOME), public part in `data/`, private part
  also in the `release` environment secret `APT_SIGNING_KEY`. Never commit it.
- Releases: push tag `vX.Y.Z-beta.N` after approval; bump `__version__` and the metainfo first.
- Not yet: RDNA3+ fan curves, NVIDIA, USB coolers.
- A fan test stops all other controlled fans, CPU and pump too (maintainer's request); only
  below 65 °C, aborted at 75 °C.

## Built from user reports (0.1.0~beta4)
Rules per program and night mode (service, `automation.py`), notifications (app, `alerts.py`),
calibration, response delay, history graph, Fahrenheit, settings backup, hardware report,
going back a version. None of these is verified on real hardware yet.
