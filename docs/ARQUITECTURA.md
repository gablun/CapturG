# Arquitectura Técnica de CapturG

CapturG está estructurado en **tres capas desacopladas** sin dependencias externas de terceros, permitiendo que el motor gráfico se pruebe en cualquier plataforma (Linux/Windows/macOS) mientras la captura de pantalla y el portapapeles aprovechan directamente las APIs nativas de Windows.

---

## 1. Diagrama de módulos

```text
+---------------------------------------------------------------+
|  CapturG.pyw / Iniciar_CapturG.bat  (Lanzadores Windows)      |
+-------------------------------+-------------------------------+
                                |
                                v
+---------------------------------------------------------------+
|  capturg_app.py  (Interfaz Tkinter estilo CleanShot)          |
|  - CapturGFloatingBar: barra flotante always-on-top           |
|  - RegionSelectorOverlay: selector fullscreen con medidas     |
|  - CaptureEditorWindow: herramientas Letra / Difuminar        |
+---------------+-------------------------------+---------------+
                |                               |
                v                               v
+-------------------------------+ +-----------------------------+
|  capturg_engine.py            | |  win32_native.py (ctypes)   |
|  - ImageBuffer (RGBA8888)     | |  - Per-Monitor DPI V2       |
|  - PNG Decode / Encode        | |  - Virtual Screen Metrics   |
|  - Gaussian 3-pass & Pixelate | |  - GDI32 BitBlt Capture     |
|  - SDF Vector Letter Badges   | |  - Clipboard CF_DIB + PNG   |
|  - CaptureSession (Undo/Redo) | |  - Win11 DWM Rounded/Dark   |
+-------------------------------+ +-----------------------------+
```

---

## 2. Motor de imagen (`capturg_engine.py`)

### 2.1 `ImageBuffer` y soporte PNG estándar
- Almacena la imagen en memoria como un `bytearray` contiguo en formato **RGBA8888** (`width * height * 4` bytes).
- **Decodificador PNG (RFC 2083)**: soporta tipos de color `0` (escala de grises), `2` (RGB), `3` (paleta `PLTE` + `tRNS`), `4` (gris+alfa) y `6` (RGBA), profundidades de 8 y 16 bits, todos los filtros de scanline (`None`, `Sub`, `Up`, `Average`, `Paeth`) e imágenes entrelazadas `Adam7`.
- **Codificador PNG**: aplica filtro `Sub` por fila y compresión `zlib` para generar archivos PNG estándar, nítidos y compactos.
- **Exportación rápida para UI y portapapeles**:
  - `to_ppm_bytes()`: genera PPM binario `P6` en pocos milisegundos para actualizar `tk.PhotoImage`.
  - `to_dib_bytes()`: construye un encabezado `BITMAPINFOHEADER` (40 bytes) seguido de píxeles BGRA bottom-up listos para `SetClipboardData(CF_DIB, ...)`.

### 2.2 Difuminado real permanente
Todo difuminado se hornea sobre los píxeles RGBA del buffer final durante `CaptureSession.render()`, garantizando que **lo que se ve en pantalla es idéntico a lo que se exporta en el PNG y se copia al portapapeles**:

- **Modo `gaussian`**: implementa un **box blur separable en 3 pasadas** (horizontal + vertical) usando **sumas prefijas**, con complejidad `O(W · H)` independiente del radio. Por el teorema central del límite, 3 pasadas de media móvil producen un difuminado gaussiano suave y uniforme que vuelve completamente ilegible el texto sensible.
- **Modo `pixelate`**: promedia bloques `B × B` píxeles dentro del rectángulo seleccionado para un efecto mosaico limpio.

### 2.3 Marcadores de letra vectoriales (SDF)
En lugar de depender de fuentes del sistema o archivos `.ttf` externos, los 36 glifos (`A`–`Z` y `0`–`9`) se definen como primitivas geométricas (segmentos y arcos elípticos). Para cada píxel del marcador se calcula la distancia euclidiana exacta al trazo más cercano (*Signed Distance Field*) con suavizado subpíxel, acompañado de:
1. Flecha indicadora opcional con sombra y contorno blanco.
2. Sombra proyectada gaussiana debajo del círculo.
3. Borde exterior blanco de alto contraste y relleno circular.

### 2.4 Orden de composición en `CaptureSession.render()`
1. Copia de la imagen recortada original (`base_image`).
2. Aplicación de todas las regiones `BlurRegion` sobre los píxeles.
3. Renderizado de todos los `LetterMarker` encima para mantener las letras siempre nítidas incluso si coinciden con una zona difuminada.

---

## 3. Integración nativa Windows (`win32_native.py`)

- **HiDPI**: invoca `SetProcessDpiAwarenessContext(-4)` (`DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2`) con respaldo a `shcore.SetProcessDpiAwareness(2)` y `SetProcessDPIAware()`, evitando recortes desplazados en monitores con escala 125 %, 150 % o 200 %.
- **Captura de pantalla**: lee las dimensiones del escritorio virtual (`SM_XVIRTUALSCREEN`..`SM_CYVIRTUALSCREEN`), captura con `BitBlt(SRCCOPY | CAPTUREBLT)` y extrae los píxeles con `GetDIBits` en formato 32-bit BGRA top-down liberando todos los handles GDI en un bloque `finally`.
- **Portapapeles**: reintenta `OpenClipboard` ante bloqueos temporales de otras apps y escribe simultáneamente `CF_DIB` y el formato registrado `"PNG"` para máxima compatibilidad con navegadores, editores y apps de mensajería.
- **Estética Windows 11**: aplica `DwmSetWindowAttribute` (`DWMWA_USE_IMMERSIVE_DARK_MODE` y `DWMWA_WINDOW_CORNER_PREFERENCE`).

---

## 4. Verificación automatizada (`test_capturg.py`)

El script de pruebas valida de extremo a extremo:
1. Compilación sintáctica de todos los módulos (`py_compile`).
2. Generación de una captura sintética de escritorio (`1120 × 680`) con texto nítido simulando datos privados.
3. Recorte de área, aplicación de difuminado gaussiano y pixelado, inserción de letras `A` y `B`, y operaciones `undo()` / `redo()`.
4. Exportación a PNG y verificación del bloque `CF_DIB`.
5. Recarga del PNG exportado desde disco para comprobar:
   - Caída de energía de gradientes (nitidez) > 84–98 % dentro de cada área difuminada.
   - `0` píxeles modificados en áreas fuera de las anotaciones.
   - Presencia verificada de los colores de relleno y píxeles blancos de las letras `A` y `B`.
