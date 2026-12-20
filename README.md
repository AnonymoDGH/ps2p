<img src="assets/ps2p-logo.svg" width="730" alt="PS2P Remote Play">

# PS2P

**Remote Play en una PS2 real, desde un PC Linux.** El PC ejecuta el juego o emulador y transmite el vídeo y el audio; la consola devuelve el mando por la red local. PS2P no ejecuta PPSSPP en la PS2.

## Estado y pruebas

- `source/`: cliente PS2, basado en [NULD-AV](https://github.com/danielnuld/nuld-av). Este árbol aún no contiene la fuente de `src/mc.o`.
- `server/`: servidor de vídeo/audio, empaquetador PSV y receptor del mando para Linux.
- `usb/ipubench/config.ini.example`: copia de ejemplo para configurar el cliente. No contiene datos privados.
- `assets/`: icono y logotipo originales de PS2P.

Para revisar los requisitos del cliente sin construirlo:

```sh
bash source/build.sh --check
```

Pruebas de la lógica del host, sin abrir red, capturar el escritorio ni tocar `/dev/uinput`:

```sh
python -m unittest discover -s tests -v
```

## Preparación para una prueba en LAN

El histórico [README del paquete](README-LEEME.txt) describe el ELF compilado que venía en el ZIP. Este repositorio conserva solo el código y recursos de trabajo, no ese ELF ni el empaquetador precompilado.

En el PC Linux con los requisitos del paquete instalado, el empaquetador se compila desde `server/` con `cc -O2 -o tools/psvpack tools/psvpack.c`. Para el mando, indica la IP real de la PS2 con `--peer` y, si el PC tiene varias interfaces, la IP local del PC con `--bind`. Ejemplo con direcciones de muestra:

```sh
sudo python3 remoteplay_input.py --peer 192.168.1.50 --bind 192.168.1.100
```

El filtro por IP no autentica al equipo. Usa una LAN de confianza, limita el acceso por firewall y no expongas el servidor a Internet. Las pruebas en PC no sustituyen una prueba con la consola.

## Créditos

El autor compartió PS2P en [Proyecto PS2P](https://github.com/AnonymoDGH/stim-link/issues/1). Se conservan las atribuciones, la licencia MIT de [`source/LICENSE`](source/LICENSE) y los avisos por archivo. No se aplica automáticamente MIT a todos los componentes ni se usan marcas oficiales de PlayStation en los assets nuevos.
