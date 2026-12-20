#!/usr/bin/env python3
import socket
import time
from evdev import UInput, ecodes, AbsInfo

PORT = 8092
HOST = "0.0.0.0"
LOG = "/tmp/remoteplay-input-debug.log"

BUTTONS = {
    0x4000: ecodes.BTN_SOUTH,
    0x2000: ecodes.BTN_EAST,
    0x8000: ecodes.BTN_WEST,
    0x1000: ecodes.BTN_NORTH,
    0x0400: ecodes.BTN_TL,
    0x0800: ecodes.BTN_TR,
    0x0100: ecodes.BTN_TL2,
    0x0200: ecodes.BTN_TR2,
    0x0001: ecodes.BTN_SELECT,
    0x0008: ecodes.BTN_START,
    0x0002: ecodes.BTN_THUMBL,
    0x0004: ecodes.BTN_THUMBR,
}

events = {
    ecodes.EV_KEY: list(BUTTONS.values()),
    ecodes.EV_ABS: [
        (ecodes.ABS_X, AbsInfo(128, 0, 255, 2, 15, 0)),
        (ecodes.ABS_Y, AbsInfo(128, 0, 255, 2, 15, 0)),
        (ecodes.ABS_RX, AbsInfo(128, 0, 255, 2, 15, 0)),
        (ecodes.ABS_RY, AbsInfo(128, 0, 255, 2, 15, 0)),
        (ecodes.ABS_HAT0X, AbsInfo(0, -1, 1, 0, 0, 0)),
        (ecodes.ABS_HAT0Y, AbsInfo(0, -1, 1, 0, 0, 0)),
    ],
}

def log(message):
    with open(LOG, "a") as f:
        f.write(time.strftime("%H:%M:%S") + " " + message + "\n")
        f.flush()

ui = None
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
received = 0
valid = 0

try:
    ui = UInput(events, name="RemotePlay PS2 Controller",
                vendor=0x0000, product=0x0000)
    sock.bind((HOST, PORT))
    log("RECEPTOR ACTIVO en UDP 8092")

    while True:
        data, address = sock.recvfrom(64)
        received += 1

        if len(data) != 12 or data[0:4] != b"RPD1":
            if received == 1 or received % 100 == 0:
                log(f"PAQUETE NO VALIDO #{received} desde {address}, longitud={len(data)}, datos={data[:12].hex()}")
            continue

        valid += 1
        buttons = int.from_bytes(data[4:6], "little")

        for mask, code in BUTTONS.items():
            ui.write(ecodes.EV_KEY, code, int(bool(buttons & mask)))

        ui.write(ecodes.EV_ABS, ecodes.ABS_X, data[6])
        ui.write(ecodes.EV_ABS, ecodes.ABS_Y, data[7])
        ui.write(ecodes.EV_ABS, ecodes.ABS_RX, data[8])
        ui.write(ecodes.EV_ABS, ecodes.ABS_RY, data[9])

        hat_x = -1 if buttons & 0x0080 else (1 if buttons & 0x0020 else 0)
        hat_y = -1 if buttons & 0x0010 else (1 if buttons & 0x0040 else 0)
        ui.write(ecodes.EV_ABS, ecodes.ABS_HAT0X, hat_x)
        ui.write(ecodes.EV_ABS, ecodes.ABS_HAT0Y, hat_y)
        ui.syn()

        if valid == 1 or valid % 100 == 0:
            log(f"PAQUETE RPD1 #{valid} desde {address}, botones=0x{buttons:04X}, sticks={list(data[6:10])}")

except KeyboardInterrupt:
    log("RECEPTOR DETENIDO")
finally:
    sock.close()
    if ui:
        ui.close()
