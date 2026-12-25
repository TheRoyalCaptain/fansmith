"""Core and safety tests against simulated hardware."""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from fansmith import FansmithError, api, controller, demo, hardware, profiles, restore, store, updater

BOARD = "it8688@platform/it87.2624"
GPU = "amdgpu@pci0000:00/0000:05:00.0"
CPU_FAN, CASE_FAN, GPU_PWM = f"{BOARD}:pwm1", f"{BOARD}:pwm2", f"{GPU}:pwm1"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.sys = os.path.join(self.tmp, "sys")
        self.fake = demo.FakeSysfs.desktop(self.sys)
        self.c = self.make()

    def make(self):
        return controller.Controller(os.path.join(self.tmp, "state"),
                                     os.path.join(self.tmp, "run"), self.sys)

    def enable(self, fan_id, role="unknown", allow_stop=False):
        self.c.start_test(fan_id)
        for _ in range(controller.TEST_HIGH_TICKS + controller.TEST_LOW_TICKS):
            self.c.tick()
        self.c.confirm_test(fan_id, True, role, "", allow_stop)

    def run_ticks(self, n=1):
        for _ in range(n):
            self.c.tick()

    def pwm(self, n=1):
        return self.fake.get(self.fake.board, f"pwm{n}")

    def mode(self, n=1):
        return self.fake.get(self.fake.board, f"pwm{n}_enable")

    def cpu(self, celsius):
        self.fake.set(self.fake.cpu, "temp1_input", celsius * 1000)

    def assertCode(self, code, function, *args):
        with self.assertRaises(FansmithError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)


class Discovery(Base):
    def test_identified_by_name_and_path(self):
        self.assertIn(CPU_FAN, self.c.hw.fans)
        self.assertNotIn("hwmon", CPU_FAN)
        self.assertEqual(self.c.hw.first_sensor("cpu").label, "Tctl")

    def test_implausible_temperature_is_unreadable(self):
        self.assertIsNone(self.c.hw.sensors[f"{BOARD}:temp2"].read())

    def test_unsupported_hardware_is_read_only(self):
        self.fake.add("mystery", "platform/mystery.0", {"pwm1": 1, "pwm1_enable": 2})
        fan = hardware.discover(self.sys).fans["mystery@platform/mystery.0:pwm1"]
        self.assertEqual((fan.controllable, fan.reason), (False, "unsupported_driver"))

    def test_laptop_is_read_only(self):
        self.fake.set(os.path.join(self.sys, "class", "dmi", "id"), "chassis_type", 10)
        self.assertFalse(any(f.controllable for f in hardware.discover(self.sys).fans.values()))

    def test_no_cpu_sensor_means_read_only(self):
        os.unlink(os.path.join(self.fake.cpu, "temp1_input"))
        self.assertFalse(any(f.controllable for f in hardware.discover(self.sys).fans.values()))

    def test_newer_amd_firmware_curve_is_read_only(self):
        os.makedirs(os.path.join(self.sys, "devices", "pci0000:00/0000:05:00.0", "gpu_od",
                                 "fan_ctrl"))
        self.assertEqual(hardware.discover(self.sys).fans[GPU_PWM].reason, "gpu_firmware_curve")


class Control(Base):
    def test_nothing_is_written_until_a_profile_is_chosen(self):
        self.run_ticks(3)
        self.assertEqual((self.mode(), self.pwm()), (2, 80))

    def test_all_fans_work_out_of_the_box(self):
        self.c.set_profile("silent")
        self.run_ticks()
        for channel in range(1, 6):
            self.assertEqual((self.mode(channel), self.pwm(channel)), (1, 128))
        self.assertEqual(self.fake.get(self.fake.gpu, "pwm1_enable"), 1)

    def test_unidentified_fan_follows_the_graphics_card_too(self):
        self.c.set_profile("balanced")
        self.fake.set(self.fake.gpu, "temp1_input", 80000)
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)

    def test_stopped_fan_stays_stopped_after_a_restart(self):
        self.c.disable_fan(CPU_FAN)
        second = self.make()
        second.set_profile("performance")
        second.tick()
        self.assertEqual(self.mode(), 2)

    def test_empty_header_is_not_a_stalled_fan(self):
        self.fake.set(self.fake.board, "fan3_input", 0)
        self.c.set_profile("silent")
        self.run_ticks(controller.STALL_TICKS + 1)
        self.assertEqual((self.c.stalled, self.pwm(3)), (set(), 128))

    def test_fan_cannot_be_enabled_without_test(self):
        self.assertCode("test_first", self.c.confirm_test, CPU_FAN, True, "cpu", "", False)

    def test_curve_drives_enabled_fan(self):
        self.enable(CPU_FAN, "cpu")
        self.c.set_profile("balanced")
        self.cpu(70)
        self.run_ticks()
        self.assertEqual((self.mode(), self.pwm()), (1, round(75 * 2.55)))

    def test_bios_profile_restores(self):
        self.enable(CPU_FAN, "cpu")
        self.c.set_profile("performance")
        self.run_ticks()
        self.c.set_profile("auto")
        self.assertEqual(self.mode(), 2)

    def test_cpu_fan_never_below_floor(self):
        self.enable(CPU_FAN, "cpu")
        profile = {"name": "off", "fans": {CPU_FAN: {"sensors": [], "points": [[0, 0]]}}}
        self.c.set_profile(self.c.save_profile(profile))
        self.run_ticks(3)
        self.assertEqual(self.pwm(), round(30 * 2.55))

    def test_case_fan_may_stop_only_when_allowed(self):
        self.enable(CASE_FAN, "case", allow_stop=True)
        self.assertEqual(self.c.floor(CASE_FAN), 0)
        self.c.set_fan_role(CASE_FAN, "cpu", True)
        self.assertEqual(self.c.floor(CASE_FAN), 30)

    def test_gpu_role_follows_the_gpu(self):
        self.enable(CASE_FAN, "gpu")
        self.c.set_profile("balanced")
        self.fake.set(self.fake.gpu, "temp1_input", 70000)
        self.run_ticks()
        self.assertEqual(self.pwm(2), round(80 * 2.55))

    def test_slows_down_gradually_with_hysteresis(self):
        self.enable(CPU_FAN, "cpu")
        self.c.set_profile("balanced")
        self.cpu(80)
        self.run_ticks()
        self.cpu(78)
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)
        self.cpu(40)
        self.run_ticks()
        self.assertEqual(self.pwm(), round(95 * 2.55))


class Safety(Base):
    def setUp(self):
        super().setUp()
        self.enable(CPU_FAN, "cpu")
        self.c.set_profile("silent")
        self.cpu(45)
        self.run_ticks()

    def test_critical_temperature_means_full_speed(self):
        self.cpu(91)
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)
        self.assertEqual(self.c.emergency, "temperature")
        self.cpu(45)
        self.run_ticks(controller.COOL_TICKS + 1)
        self.assertEqual(self.c.emergency, "")

    def test_critical_temperature_overrides_bios_profile(self):
        self.c.set_profile("auto")
        self.cpu(95)
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)
        self.cpu(40)
        self.run_ticks(controller.COOL_TICKS + 1)
        self.assertEqual(self.mode(), 2)

    def test_broken_sensor_means_full_speed(self):
        self.fake.set(self.fake.cpu, "temp1_input", "garbage")
        self.run_ticks(controller.SENSOR_TRIES)
        self.assertEqual(self.pwm(), 255)

    def test_vanished_chosen_sensor_means_full_speed(self):
        profile = {"name": "x", "fans": {CPU_FAN: {"sensors": ["gone@x:temp1"],
                                                    "points": [[30, 30]]}}}
        self.c.set_profile(self.c.save_profile(profile))
        self.run_ticks()
        self.assertEqual(self.pwm(), 255)

    def test_stalled_cpu_fan_means_full_speed(self):
        self.fake.set(self.fake.board, "fan1_input", 0)
        self.run_ticks(controller.STALL_TICKS)
        self.assertEqual(self.pwm(), 255)

    def test_stop_restores(self):
        self.c.stop()
        self.assertEqual(self.mode(), 2)

    def test_suspend_releases_and_resume_reapplies(self):
        self.c.suspend()
        self.run_ticks()
        self.assertEqual(self.mode(), 2)
        self.c.resume()
        self.run_ticks()
        self.assertEqual(self.mode(), 1)

    def test_restore_after_crash(self):
        self.assertEqual(self.mode(), 1)
        self.assertEqual(restore.restore_all(self.c.restore_path, self.sys), [])
        self.assertEqual(self.mode(), 2)

    def test_next_start_restores_and_keeps_profile(self):
        second = self.make()
        self.assertEqual(self.mode(), 2)
        self.assertEqual(second.config["active"], "silent")

    def test_manual_original_is_restored_exactly(self):
        self.c.set_profile("auto")
        self.fake.set(self.fake.board, "pwm1_enable", 1)
        self.fake.set(self.fake.board, "pwm1", 123)
        self.c.set_profile("performance")
        self.run_ticks()
        self.c.stop()
        self.assertEqual((self.mode(), self.pwm()), (1, 123))

    def test_failed_restore_means_full_speed(self):
        real = hardware.write_int

        def refuse_auto(path, value):
            if path.endswith("pwm1_enable") and value == 2:
                raise OSError("refused")
            real(path, value)

        with mock.patch.object(hardware, "write_int", refuse_auto):
            self.c.stop()
        self.assertEqual(self.pwm(), 255)

    def test_corrupt_restore_file_means_full_speed(self):
        with open(self.c.restore_path, "w") as f:
            f.write("{")
        self.assertIn(CPU_FAN, restore.restore_all(self.c.restore_path, self.sys))
        self.assertEqual(self.pwm(), 255)

    def test_no_control_without_restore_record(self):
        self.c.set_profile("auto")
        with mock.patch.object(store, "write_json", side_effect=OSError("disk full")):
            self.c.config["active"] = "performance"
            self.run_ticks()
        self.assertEqual(self.mode(), 2)
        self.assertIn(CPU_FAN, self.c.faulted)

    def test_restore_file_holds_no_paths(self):
        with open(self.c.restore_path) as f:
            self.assertNotIn(self.tmp, f.read())


class Testing(Base):
    def test_unanswered_test_expires_and_fan_stays_with_bios(self):
        self.c.start_test(CPU_FAN)
        self.run_ticks(controller.TEST_HIGH_TICKS + controller.TEST_LOW_TICKS)
        self.assertEqual(self.mode(), 2)
        self.run_ticks(controller.TEST_ANSWER_TICKS + 1)
        self.assertIsNone(self.c.test)

    def test_refused_when_warm_and_aborted_when_it_gets_warm(self):
        self.cpu(85)
        self.assertCode("too_hot", self.c.start_test, CPU_FAN)
        self.cpu(40)
        self.c.start_test(CPU_FAN)
        self.run_ticks()
        self.cpu(85)
        self.run_ticks()
        self.assertEqual((self.c.test, self.mode()), (None, 2))


class FixedSpeed(Base):
    def use(self, entry, fan_id=CASE_FAN):
        profile = self.c.save_profile({"name": "m", "fans": {fan_id: entry}})
        self.c.set_profile(profile)

    def test_percentage_respects_the_floor(self):
        self.enable(CASE_FAN, "cpu")
        self.use({"percent": 70})
        self.run_ticks()
        self.assertEqual(self.pwm(2), round(70 * 2.55))
        self.use({"percent": 0})
        self.run_ticks()
        self.assertEqual(self.pwm(2), round(30 * 2.55))

    def simulate(self, ticks):
        for _ in range(ticks):
            self.fake.set(self.fake.board, "fan2_input", self.pwm(2) * 8)
            self.c.tick()

    def test_target_rpm_is_approached_and_held(self):
        self.enable(CASE_FAN, "case")
        self.use({"rpm": 1200})
        self.simulate(90)
        self.assertLess(abs(self.pwm(2) * 8 - 1200), 60)

    def test_unreachable_target_stays_within_limits(self):
        self.enable(CASE_FAN, "cpu")
        self.use({"rpm": 9000})
        self.simulate(90)
        self.assertEqual(self.pwm(2), 255)
        self.use({"rpm": 100})
        self.simulate(90)
        self.assertEqual(self.pwm(2), round(30 * 2.55))

    def test_target_without_tachometer_means_full_speed(self):
        self.use({"rpm": 900}, GPU_PWM)
        self.run_ticks()
        self.assertEqual(self.fake.get(self.fake.gpu, "pwm1"), 255)

    def test_safety_limit_beats_a_fixed_speed(self):
        self.use({"percent": 40})
        self.cpu(95)
        self.run_ticks()
        self.assertEqual(self.pwm(2), 255)

    def test_fixed_speeds_survive_export_and_bad_ones_are_refused(self):
        first = self.c.save_profile({"name": "m", "fans": {CPU_FAN: {"percent": 55},
                                                          CASE_FAN: {"rpm": 900}}})
        second = self.c.import_profile(self.c.export_profile(first))
        self.assertEqual(self.c.config["profiles"][first], self.c.config["profiles"][second])
        for entry in ({"percent": 101}, {"rpm": 0}, {"percent": 5, "rpm": 500}, {"rpm": "1"}, 7):
            with self.assertRaises(FansmithError):
                self.c.save_profile({"name": "m", "fans": {CPU_FAN: entry}})


class OtherFansDuringTest(Base):
    def test_others_stop_and_come_back(self):
        self.c.set_profile("balanced")
        self.run_ticks()
        before = self.pwm(1)
        self.c.start_test(CASE_FAN)
        self.run_ticks()
        self.assertEqual((self.pwm(1), self.pwm(2), self.pwm(3)), (0, 255, 0))
        self.run_ticks(controller.TEST_HIGH_TICKS + controller.TEST_LOW_TICKS)
        self.assertEqual(self.pwm(1), before)

    def test_bios_gets_the_others_back_after_the_test(self):
        self.c.start_test(CASE_FAN)
        self.run_ticks(controller.TEST_HIGH_TICKS + controller.TEST_LOW_TICKS + 1)
        for channel in range(1, 6):
            self.assertEqual(self.mode(channel), 2)

    def test_warming_up_ends_the_test_and_restarts_the_others(self):
        self.c.start_test(CASE_FAN)
        self.run_ticks()
        self.cpu(76)
        self.run_ticks()
        self.assertEqual((self.c.test, self.mode(1)), (None, 2))

    def test_crash_during_a_test_restores_every_fan(self):
        self.c.start_test(CASE_FAN)
        self.run_ticks()
        restore.restore_all(self.c.restore_path, self.sys)
        for channel in range(1, 6):
            self.assertEqual(self.mode(channel), 2)


class OldAmd(Base):
    def test_mode_zero_is_restored_as_zero(self):
        self.enable(GPU_PWM, "gpu")
        self.c.set_profile("balanced")
        self.run_ticks()
        self.assertEqual(self.fake.get(self.fake.gpu, "pwm1_enable"), 1)
        self.c.stop()
        self.assertEqual(self.fake.get(self.fake.gpu, "pwm1_enable"), 0)

    def test_full_speed_is_manual_255(self):
        fan = self.c.hw.fans[GPU_PWM]
        fan.full_speed()
        self.assertEqual((self.fake.get(self.fake.gpu, "pwm1_enable"),
                          self.fake.get(self.fake.gpu, "pwm1")), (1, 255))


class Profiles(Base):
    def test_export_import_round_trip(self):
        first = self.c.save_profile({"name": "Nacht", "base": "silent", "fans": {}})
        second = self.c.import_profile(self.c.export_profile(first))
        self.assertEqual(self.c.config["profiles"][first], self.c.config["profiles"][second])

    def test_delete_active_profile(self):
        profile = self.c.save_profile({"name": "x", "fans": {}})
        self.c.set_profile(profile)
        self.c.delete_profile(profile)
        self.assertEqual(self.c.config["active"], "balanced")

    def test_bad_input_is_rejected(self):
        for text in ("", "[]", "{}", "[" * 100000, json.dumps({"format": profiles.FORMAT})):
            self.assertCode("invalid_import", self.c.import_profile, text)
        for points in ([], [[50, 101]], [[50, 50], [40, 60]], [[40, 60], [50, 50]], [[True, 1]]):
            self.assertCode("invalid_curve", profiles.validate_points, points)
        path = {"name": "x", "fans": {"a b;rm": {"points": [[1, 1]]}}}
        self.assertCode("invalid_profile", self.c.save_profile, path)

    def test_damaged_config_is_kept_aside(self):
        self.c.set_critical(90, 90)
        with open(self.c.config_path, "w") as f:
            f.write("nonsense")
        second = self.make()
        self.assertIn("config_reset", second.state()["warnings"])
        self.assertTrue(os.path.exists(second.config_path + ".broken"))


class Editing(unittest.TestCase):
    def test_dragging_and_adding_keeps_the_curve_valid(self):
        points = [[40, 40], [60, 55], [80, 100]]
        profiles.move_point(points, 1, 500, -10)
        self.assertEqual(points[1], [79, 40])
        profiles.move_point(points, 0, -5, 200)
        self.assertEqual(points[0], [20, 40])
        self.assertEqual(profiles.add_point(points, 50, 100), 1)
        profiles.validate_points(points)
        self.assertIsNone(profiles.add_point(points, 50, 10))


class Api(Base):
    def test_requests_are_validated(self):
        self.assertCode("invalid_request", api.parse, "__init__", "{}")
        self.assertCode("invalid_request", api.parse, "set_profile", "{}")
        self.assertCode("invalid_request", api.parse, "set_profile", '{"profile_id": 1}')

    def test_every_method_exists(self):
        for name in api.METHODS:
            if name not in ("get_state", "check_updates", "install_update", "rollback_update"):
                self.assertTrue(callable(getattr(self.c, name)), name)

    def test_lowering_protection_needs_admin(self):
        for name in ("start_test", "confirm_test", "set_fan_role", "set_critical",
                     "set_update_mode", "install_update"):
            self.assertEqual(api.METHODS[name][0], api.CONFIGURE)


class Updates(unittest.TestCase):
    def run_action(self, action, mode):
        commands = []

        def fake(command, **_kwargs):
            commands.append(command)
            out = "  Installed: 1.0\n  Candidate: 1.1\n" if "policy" in command else ""
            return mock.Mock(stdout=out)

        status = updater.perform(action, mode, run=fake)
        installs = [c for c in commands if "install" in c]
        return status, installs, commands

    def test_off_and_unset_do_nothing(self):
        for mode in ("off", ""):
            self.assertEqual(self.run_action("timer", mode)[2], [])

    def test_download_does_not_install(self):
        status, installs, _ = self.run_action("timer", "download")
        self.assertIn("--download-only", installs[0])
        self.assertEqual(status["available"], "1.1")

    def test_auto_installs(self):
        _, installs, _ = self.run_action("timer", "auto")
        self.assertNotIn("--download-only", installs[0])

    def test_check_never_installs(self):
        self.assertEqual(self.run_action("check", "auto")[1], [])


if __name__ == "__main__":
    unittest.main()
