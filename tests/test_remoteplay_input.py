import argparse
import io
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace

from server import remoteplay_input as pad


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class VirtualPad:
    def __init__(self):
        self.events = []
        self.frames = 0
        self.closed = False

    def write(self, kind, code, value):
        self.events.append((kind, code, value))

    def syn(self):
        self.frames += 1

    def close(self):
        self.closed = True


class ControllerLinkTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.published = []
        self.link = pad.ControllerLink(self.published.append, 0.5, self.clock)
        self.pressed = pad.PadState(0x4380, (0, 255, 92, 231))

    def test_timeout_releases_once_and_allows_reconnection(self):
        self.link.accept(self.pressed)
        self.clock.now = 0.49
        self.assertFalse(self.link.expire())
        self.clock.now = 0.5
        self.assertTrue(self.link.expire())
        self.assertEqual(self.published, [self.pressed, pad.NEUTRAL])
        self.clock.now = 10
        self.assertFalse(self.link.expire())
        self.assertEqual(len(self.published), 2)
        self.link.accept(self.pressed)
        self.assertEqual(self.published[-1], self.pressed)

    def test_unchanged_valid_input_refreshes_deadline_without_duplicate_events(self):
        self.link.accept(self.pressed)
        self.clock.now = 0.4
        self.link.accept(self.pressed)
        self.clock.now = 0.8
        self.assertFalse(self.link.expire())
        self.assertEqual(self.published, [self.pressed])
        self.clock.now = 1.0
        self.assertTrue(self.link.expire())
        self.assertEqual(self.published[-1], pad.NEUTRAL)

    def test_no_activity_does_not_create_events(self):
        self.clock.now = 5
        self.assertFalse(self.link.expire())
        self.assertEqual(self.published, [])


class VirtualPadTests(unittest.TestCase):
    def setUp(self):
        self.device = VirtualPad()
        names = ("EV_KEY", "EV_ABS", *pad.BUTTONS.values(), *pad.STICKS, *pad.HATS)
        self.codes = SimpleNamespace(**dict(zip(names, range(len(names)))))

    def test_neutral_frame_releases_every_key_and_centers_every_axis(self):
        link = pad.ControllerLink(lambda state: pad.write_state(self.device, self.codes, state))
        held = sum(pad.BUTTONS) | 0x80 | 0x10
        link.accept(pad.PadState(held, (41, 192, 8, 221)))
        self.assertIn((self.codes.EV_KEY, self.codes.BTN_TL2, 1), self.device.events)
        self.assertIn((self.codes.EV_KEY, self.codes.BTN_TR2, 1), self.device.events)
        self.assertIn((self.codes.EV_ABS, self.codes.ABS_HAT0X, -1), self.device.events)
        self.device.events.clear()

        pad.close_controller(self.device, link)

        expected = {(self.codes.EV_KEY, getattr(self.codes, name), 0) for name in pad.BUTTONS.values()}
        expected.update((self.codes.EV_ABS, getattr(self.codes, name), 128) for name in pad.STICKS)
        expected.update((self.codes.EV_ABS, getattr(self.codes, name), 0) for name in pad.HATS)
        self.assertEqual(set(self.device.events), expected)
        self.assertEqual(self.device.frames, 2)
        self.assertTrue(self.device.closed)

    def test_device_still_closes_if_final_release_write_fails(self):
        def fail_write(_state):
            raise OSError("virtual pad disconnected")

        with self.assertRaises(OSError):
            pad.close_controller(self.device, pad.ControllerLink(fail_write))
        self.assertTrue(self.device.closed)


class OptionsTests(unittest.TestCase):
    def test_requires_one_explicit_ipv4_peer(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            pad.parse_args([])
        self.assertEqual(result.exception.code, 2)
        for value in ("0.0.0.0", "255.255.255.255", "239.1.0.2", "un-nombre-local", "::1"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                pad.peer_address(value)

    def test_peer_bind_and_default_timeout(self):
        options = pad.parse_args(["--peer", "192.0.2.25", "--bind", "192.0.2.10"])
        self.assertEqual((options.peer, options.bind, options.timeout), ("192.0.2.25", "192.0.2.10", 0.5))
        for value in ("bad", "0", "nan", "inf", "-1", "6"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                pad.timeout_seconds(value)


if __name__ == "__main__":
    unittest.main()
