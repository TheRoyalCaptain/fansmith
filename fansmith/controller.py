"""The control loop and its safety rules. Call tick() once per second."""

import collections
import json
import os
import time
import uuid

from . import FansmithError, automation, hardware, profiles, restore, store

SENSOR_TRIES = 3       # failed readings before a fan goes to 100 %
STALL_TICKS = 6
HYSTERESIS = 3         # °C the temperature must drop before a fan slows down
RAMP_DOWN = 5          # % per tick
COOL_MARGIN = 5        # °C below critical before an emergency ends
COOL_TICKS = 10
RPM_EVERY = 3           # ticks between corrections, fans need time to spin up or down
RPM_STEP = 5            # largest correction in %
TEST_HIGH_TICKS = 6
TEST_LOW_TICKS = 8
TEST_ANSWER_TICKS = 300  # a finished test that is never answered expires
OVERRIDE_EVERY = 5       # ticks between looking for running programs and the clock
HISTORY = 600            # seconds of temperatures kept for the graph
CALIBRATE_FROM = 60      # %
CALIBRATE_STEP = 5
CALIBRATE_WAIT = 4       # ticks per step
CALIBRATE_MARGIN = 5     # added to the lowest duty at which the fan still turned
SETTINGS_FORMAT = "fansmith-settings"
TEST_START_BELOW = 65    # °C: the other fans stop during a test, so only when cool
TEST_ABORT_AT = 75
RESCAN_TICKS = 10        # finds drivers that load late


class Controller:
    def __init__(self, state_dir, run_dir, sysfs="/sys", programs=automation.running_programs,
                 clock=time.localtime):
        self.sysfs = sysfs
        self.programs, self.clock = programs, clock
        self.override = None     # (key, profile_id, kind, name) from automation
        self.dismissed = None    # an override the user overruled by picking a profile
        self.history = collections.deque(maxlen=HISTORY)
        self.rising = {}         # fan id -> ticks a higher speed has been wanted
        self.config_path = os.path.join(state_dir, "config.json")
        self.restore_path = os.path.join(run_dir, "restore.json")
        self.config, config_ok = store.load_config(self.config_path)
        self.warnings = set() if config_ok else {"config_reset"}
        self.failed_restore = restore.restore_all(self.restore_path, sysfs)
        try:
            # Fans that could not be restored keep their recorded original state.
            self.originals = dict(store.read_json(self.restore_path))
        except (OSError, ValueError, TypeError):
            self.originals = {}
        self.hw = hardware.discover(sysfs)
        self.temps = {}
        self.sensor_errors = {}
        self.duty = {}        # fan id -> [percent, temperature it was chosen at]
        self.stalls = {}
        self.stalled = set()
        self.spinning = set()  # fans seen turning; an empty header is not a stalled fan
        self.faulted = set()
        self.emergency = ""
        self.cool = 0
        self.suspended = False
        self.test = None
        self.ticks = 0

    # -- helpers -----------------------------------------------------------------------------

    def settings(self, fan_id):
        fan = self.hw.fans.get(fan_id)
        default = {"name": "", "role": "gpu" if fan and fan.is_gpu else "unknown",
                   "enabled": bool(fan and fan.controllable), "allow_stop": False, "min": 0}
        return {**default, **self.config["fans"].get(fan_id, {})}

    def floor(self, fan_id):
        s = self.settings(fan_id)
        if s["allow_stop"] and s["role"] == "case":
            return 0
        # A measured minimum can only raise the floor of the role.
        return max(profiles.FLOORS[s["role"]], s["min"])

    def _save(self):
        store.write_json(self.config_path, self.config)

    def _fan(self, fan_id):
        fan = self.hw.fans.get(fan_id)
        if fan is None:
            raise FansmithError("unknown_fan")
        return fan

    def rescan(self):
        self.hw = hardware.discover(self.sysfs)

    # -- taking and releasing fans -----------------------------------------------------------

    def _take(self, fan):
        """Record the original state before the first write. No record means no control."""
        if fan.id not in self.originals:
            original = fan.snapshot()
            store.write_json(self.restore_path, {**self.originals, fan.id: original})
            self.originals[fan.id] = original

    def _drive(self, fan, percent):
        try:
            self._take(fan)
            fan.set_percent(percent)
        except OSError:
            # Hand it back; _release() falls back to full speed.
            self.faulted.add(fan.id)
            self._release(fan.id)

    def _release(self, fan_id):
        original = self.originals.get(fan_id)
        fan = self.hw.fans.get(fan_id)
        if original is None or fan is None:
            return
        try:
            restored = fan.restore_or_full_speed(original)
        except OSError:
            restored = False
        if restored:
            del self.originals[fan_id]
            self.duty.pop(fan_id, None)
            store.write_json(self.restore_path, self.originals)
        else:
            self.faulted.add(fan_id)

    def release_all(self):
        self.test = None
        for fan_id in list(self.originals):
            self._release(fan_id)

    # -- control loop ------------------------------------------------------------------------

    def _read_sensors(self):
        self.temps = {}
        for sensor in self.hw.sensors.values():
            value = sensor.read()
            self.temps[sensor.id] = value
            self.sensor_errors[sensor.id] = 0 if value is not None else \
                self.sensor_errors.get(sensor.id, 0) + 1
        if any(not os.path.exists(s.path) for s in self.hw.sensors.values()):
            self.rescan()

    def _critical_state(self):
        cpu = self.hw.first_sensor("cpu")
        if cpu is None or self.sensor_errors.get(cpu.id, 0) >= SENSOR_TRIES:
            return "sensor"
        hot = cool = False
        for sensor in self.hw.sensors.values():
            temp = self.temps.get(sensor.id)
            if sensor.kind == "cpu":
                limit = self.config["critical"]["cpu"]
            elif sensor.kind == "gpu":
                limit = self.config["critical"]["gpu"]
            elif sensor.kind == "drive" and sensor.crit:
                limit = sensor.crit
            else:
                continue
            if temp is None:
                continue
            hot = hot or temp >= limit
            cool = cool or temp > limit - COOL_MARGIN
        if hot:
            self.cool = 0
            return "temperature"
        if self.emergency:
            self.cool = 0 if cool else self.cool + 1
            if self.cool < COOL_TICKS:
                return self.emergency
        return ""

    @property
    def effective(self):
        """The profile in force: the chosen one, unless a program or the night hours say otherwise."""
        if self.override and self.override[0] != self.dismissed:
            return self.override[1]
        return self.config["active"]

    def update_override(self):
        rules, schedule = self.config["rules"], self.config["schedule"]
        before = self.effective
        now = self.clock()
        self.override = automation.override(
            rules, schedule, self.programs() if rules else set(), now.tm_hour * 60 + now.tm_min)
        if self.override is None or self.override[0] != self.dismissed:
            self.dismissed = None
        if self.effective != before:
            self.duty.clear()

    def default_sensors(self, role):
        cpu, gpu = self.hw.first_sensor("cpu"), self.hw.first_sensor("gpu")
        # An unknown fan may well be cooling the graphics card, so it watches both.
        chosen = {"gpu": [gpu], "case": [cpu, gpu], "unknown": [cpu, gpu]}.get(role, [cpu])
        return [s.id for s in chosen if s]

    def curve_for(self, fan_id, profile_id=None):
        """What a profile does with a fan: {sensors, points}, {percent} or {rpm}.

        None for the BIOS profile.
        """
        profile_id = profile_id or self.effective
        if profile_id == "auto":
            return None
        role = self.settings(fan_id)["role"]
        custom = self.config["profiles"].get(profile_id)
        entry = custom["fans"].get(fan_id) if custom else None
        if entry:
            if "points" not in entry:
                return dict(entry)
            return {"sensors": entry["sensors"] or self.default_sensors(role),
                    "points": entry["points"]}
        base = custom["base"] if custom else profile_id
        return {"sensors": self.default_sensors(role),
                "points": profiles.builtin_points(base, role)}

    def _target(self, fan_id, curve):
        """Duty for a fan from its curve, or 100 when a chosen sensor is missing or broken."""
        values = []
        for sensor_id in curve["sensors"]:
            value = self.temps.get(sensor_id)
            if value is not None:
                values.append(value)
            elif sensor_id not in self.hw.sensors or \
                    self.sensor_errors.get(sensor_id, 0) >= SENSOR_TRIES:
                return 100, None
        previous = self.duty.get(fan_id)
        if not values or len(values) < len(curve["sensors"]):
            return (previous[0] if previous else 100), None  # short glitch: hold
        temp = max(values)
        wanted = max(self.floor(fan_id), round(profiles.interpolate(curve["points"], temp)))
        delay = self.config["delay"]
        if previous and delay and wanted > previous[0] \
                and temp < self.config["critical"]["cpu"] - 10:
            # Ignore short spikes; near the limit react at once.
            self.rising[fan_id] = self.rising.get(fan_id, 0) + 1
            if self.rising[fan_id] <= delay:
                return previous[0], previous[1]
        else:
            self.rising.pop(fan_id, None)
        if previous and previous[1] is not None and wanted < previous[0]:
            if temp > previous[1] - HYSTERESIS:
                return previous[0], previous[1]
            wanted = max(wanted, previous[0] - RAMP_DOWN)
        return wanted, temp

    def _towards_rpm(self, fan, wanted):
        """Nudge the duty until the tachometer reads the wanted speed."""
        rpm = fan.rpm()
        if rpm is None:
            return 100  # no feedback: never guess a speed
        floor = self.floor(fan.id)
        if fan.id not in self.duty:
            current = fan.percent()
            return max(floor, 50 if current is None else current)
        percent = self.duty[fan.id][0]
        error = wanted - rpm
        if self.ticks % RPM_EVERY == 0 and abs(error) > max(30, wanted * 0.03):
            step = max(1, min(RPM_STEP, round(abs(error) / 50)))
            percent += step if error > 0 else -step
        return max(floor, min(100, percent))

    def _check_stall(self, fan, percent):
        rpm = fan.rpm()
        if self.settings(fan.id)["role"] == "case" or rpm is None or percent <= 0:
            return False
        if rpm > 0:
            self.spinning.add(fan.id)
            self.stalls[fan.id] = 0
            return fan.id in self.stalled
        if fan.id not in self.spinning:
            return False
        self.stalls[fan.id] = self.stalls.get(fan.id, 0) + 1
        if self.stalls[fan.id] >= STALL_TICKS:
            self.stalled.add(fan.id)
        return fan.id in self.stalled

    def tick(self):
        if self.suspended:
            return
        self.ticks += 1
        if self.ticks % RESCAN_TICKS == 0:
            self.rescan()
        self._read_sensors()
        self._record()
        if self.ticks % OVERRIDE_EVERY == 1:
            self.update_override()
        self.emergency = self._critical_state()
        if self.test:
            if self.emergency or self._test_too_hot(TEST_ABORT_AT):
                self.test = None
            else:
                self._test_step()
        phase = self.test["phase"] if self.test else None
        testing = self.test["fan"] if phase in ("high", "low", "calibrate") else None
        stop_others = phase in ("high", "low")
        for fan_id, fan in list(self.hw.fans.items()):
            if fan_id == testing:
                continue
            if not fan.controllable or not self.settings(fan_id)["enabled"]:
                self._release(fan_id)
                continue
            if fan_id in self.faulted:
                continue
            if stop_others:
                self._drive(fan, 0)
                self.duty.pop(fan_id, None)
                self.stalls.pop(fan_id, None)
                continue
            if self.emergency:
                self._drive(fan, 100)
                self.duty[fan_id] = [100, None]
                continue
            curve = self.curve_for(fan_id)
            if curve is None:
                self._release(fan_id)
                continue
            if "rpm" in curve:
                percent, temp = self._towards_rpm(fan, curve["rpm"]), None
            elif "percent" in curve:
                percent, temp = max(self.floor(fan_id), curve["percent"]), None
            else:
                percent, temp = self._target(fan_id, curve)
            if self._check_stall(fan, percent):
                percent, temp = 100, None
            self.duty[fan_id] = [percent, temp]
            self._drive(fan, percent)

    def _record(self):
        def hottest(kind):
            values = [self.temps[s.id] for s in self.hw.sensors.values()
                      if s.kind == kind and self.temps.get(s.id) is not None]
            return max(values) if values else None
        self.history.append((hottest("cpu"), hottest("gpu")))

    def get_history(self):
        return {"cpu": [h[0] for h in self.history], "gpu": [h[1] for h in self.history]}

    # -- testing a fan -----------------------------------------------------------------------

    def _test_too_hot(self, limit):
        for sensor in self.hw.sensors.values():
            temp = self.temps.get(sensor.id)
            if sensor.kind in ("cpu", "gpu") and temp is not None \
                    and temp >= min(limit, self.config["critical"][sensor.kind] - 10):
                return True
        return False

    def start_test(self, fan_id):
        """Run a fan at full speed, then slowly, so the user can see and hear it respond.

        Meanwhile every other controlled fan stops, CPU fan and pump included, so that the
        tested one can be told apart. This lasts seconds and only happens while cool.
        """
        fan = self._fan(fan_id)
        if not fan.controllable:
            raise FansmithError("read_only")
        if self.test and not self.test["phase"] == "done":
            raise FansmithError("test_running")
        self._read_sensors()
        if self._critical_state() or self._test_too_hot(TEST_START_BELOW):
            raise FansmithError("too_hot")
        self.faulted.discard(fan_id)
        self._release(fan_id)
        self.test = {"fan": fan_id, "phase": "high", "ticks": 0, "rpm_high": None, "rpm_low": None}

    def _test_step(self):
        test = self.test
        fan = self.hw.fans.get(test["fan"])
        if fan is None:
            self.test = None
            return
        test["ticks"] += 1
        if test["phase"] == "calibrate":
            self._calibrate_step(fan)
            return
        if test["phase"] in ("done", "measured"):
            if test["ticks"] > TEST_ANSWER_TICKS:
                self.test = None
            return
        low = max(30, profiles.FLOORS[self.settings(fan.id)["role"]])
        self._drive(fan, 100 if test["phase"] == "high" else low)
        if fan.id in self.faulted:
            self.test = None
        elif test["phase"] == "high" and test["ticks"] >= TEST_HIGH_TICKS:
            test.update(phase="low", ticks=0, rpm_high=fan.rpm())
        elif test["phase"] == "low" and test["ticks"] >= TEST_LOW_TICKS:
            test.update(phase="done", ticks=0, rpm_low=fan.rpm())
            self._release(fan.id)

    def start_calibration(self, fan_id):
        """Step a fan down to find where it stops turning. Only case fans go all the way down."""
        fan = self._fan(fan_id)
        if not fan.controllable:
            raise FansmithError("read_only")
        if not fan.rpm():
            raise FansmithError("no_tachometer")
        if self.test and self.test["phase"] not in ("done", "measured"):
            raise FansmithError("test_running")
        self._read_sensors()
        if self._critical_state() or self._test_too_hot(TEST_START_BELOW):
            raise FansmithError("too_hot")
        self.faulted.discard(fan_id)
        role = self.settings(fan_id)["role"]
        lowest = 0 if role == "case" else profiles.FLOORS[role]
        start = max(CALIBRATE_FROM, lowest)
        self.test = {"fan": fan_id, "phase": "calibrate", "ticks": 0, "duty": start,
                     "lowest": lowest, "spinning": None, "minimum": None, "stopped": False}

    def _calibrate_step(self, fan):
        test = self.test
        self._drive(fan, test["duty"])
        if fan.id in self.faulted:
            self.test = None
            return
        if test["ticks"] < CALIBRATE_WAIT:
            return
        rpm = fan.rpm()
        stopped = not rpm
        if not stopped:
            test["spinning"] = test["duty"]
            if test["duty"] > test["lowest"]:
                test.update(duty=max(test["lowest"], test["duty"] - CALIBRATE_STEP), ticks=0)
                return
        if test["spinning"] is None:
            self.test = None  # never turned: nothing learned
        else:
            minimum = min(100, test["spinning"] + CALIBRATE_MARGIN) if stopped else 0
            self.config["fans"][fan.id] = {**self.settings(fan.id), "min": minimum}
            self._save()
            test.update(phase="measured", ticks=0, minimum=minimum, stopped=stopped)
        self.duty.pop(fan.id, None)
        self.stalls.pop(fan.id, None)
        self._release(fan.id)

    def confirm_test(self, fan_id, responded, role="unknown", name="", allow_stop=False):
        """Store what the user saw during a finished test: a fan that did not respond is left alone."""
        if not self.test or self.test["fan"] != fan_id or self.test["phase"] != "done":
            raise FansmithError("test_first")
        settings = {**self.settings(fan_id),
                    "name": profiles.clean_name(name, allow_empty=True), "role": role,
                    "enabled": responded is True, "allow_stop": allow_stop is True and role == "case"}
        if role not in profiles.ROLES:
            raise FansmithError("invalid_role")
        self.config["fans"][fan_id] = settings
        self.test = None
        self.stalled.discard(fan_id)
        self._save()

    def cancel_test(self):
        if self.test:
            self._release(self.test["fan"])
            self.test = None

    # -- settings ----------------------------------------------------------------------------

    def set_fan_name(self, fan_id, name):
        self._fan(fan_id)
        self.config["fans"][fan_id] = {**self.settings(fan_id),
                                       "name": profiles.clean_name(name, allow_empty=True)}
        self._save()

    def set_fan_role(self, fan_id, role, allow_stop=False):
        self._fan(fan_id)
        if role not in profiles.ROLES:
            raise FansmithError("invalid_role")
        self.config["fans"][fan_id] = {**self.settings(fan_id), "role": role,
                                       "allow_stop": allow_stop is True and role == "case"}
        self.duty.pop(fan_id, None)
        self._save()

    def disable_fan(self, fan_id):
        self._fan(fan_id)
        self.config["fans"][fan_id] = {**self.settings(fan_id), "enabled": False}
        self._release(fan_id)
        self._save()

    def set_profile(self, profile_id):
        if profile_id not in profiles.BUILTIN and profile_id not in self.config["profiles"]:
            raise FansmithError("unknown_profile")
        self.config["active"] = profile_id
        # A choice by hand wins until the program ends or the night hours are over.
        self.dismissed = self.override[0] if self.override else None
        self.duty.clear()
        self.faulted.clear()
        self.stalled.clear()
        self.stalls.clear()
        if profile_id == "auto":
            self.release_all()
        self._save()

    def save_profile(self, data):
        clean = profiles.validate_profile(data)
        profile_id = data.get("id")
        if profile_id is None:
            if len(self.config["profiles"]) >= profiles.MAX_PROFILES:
                raise FansmithError("too_many_profiles")
            profile_id = "custom-" + uuid.uuid4().hex[:12]
        elif profile_id not in self.config["profiles"]:
            raise FansmithError("unknown_profile")
        self.config["profiles"][profile_id] = clean
        self.duty.clear()
        self._save()
        return profile_id

    def delete_profile(self, profile_id):
        if profile_id not in self.config["profiles"]:
            raise FansmithError("unknown_profile")
        if self.config["active"] == profile_id:
            self.set_profile("balanced")
        del self.config["profiles"][profile_id]
        self.config["rules"] = [r for r in self.config["rules"] if r["profile_id"] != profile_id]
        if self.config["schedule"]["profile_id"] == profile_id:
            self.config["schedule"] = dict(automation.NO_SCHEDULE)
        self.update_override()
        self._save()

    def export_profile(self, profile_id):
        if profile_id not in self.config["profiles"]:
            raise FansmithError("unknown_profile")
        return profiles.export_profile(self.config["profiles"][profile_id])

    def import_profile(self, text):
        return self.save_profile(profiles.import_profile(text))

    def set_critical(self, cpu, gpu):
        for value, high in ((cpu, 95), (gpu, 100)):
            if isinstance(value, bool) or not isinstance(value, int) or not 60 <= value <= high:
                raise FansmithError("invalid_limit")
        self.config["critical"] = {"cpu": cpu, "gpu": gpu}
        self._save()

    def set_update_mode(self, mode):
        if mode not in store.UPDATE_MODES[1:]:
            raise FansmithError("invalid_mode")
        self.config["update_mode"] = mode
        self._save()

    def _profile_ids(self):
        return (*profiles.BUILTIN, *self.config["profiles"])

    def set_delay(self, seconds):
        if isinstance(seconds, bool) or not isinstance(seconds, int) or not 0 <= seconds <= 30:
            raise FansmithError("invalid_limit")
        self.config["delay"] = seconds
        self._save()

    def set_schedule(self, schedule):
        self.config["schedule"] = automation.validate_schedule(schedule, self._profile_ids())
        self.dismissed = None
        self.update_override()
        self._save()

    def set_rules(self, rules):
        self.config["rules"] = automation.validate_rules(rules, self._profile_ids())
        self.dismissed = None
        self.update_override()
        self._save()

    def export_settings(self):
        return json.dumps({"format": SETTINGS_FORMAT, "version": 1, "settings": self.config},
                          indent=2)

    def import_settings(self, text):
        """Replace all settings by a backup, except what updates are allowed to do."""
        if not isinstance(text, str) or len(text) > profiles.MAX_IMPORT:
            raise FansmithError("invalid_import")
        try:
            data = json.loads(text)
            if data.get("format") != SETTINGS_FORMAT or data.get("version") != 1:
                raise FansmithError("invalid_import")
            config = store.parse_config(data["settings"])
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError,
                FansmithError) as error:
            raise FansmithError("invalid_import") from error
        config["update_mode"] = self.config["update_mode"]
        self.release_all()
        self.config = config
        self.duty.clear()
        self.dismissed = None
        self.update_override()
        self._save()

    # -- lifecycle ---------------------------------------------------------------------------

    def suspend(self):
        self.release_all()
        self.suspended = True

    def resume(self):
        self.suspended = False
        self.duty.clear()
        self.faulted.clear()
        self.stalled.clear()
        self.stalls.clear()
        self.sensor_errors.clear()
        self.rescan()

    def stop(self):
        self.release_all()

    # -- state for the app -------------------------------------------------------------------

    def state(self):
        fans = []
        for fan_id, fan in self.hw.fans.items():
            fans.append({
                "id": fan_id, "chip": fan.chip, "channel": fan.channel,
                "controllable": fan.controllable, "reason": fan.reason,
                "rpm": fan.rpm(), "percent": fan.percent(), "floor": self.floor(fan_id),
                "faulted": fan_id in self.faulted, "stalled": fan_id in self.stalled,
                "curve": self.curve_for(fan_id), **self.settings(fan_id),
            })
        sensors = [{"id": s.id, "chip": s.chip, "label": s.label, "kind": s.kind,
                    "temp": self.temps.get(s.id)} for s in self.hw.sensors.values()]
        listed = [{"id": i, "builtin": True} for i in profiles.BUILTIN]
        listed += [{"id": i, "builtin": False, **p} for i, p in self.config["profiles"].items()]
        warnings = set(self.warnings) | set(self.hw.notes)
        if self.failed_restore:
            warnings.add("restore_failed")
        return {
            "active": self.config["active"], "effective": self.effective,
            "override": None if not self.override or self.override[0] == self.dismissed else
            {"kind": self.override[2], "name": self.override[3]},
            "delay": self.config["delay"], "schedule": self.config["schedule"],
            "rules": self.config["rules"], "profiles": listed, "fans": fans, "sensors": sensors,
            "emergency": self.emergency, "warnings": sorted(warnings), "test": self.test,
            "critical": self.config["critical"], "update_mode": self.config["update_mode"],
        }
