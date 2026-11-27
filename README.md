# LocalPress

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-111827)](#instalación)

**LocalPress** es un software local (100% offline, sin nube ni límites de tamaño) diseñado para comprimir **cualquier archivo o carpeta al máximo posible**, combinando:

1. **Modo Sin Pérdida Ultra (`.lpress`)** — Compresión **100% reversible bit a bit** verificada con **SHA-256**. Compite automáticamente múltiples motores nativos (`XZ/LZMA2 Extreme`, `XZ Diccionario Grande`, filtros ejecutables `BCJ ARM64/x86`, `XZ Delta-4`, `Zstandard Ultra -22`, `Brotli -q 11`, `Bzip2 -9`, `Zlib`, `store`) junto con preprocesadores reversibles (`delta`, `transpose`) y empaquetado TAR sólido ordenado por extensión.
2. **Modo Formato Extremo (`--media`)** — Optimización inteligente por formato para lograr reducciones del **60% al 95%+** manteniendo formatos estándar reproducibles:
   - **Imágenes** (`.png`, `.jpg`, `.webp`, `.bmp`, `.tiff`): competición automática **AVIF vs WebP**, JPEG progresivo, cuantización PNG o `jpegtran` sin pérdida.
   - **Vídeos** (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`): transcodificación con `ffmpeg` a **HEVC (`libx265`)** y **AV1 (`libsvtav1`)**.
   - **Audio** (`.wav`, `.flac`, `.mp3`, `.m4a`): codificación eficiente **Opus VBR (`libopus`)**.
   - **Office y ZIP** (`.docx`, `.pptx`, `.xlsx`, `.epub`, `.zip`): reempaquetado `Deflate-9` + optimización automática de imágenes incrustadas preservando la validez del documento.
   - **PDF** (`.pdf`): optimización nativa con Ghostscript (`gs`) si está instalado, o `.lpress` sin pérdida.

---

## Inicio rápido

### 1. Ejecutar la interfaz web local
```bash
./start.sh
```
Abre automáticamente **`http://127.0.0.1:8420`** en tu navegador (en macOS también puedes hacer doble clic en `LocalPress.command`).

Desde la interfaz puedes:
- Arrastrar **uno o varios archivos** (varios archivos se agrupan en un único paquete sólido `.lpress`).
- Elegir archivos o **carpetas completas** con el selector nativo de Finder (sin copiar archivos multi-GB por red).
- Ver el análisis instantáneo de **entropía de Shannon**, la tabla comparativa de todos los motores evaluados y el historial de espacio ahorrado.

### 2. Usar desde terminal (CLI)
Puedes pasar cualquier subcomando directamente a `./start.sh` (o `localpress` tras `pip install -e .`):

```bash
# Analizar entropía y estrategia recomendada
./start.sh analyze ruta/al/archivo

# Comparar todos los motores sin pérdida sobre un archivo
./start.sh benchmark datos.csv

# Comprimir cualquier archivo o carpeta al máximo sin pérdida (.lpress)
./start.sh compress mi_carpeta_o_archivo

# Empaquetar múltiples archivos en un único .lpress sólido
./start.sh compress a.json b.csv c.log --bundle -o respaldo.lpress

# Descomprimir y verificar integridad SHA-256 bit a bit
./start.sh decompress respaldo.lpress

# Inspeccionar metadatos de un .lpress sin descomprimir
./start.sh inspect respaldo.lpress

# Compresión extrema multimedia / Office / PDF
./start.sh compress video.mp4 --media --preset extreme
./start.sh compress foto.png --media --preset extreme --format auto
./start.sh compress audio.wav --media --preset high
./start.sh compress presentacion.pptx --media --preset high
```

---

## Instalación

El núcleo CLI funciona únicamente con la biblioteca estándar de Python (`>= 3.9`). Para habilitar la interfaz web, AVIF/WebP, preprocesado acelerado con NumPy y tablas `rich`:

```bash
pip install -e ".[full]"
# o bien:
pip install -r requirements.txt
```

### Motores nativos recomendados
LocalPress detecta automáticamente los binarios disponibles en el sistema (`PATH`, `/opt/homebrew/bin`, `/usr/local/bin`):

- **macOS (Homebrew):**
  ```bash
  brew install xz zstd brotli ffmpeg webp jpeg-turbo ghostscript
  ```
- **Ubuntu / Debian:**
  ```bash
  sudo apt-get install xz-utils zstd brotli bzip2 ffmpeg webp libjpeg-turbo-progs ghostscript
  ```

---

## Benchmarks medidos

Resultados reales medidos en pruebas sintéticas reproducibles con LocalPress v1.1.0:

| Escenario de prueba | Modo | Original | Resultado | Reducción | Motor ganador |
| :--- | :--- | ---: | ---: | ---: | :--- |
| Logs CSV estructurados (25k filas) | Sin pérdida (`.lpress`) | 1.36 MB | 1.37 KB | **99.90%** (994x) | `brotli-max` |
| Array binario `int32` (100k valores) | Sin pérdida (`.lpress`) | 400 KB | 417 B | **99.90%** (959x) | `transpose:4+delta:1 -> zstd-ultra` |
| Imagen PNG 1080p (gradiente + ruido) | Formato extremo | 4.61 MB | 7.75 KB | **99.83%** (594x) | `pillow-avif-q36` (auto AVIF vs WebP) |
| Audio WAV sin comprimir (5s) | Formato extremo | 441 KB | 47.9 KB | **89.14%** (9.2x) | `opus-64k` |

> **Nota sobre archivos reales:** En datos del mundo real, la reducción depende de la entropía de Shannon: texto/código/JSON/backups suelen reducirse un **70%–95%** sin pérdida; vídeos/fotos/audio/Office ya comprimidos se reducen un **50%–90%** en modo `--media`; y archivos cifrados o aleatorios (~8.0 bits/byte) usan automáticamente el fallback `store` sin inflar el payload.

---

## Formato del contenedor `.lpress`

```text
+------------+-------------------+------------------------+----------------------+
| MAGIC (8B) | HEADER_LEN (4B BE)| JSON METADATA (UTF-8)  | COMPRESSED PAYLOAD   |
| "LPRESS01" | uint32            | version, name, is_dir, | (raw stream del      |
|            |                   | original_size, sha256, |  motor ganador)      |
|            |                   | engine, preprocessors  |                      |
+------------+-------------------+------------------------+----------------------+
```

- Al descomprimir, LocalPress extrae exactamente `payload_size` bytes, invierte la cadena de preprocesadores en orden reverso y **verifica el SHA-256 original antes de entregar el archivo**.
- Las extracciones TAR validan cada entrada contra ataques de *path traversal* (`../` y enlaces simbólicos externos).

---

## Arquitectura del proyecto

```text
LocalPress/
├── start.sh                       # Lanzador rápido (Web UI o CLI)
├── LocalPress.command             # Lanzador directo con doble clic en macOS
├── pyproject.toml                 # Empaquetado Python y script `localpress`
├── localpress/
│   ├── cli.py                     # CLI completa con tablas Rich
│   ├── core/
│   │   ├── analyzer.py            # Entropía de Shannon y detección por magic bytes
│   │   ├── binaries.py            # Descubrimiento de motores nativos
│   │   ├── engines.py             # Carrera multi-motor sin pérdida (.lpress)
│   │   ├── format.py              # Formato .lpress + TAR sólido ordenado por extensión
│   │   ├── media.py               # Compresor AVIF/WebP/x265/AV1/Opus/Office/PDF
│   │   └── preprocessors.py       # Filtros reversibles delta y transpose (NumPy/Python)
│   └── web/
│       ├── server.py              # API FastAPI con streaming y trabajos en segundo plano
│       └── static/                # Interfaz web HTML/CSS/JS sin frameworks pesados
└── tests/
    └── test_localpress.py         # Suite completa de 65 pruebas automatizadas
```

---

## Desarrollo y pruebas

```bash
pip install -e ".[full,dev]"
pytest -v
```

Consulta [CONTRIBUTING.md](CONTRIBUTING.md) y [CHANGELOG.md](CHANGELOG.md) para más detalles.

## Licencia

Distribuido bajo licencia **MIT**. Consulta [LICENSE](LICENSE).
