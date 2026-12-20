PS2P — PAQUETE DE PRUEBA PARA ANONYMODOGH
==========================================

CONTENIDO
---------
client/PS2P.elf
    ELF final ya compilado. No necesita compilarse para probarlo.

usb/ipubench/config.ini.example
    Ejemplo de configuración para el USB.

server/
    Servidor de video/audio, receptor de controles y herramientas.
    El servidor incluido NO detiene Docker, Jellyfin ni TubeStation
    y NO inicia PPSSPP automáticamente.

source/
    Código fuente del cliente PS2, bibliotecas y archivos de compilación.

PRUEBA EN LA PS2
----------------
1. Copiar PS2P.elf al USB.
2. Crear la carpeta ipubench en la raíz del USB.
3. Copiar config.ini.example dentro de ipubench y renombrarlo config.ini.
4. Editar [link] servidor con la IP LAN del PC que ejecutará el servidor.
5. Conectar la PS2 a la misma red que el PC e iniciar PS2P.elf.

El cliente busca mass0:/ipubench/config.ini.
Los resultados se escriben en mass0:/ipubench/results.txt.

SERVIDOR LINUX
--------------
Instalar dependencias:
    sudo apt install ffmpeg python3 python3-evdev

El sistema debe tener una sesión gráfica X11 y una fuente de audio
PulseAudio o PipeWire-Pulse accesible para el usuario que ejecuta
el servidor.

Desde la carpeta server del paquete, abrir dos terminales:

Terminal 1 — controles:
    sudo modprobe uinput
    sudo python3 remoteplay_input.py

Terminal 2 — video y audio:
    python3 tools/remoteplay_server.py --display=:0.0 --size=1280x720 --fps=10 --rate=1500000

Si la fuente de audio no se llama auto_null.monitor, consultar:
    pactl list short sources

Y arrancar el servidor indicando la fuente correcta:
    python3 tools/remoteplay_server.py --display=:0.0 --audio-source=NOMBRE_DE_FUENTE

Abrir previamente el emulador o aplicación que se quiera mostrar en
la pantalla indicada por --display.

Puertos UDP:
    8091 — transmisión de video y audio
    8092 — controles PS2

Permitir esos puertos en el firewall y usar la IP LAN del PC en
config.ini. El audio se captura del monitor de la fuente PulseAudio.

COMPILACIÓN OPCIONAL
--------------------
Solo si se desea modificar o recompilar el cliente:
- Instalar PS2DEV/PS2SDK y sus dependencias, incluido libmad.
- Configurar PS2DEV y PS2SDK.
- Desde source ejecutar:
      ./build.sh example/PS2P.elf

No es necesario compilar para probar el ELF incluido.

NOTA
----
Este paquete es una copia independiente para pruebas. No incluye
configuraciones privadas, direcciones IP del servidor original,
copias antiguas de ELF, objetos de compilación ni archivos temporales.
