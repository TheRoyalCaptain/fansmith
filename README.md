# Fansmith

Control your computer fans with profiles on Ubuntu. [Nederlandse versie](README.nl.md)

> **Beta.** Tested with simulated hardware; real-hardware results are listed below. Fan control can
> overheat a computer if something is wrong. Use it at your own risk.

![Overview](docs/screenshots/overview.png)
![Fan curve](docs/screenshots/fans.png)

*Screenshots show the built-in demo with simulated hardware.*

## Features

- Live temperatures, fan speeds and the active profile
- Ultra silent, Silent, Balanced, Performance, Max power and Automatic (BIOS), plus your own profiles with import/export
- A curve per fan with draggable points and the temperature sensors you choose
- Or a fixed percentage or target rpm, per fan or for all fans at once (ignores temperature until
  the safety limit; needs a speed reading for rpm)
- Roles (CPU cooler, pump, graphics card cooling, case fan) that decide the lowest speed
- Also from the top bar icon, a right-click on the dock icon, Ctrl+1 to Ctrl+6, or a terminal:
  `fansmith-ctl status`, `fansmith-ctl use silent`, `fansmith-ctl all 60` (bind these to your own
  shortcuts in GNOME Settings)
- Automatic switching per game or app, and a night mode
- Notifications for heat and fan problems, a temperature graph, °C or °F
- Measure each fan's lowest speed; delay against short temperature spikes
- Back up all settings, save an anonymous hardware report, go back to the previous version
- Starts in the background at login (changeable in Settings); the fans are controlled from boot
- English and Dutch, following the system language
- Updates: install automatically, download only, or not at all

## Install

Needs Ubuntu 24.04 or newer. One command in a terminal:

```sh
wget -qO- https://raw.githubusercontent.com/TheRoyalCaptain/fansmith/main/install.sh | sudo sh
```

It adds the signed APT repository and installs the app. Read [install.sh](install.sh) first if you
like. Prefer not to pipe a script into `sudo`? Download the `.deb` and `SHA256SUMS` from the
[releases page](https://github.com/TheRoyalCaptain/fansmith/releases), run `sha256sum -c SHA256SUMS`
and then `sudo apt install ./fansmith_*_all.deb`.

Open **Fansmith** from the app menu. The BIOS stays in charge until you pick a profile; then all
supported fans follow it, without any setup. Afterwards, tell Fansmith under **Fans** what each fan
cools: until then it runs at 50 % or more and follows the warmer of CPU and graphics card. Check
once that every fan responds (**Test fan**).

## Remove

```sh
sudo apt remove fansmith    # hands the fans back to the BIOS
sudo apt purge fansmith     # also deletes settings and profiles
```

## Updates

The package adds its own signed APT repository. Choose in **Settings** what happens with a new
version. Installing yourself works with the button in the app or with `sudo apt upgrade`; Ubuntu's
Software Updater may also offer the new version.

## Hardware

| Hardware | Support |
|---|---|
| ITE (`it87`), Nuvoton (`nct6775`, `nct6687`), Fintek and Winbond motherboard chips | Control |
| AMD graphics cards with the classic `pwm` interface | Control |
| AMD cards with a firmware fan curve (RX 7000 and newer), NVIDIA, Intel | Not controlled |
| Laptops | Read only |
| AIO coolers and fan hubs on USB | Not supported |

**Verified on real hardware:** nothing yet.

Fansmith never installs drivers. Many Gigabyte boards need the
[frankcrawford/it87](https://github.com/frankcrawford/it87) driver before motherboard fans appear;
follow its instructions, and with Secure Boot enabled sign the module rather than disabling
protection. Avoid `force_id`, `fix_pwm_polarity`, `ignore_resource_conflict` and
`acpi_enforce_resources=lax` unless you understand the risks.

## Safety

- The original state of a fan is recorded before the first change and put back when the service
  stops, fails or crashes. If that fails, the fan runs at 100 %.
- A failing sensor or a critical temperature means 100 %.
- CPU fans and pumps never stop, except during a fan test. A fan without a role never runs below 50 %, which may still be
  too low for some pumps (set the role to Pump for 60 %).
- While you test a fan, all other controlled fans stop for about 15 seconds, CPU fan and pump
  included. A test only starts below 65 °C and is aborted at 75 °C.
- Before sleep the fans go back to the BIOS; afterwards your profile returns.

## Known limits and risks

- A frozen kernel cannot be rescued by any program.
- Fans on a splitter or hub act as one fan, and only one of them reports its speed.
- Some fans cannot go as slow or stop as low as the curve says.
- Do not run another fan control program at the same time.
- "Automatic (BIOS)" follows the BIOS, which may not know your graphics card temperature.

## License

[GPL-3.0-or-later](LICENSE)
