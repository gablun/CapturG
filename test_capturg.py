"""
Prueba integral de CapturG con captura de ejemplo y verificación real del PNG exportado.

Ejecuta:
1. Comprobación de sintaxis de todos los módulos de CapturG.
2. Generación de una captura de escritorio realista con datos privados legibles.
3. Simulación del flujo completo de CapturG:
   - Selección de un área de la pantalla (recorte)
   - Difuminado de datos privados (gaussiano suave + pixelado)
   - Marcado de detalles con letras estilo CleanShot (A con flecha y B directa)
   - Prueba de Deshacer / Rehacer y generación de DIB para portapapeles Windows
   - Exportación del PNG final
4. Recarga del PNG exportado desde disco y comprobación matemática de que:
   - El difuminado está aplicado permanentemente en los píxeles del PNG exportado
     (caída drástica de energía de bordes/nitidez sobre los datos privados).
   - Las zonas no editadas permanecen intactas bit a bit.
   - Los marcadores de letra (A, B) aparecen con sus colores y trazos blancos nítidos.
"""

from __future__ import annotations

import os
import py_compile
import struct
import time
from typing import Dict, List, Tuple

from capturg_engine import (
    MARKER_COLORS,
    CaptureSession,
    ImageBuffer,
)

# Fuente bitmap compacta 5x7 para generar una captura de ejemplo con texto realista y nítido
_FONT_5X7: Dict[str, List[str]] = {
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".####", "#....", "#....", "#..##", "#...#", "#...#", ".###."],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "#..#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#...#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#...#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#..##", "#.#.#", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "..##.", ".#...", "#....", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["#...#", "#...#", "#...#", "#####", "....#", "....#", "....#"],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "####.", "#...#", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ".": [".....", ".....", ".....", ".....", ".....", ".##..", ".##.."],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "+": [".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."],
    "@": [".###.", "#...#", "#.###", "#.#.#", "#.###", "#....", ".###."],
    "/": ["....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."],
    "_": [".....", ".....", ".....", ".....", ".....", ".....", "#####"],
}


def draw_bitmap_text(
    img: ImageBuffer,
    x: int,
    y: int,
    text: str,
    color: Tuple[int, int, int, int],
    scale: int = 2,
) -> None:
    cursor_x = x
    step = 6 * scale
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "#":
                    img.fill_rect(
                        cursor_x + rx * scale,
                        y + ry * scale,
                        cursor_x + (rx + 1) * scale,
                        y + (ry + 1) * scale,
                        color,
                    )
        cursor_x += step


def create_sample_desktop_screenshot() -> ImageBuffer:
    """Genera una captura de pantalla de ejemplo de 1120x680 simulando una app de escritorio."""
    img = ImageBuffer.solid(1120, 680, (22, 27, 38, 255))

    # Fondo tipo escritorio con banda superior sutil
    img.fill_rect(0, 0, 1120, 32, (15, 19, 28, 255))
    draw_bitmap_text(img, 16, 10, "WINDOWS 11 DESKTOP  -  PANEL CORPORATIVO", (160, 175, 198, 255), scale=2)
    draw_bitmap_text(img, 995, 10, "22:30", (200, 210, 225, 255), scale=2)

    # Ventana de aplicación principal (de x=150..1040, y=64..620)
    img.fill_rounded_rect(150, 64, 1040, 620, 14, (246, 248, 252, 255), border_color=(72, 85, 106, 255), border_width=2)

    # Barra de título de la ventana
    img.fill_rounded_rect(150, 64, 1040, 112, 14, (30, 41, 59, 255))
    img.fill_rect(150, 96, 1040, 112, (30, 41, 59, 255))
    draw_bitmap_text(img, 174, 81, "MI EMPRESA CLOUD  /  CUENTA Y CREDENCIALES", (241, 245, 249, 255), scale=2)

    # Botones de ventana (minimizar/maximizar/cerrar)
    img.fill_rounded_rect(976, 80, 990, 94, 7, (250, 204, 21, 255))
    img.fill_rounded_rect(998, 80, 1012, 94, 7, (52, 211, 153, 255))
    img.fill_rounded_rect(1020, 80, 1034, 94, 7, (248, 113, 113, 255))

    # Barra lateral izquierda dentro de la ventana
    img.fill_rect(152, 112, 332, 618, (238, 242, 248, 255))
    img.fill_rect(332, 112, 333, 618, (212, 220, 232, 255))
    draw_bitmap_text(img, 172, 138, "RESUMEN", (100, 116, 139, 255), scale=2)
    img.fill_rounded_rect(164, 172, 320, 208, 8, (10, 132, 255, 255))
    draw_bitmap_text(img, 176, 183, "SEGURIDAD", (255, 255, 255, 255), scale=2)
    draw_bitmap_text(img, 172, 230, "FACTURAS", (100, 116, 139, 255), scale=2)
    draw_bitmap_text(img, 172, 270, "EQUIPO", (100, 116, 139, 255), scale=2)

    # Cabecera del área principal
    draw_bitmap_text(img, 360, 134, "CONFIGURACION DE CUENTA", (15, 23, 42, 255), scale=3)
    draw_bitmap_text(img, 360, 166, "REVISA EL ESTADO ANTES DE COMPARTIR", (100, 116, 139, 255), scale=2)

    # Píldora de estado "ACTIVO" (detalle que marcaremos con letra B)
    img.fill_rounded_rect(865, 134, 1012, 170, 16, (220, 252, 231, 255), border_color=(34, 197, 94, 255), border_width=2)
    draw_bitmap_text(img, 898, 145, "ACTIVO", (21, 128, 61, 255), scale=2)

    # Tarjeta de Datos Privados
    img.fill_rounded_rect(356, 200, 1014, 488, 12, (255, 255, 255, 255), border_color=(203, 213, 225, 255), border_width=2)
    draw_bitmap_text(img, 378, 220, "DATOS PRIVADOS Y CLAVES DE ACCESO", (30, 41, 59, 255), scale=2)
    img.fill_rect(376, 248, 994, 250, (226, 232, 240, 255))

    rows = [
        ("CORREO:", "CARLOS.MENDEZ@EMPRESA.ES", (248, 250, 252, 255)),
        ("API KEY:", "SK-LIVE-9482-ABCD-7731-XZ", (255, 247, 237, 255)),
        ("TELEFONO:", "+34 612 889 401", (248, 250, 252, 255)),
        ("IBAN:", "ES91 2100 0418 4502 0005", (241, 245, 249, 255)),
    ]
    base_y = 268
    for idx, (lbl, val, row_bg) in enumerate(rows):
        ry = base_y + idx * 52
        img.fill_rounded_rect(376, ry, 994, ry + 40, 6, row_bg, border_color=(226, 232, 240, 255), border_width=1)
        draw_bitmap_text(img, 390, ry + 13, lbl, (71, 85, 105, 255), scale=2)
        draw_bitmap_text(img, 540, ry + 13, val, (15, 23, 42, 255), scale=2)

    # Pie con botón de acción "EXPORTAR INFORME" (detalle que marcaremos con letra A)
    img.fill_rounded_rect(356, 514, 650, 566, 10, (10, 132, 255, 255))
    draw_bitmap_text(img, 390, 533, "EXPORTAR INFORME", (255, 255, 255, 255), scale=2)

    img.fill_rounded_rect(672, 514, 910, 566, 10, (226, 232, 240, 255), border_color=(148, 163, 184, 255), border_width=1)
    draw_bitmap_text(img, 710, 533, "CANCELAR", (51, 65, 85, 255), scale=2)

    # Barra de tareas inferior simulada
    img.fill_rect(0, 640, 1120, 680, (15, 19, 28, 255))
    draw_bitmap_text(img, 455, 653, "CAPTURG LOCAL TEST", (148, 163, 184, 255), scale=2)
    return img


def compute_region_edge_energy(img: ImageBuffer, x: int, y: int, w: int, h: int) -> float:
    """
    Mide la nitidez/energía de bordes (gradiente medio horizontal + vertical) en una región.
    El texto nítido tiene energía alta; tras un difuminado real cae drásticamente.
    """
    d = img.data
    iw = img.width
    total = 0.0
    count = 0
    for py in range(max(0, y), min(img.height - 1, y + h - 1)):
        for px in range(max(0, x), min(img.width - 1, x + w - 1)):
            i0 = (py * iw + px) * 4
            ix = i0 + 4
            iy = i0 + iw * 4
            lum0 = 0.299 * d[i0] + 0.587 * d[i0 + 1] + 0.114 * d[i0 + 2]
            lumx = 0.299 * d[ix] + 0.587 * d[ix + 1] + 0.114 * d[ix + 2]
            lumy = 0.299 * d[iy] + 0.587 * d[iy + 1] + 0.114 * d[iy + 2]
            total += abs(lum0 - lumx) + abs(lum0 - lumy)
            count += 1
    return total / max(1, count)


def count_changed_pixels(a: ImageBuffer, b: ImageBuffer, x: int, y: int, w: int, h: int) -> int:
    changed = 0
    for py in range(y, y + h):
        for px in range(x, x + w):
            if a.get_pixel(px, py) != b.get_pixel(px, py):
                changed += 1
    return changed


def run_all_tests() -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.path.join(base_dir, "pruebas")
    os.makedirs(out_dir, exist_ok=True)

    print("1) Verificando sintaxis de módulos de CapturG...")
    for fname in ("capturg_engine.py", "win32_native.py", "capturg_app.py", "CapturG.pyw"):
        py_compile.compile(os.path.join(base_dir, fname), doraise=True)
    print("   OK: todos los módulos compilan sin errores.")

    print("2) Generando captura de pantalla de ejemplo (1120x680)...")
    t0 = time.time()
    desktop = create_sample_desktop_screenshot()
    full_path = os.path.join(out_dir, "00_pantalla_ejemplo.png")
    desktop.save_png(full_path)
    print(f"   OK: guardada en {full_path} ({os.path.getsize(full_path)} bytes, {time.time() - t0:.2f}s)")

    print("3) Simulando selección de área de pantalla (crop 890x556)...")
    # Seleccionamos el área de la ventana principal
    crop_x, crop_y, crop_w, crop_h = 150, 64, 890, 556
    cropped = desktop.crop(crop_x, crop_y, crop_w, crop_h)
    cropped_path = os.path.join(out_dir, "01_area_seleccionada.png")
    cropped.save_png(cropped_path)
    assert cropped.width == crop_w and cropped.height == crop_h

    print("4) Aplicando anotaciones en CaptureSession (difuminado + letras + undo/redo)...")
    session = CaptureSession(cropped)

    # Coordenadas relativas al recorte (restamos crop_x=150, crop_y=64)
    # Datos privados:
    # - Correo:   x=384..710, y=206..242 -> Difuminado gaussiano suave
    # - API Key:  x=384..710, y=258..294 -> Difuminado gaussiano fuerte
    # - Teléfono: x=384..620, y=310..346 -> Difuminado gaussiano fuerte
    # - IBAN:     x=384..710, y=362..398 -> Difuminado pixelado
    blur_email = session.add_blur(384, 206, 710, 242, mode="gaussian", strength=16)
    blur_apikey = session.add_blur(384, 258, 710, 294, mode="gaussian", strength=18)
    blur_phone = session.add_blur(384, 310, 620, 346, mode="gaussian", strength=16)
    blur_iban = session.add_blur(384, 362, 710, 398, mode="pixelate", strength=11)
    assert all(b is not None for b in (blur_email, blur_apikey, blur_phone, blur_iban))

    # Marcadores con letra estilo CleanShot:
    # - Letra A (roja) con flecha señalando el botón "EXPORTAR INFORME"
    session.add_letter(
        x=565,
        y=518,
        letter="A",
        color=MARKER_COLORS["Rojo"],
        radius=20,
        pointer=(490, 480),
    )
    # - Letra B (azul) marcando la píldora "ACTIVO"
    session.add_letter(
        x=706,
        y=88,
        letter="B",
        color=MARKER_COLORS["Azul"],
        radius=20,
    )

    # Verificar Undo / Redo
    session.add_letter(x=100, y=100, letter="Z", color=MARKER_COLORS["Verde"])
    assert len(session.annotations) == 7
    assert session.undo() is True
    assert len(session.annotations) == 6
    assert session.redo() is True
    assert len(session.annotations) == 7
    assert session.undo() is True
    assert len(session.annotations) == 6

    print("5) Exportando PNG final y verificando formato DIB de portapapeles...")
    t1 = time.time()
    exported_path = os.path.join(out_dir, "02_capturg_exportado.png")
    session.export_png(exported_path)
    dib_bytes = session.export_dib_bytes()
    assert len(dib_bytes) == 40 + crop_w * crop_h * 4
    bi_size, bi_w, bi_h, bi_planes, bi_bpp = struct.unpack("<IiiHH", dib_bytes[:16])
    assert (bi_size, bi_w, bi_h, bi_planes, bi_bpp) == (40, crop_w, crop_h, 1, 32)
    print(f"   OK: exportado en {exported_path} ({os.path.getsize(exported_path)} bytes, {time.time() - t1:.2f}s)")
    print(f"   OK: bloque CF_DIB de Windows válido ({len(dib_bytes)} bytes, 32-bit BGRA).")

    print("6) Recargando PNG exportado desde disco y comprobando difuminado y marcas...")
    reloaded = ImageBuffer.load_png(exported_path)
    assert reloaded.width == crop_w and reloaded.height == crop_h

    blur_checks = [
        ("Correo (Gaussian)", 384, 206, 326, 36),
        ("API Key (Gaussian)", 384, 258, 326, 36),
        ("Teléfono (Gaussian)", 384, 310, 236, 36),
        ("IBAN (Pixelate)", 384, 362, 326, 36),
    ]
    for label, rx, ry, rw, rh in blur_checks:
        e_before = compute_region_edge_energy(cropped, rx, ry, rw, rh)
        e_after = compute_region_edge_energy(reloaded, rx, ry, rw, rh)
        reduction_pct = (1.0 - (e_after / max(1e-6, e_before))) * 100.0
        changed = count_changed_pixels(cropped, reloaded, rx, ry, rw, rh)
        print(
            f"   - {label:20s}: nitidez antes={e_before:6.2f} -> después={e_after:6.2f} "
            f"(reducción {reduction_pct:5.1f}%, píxeles modificados={changed})"
        )
        assert changed > (rw * rh) * 0.25, f"Pocos píxeles alterados en {label}"
        assert reduction_pct > 55.0, f"Difuminado insuficiente en {label}: {reduction_pct:.1f}%"

    # Verificar que una zona no editada (barra lateral izquierda) sigue 100% intacta
    untouched_changed = count_changed_pixels(cropped, reloaded, 20, 120, 120, 140)
    assert untouched_changed == 0, f"La zona no editada cambió en {untouched_changed} píxeles"
    print("   - Zona no editada (barra lateral): 0 píxeles modificados (intacta 100%).")

    # Verificar presencia de marcadores A (rojo) y B (azul) en el PNG recargado
    # Alrededor del centro del marcador A (565, 518) deben existir píxeles rojos del círculo y blancos de la letra
    red_hits = white_hits = 0
    for py in range(500, 536):
        for px in range(547, 583):
            r, g, b, _ = reloaded.get_pixel(px, py)
            if r > 230 and g < 90 and b < 90:
                red_hits += 1
            if r > 240 and g > 240 and b > 240:
                white_hits += 1
    assert red_hits > 300 and white_hits > 120, f"Marcador A no detectado correctamente ({red_hits}, {white_hits})"
    print(f"   - Marcador 'A' verificado en PNG exportado (rojo={red_hits} px, letra blanca={white_hits} px).")

    blue_hits = b_white_hits = 0
    for py in range(70, 106):
        for px in range(688, 724):
            r, g, b, _ = reloaded.get_pixel(px, py)
            if b > 220 and g > 110 and r < 60:
                blue_hits += 1
            if r > 240 and g > 240 and b > 240:
                b_white_hits += 1
    assert blue_hits > 300 and b_white_hits > 120, f"Marcador B no detectado correctamente ({blue_hits}, {b_white_hits})"
    print(f"   - Marcador 'B' verificado en PNG exportado (azul={blue_hits} px, letra blanca={b_white_hits} px).")

    print("\nTODAS LAS PRUEBAS DE CAPTURG PASARON CORRECTAMENTE.")


if __name__ == "__main__":
    run_all_tests()
