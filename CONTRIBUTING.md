# Guía de Contribución a LocalPress

¡Gracias por tu interés en mejorar **LocalPress**!

## Entorno de desarrollo

```bash
git clone https://github.com/<tu-usuario>/LocalPress.git
cd LocalPress
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[full,dev]"
```

### Herramientas nativas recomendadas

En **macOS (Homebrew)**:
```bash
brew install xz zstd brotli ffmpeg webp jpeg-turbo ghostscript
```

En **Ubuntu / Debian**:
```bash
sudo apt-get install xz-utils zstd brotli bzip2 ffmpeg webp libjpeg-turbo-progs ghostscript
```

## Ejecutar pruebas

```bash
pytest -v
```

## Convenciones
- Mantén el núcleo sin pérdida (`localpress/core/`) 100% determinista, reversible bit a bit y verificado con `SHA-256`.
- Cualquier nuevo preprocesador debe incluir pruebas de ida y vuelta exacta (`apply_pipeline` / `invert_pipeline`) sobre buffers vacíos, impares y aleatorios.
- Asegúrate de que todos los tests pasen antes de abrir un Pull Request.
