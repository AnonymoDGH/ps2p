#!/usr/bin/env python3
"""Read-only prerequisites check for the PS2P Linux host."""

import argparse
import configparser
import importlib.util
import ipaddress
import json
import os
import platform
import re
import shutil
import stat
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = Path("usb/ipubench/config.ini.example")
NOTE = (
    "No se realizó ninguna captura ni se abrió una conexión o dispositivo. "
    "La sesión X11, la fuente de audio y la PS2 aún se tienen que probar."
)


@dataclass(frozen=True)
class Check:
    name: str
    state: str
    required: bool
    detail: str


class HostProbe:
    """Metadata operations only; FFmpeg prints build capabilities and exits."""

    system = staticmethod(platform.system)
    which = staticmethod(shutil.which)

    @staticmethod
    def file_mode(path):
        try:
            return path.stat().st_mode
        except FileNotFoundError:
            return None

    @staticmethod
    def access(path, mode):
        return os.access(path, mode)

    @staticmethod
    def has_evdev():
        return importlib.util.find_spec("evdev") is not None

    @staticmethod
    def ffmpeg_listing(binary, flag):
        return subprocess.run(
            [binary, "-hide_banner", flag],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=5,
            check=True,
            encoding="utf-8",
            errors="replace",
        ).stdout


def check_ffmpeg(probe, binary, flag, title, pattern, required):
    try:
        output = probe.ffmpeg_listing(binary, flag)
    except (OSError, subprocess.SubprocessError):
        return Check(title, "unknown", True, "FFmpeg no respondió al listado de capacidades.")
    heading = "Devices:" if flag == "-devices" else "Encoders:"
    if not any(line.strip() == heading for line in output.splitlines()):
        return Check(title, "unknown", True, "FFmpeg no devolvió un listado reconocible.")
    matches = map(pattern.match, output.splitlines())
    names = {match.group(1) for match in matches if match}
    missing = sorted(required - names)
    if missing:
        return Check(title, "fail", True, "La compilación de FFmpeg no ofrece: " + ", ".join(missing) + ".")
    return Check(title, "pass", True, "Disponible: " + ", ".join(sorted(required)) + ".")


def check_display(probe, environ, selected):
    # The server defaults to :0.0 but can take the user's current X display.
    display = selected or environ.get("DISPLAY") or ":0.0"
    local = re.fullmatch(r"(?:(?:unix|local)/?)?:(\d{1,5})(?:\.\d{1,3})?", display)
    if not local:
        return Check("X11", "unknown", True, "DISPLAY no identifica un socket X11 local comprobable.")
    endpoint = Path(f"/tmp/.X11-unix/X{int(local.group(1))}")
    try:
        mode = probe.file_mode(endpoint)
    except OSError:
        return Check("X11", "unknown", True, "No se pudieron leer los metadatos del socket X11.")
    if mode is not None and not stat.S_ISSOCK(mode):
        return Check("X11", "fail", True, f"{endpoint} existe, pero no es un socket X11.")
    if mode is None:
        return Check("X11", "unknown", True, f"No se ve {endpoint}; revisa DISPLAY y la sesión X11/Xwayland.")
    detail = f"Socket presente para {display}; permisos de captura no comprobados."
    if display != ":0.0":
        detail += f" Usa --display {display} al iniciar el servidor."
    return Check("X11", "pass", True, detail)


def check_packer(probe, root):
    packer = root / "server" / "tools" / "psvpack"
    try:
        mode = probe.file_mode(packer)
        if mode is None or not stat.S_ISREG(mode):
            return Check("psvpack", "fail", True, "Falta server/tools/psvpack: compílalo desde server/ con "
                         "cc -O2 -o tools/psvpack tools/psvpack.c.")
        if not probe.access(packer, os.X_OK):
            return Check("psvpack", "fail", True, "Existe, pero este usuario no tiene permiso para ejecutarlo.")
    except OSError:
        return Check("psvpack", "unknown", True, "No se pudieron consultar los permisos de ejecución.")
    return Check("psvpack", "pass", True, "Archivo ejecutable presente; no se ha iniciado.")


def check_uinput(probe, required):
    try:
        device = Path("/dev/uinput")
        mode = probe.file_mode(device)
        if mode is None or not stat.S_ISCHR(mode):
            return Check("uinput", "fail", required, "No se encontró el dispositivo /dev/uinput.")
        if not probe.access(device, os.W_OK):
            return Check("uinput", "fail", required, "Este usuario no tiene permiso de escritura en /dev/uinput.")
    except OSError:
        return Check("uinput", "unknown", required, "No se pudieron consultar los permisos de /dev/uinput.")
    return Check("uinput", "pass", required, "Metadatos y permiso de escritura visibles; no se abrió.")


def check_usb(path, required):
    try:
        if not path.is_file():
            return Check("INI USB", "fail", required, "No se encontró un archivo de configuración regular.")
        with path.open("rb") as config:
            data = config.read(16384)
    except OSError:
        return Check("INI USB", "unknown", required, "No se pudo leer la configuración.")
    if len(data) >= 16384 or b"\0" in data or data.startswith(b"\xef\xbb\xbf"):
        return Check("INI USB", "fail", required, "Usa un INI de texto sin BOM de menos de 16 KiB.")
    try:
        parser = configparser.ConfigParser(
            interpolation=None, delimiters=("=",), inline_comment_prefixes=(";", "#")
        )
        parser.read_string(data.decode("utf-8"))
        sections = {name.lower(): parser[name] for name in parser.sections()}
    except (UnicodeDecodeError, configparser.Error):
        return Check("INI USB", "fail", required, "No se pudo interpretar el INI como texto UTF-8.")
    try:
        if "link" not in sections or "servidor" not in sections["link"]:
            raise ValueError
        server = ipaddress.IPv4Address(sections["link"]["servidor"])
        if server.is_unspecified or server.is_loopback or server.is_multicast or int(server) == 0xffffffff:
            raise ValueError
    except ValueError:
        return Check("INI USB", "fail", required, "Configura [link] servidor con la IPv4 LAN del PC anfitrión.")
    red = sections.get("red", {})
    if red.get("ip", "dhcp").lower() != "dhcp":
        try:
            console = ipaddress.IPv4Address(red["ip"])
            if (console == server or console.is_unspecified or console.is_loopback
                    or console.is_multicast or int(console) == 0xffffffff):
                raise ValueError
            netmask = str(ipaddress.IPv4Address(red.get("mascara", "255.255.255.0")))
            ipaddress.IPv4Network("0.0.0.0/" + netmask)
            if red.get("puerta"):
                ipaddress.IPv4Address(red["puerta"])
        except ValueError:
            return Check("INI USB", "fail", required, "Revisa la IPv4 estática, máscara y puerta de [red].")
    detail = "Formato e IPv4 válidos; conectividad no comprobada."
    if path.name.endswith(".example"):
        detail = "Ejemplo válido: copia como ipubench/config.ini y cambia la IPv4 por la de tu PC."
    return Check("INI USB", "pass", required, detail)


def inspect(probe, environ, root, *, display=None, require_input=False, usb_config=None):
    system = probe.system()
    linux = system == "Linux"
    checks = [Check("Plataforma", "pass" if linux else "fail", True,
                    "Linux detectado." if linux else f"{system or 'Plataforma desconocida'}: usa Linux para el host.")]
    ffmpeg = probe.which("ffmpeg")
    checks.append(Check("FFmpeg", "pass" if ffmpeg else "fail", True,
                        "Comando localizado." if ffmpeg else "No se encontró ffmpeg en PATH."))
    if linux and ffmpeg:
        checks.append(check_ffmpeg(probe, ffmpeg, "-devices", "Captura FFmpeg",
                                   re.compile(r"^\s*D[.E]?\s+([\w-]+)\s+"), {"x11grab", "pulse"}))
        checks.append(check_ffmpeg(probe, ffmpeg, "-encoders", "Codificación FFmpeg",
                                   re.compile(r"^\s*[AV][A-Z.]{5}\s+([\w-]+)\s+"), {"mpeg2video", "mp2"}))
    if linux:
        checks.append(check_display(probe, environ, display))
        checks.append(check_packer(probe, root))
        pactl = probe.which("pactl")
        checks.append(Check("pactl", "pass" if pactl else "fail", False,
                            "Disponible para enumerar fuentes manualmente." if pactl else
                            "No está instalado; es opcional para consultar fuentes PulseAudio/PipeWire."))
        try:
            evdev = probe.has_evdev()
            checks.append(Check("python3-evdev", "pass" if evdev else "fail", require_input,
                                "Módulo visible para este Python." if evdev else "Módulo no encontrado."))
        except (ImportError, OSError, ValueError):
            checks.append(Check("python3-evdev", "unknown", require_input,
                                "No se pudo comprobar si el módulo está disponible."))
        checks.append(check_uinput(probe, require_input))
    else:
        checks.append(Check("Host Linux", "unknown", True,
                            "X11, empaquetador nativo y dispositivos Linux no comprobados en esta plataforma."))
    compiler = probe.which("cc") or probe.which("gcc") or probe.which("clang")
    checks.append(Check("Compilador C", "pass" if compiler else "fail", False,
                        "Comando localizado." if compiler else "Solo es necesario si vas a compilar psvpack."))
    checks.append(check_usb(usb_config if usb_config is not None else root / SAMPLE, usb_config is not None))
    return checks


def exit_status(checks):
    states = {check.state for check in checks if check.required}
    return 1 if "fail" in states else 2 if "unknown" in states else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Comprueba requisitos de PS2P sin iniciar el servidor.")
    parser.add_argument("--display", help="pantalla del servidor; usa DISPLAY o :0.0 si no se especifica")
    parser.add_argument("--require-input", action="store_true", help="exige evdev y uinput para el mando")
    parser.add_argument("--usb-config", type=Path, help="valida un INI del USB; si se omite, revisa el ejemplo")
    parser.add_argument("--json", action="store_true", help="imprime resultados estructurados")
    args = parser.parse_args(argv)
    checks = inspect(HostProbe(), os.environ, ROOT, display=args.display,
                     require_input=args.require_input, usb_config=args.usb_config)
    code = exit_status(checks)
    if args.json:
        print(json.dumps({"exit_code": code, "checks": [asdict(check) for check in checks], "note": NOTE}))
    else:
        labels = {"pass": "OK", "fail": "FALTA", "unknown": "INCONCLUSO"}
        for check in checks:
            print(f"[{labels[check.state]}] {check.name} "
                  f"({'necesario' if check.required else 'opcional'}): {check.detail}")
        print(NOTE)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
