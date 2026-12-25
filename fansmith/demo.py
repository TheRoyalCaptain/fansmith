"""Simulated hardware, for tests, screenshots and `fansmith --demo`. Writes only to a temp dir."""

import math
import os

from . import hardware


def _write(directory, name, value):
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, name), "w", encoding="utf-8") as f:
        f.write(f"{value}\n")


class FakeSysfs:
    def __init__(self, root, chassis=3):
        self.root = str(root)
        self.count = 0
        self.ticks = 0
        _write(os.path.join(self.root, "class", "dmi", "id"), "chassis_type", chassis)
        os.makedirs(os.path.join(self.root, "class", "hwmon"), exist_ok=True)

    def add(self, name, devpath, files):
        """Add an hwmon device; returns its directory."""
        device = os.path.join(self.root, "devices", devpath)
        directory = os.path.join(device, "hwmon", f"hwmon{self.count}")
        _write(directory, "name", name)
        for filename, value in files.items():
            _write(directory, filename, value)
        os.symlink(device, os.path.join(directory, "device"))
        os.symlink(directory, os.path.join(self.root, "class", "hwmon", f"hwmon{self.count}"))
        self.count += 1
        return directory

    @classmethod
    def desktop(cls, root):
        """A typical desktop: AMD CPU, ITE Super I/O with five headers, older AMD card, NVMe."""
        fake = cls(root)
        fake.cpu = fake.add("k10temp", "pci0000:00/0000:00:18.3",
                            {"temp1_input": 42000, "temp1_label": "Tctl"})
        board = {"temp1_input": 31000, "temp2_input": -55000}
        for n in range(1, 6):
            board.update({f"pwm{n}": 80, f"pwm{n}_enable": 2, f"fan{n}_input": 900 + n * 40})
        fake.board = fake.add("it8688_00000000", "platform/it87.2624", board)
        fake.gpu = fake.add("amdgpu", "pci0000:00/0000:05:00.0",
                            {"temp1_input": 39000, "temp1_label": "edge", "temp1_crit": 120000,
                             "pwm1": 24, "pwm1_enable": 0})
        fake.nvme = fake.add("nvme", "pci0000:00/0000:01:00.0/nvme/nvme0",
                             {"temp1_input": 33000, "temp1_label": "Composite",
                              "temp1_crit": 84000})
        return fake

    def set(self, directory, name, value):
        _write(directory, name, value)

    def get(self, directory, name):
        return hardware.read_int(os.path.join(directory, name))

    def animate(self):
        """One step of a gentle simulation for the demo: temperatures wave, fans follow."""
        self.ticks += 1
        wave = math.sin(self.ticks / 12)
        self.set(self.cpu, "temp1_input", int(52000 + 12000 * wave))
        self.set(self.gpu, "temp1_input", int(48000 + 9000 * math.sin(self.ticks / 17)))
        for n in range(1, 6):
            if self.get(self.board, f"pwm{n}_enable") == 2:
                self.set(self.board, f"pwm{n}", 90)
            self.set(self.board, f"fan{n}_input", self.get(self.board, f"pwm{n}") * 7 + n * 23)
