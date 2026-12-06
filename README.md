# CapturG

**CapturG** es una aplicación de escritorio para **Windows** inspirada en **CleanShot**, diseñada para capturar un área de la pantalla, marcar detalles con letras, difuminar datos privados y copiar o guardar el resultado en PNG **100 % en local y sin dependencias externas**.

![Plataforma](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.8%2B%20stdlib-3776AB?style=flat-square&logo=python)
![Offline](https://img.shields.io/badge/Modo-100%25%20Local-30D158?style=flat-square)
![Dependencias](https://img.shields.io/badge/Dependencias-Ninguna%20(Zero%20pip)-FF9F0A?style=flat-square)

---

## Vista previa (antes y después)

Resultado generado y verificado automáticamente por [`test_capturg.py`](test_capturg.py):

| Área seleccionada (original) | PNG exportado con CapturG (difuminado + letras) |
| :---: | :---: |
| ![Área seleccionada](pruebas/01_area_seleccionada.png) | ![PNG exportado con CapturG](pruebas/02_capturg_exportado.png) |

> En el PNG exportado, el difuminado (**gaussiano suave** en Correo, API Key y Teléfono; **pixelado** en IBAN) se hornea directamente en los píxeles finales y las insignias **`A`** (con flecha) y **`B`** se renderizan con tipografía vectorial antialiasada.

---

## Características principales

- **Barra flotante sencilla**: siempre encima de tus ventanas (`always-on-top`), arrastrable y sin desorden visual.
- **Selección de área de pantalla**: captura nativa Win32 GDI (`BitBlt`) con soporte **HiDPI (Per-Monitor V2)** y **multi-monitor**, pantalla congelada, medidas `W × H px` en vivo y `ESC` para cancelar.
- **Marcadores de detalle con letra (`A`–`Z`)**:
  - **Clic directo**: coloca una insignia circular con sombra suave y borde blanco.
  - **Clic y arrastrar**: dibuja una flecha desde el detalle hasta la insignia de letra.
  - Avance automático (`A → B → C...`) y paleta de 6 colores de alto contraste.
- **Difuminado permanente de datos privados**:
  - **Suave**: difuminado gaussiano real en 3 pasadas separables con sumas prefijas `O(W·H)`.
  - **Pixelado**: mosaico por bloques con intensidad configurable (`Suave`, `Medio`, `Fuerte`).
- **Exportación local instantánea**:
  - **Copiar (`Ctrl+C`)**: copia al portapapeles de Windows en formatos `CF_DIB` y `PNG` simultáneamente.
  - **Guardar PNG (`Ctrl+S`)**: guarda el PNG final en `Imágenes\CapturG\` (o donde elijas).
- **Historial no destructivo**: `Deshacer` (`Ctrl+Z`), `Rehacer` (`Ctrl+Y`) y `Limpiar`.

---

## Instalación y uso en Windows

No requiere `pip install` ni conexión a internet; solo **Python 3.8+** instalado en Windows (incluye `tkinter` por defecto).

1. Clona o descarga este repositorio:
   ```bat
   git clone https://github.com/gablun/CapturG.git
   cd CapturG
   ```
2. Haz doble clic en **`Iniciar_CapturG.bat`** (o directamente en **`CapturG.pyw`** para abrir sin consola).
3. Pulsa **✂ Capturar área**, arrastra sobre la zona de pantalla deseada, marca detalles con **● Letra**, oculta datos privados con **▦ Difuminar** y pulsa **Copiar** o **Guardar PNG**.

También puedes abrir una imagen PNG existente desde la barra flotante (**Abrir PNG**) o por línea de comandos:

```bat
python capturg_app.py --open ruta\a\mi_captura.png
```

---

## Atajos de teclado en el editor

| Atajo | Acción |
| :--- | :--- |
| `L` | Activar herramienta **Letra** |
| `B` | Activar herramienta **Difuminar** |
| `Ctrl + Z` | Deshacer último cambio |
| `Ctrl + Y` | Rehacer cambio |
| `Ctrl + C` | Copiar captura renderizada al portapapeles de Windows |
| `Ctrl + S` | Guardar captura renderizada como archivo PNG |
| `ESC` | Cancelar selección de área |

---

## Estructura del proyecto

```text
capturg/
├── CapturG.pyw             # Lanzador sin consola para Windows
├── Iniciar_CapturG.bat     # Lanzador rápido con detección automática de Python
├── capturg_app.py          # Interfaz gráfica: barra flotante, selector y editor
├── capturg_engine.py       # Motor puro en Python: PNG, difuminado real y letras SDF
├── win32_native.py         # Integración nativa Win32 (HiDPI, BitBlt, portapapeles, DWM)
├── test_capturg.py         # Suite de pruebas con captura de ejemplo y verificación de PNG
├── docs/
│   └── ARQUITECTURA.md     # Documentación técnica del motor y pipeline de renderizado
├── pruebas/
│   ├── 00_pantalla_ejemplo.png
│   ├── 01_area_seleccionada.png
│   └── 02_capturg_exportado.png
├── LICENSE                 # Licencia MIT
└── README.md
```

---

## Pruebas automatizadas

Puedes ejecutar la verificación completa en cualquier sistema con Python 3.8+:

```bash
python3 test_capturg.py
```

La prueba genera una captura de ejemplo, recorta el área, aplica difuminado gaussiano y pixelado sobre datos sensibles, añade marcadores `A` y `B`, valida `Undo/Redo`, verifica la estructura `CF_DIB` de Windows, exporta el PNG, lo recarga desde disco y comprueba matemáticamente la caída de nitidez en cada zona difuminada (> 84–98 % de reducción) junto con la integridad bit a bit de las zonas no editadas.

---

## Documentación adicional

Consulta [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) para ver el detalle técnico del decodificador/codificador PNG, el difuminado gaussiano por sumas prefijas, la tipografía vectorial SDF y la integración con la API Win32.

## Licencia

Distribuido bajo licencia **MIT**. Consulta [LICENSE](LICENSE) para más detalles.
