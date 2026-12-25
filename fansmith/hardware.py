"""Discovery of temperature sensors and fans in sysfs.

Devices are identified by driver name and device path, never by hwmon number.
"""

import os
import re
from dataclasses import dataclass, field

# Drivers whose pwm interface follows the hwmon ABI and that we are willing to write to.
BOARD_DRIVERS = re.compile(
    r"^(it8[67]\d{0,3}|nct6(106|116|687|775|776|779|79\d)|f71\d{3}[a-z]*|f8000|f81\d{3}[a-z]*"
    r"|w83(627|667)[a-z]+)$"
)
CPU_DRIVERS = {"k10temp", "zenpower", "coretemp"}
GPU_DRIVERS = {"amdgpu", "radeon", "nouveau"}
DRIVE_DRIVERS = {"nvme", "drivetemp"}
LAPTOP_CHASSIS = {8, 9, 10, 11, 14, 30, 31, 32}


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def read_int(path):
    try:
        return int(read_text(path))
    except (TypeError, ValueError):
        return None


def write_int(path, value):
    """Write one sysfs attribute. Raises OSError when the driver refuses."""
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
    try:
        os.write(fd, f"{int(value)}\n".encode())
    finally:
        os.close(fd)


@dataclass
class Sensor:
    id: str
    chip: str
    label: str
    kind: str  # cpu | gpu | drive | board
    path: str
    crit: float | None = None

    def read(self):
        """Temperature in °C, or None when unreadable or implausible."""
        raw = read_int(self.path)
        if raw is None:
            return None
        value = raw / 1000
        return value if -20 < value < 125 else None


@dataclass
class Fan:
    id: str
    chip: str
    devpath: str
    channel: int
    directory: str
    controllable: bool
    reason: str = ""  # why it is read only
    is_gpu: bool = False

    def _path(self, suffix):
        return os.path.join(self.directory, suffix)

    @property
    def pwm_path(self):
        return self._path(f"pwm{self.channel}")

    @property
    def enable_path(self):
        return self._path(f"pwm{self.channel}_enable")

    def rpm(self):
        return read_int(self._path(f"fan{self.channel}_input"))

    def percent(self):
        raw = read_int(self.pwm_path)
        return None if raw is None else round(raw * 100 / 255)

    def snapshot(self):
        """The current state, exactly as needed to put it back."""
        enable, pwm = read_int(self.enable_path), read_int(self.pwm_path)
        if enable is None or pwm is None:
            raise OSError(f"cannot read the state of {self.id}")
        return {"enable": enable, "pwm": pwm}

    def set_percent(self, percent):
        raw = round(max(0, min(100, percent)) * 255 / 100)
        enable = read_int(self.enable_path)
        # it87 reports a manual channel at 100 % as mode 0 ("full speed").
        if enable != 1 and not (enable == 0 and raw == 255 and self.chip.startswith("it8")):
            write_int(self.enable_path, 1)
        write_int(self.pwm_path, raw)

    def restore(self, snapshot):
        """Put the original state back. Raises OSError if that fails.

        The mode that was read is written back unchanged: its meaning differs per driver
        (on older AMD cards 0 is automatic and 2 is not).
        """
        enable = snapshot["enable"]
        write_int(self.enable_path, enable)
        if enable == 1:
            write_int(self.pwm_path, snapshot["pwm"])
        if read_int(self.enable_path) != enable:
            raise OSError(f"{self.id} did not accept mode {enable}")

    def full_speed(self):
        try:
            self.set_percent(100)
        except OSError:
            if self.is_gpu:  # enable=0 does not mean full speed on every GPU
                raise
            write_int(self.enable_path, 0)

    def restore_or_full_speed(self, snapshot):
        """Returns True when the original state is back, False when the fan runs at 100 %."""
        try:
            self.restore(snapshot)
            return True
        except (OSError, KeyError, TypeError):
            self.full_speed()
            return False


@dataclass
class Hardware:
    fans: dict = field(default_factory=dict)
    sensors: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)

    def first_sensor(self, kind):
        """The preferred sensor of a kind, e.g. Tctl for the CPU."""
        preferred = {"cpu": ("Tctl", "Tdie", "Package id 0"), "gpu": ("edge",)}.get(kind, ())
        candidates = [s for s in self.sensors.values() if s.kind == kind]
        for label in preferred:
            for sensor in candidates:
                if sensor.label == label:
                    return sensor
        return candidates[0] if candidates else None


def _indices(names, prefix, suffix):
    pattern = re.compile(rf"^{prefix}(\d+){suffix}$")
    return sorted(int(m.group(1)) for m in map(pattern.match, names) if m)


def discover(root="/sys"):
    hw = Hardware()
    base = os.path.join(root, "class", "hwmon")
    devices = os.path.realpath(os.path.join(root, "devices"))
    laptop = read_int(os.path.join(root, "class", "dmi", "id", "chassis_type")) in LAPTOP_CHASSIS
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        entries = []
    for entry in entries:
        directory = os.path.join(base, entry)
        full_name = read_text(os.path.join(directory, "name"))
        if not full_name:
            continue
        # Some drivers append a board id, e.g. it8688_60050607.
        chip = re.sub(r"_[0-9a-f]{8}$", "", full_name)
        link = os.path.join(directory, "device")
        if os.path.exists(link):
            devpath = os.path.relpath(os.path.realpath(link), devices)
        else:
            devpath = f"virtual/{chip}"
        names = os.listdir(directory)
        kind = ("cpu" if chip in CPU_DRIVERS else "gpu" if chip in GPU_DRIVERS
                else "drive" if chip in DRIVE_DRIVERS else "board")
        for n in _indices(names, "temp", "_input"):
            stem = os.path.join(directory, f"temp{n}")
            crit = read_int(stem + "_crit")
            sensor = Sensor(
                id=f"{chip}@{devpath}:temp{n}",
                chip=chip,
                label=read_text(stem + "_label") or f"temp{n}",
                kind=kind,
                path=stem + "_input",
                crit=crit / 1000 if crit and 0 < crit < 150000 else None,
            )
            hw.sensors[sensor.id] = sensor
        for n in _indices(names, "pwm", ""):
            fan = Fan(
                id=f"{chip}@{devpath}:pwm{n}",
                chip=chip,
                devpath=devpath,
                channel=n,
                directory=directory,
                controllable=False,
                is_gpu=chip in GPU_DRIVERS,
            )
            if laptop:
                fan.reason = "laptop"
            elif f"pwm{n}_enable" not in names:
                fan.reason = "no_mode_switch"
            elif chip == "amdgpu" and os.path.isdir(os.path.join(directory, "device", "gpu_od",
                                                                   "fan_ctrl")):
                fan.reason = "gpu_firmware_curve"
            elif chip != "amdgpu" and not BOARD_DRIVERS.match(chip):
                fan.reason = "unsupported_driver"
            else:
                fan.controllable = True
            hw.fans[fan.id] = fan
    if laptop:
        hw.notes.append("laptop")
    if not any(f.controllable and not f.is_gpu for f in hw.fans.values()) and not laptop:
        hw.notes.append("no_board_fans")
    if hw.first_sensor("cpu") is None:
        hw.notes.append("no_cpu_sensor")
        for fan in hw.fans.values():
            fan.controllable, fan.reason = False, "no_cpu_sensor"
    return hw
