"""UDP fast path shared by RemotePlay, live video and PS2V file playback."""
import io
import socket
import struct
import threading
import time

PAY = 1408
OUT = 32


def serve(port, open_stream, name="fast"):
    threading.Thread(
        target=_run, args=(port, open_stream, name), daemon=True
    ).start()


class _Client:
    def __init__(self, addr, rate, stream, now, req):
        self.addr = addr
        self.rate = rate
        self.req = req

        if isinstance(stream, (bytes, bytearray, memoryview)):
            stream = io.BytesIO(stream)

        self.owner = getattr(stream, "__self__", None)
        self.read = getattr(stream, "read", stream)
        self.close = getattr(stream, "close", None)
        if self.close is None and self.owner is not None:
            self.close = getattr(self.owner, "close", None)

        if not callable(self.read):
            raise TypeError("open_stream no devolvió una función de lectura")

        self.base = 0
        self.next = 0
        self.window = OUT
        self.out = {}
        self.end = None

        self.t0 = now
        self.heard = now
        self.moved = now
        self.last_tx = now

        self.sent = 0.0
        self.due = 0.0
        self.last = now
        self.total = 0
        self.again = 0

        self.pace = rate
        self.eased = now
        self.mark = (0, 0)

        self.said = (0, 0, 0)
        self.said_at = now
        self.same = 0
        self.back_at = -1
        self.back_when = 0

    def go_back(self, now):
        self.next = self.base
        self.again += 1
        self.moved = now

    def feedback(self, expect, window, flags, now):
        self.heard = now
        expect = min(expect, self.next)
        window = min(max(0, window), OUT)

        if expect > self.base:
            for seq in range(self.base, expect):
                self.out.pop(seq, None)
            self.base = expect
            self.moved = now
            self.same = 0
        elif expect == self.base and self.next > self.base:
            self.same += 1

        if self.next < expect:
            self.next = expect

        self.window = window
        quiet = (
            self.next > self.base
            and expect == self.base
            and now - self.last_tx > 0.015
        )

        if (
            (flags & 1 or quiet or self.same >= 2)
            and self.next > self.base
            and (
                self.base != self.back_at
                or now - self.back_when > 0.03
            )
        ):
            self.back_at = self.base
            self.back_when = now
            self.same = 0
            self.go_back(now)

    def packet(self, seq):
        if seq in self.out:
            return self.out[seq]

        if self.end is not None and seq > self.end:
            return None

        data = self.read(PAY)
        if data is None:
            return None

        if not data:
            self.end = seq
            packet = b"PE" + struct.pack("<I", seq)
        else:
            packet = b"PS" + struct.pack("<I", seq) + data

        self.out[seq] = packet
        return packet

    def pump(self, sock, now):
        if self.next > self.base and now - self.moved > 0.1:
            self.go_back(now)

        if now - self.eased >= 0.5:
            sent = self.total - self.mark[0]
            took = self.base - self.mark[1]

            if sent > 20:
                waste = 1 - took / sent
                if waste > 0.10:
                    self.pace = max(self.rate * 2 / 3, self.pace * 0.95)
                elif waste < 0.03:
                    self.pace = min(self.rate, self.pace * 1.05)

            self.eased = now
            self.mark = (self.total, self.base)

        if now - self.said_at > 5:
            b, t, a = self.said
            elapsed = max(now - self.said_at, 0.001)
            print(
                f"{self.addr[0]}: took "
                f"{(self.base - b) * PAY / 1024 / elapsed:.0f} KB/s, "
                f"{self.total - t} datagrams sent for "
                f"{self.base - b} taken, again from a gap "
                f"{self.again - a} times, pace "
                f"{self.pace / 1024:.0f} KB/s, window {self.window}",
                flush=True,
            )
            self.said = (self.base, self.total, self.again)
            self.said_at = now

        self.due += max(0.0, now - self.last) * self.pace
        self.last = now

        if self.sent < self.due - 3 * PAY:
            self.sent = max(0.0, self.due - 3 * PAY)

        did = False
        limit = self.base + min(self.window, OUT)

        while self.sent < self.due and self.next < limit:
            if self.end is not None and self.next > self.end:
                break

            packet = self.packet(self.next)
            if packet is None:
                break

            try:
                sock.sendto(packet, self.addr)
            except OSError:
                break

            self.next += 1
            self.sent += PAY
            self.total += 1
            self.last_tx = now
            did = True

        return did

    def report(self, name):
        if self.close:
            try:
                self.close()
            except (OSError, ValueError):
                pass

        elapsed = max(time.perf_counter() - self.t0, 0.001)
        print(
            f"{self.addr[0]}: {name} asked {self.rate >> 10} KB/s: "
            f"it took {self.base} datagrams in {elapsed:.1f} s = "
            f"{self.base * PAY / 1024 / elapsed:.0f} KB/s; "
            f"{self.total} sent, sent again from a gap "
            f"{self.again} times, pace at the end "
            f"{self.pace / 1024:.0f} KB/s",
            flush=True,
        )


def _run(port, open_stream, name):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
    sock.bind(("", port))
    sock.setblocking(False)

    client = None

    while True:
        data = None
        addr = None

        try:
            data, addr = sock.recvfrom(64)
        except (BlockingIOError, ConnectionResetError):
            pass
        except OSError as exc:
            print(f"{name}: UDP receive error: {exc}", flush=True)
            time.sleep(0.01)

        now = time.perf_counter()

        if data and data.startswith(b"fast"):
            if (
                client is not None
                and client.addr == addr
                and client.req == data
            ):
                client.heard = now
            else:
                if client is not None:
                    client.report(name)
                    client = None

                try:
                    parts = data.split()
                    if len(parts) < 2:
                        raise ValueError("solicitud fast incompleta")

                    what = parts[2].decode() if len(parts) > 2 else ""
                    rate = max(1, int(parts[1])) * 1024
                    stream = open_stream(what)

                    if stream is not None:
                        client = _Client(addr, rate, stream, now, data)
                except Exception as exc:
                    print(
                        f"{name}: no se pudo abrir el flujo: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )

        elif client is not None and addr == client.addr and data:
            if data[:1] == b"F" and len(data) >= 13:
                expect, window, flags = struct.unpack_from(
                    "<IHxxI", data, 1
                )
                client.feedback(expect, window, flags, now)

            elif data[:1] == b"X":
                client.report(name)
                client = None

        if client is not None:
            if now - client.heard > 5:
                client.report(name)
                client = None
            else:
                try:
                    if not client.pump(sock, now):
                        time.sleep(0.0005)
                except (OSError, ValueError, TypeError) as exc:
                    print(
                        f"{name}: error de transmisión: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
                    client.report(name)
                    client = None
        else:
            time.sleep(0.001)
