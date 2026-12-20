"""Local tests for the stream reader. They open no sockets or capture devices."""
import io
import subprocess
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

TOOLS = Path(__file__).resolve().parents[1] / "server" / "tools"
sys.path.insert(0, str(TOOLS))
try:
    import remoteplay_server as server
finally:
    sys.path.pop(0)


class FragmentedPipe(io.BytesIO):
    """Simulate the initial short read a blocking raw pipe can return."""

    def __init__(self, data):
        super().__init__(data)
        self.first = True

    def read(self, size=-1):
        if self.first:
            self.first = False
            size = min(size, 2)
        return super().read(size)


def video_state():
    """Instantiate just the state used by video methods, without starting I/O."""
    stream = server.RemoteLive.__new__(server.RemoteLive)
    stream.args = server.parse_args([])
    stream.closed = False
    stream.capture_lock = threading.Lock()
    stream.ffmpeg = stream.pack = None
    return stream


class ExactReadTests(unittest.TestCase):
    def test_partial_read_preserves_the_next_record(self):
        stream = video_state()
        stream.pack = SimpleNamespace(stdout=FragmentedPipe(b"alphaomega"))

        self.assertEqual(stream.exact(5), b"alpha")
        self.assertEqual(stream.exact(5), b"omega")

    def test_early_eof_reports_progress(self):
        stream = video_state()
        stream.pack = SimpleNamespace(stdout=FragmentedPipe(b"abc"))

        with self.assertRaisesRegex(EOFError, "3/5 bytes"):
            stream.exact(5)

    def test_empty_read_does_not_touch_the_pipe(self):
        stream = video_state()
        stream.pack = SimpleNamespace(stdout=FragmentedPipe(b"abc"))

        self.assertEqual(stream.exact(0), b"")
        self.assertTrue(stream.pack.stdout.first)
        self.assertEqual(stream.exact(3), b"abc")


class StreamOptionsTests(unittest.TestCase):
    def test_default_video_command_is_unchanged(self):
        args = server.parse_args([])
        self.assertEqual(server.video_capture_command(args), [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "x11grab", "-framerate", "10", "-draw_mouse", "0",
            "-video_size", "640x480", "-i", ":0.0", "-an", "-vf",
            "scale=1280:720:flags=bilinear:out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-c:v", "mpeg2video", "-threads", "1",
            "-bf", "0", "-g", "100", "-dc", "10",
            "-b:v", "1500000", "-maxrate", "1500000", "-bufsize", "375000",
            "-flags", "+low_delay", "-flush_packets", "1",
            "-f", "mpeg2video", "-",
        ])

    def test_capture_size_aliases_do_not_change_fixed_output(self):
        for flag in ("--size", "--capture-size"):
            with self.subTest(flag=flag):
                args = server.parse_args([flag, "800X600"])
                command = server.video_capture_command(args)
                self.assertEqual(command[command.index("-video_size") + 1], "800x600")
                self.assertTrue(command[command.index("-vf") + 1].startswith("scale=1280:720:"))

    def test_tunable_gop_uses_requested_frame_rate_and_keeps_low_delay(self):
        args = server.parse_args(["--fps", "12", "--keyframe-seconds", "3", "--rate", "1300000"])
        command = server.video_capture_command(args)
        self.assertEqual(command[command.index("-framerate") + 1], "12")
        self.assertEqual(command[command.index("-g") + 1], "36")
        self.assertEqual(command[command.index("-b:v") + 1], "1300000")
        self.assertEqual(command[command.index("-bf") + 1], "0")
        self.assertEqual(command[command.index("-flags") + 1], "+low_delay")

    def test_invalid_capture_and_timing_options_fail_before_startup(self):
        for argv in (["--size", "640x0"], ["--capture-size", "big"],
                     ["--fps", "0"], ["--rate", "no"], ["--keyframe-seconds", "-1"],
                     ["--fps", "2147483648"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    server.parse_args(argv)
                self.assertEqual(error.exception.code, 2)

    def test_check_prints_settings_without_starting_capture_or_listener(self):
        output = io.StringIO()
        with patch.object(server, "missing_host_tools", return_value=[]), \
             patch.object(server.fastsrv, "serve") as listen, \
             patch.object(server.subprocess, "Popen") as capture, redirect_stdout(output):
            code = server.main(["--check", "--size", "800x600"])

        self.assertEqual(code, 0)
        self.assertIn("captura 800x600", output.getvalue())
        self.assertIn("salida 1280x720", output.getvalue())
        self.assertIn("10 FPS", output.getvalue())
        self.assertIn("GOP 100", output.getvalue())
        listen.assert_not_called()
        capture.assert_not_called()

    def test_check_exits_nonzero_when_dependency_is_missing(self):
        output = io.StringIO()
        with patch.object(server, "missing_host_tools", return_value=["FFmpeg"]), redirect_stdout(output):
            code = server.main(["--check"])

        self.assertEqual(code, 1)
        self.assertIn("FFmpeg", output.getvalue())


class CaptureLifecycleTests(unittest.TestCase):
    @staticmethod
    def process():
        return Mock(stdout=io.BytesIO(), poll=Mock(return_value=None))

    def test_partial_start_releases_ffmpeg_after_packer_fails(self):
        stream = video_state()
        ffmpeg = self.process()

        with patch.object(server.subprocess, "Popen",
                          side_effect=[ffmpeg, FileNotFoundError("psvpack")]):
            with self.assertRaises(FileNotFoundError):
                stream.start_capture()

        ffmpeg.terminate.assert_called_once()
        ffmpeg.wait.assert_called_once()
        self.assertTrue(ffmpeg.stdout.closed)
        self.assertIsNone(stream.ffmpeg)

    def test_forced_stop_reaps_packer_and_closes_both_pipes_once(self):
        stream = video_state()
        ffmpeg, pack = self.process(), self.process()
        pack.wait.side_effect = [subprocess.TimeoutExpired("psvpack", 1), 0]
        stream.ffmpeg, stream.pack = ffmpeg, pack

        stream.stop_capture()
        stream.stop_capture()

        pack.kill.assert_called_once()
        self.assertEqual(pack.wait.call_count, 2)
        ffmpeg.terminate.assert_called_once()
        self.assertTrue(pack.stdout.closed)
        self.assertTrue(ffmpeg.stdout.closed)

    def test_closed_stream_cannot_start_a_new_capture(self):
        stream = video_state()
        stream.closed = True

        with patch.object(server.subprocess, "Popen") as popen:
            self.assertFalse(stream.start_capture())
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
