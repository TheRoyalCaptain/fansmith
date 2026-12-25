"""Automatic switching, response delay, calibration, backup, history and going back a version."""

import json
import os
import time
import unittest
from unittest import mock

from test_fansmith import CASE_FAN, CPU_FAN, Base

from fansmith import FansmithError, automation, controller, report, updater

NIGHT = {"enabled": True, "start": "23:00", "end": "07:00", "profile_id": "ultra_silent"}


class Switching(Base):
    def make(self):
        self.running, self.hour = set(), 12
        return controller.Controller(
            os.path.join(self.tmp, "state"), os.path.join(self.tmp, "run"), self.sys,
            programs=lambda: self.running,
            clock=lambda: time.struct_time((2026, 1, 1, self.hour, 0, 0, 3, 1, 0)))

    def settle(self):
        self.run_ticks(controller.OVERRIDE_EVERY)

    def test_night_window_crosses_midnight(self):
        for now, expected in ((0, True), (23 * 60, True), (7 * 60, False), (12 * 60, False)):
            self.assertEqual(automation.in_window(now, 23 * 60, 7 * 60), expected)

    def test_program_switches_and_switches_back(self):
        self.c.set_rules([{"program": "Game.exe", "profile_id": "performance"}])
        self.running.add("game.exe")
        self.settle()
        self.assertEqual((self.c.effective, self.c.config["active"]), ("performance", "auto"))
        self.assertEqual(self.mode(), 1)
        self.running.clear()
        self.settle()
        self.assertEqual((self.c.effective, self.mode()), ("auto", 2))

    def test_choice_by_hand_wins_until_the_program_ends(self):
        self.c.set_rules([{"program": "game", "profile_id": "max"}])
        self.running.add("game")
        self.settle()
        self.c.set_profile("silent")
        self.settle()
        self.assertEqual(self.c.effective, "silent")
        self.running.clear()
        self.settle()
        self.running.add("game")
        self.settle()
        self.assertEqual(self.c.effective, "max")

    def test_schedule_and_program_priority(self):
        self.c.set_schedule(NIGHT)
        self.hour = 23
        self.settle()
        self.assertEqual(self.c.effective, "ultra_silent")
        self.c.set_rules([{"program": "game", "profile_id": "performance"}])
        self.running.add("game")
        self.settle()
        self.assertEqual(self.c.effective, "performance")

    def test_bad_rules_and_times_are_refused(self):
        for rules in ([{"program": "/bin/x", "profile_id": "max"}],
                      [{"program": "x", "profile_id": "nope"}], [{"program": "x"}], "x"):
            with self.assertRaises(FansmithError):
                self.c.set_rules(rules)
        with self.assertRaises(FansmithError):
            self.c.set_schedule({**NIGHT, "start": "24:00"})

    def test_deleting_a_profile_drops_its_rules(self):
        profile = self.c.save_profile({"name": "x", "fans": {}})
        self.c.set_rules([{"program": "game", "profile_id": profile}])
        self.c.delete_profile(profile)
        self.assertEqual(self.c.config["rules"], [])

    def test_running_programs_include_itself(self):
        self.assertTrue(automation.running_programs(uid=os.getuid()))


class Delay(Base):
    def setUp(self):
        super().setUp()
        self.enable(CPU_FAN, "cpu")
        self.c.set_profile("balanced")
        self.c.set_delay(3)
        self.cpu(40)
        self.run_ticks()

    def test_short_spike_is_ignored_but_lasting_heat_is_not(self):
        self.cpu(70)
        self.run_ticks(3)
        self.assertEqual(self.pwm(), round(40 * 2.55))
        self.run_ticks()
        self.assertEqual(self.pwm(), round(75 * 2.55))

    def test_near_the_limit_there_is_no_delay(self):
        self.cpu(82)
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)


class Calibration(Base):
    def measure(self, fan_id, stops_below):
        self.c.start_calibration(fan_id)
        for _ in range(120):
            duty = self.pwm(2) * 100 / 255
            self.fake.set(self.fake.board, "fan2_input", 0 if duty < stops_below else 700)
            self.c.tick()
            if not self.c.test or self.c.test["phase"] != "calibrate":
                return

    def test_stall_point_raises_the_floor(self):
        self.enable(CASE_FAN, "case")
        self.measure(CASE_FAN, 33)
        self.assertEqual(self.c.test["minimum"], 40)
        self.assertEqual(self.c.floor(CASE_FAN), 40)
        self.assertEqual(self.mode(2), 2)

    def test_cpu_fan_is_never_taken_below_its_floor(self):
        self.enable(CASE_FAN, "cpu")
        self.c.start_calibration(CASE_FAN)
        lowest = 100
        while self.c.test["phase"] == "calibrate":
            self.c.tick()
            if self.mode(2) == 1:
                lowest = min(lowest, self.pwm(2))
        self.assertEqual(lowest, round(30 * 2.55))
        self.assertEqual(self.c.floor(CASE_FAN), 30)

    def test_aborts_when_warm(self):
        self.c.start_calibration(CASE_FAN)
        self.run_ticks()
        self.cpu(80)
        self.run_ticks()
        self.assertIsNone(self.c.test)


class Backup(Base):
    def test_round_trip_keeps_update_choice(self):
        self.c.set_update_mode("off")
        self.c.set_fan_name(CPU_FAN, "Koeler")
        self.c.set_delay(5)
        backup = self.c.export_settings()
        self.c.set_delay(0)
        self.c.set_fan_name(CPU_FAN, "")
        self.c.set_update_mode("auto")
        self.c.import_settings(backup)
        self.assertEqual((self.c.config["delay"], self.c.settings(CPU_FAN)["name"],
                          self.c.config["update_mode"]), (5, "Koeler", "auto"))

    def test_garbage_changes_nothing(self):
        for text in ("", "{}", json.dumps({"format": "fansmith-settings", "version": 1,
                                           "settings": {"fans": 1}})):
            with self.assertRaises(FansmithError):
                self.c.import_settings(text)

    def test_config_from_an_older_version_still_loads(self):
        self.c.set_delay(0)
        with open(self.c.config_path) as f:
            data = json.load(f)
        for key in ("delay", "rules", "schedule"):
            del data[key]
        with open(self.c.config_path, "w") as f:
            json.dump(data, f)
        self.assertNotIn("config_reset", self.make().state()["warnings"])


class Extras(Base):
    def test_history(self):
        self.run_ticks(3)
        self.assertEqual(self.c.get_history()["cpu"], [42.0] * 3)

    def test_report_has_no_personal_data(self):
        self.c.set_fan_name(CPU_FAN, "secretname")
        text = report.build(self.sys)
        self.assertNotIn("secretname", text)
        self.assertNotIn(self.tmp, text)

    def test_going_back_picks_the_version_before_this_one(self):
        order = ["1~beta1", "1~beta2", "1~beta3"]

        def fake(command, **_kwargs):
            out, code = "", 0
            if "madison" in command:
                out = "\n".join(f" fansmith | {v} | url" for v in order)
            elif "-W" in command:
                out = "1~beta3"
            elif "--compare-versions" in command:
                code = 0 if order.index(command[2]) < order.index(command[4]) else 1
            return mock.Mock(stdout=out, returncode=code)

        self.assertEqual(updater.previous(run=fake), "1~beta2")


if __name__ == "__main__":
    unittest.main()
