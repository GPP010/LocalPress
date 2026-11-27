# Changelog

## [1.1.0] - 2026-11-27
### Añadido
- Soporte **AVIF** para imágenes con carrera automática **AVIF vs WebP** en modo `auto` (`high`/`extreme`).
- Filtros nativos streaming **BCJ (`xz-arm64`, `xz-x86`)** para ejecutables/librerías y **`xz-delta4`** para grandes binarios/RAW.
- Empaquetado sólido TAR **ordenado por extensión y tamaño** para mejorar la compresión en carpetas y paquetes multi-archivo.
- Soporte multi-archivo en CLI (`--bundle`) y en la interfaz web (arrastrar múltiples archivos para crear un `.lpress` sólido).
- Optimización de **PDF** mediante Ghostscript (`gs`) cuando está disponible.
- Interfaz CLI enriquecida con tablas y paneles `rich` (con fallback automático sin dependencias).
- Historial de sesión con contador acumulado de espacio ahorrado y atajo `Cmd/Ctrl + Enter` en la UI web.
- Lanzador `./start.sh`, licencia MIT, CI de GitHub Actions y documentación completa.

## [1.0.0] - 2026-11-27
### Inicial
- Contenedor sin pérdida `.lpress` con verificación criptográfica SHA-256.
- Competición multi-motor (`xz-extreme`, `xz-dict`, `zstd-ultra`, `brotli-max`, `bzip2-max`, `zlib-max`, `store`) + preprocesadores reversibles (`delta`, `transpose`).
- Optimización por formato para imágenes, vídeo (`x265`/`SVT-AV1`), audio (`Opus`) y contenedores Office/ZIP.
- Interfaz web local (FastAPI) con selector nativo de Finder y CLI completa.
