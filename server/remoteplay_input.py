#!/usr/bin/env python3
"""Receive PS2 Remote Play controller state for a Linux virtual gamepad."""

import argparse
import ipaddress
import logging
import signal
import socket
import time
from dataclasses import dataclass

PORT = 8092
DEFAULT_TIMEOUT = 0.50
LOG = logging.getLogger(__name__)

BUTTONS = {
    0x4000: "BTN_SOUTH",
    0x2000: "BTN_EAST",
    0x8000: "BTN_WEST",
    0x1000: "BTN_NORTH",
    0x0400: "BTN_TL",
    0x0800: "BTN_TR",
    0x0100: "BTN_TL2",
    0x0200: "BTN_TR2",
    0x0001: "BTN_SELECT",
    0x0008: "BTN_START",
    0x0002: "BTN_THUMBL",
    0x0004: "BTN_THUMBR",
}
STICKS = ("ABS_X", "ABS_Y", "ABS_RX", "ABS_RY")
HATS = ("ABS_HAT0X", "ABS_HAT0Y")


@dataclass(frozen=True)
class PadState:
    buttons: int = 0
    sticks: tuple = (128, 128, 128, 128)


NEUTRAL = PadState()


class ControllerLink:
    """Publish complete controller snapshots and clear stale input only once."""

    def __init__(self, publish, timeout=DEFAULT_TIMEOUT, clock=time.monotonic):
        self.publish = publish
        self.timeout = timeout
        self.clock = clock
        self.last_seen = None
        self.current = NEUTRAL

    def accept(self, state):
        self.last_seen = self.clock()
        self.apply(state)

    def apply(self, state, *, force=False):
        if force or state != self.current:
            self.publish(state)
            self.current = state

    def neutralize(self, *, force=False):
        self.last_seen = None
        self.apply(NEUTRAL, force=force)

    def expire(self):
        if self.last_seen is None or self.clock() - self.last_seen < self.timeout:
            return False
        self.neutralize()
        return True


def decode_packet(data):
    if len(data) != 12 or data[:4] != b"RPD1":
        return None
    return PadState(int.from_bytes(data[4:6], "little"), tuple(data[6:10]))


def capabilities(codes, abs_info):
    return {
        codes.EV_KEY: [getattr(codes, name) for name in BUTTONS.values()],
        codes.EV_ABS: [
            (getattr(codes, name), abs_info(128, 0, 255, 2, 15, 0))
            for name in STICKS
        ] + [
            (getattr(codes, name), abs_info(0, -1, 1, 0, 0, 0))
            for name in HATS
        ],
    }


def write_state(device, codes, state):
    for mask, name in BUTTONS.items():
        device.write(codes.EV_KEY, getattr(codes, name), int(bool(state.buttons & mask)))
    for name, value in zip(STICKS, state.sticks):
        device.write(codes.EV_ABS, getattr(codes, name), value)
    hat_x = -1 if state.buttons & 0x0080 else (1 if state.buttons & 0x0020 else 0)
    hat_y = -1 if state.buttons & 0x0010 else (1 if state.buttons & 0x0040 else 0)
    device.write(codes.EV_ABS, codes.ABS_HAT0X, hat_x)
    device.write(codes.EV_ABS, codes.ABS_HAT0Y, hat_y)
    device.syn()


def close_controller(device, link):
    try:
        # Force a complete release even if the last write failed part-way.
        link.neutralize(force=True)
    finally:
        device.close()


def ipv4(value):
    try:
        return str(ipaddress.IPv4Address(value))
    except ipaddress.AddressValueError as error:
        raise argparse.ArgumentTypeError("se requiere una dirección IPv4") from error


def peer_address(value):
    address = ipaddress.IPv4Address(ipv4(value))
    if address.is_unspecified or address.is_multicast or str(address) == "255.255.255.255":
        raise argparse.ArgumentTypeError("la IP debe identificar a una sola consola")
    return str(address)


def timeout_seconds(value):
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("se requiere un número de segundos") from error
    if not 0.1 <= seconds <= 5:
        raise argparse.ArgumentTypeError("el timeout debe estar entre 0.1 y 5 segundos")
    return seconds


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Receptor LAN de mandos PS2P (UDP 8092).")
    parser.add_argument("--peer", required=True, type=peer_address,
                        help="dirección IPv4 LAN de la PS2 autorizada, no la del PC")
    parser.add_argument("--bind", default="0.0.0.0", type=ipv4,
                        help="IPv4 local del PC; usa su IP LAN para escuchar solo allí")
    parser.add_argument("--timeout", default=DEFAULT_TIMEOUT, type=timeout_seconds,
                        help="segundos sin entrada válida antes de soltar el mando (por defecto 0.50)")
    return parser.parse_args(argv)


def receive(sock, link, peer, stopped):
    while not stopped():
        try:
            data, address = sock.recvfrom(64)
        except socket.timeout:
            link.expire()
            continue
        # Invalid or foreign traffic must never extend the valid input deadline.
        link.expire()
        if address[0] != peer:
            continue
        state = decode_packet(data)
        if state is not None:
            link.accept(state)


def serve(options, uinput, codes, abs_info):
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    previous = signal.signal(signal.SIGTERM, request_stop)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((options.bind, PORT))
            sock.settimeout(min(0.05, options.timeout / 2))
            ui = uinput(capabilities(codes, abs_info), name="RemotePlay PS2 Controller",
                        vendor=0x0000, product=0x0000)
            link = ControllerLink(lambda state: write_state(ui, codes, state), options.timeout)
            try:
                LOG.info("Receptor activo en %s:%d, PS2 permitida: %s", options.bind, PORT, options.peer)
                receive(sock, link, options.peer, lambda: stopping)
            finally:
                close_controller(ui, link)
    finally:
        signal.signal(signal.SIGTERM, previous)


def main(argv=None):
    options = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        from evdev import AbsInfo, UInput, ecodes
    except ImportError:
        LOG.error("El receptor necesita Linux, uinput y python3-evdev.")
        return 1
    try:
        serve(options, UInput, ecodes, AbsInfo)
    except KeyboardInterrupt:
        pass
    except OSError as error:
        LOG.error("No se pudo completar la captura del mando: %s", error)
        return 1
    LOG.info("Receptor detenido.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
