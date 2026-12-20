# Ficha de prueba en una PS2 real

Sirve para comparar dos configuraciones en la misma consola. No sustituye una matriz de compatibilidad.

## Línea base

1. Usa Ethernet y los valores de [la guía inicial](../README.md#ajustar-el-vídeo): salida 1280×720, captura 640×480, 10 FPS, 1,5 Mbit/s e intervalo de cuadros clave de 10 segundos.
2. Abre la misma escena de un juego en el PC y repítela durante 60 segundos. Conserva el mismo modo de vídeo de la PS2, el monitor de audio y el tamaño de la ventana.
3. Anota si se mantienen vídeo, audio y mando. Si el cliente llega a registrar el resultado, guarda los contadores de cuadros mostrados, perdidos y tardíos de `ipubench/results.txt`. Un log incompleto se anota como tal.
4. Si quieres medir latencia, graba el mando y la pantalla juntos. Pulsa cinco veces en un menú con respuesta visual clara y cuenta los cuadros entre la pulsación y el cambio de imagen. Con un vídeo de frecuencia conocida, divide los cuadros por esa frecuencia y multiplica por 1000 para estimar milisegundos. Reporta la mediana. Es una estimación de botón a pantalla, no solo de red.

## Comparación

Repite el recorrido y cambia **una sola opción**: FPS, bitrate o intervalo de cuadros clave. No cambies la resolución de salida del cliente actual.

| Dato | Línea base | Variante |
| --- | --- | --- |
| Modelo de PS2 y conexión de vídeo | | |
| Versión o fecha del ELF | | |
| PC, modo gráfico y juego | | |
| Captura / FPS / bitrate / intervalo | | |
| Cuadros mostrados / perdidos / tardíos | | |
| Latencia aproximada (ms, mediana) | | |
| Cortes de audio, vídeo o mando | | |

No adjuntes direcciones IP, números de serie, credenciales ni capturas de ventanas privadas a reportes públicos.
