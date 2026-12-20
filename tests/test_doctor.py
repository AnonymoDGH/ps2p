import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from server.tools import doctor


class FixtureHost:
    def __init__(self):
        self.platform = "Linux"
        self.commands = {name: f"/usr/bin/{name}" for name in ("ffmpeg", "cc", "pactl")}
        self.listings = {
            "-devices": "Devices:\n D. = Demuxing\n D  x11grab  X11 grab\n D  pulse  Pulse input\n",
            "-encoders": "Encoders:\n V..... mpeg2video  MPEG2 video\n A..... mp2  MP2 audio\n",
        }
        self.fs = {
            "/tmp/.X11-unix/X0": stat.S_IFSOCK,
            "/tmp/.X11-unix/X1": stat.S_IFSOCK,
            "/dev/uinput": stat.S_IFCHR,
        }
        self.evdev = True
        self.pack_access = self.input_access = True
        self.files = []
        self.executed = []

    def system(self):
        return self.platform

    def which(self, name):
        return self.commands.get(name)

    def file_mode(self, path):
        self.files.append(path.as_posix())
        return stat.S_IFREG if path.name == "psvpack" else self.fs.get(path.as_posix())

    def access(self, path, mode):
        return (mode == os.X_OK and self.pack_access) if path.name == "psvpack" else self.input_access

    def has_evdev(self):
        return self.evdev

    def ffmpeg_listing(self, binary, flag):
        self.executed.append((binary, flag))
        result = self.listings[flag]
        if isinstance(result, Exception):
            raise result
        return result


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sample = self.root / doctor.SAMPLE
        self.sample.parent.mkdir(parents=True)
        self.sample.write_text("[red]\nip=dhcp\n[link]\nservidor=192.0.2.10\n", encoding="utf-8")
        self.host = FixtureHost()

    def inspect(self, environ=None, **options):
        return doctor.inspect(self.host, environ or {}, self.root, **options)

    def test_linux_checks_only_execute_ffmpeg_listings(self):
        checks = self.inspect({"DISPLAY": ":1.0"}, require_input=True)
        self.assertTrue(all(check.state == "pass" for check in checks))
        self.assertEqual(self.host.executed, [("/usr/bin/ffmpeg", "-devices"), ("/usr/bin/ffmpeg", "-encoders")])
        self.assertIn("/tmp/.X11-unix/X1", self.host.files)
        self.assertEqual(doctor.exit_status(checks), 0)

    def test_windows_diagnostic_does_not_run_ffmpeg_or_touch_linux_devices(self):
        self.host.platform = "Windows"
        checks = self.inspect()
        self.assertEqual(doctor.exit_status(checks), 1)
        self.assertEqual(self.host.executed, [])
        self.assertEqual(self.host.files, [])

    def test_input_is_optional_unless_required(self):
        self.host.evdev = False
        self.host.input_access = False
        checks = self.inspect()
        self.assertEqual(doctor.exit_status(checks), 0)
        self.assertEqual({c.name for c in checks if c.state == "fail"}, {"python3-evdev", "uinput"})
        self.assertEqual(doctor.exit_status(self.inspect(require_input=True)), 1)

    def test_missing_ffmpeg_feature_or_packer_permission_is_a_blocker(self):
        self.host.listings["-devices"] = "Devices:\n D  x11grab  X11 grab\n"
        self.host.pack_access = False
        checks = self.inspect()
        self.assertEqual(doctor.exit_status(checks), 1)
        self.assertEqual({c.name for c in checks if c.state == "fail"}, {"Captura FFmpeg", "psvpack"})

    def test_remote_or_unseen_display_is_inconclusive(self):
        self.assertEqual(doctor.exit_status(self.inspect({"DISPLAY": "localhost:10.0"})), 2)
        self.assertNotIn("/tmp/.X11-unix/X10", self.host.files)
        self.assertEqual(doctor.exit_status(self.inspect(display=":12.0")), 2)

    def test_ffmpeg_timeout_is_inconclusive(self):
        self.host.listings["-encoders"] = subprocess.TimeoutExpired("ffmpeg", 5)
        self.assertEqual(doctor.exit_status(self.inspect()), 2)

    def test_explicit_usb_configuration_is_required_and_does_not_echo_the_address(self):
        config = self.root / "config.ini"
        config.write_text("[red]\nip=dhcp\n[link]\nservidor=127.0.0.1\n", encoding="utf-8")
        checks = self.inspect(usb_config=config)
        self.assertEqual(doctor.exit_status(checks), 1)
        self.assertNotIn("127.0.0.1", checks[-1].detail)
        config.write_text(
            "[RED]\nip=192.0.2.50\nmascara=255.255.255.0\npuerta=192.0.2.1\n"
            "[LINK]\nservidor=192.0.2.10 ; PC del ejemplo\n",
            encoding="utf-8",
        )
        self.assertEqual(doctor.exit_status(self.inspect(usb_config=config)), 0)

    def test_json_reports_the_same_exit_code(self):
        self.host.platform = "Windows"
        output = io.StringIO()
        with patch.object(doctor, "HostProbe", return_value=self.host), \
                patch.object(doctor, "ROOT", self.root), redirect_stdout(output):
            self.assertEqual(doctor.main(["--json"]), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["exit_code"], 1)
        self.assertIn("note", report)
        self.assertTrue(report["checks"][0]["required"])


if __name__ == "__main__":
    unittest.main()
