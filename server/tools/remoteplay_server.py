#!/usr/bin/env python3
"""Servidor Linux de vídeo en directo para NULD-AV / RemotePlay."""
import argparse
import os
import shutil
import socket
import collections
import struct
import subprocess
import threading
import time
from pathlib import Path

import fastsrv

ROOT = Path(__file__).resolve().parent.parent
# The PS2 player in source/src/nav.c accepts only this encoded size.
PS2_OUTPUT_SIZE = "1280x720"
MAX_INT = 2**31 - 1


def positive_int(value):
    try:
        result = int(value)
    except ValueError:
        result = 0
    if not 1 <= result <= MAX_INT:
        raise argparse.ArgumentTypeError("debe ser un entero positivo de 32 bits")
    return result


def capture_size(value):
    width, separator, height = value.lower().partition("x")
    if separator and width.isascii() and height.isascii() and width.isdigit() and height.isdigit():
        try:
            return f"{positive_int(width)}x{positive_int(height)}"
        except argparse.ArgumentTypeError:
            pass
    raise argparse.ArgumentTypeError("usa ANCHOxALTO con dimensiones positivas (ejemplo: 640x480)")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", default=":0.0")
    parser.add_argument("--audio-source", default="auto_null.monitor",
                        help="fuente PulseAudio/PipeWire para capturar el sonido")
    parser.add_argument("--size", "--capture-size", dest="size", default="640x480", type=capture_size,
                        help=f"tamaño de captura X11; la salida a PS2 sigue fija en {PS2_OUTPUT_SIZE}")
    parser.add_argument("--fps", type=positive_int, default=10,
                        help="cuadros por segundo solicitados (predeterminado: 10)")
    parser.add_argument("--rate", type=positive_int, default=1500000,
                        help="bitrate de vídeo en bits/s (predeterminado: 1500000)")
    parser.add_argument("--keyframe-seconds", type=positive_int, default=10,
                        help="duración nominal del GOP en segundos (predeterminado: 10)")
    parser.add_argument("--check", action="store_true",
                        help="muestra los ajustes y detecta FFmpeg/psvpack sin iniciar el servidor")
    args = parser.parse_args(argv)
    if args.fps * args.keyframe_seconds > MAX_INT:
        parser.error("--fps multiplicado por --keyframe-seconds excede el rango del GOP")
    return args


def video_capture_command(args):
    fps = str(args.fps)
    rate = str(args.rate)
    scale = PS2_OUTPUT_SIZE.replace("x", ":")
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "x11grab", "-framerate", fps, "-draw_mouse", "0",
        "-video_size", args.size, "-i", args.display, "-an", "-vf",
        f"scale={scale}:flags=bilinear:out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v", "mpeg2video", "-threads", "1",
        "-bf", "0", "-g", str(args.fps * args.keyframe_seconds), "-dc", "10",
        "-b:v", rate, "-maxrate", rate, "-bufsize", str(max(250000, args.rate // 4)),
        "-flags", "+low_delay", "-flush_packets", "1", "-f", "mpeg2video", "-",
    ]


def missing_host_tools():
    missing = []
    if not shutil.which("ffmpeg"):
        missing.append("FFmpeg en PATH")
    pack = ROOT / "tools" / "psvpack"
    if not pack.is_file() or not os.access(pack, os.X_OK):
        missing.append("tools/psvpack compilado y ejecutable")
    return missing


def describe_video(args):
    return (
        f"pantalla {args.display}, captura {args.size}, salida {PS2_OUTPUT_SIZE}, "
        f"{args.fps} FPS, {args.rate} bit/s, GOP {args.fps * args.keyframe_seconds} cuadros"
    )


class RemoteLive:
    def __init__(self, args):
        self.args = args
        self.units = collections.deque()
        self.current = b""
        self.offset = 0
        self.lock = threading.Lock()
        self.capture_lock = threading.Lock()
        self.closed = False
        self.ended = False
        self.started = time.time()
        self.pictures = 0
        self.ffmpeg = None
        self.pack = None
        self.audio_capture = None
        self.audio_encoder = None
        self.audio_socket = None
        self.audio_stopping = False
        self.audio_feed_thread = None
        self.audio_thread = None
        try:
            self.start_audio()
        except Exception as exc:
            self.stop_audio()
            print("RemotePlay: audio no iniciado:", exc, flush=True)
        threading.Thread(target=self.reader, daemon=True).start()

    def exact(self, n):
        if n == 0:
            return b""
        pack = self.pack
        if pack is None or pack.stdout is None:
            raise EOFError("psvpack no está disponible")
        pipe = pack.stdout
        data = bytearray()
        while len(data) < n:
            part = pipe.read(n - len(data))
            if not part:
                raise EOFError(f"Flujo PSV incompleto: {len(data)}/{n} bytes")
            data.extend(part)
        return bytes(data)

    def start_capture(self):
        fps = str(self.args.fps)
        with self.capture_lock:
            if self.closed:
                return False
            try:
                self.ffmpeg = subprocess.Popen(
                    video_capture_command(self.args),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
                )
                self.pack = subprocess.Popen(
                    ["./tools/psvpack", "-", "-", fps, "1"],
                    cwd=ROOT, stdin=self.ffmpeg.stdout,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    bufsize=0
                )
                self.ffmpeg.stdout.close()
            except (OSError, ValueError):
                self._stop_capture_locked()
                raise
            return True

    def start_audio(self):
        self.audio_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.audio_socket.bind(("127.0.0.1", 0))
        self.audio_socket.settimeout(0.5)
        port = self.audio_socket.getsockname()[1]

        self.audio_encoder = subprocess.Popen(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
                "-c:a", "mp2", "-b:a", "192k",
                "-flush_packets", "1", "-f", "mp2",
                f"udp://127.0.0.1:{port}?pkt_size=576"
            ],
            stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
        )

        self.audio_capture = subprocess.Popen(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "pulse", "-i", self.args.audio_source,
                "-ac", "2", "-ar", "48000",
                "-f", "s16le", "pipe:1"
            ],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
        )

        self.audio_feed_thread = threading.Thread(
            target=self.audio_feed, daemon=True
        )
        self.audio_thread = threading.Thread(
            target=self.audio_reader, daemon=True
        )
        self.audio_feed_thread.start()
        self.audio_thread.start()

    def audio_feed(self):
        try:
            while not self.closed and not self.audio_stopping:
                data = self.audio_capture.stdout.read(1920)
                if not data:
                    break
                self.audio_encoder.stdin.write(data)
        except (OSError, ValueError, AttributeError):
            pass

    def audio_reader(self):
        while not self.closed and not self.audio_stopping:
            try:
                data, _ = self.audio_socket.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break

            if data and self.pictures > 0:
                pad = -len(data) % 16
                header = struct.pack("<B3xI", ord("A"), len(data))
                padding = struct.pack("<B3xI", ord("P"), pad) + bytes(pad)
                with self.lock:
                    self.units.append((0, header + data + padding))

    def stop_audio(self):
        self.audio_stopping = True

        if self.audio_capture and self.audio_capture.poll() is None:
            self.audio_capture.terminate()

        if self.audio_capture and self.audio_capture.stdout:
            try:
                self.audio_capture.stdout.close()
            except OSError:
                pass

        if self.audio_encoder and self.audio_encoder.stdin:
            try:
                self.audio_encoder.stdin.close()
            except (OSError, ValueError):
                pass

        for proc in (self.audio_capture, self.audio_encoder):
            if proc:
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

        if self.audio_socket:
            try:
                self.audio_socket.close()
            except OSError:
                pass

    def stop_capture(self):
        with self.capture_lock:
            self._stop_capture_locked()

    def _stop_capture_locked(self):
        # A disconnect and the reader's finally block may both stop capture.
        # Clear the handles while holding the lock so only one reaps each pair.
        processes = (self.pack, self.ffmpeg)
        self.pack = self.ffmpeg = None
        for proc in processes:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
        for proc in processes:
            if proc is None:
                continue
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                proc.wait()
            finally:
                if proc.stdout is not None:
                    proc.stdout.close()

    def reader(self):
        self.vwait = 0
        header_sent = False
        while not self.closed:
            late = False
            try:
                if not self.start_capture():
                    break
                # Audio pausado para mantener separado el flujo PSV.
                stream_header = self.exact(64)
                if not stream_header.startswith(b'psv '):
                    raise ValueError('Cabecera ASCII psv no reconocida')
                if not header_sent:
                    with self.lock:
                        self.units.append((0, stream_header))
                    header_sent = True
                while not self.closed:
                    unit = bytearray()
                    while True:
                        chunk_header = self.exact(8)
                        size = struct.unpack_from('<I', chunk_header, 4)[0]
                        unit.extend(chunk_header)
                        unit.extend(self.exact(size))
                        if chunk_header[:1] == b'P':
                            break
                    with self.lock:
                        self.units.append((1, bytes(unit)))
                        self.pictures += 1
                        self.vwait += 1
                        late = self.vwait > 20 and not self.closed
                        if late:
                            self.units.clear()
                            self.vwait = 0
                    if late:
                        print('RemotePlay: PS2 atrasada; reiniciando captura de vídeo', flush=True)
                        break
            except (EOFError, OSError, ValueError) as exc:
                if not self.closed:
                    print('RemotePlay: captura reiniciada:', exc, flush=True)
            finally:
                self.stop_capture()
            if not self.closed and not late:
                time.sleep(0.5)


        self.ended = True
    def read(self, n):
        with self.lock:
            if self.offset >= len(self.current):
                if not self.units:
                    return b'' if self.ended else None
                kind, data = self.units.popleft()
                if kind:
                    self.vwait = max(0, self.vwait - 1)
                self.current = data
                self.offset = 0

            end = min(self.offset + n, len(self.current))
            result = self.current[self.offset:end]
            self.offset = end
            return result

    def close(self):
        self.closed = True
        self.stop_capture()
        self.stop_audio()
        elapsed = max(1, time.time() - self.started)
        print(
            f"RemotePlay: {self.pictures} imágenes en {elapsed:.0f} s",
            flush=True
        )



class RemoteSession:
    """Sesión independiente: no administra Docker ni inicia aplicaciones."""
    def __init__(self, args):
        self.stream = RemoteLive(args)

    def read(self, n):
        return self.stream.read(n)

    def close(self):
        self.stream.close()


def main(argv=None):
    args = parse_args(argv)
    missing = missing_host_tools()
    if args.check:
        print("RemotePlay:", describe_video(args))
        if missing:
            print("Falta:", "; ".join(missing))
        else:
            print("FFmpeg y tools/psvpack disponibles.")
        print("No se inició la captura ni la red; no se verificaron X11, audio ni PS2.")
        return int(bool(missing))

    if missing:
        raise SystemExit("No se inició el servidor. Falta: " + "; ".join(missing))

    print(f"RemotePlay Linux listo: {describe_video(args)}, UDP 8091", flush=True)
    fastsrv.serve(8091, lambda what: RemoteSession(args), "remoteplay")
    threading.Event().wait()


if __name__ == "__main__":
    raise SystemExit(main())
