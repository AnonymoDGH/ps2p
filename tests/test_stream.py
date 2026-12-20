"""Local tests for the stream reader. They open no sockets or capture devices."""
import io
import subprocess
import sys
import threading
import unittest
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
    stream.args = SimpleNamespace(display=":0.0", size="640x480", fps=10, rate="1500000")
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
