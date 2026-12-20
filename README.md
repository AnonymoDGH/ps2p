<p align="center">
  <img src="assets/ps2p-logo.svg" width="740" alt="PS2P Remote Play">
</p>

# PS2P

Juega desde una **PlayStation 2 real** a lo que ejecuta un PC Linux en la misma red. El PC corre PPSSPP u otra aplicación y envía el vídeo y el audio. La PS2 muestra esa señal y devuelve los controles del mando. **PS2P no es un emulador ni un launcher de juegos.**

[Primera prueba](#primera-prueba) · [Ajustar el vídeo](#ajustar-el-vídeo) · [Solución de problemas](#solución-de-problemas) · [Desarrollo](#desarrollo)

## Primera prueba

Necesitas una PS2 con Ethernet y un launcher de homebrew, una memoria USB y el `PS2P.elf` del paquete de pruebas del autor. El repositorio contiene fuentes, **no el ELF**. Para probar el binario que ya tienes no necesitas PS2SDK ni recompilar.

En el PC necesitas una **sesión X11** y audio PulseAudio o PipeWire con compatibilidad PulseAudio. Los ejemplos usan Debian/Ubuntu. Ejecuta los comandos desde la raíz del repo y mantén la PS2 y el PC en una LAN de confianza, preferiblemente por cable.

### 1. Prepara el PC

```sh
sudo apt install build-essential ffmpeg python3 python3-evdev pulseaudio-utils
make -C server
python3 server/tools/doctor.py
```

Si ya preparaste el USB, también puedes revisar su configuración con
`python3 server/tools/doctor.py --require-input --usb-config /ruta/ipubench/config.ini`.
La herramienta no abre conexiones ni toca el mando virtual.

Abre PPSSPP en la sesión que vas a transmitir. Confirma tu pantalla y busca una fuente de audio que termine en `.monitor`:

```sh
printf "%s\n" "$DISPLAY"
pactl list short sources
```

Si el juego se escucha en el PC pero en la PS2 no, elige el monitor de la salida que está usando PPSSPP. FFmpeg captura una zona de la sesión X11: usa una sesión dedicada o cierra las ventanas privadas antes de iniciar. [Dispositivos de captura de FFmpeg](https://ffmpeg.org/ffmpeg-devices.html).

### 2. Prepara el USB

```text
USB/
├── PS2P.elf
└── ipubench/
    └── config.ini
```

Copia [`config.ini.example`](usb/ipubench/config.ini.example) al USB con el nombre `ipubench/config.ini`. Cambia `servidor` por **la IP LAN del PC**, no la de la consola. Deja `ip = dhcp` si tu router asigna las direcciones.

```ini
[red]
ip = dhcp

[link]
servidor = 192.168.1.100
```

### 3. Arranca el mando y la transmisión

En una terminal, carga `uinput` si tu sistema lo necesita. Sustituye las direcciones del ejemplo: `--peer` es **la IP de tu PS2** y `--bind` es la del PC. El receptor puede necesitar permisos para usar `/dev/uinput`.

```sh
sudo modprobe uinput
sudo python3 server/remoteplay_input.py --peer 192.168.1.50 --bind 192.168.1.100
```

En otra terminal, como el usuario de la sesión gráfica, cambia `TU_SALIDA.monitor` por el nombre que viste en `pactl`:

```sh
python3 server/tools/remoteplay_server.py --display "$DISPLAY" --audio-source TU_SALIDA.monitor
```

Arranca `PS2P.elf` desde la consola. El audio/vídeo usa **UDP 8091** y el mando **UDP 8092**. Limita ambos puertos por firewall a la IP local de la PS2 y no los redirijas desde Internet. El filtro por IP del mando no es autenticación.

## Ajustar el vídeo

| Opción | Predeterminado | Qué ajusta |
| --- | --- | --- |
| `--capture-size` / `--size` | `640x480` | Tamaño de la zona capturada de X11. |
| `--fps` | `10` | Cuadros por segundo pedidos al capturador. |
| `--rate` | `1500000` | Bitrate de vídeo, en bits/s. |
| `--keyframe-seconds` | `10` | Intervalo entre cuadros clave, en segundos. |

La captura **se escala a 1280×720**; el [cliente actual requiere esa resolución](source/src/nav.c). Cambiar `--capture-size` no cambia la salida que recibe la consola. Empieza con los valores por defecto y sigue la [ficha de prueba en PS2](docs/prueba-en-ps2.md) para comparar cuadros y latencia. Otros FPS e intervalos no están verificados en una PS2 real.

Para revisar los parámetros y dependencias sin iniciar la transmisión:

```sh
python3 server/tools/remoteplay_server.py --check
```

## Solución de problemas

| Si pasa esto | Revisa esto primero |
| --- | --- |
| La PS2 no conecta | Ruta `ipubench/config.ini`, IP del PC, Ethernet y acceso local a UDP 8091. |
| Hay imagen pero no audio | La fuente `.monitor` de la salida donde suena PPSSPP. |
| Hay imagen pero no mando | IP de la PS2 en `--peer`, acceso a UDP 8092 y permisos del receptor sobre `/dev/uinput`. |
| El PC dice que falta `psvpack` | Ejecuta `make -C server` en el PC Linux. |
| La imagen se corta o llega tarde | Prueba por Ethernet con los valores iniciales y consulta `ipubench/results.txt` en el USB cuando el cliente registre el resultado. |

## Desarrollo

- `source/`: cliente PS2, basado en [NULD-AV](https://github.com/danielnuld/nuld-av).
- `server/`: captura, empaquetador PSV y entrada del mando.
- `usb/`: configuración de ejemplo. `assets/`: logo e icono de PS2P.

```sh
python3 -m unittest discover -s tests -v
bash source/build.sh --check
```

Las pruebas del host no abren puertos, no capturan el escritorio y no tocan `/dev/uinput`. Para reconstruir el ELF faltan la fuente que genera `src/mc.o` (normalmente `src/mc.s`) o la revisión exacta que usó el autor, además de [PS2DEV/PS2SDK](https://github.com/ps2dev/ps2dev) con `libmad`. El chequeo de compilación informa qué falta y no construye nada.

En Windows con MinGW puedes construir el empaquetador y ejecutar las pruebas con `mingw32-make -C server CC=gcc` y `mingw32-make -C server test PYTHON=py`. Eso no habilita el servidor de captura ni el mando virtual de Linux en Windows.

## Créditos y licencias

PS2P fue compartido por su autor en [Proyecto PS2P](https://github.com/AnonymoDGH/stim-link/issues/1). El [README original del paquete](README-LEEME.txt) se conserva como referencia histórica. Se mantienen la [licencia MIT de `source/`](source/LICENSE) y los avisos de cada componente; la licencia MIT no se extiende automáticamente a todo lo incluido.

El decodificador PSV conserva la atribución de libmpeg de PS2SDK (Eugene Plotnikov, 2006–2007) y la [Academic Free License 2.0](source/LICENSE-AFL-2.0.txt). El código original de PS2SDK está disponible en [su repositorio](https://github.com/ps2dev/ps2sdk).
