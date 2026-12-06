"""
CapturG — Motor local de procesamiento de imágenes y anotaciones (sin dependencias externas).

Incluye:
- Decodificador y codificador PNG estándar (RFC 2083, tipos de color 0/2/3/4/6, todos los filtros).
- Exportación PPM (para previsualización instantánea en Tkinter) y DIB (para portapapeles de Windows).
- Difuminado real (Gaussian 3-pass separable con sumas prefijas O(W*H) y modo Pixelado).
- Marcadores de letra estilo CleanShot (A-Z, 0-9) renderizados con SDF vectorial antialiasado,
  sombra suave, borde blanco y flecha indicadora opcional.
- Sesión de captura con historial completo de deshacer / rehacer.
"""

from __future__ import annotations

import io
import math
import struct
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union


ColorRGBA = Tuple[int, int, int, int]
ColorRGB = Tuple[int, int, int]

# Paleta estilo CleanShot X
MARKER_COLORS: Dict[str, str] = {
    "Rojo": "#FF3B30",
    "Azul": "#0A84FF",
    "Verde": "#30D158",
    "Naranja": "#FF9F0A",
    "Morado": "#AF52DE",
    "Grafito": "#2C2C2E",
}


def hex_to_rgb(hex_color: str) -> ColorRGB:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (255, 59, 48)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _clamp_byte(v: float) -> int:
    if v <= 0:
        return 0
    if v >= 255:
        return 255
    return int(v + 0.5)


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


class ImageBuffer:
    """Buffer de imagen RGBA8888 en memoria (width * height * 4 bytes)."""

    __slots__ = ("width", "height", "data")

    def __init__(self, width: int, height: int, data: Optional[bytearray] = None):
        if width <= 0 or height <= 0:
            raise ValueError(f"Dimensiones inválidas: {width}x{height}")
        self.width = int(width)
        self.height = int(height)
        expected = self.width * self.height * 4
        if data is None:
            self.data = bytearray(expected)
        else:
            if len(data) != expected:
                raise ValueError(
                    f"Tamaño de buffer incorrecto: esperado {expected}, recibido {len(data)}"
                )
            self.data = data if isinstance(data, bytearray) else bytearray(data)

    @classmethod
    def solid(cls, width: int, height: int, color: ColorRGBA = (255, 255, 255, 255)) -> "ImageBuffer":
        r, g, b, a = color
        row = bytes((r, g, b, a)) * width
        return cls(width, height, bytearray(row * height))

    def copy(self) -> "ImageBuffer":
        return ImageBuffer(self.width, self.height, bytearray(self.data))

    def get_pixel(self, x: int, y: int) -> ColorRGBA:
        idx = (y * self.width + x) * 4
        d = self.data
        return (d[idx], d[idx + 1], d[idx + 2], d[idx + 3])

    def set_pixel(self, x: int, y: int, color: ColorRGBA) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            idx = (y * self.width + x) * 4
            d = self.data
            d[idx] = color[0]
            d[idx + 1] = color[1]
            d[idx + 2] = color[2]
            d[idx + 3] = color[3]

    def blend_pixel(self, x: int, y: int, r: int, g: int, b: int, alpha: float) -> None:
        """Mezcla Porter-Duff source-over sobre (x, y) con alpha en [0.0, 1.0]."""
        if alpha <= 0.0 or x < 0 or y < 0 or x >= self.width or y >= self.height:
            return
        idx = (y * self.width + x) * 4
        d = self.data
        if alpha >= 0.999:
            d[idx] = r
            d[idx + 1] = g
            d[idx + 2] = b
            d[idx + 3] = 255
            return
        inv = 1.0 - alpha
        d[idx] = int(r * alpha + d[idx] * inv + 0.5)
        d[idx + 1] = int(g * alpha + d[idx + 1] * inv + 0.5)
        d[idx + 2] = int(b * alpha + d[idx + 2] * inv + 0.5)
        d[idx + 3] = int(min(255.0, d[idx + 3] + (255 - d[idx + 3]) * alpha) + 0.5)

    def fill_rect(self, x0: int, y0: int, x1: int, y1: int, color: ColorRGBA) -> None:
        """Rellena un rectángulo [x0, x1) x [y0, y1) con mezcla alfa."""
        cx0 = max(0, int(x0))
        cy0 = max(0, int(y0))
        cx1 = min(self.width, int(x1))
        cy1 = min(self.height, int(y1))
        if cx0 >= cx1 or cy0 >= cy1:
            return
        r, g, b, a = color
        if a <= 0:
            return
        d = self.data
        w = self.width
        if a >= 255:
            span = bytes((r, g, b, 255)) * (cx1 - cx0)
            span_len = len(span)
            for y in range(cy0, cy1):
                start = (y * w + cx0) * 4
                d[start : start + span_len] = span
        else:
            alpha = a / 255.0
            inv = 1.0 - alpha
            ra = r * alpha
            ga = g * alpha
            ba = b * alpha
            for y in range(cy0, cy1):
                row_base = y * w * 4
                for x in range(cx0, cx1):
                    idx = row_base + x * 4
                    d[idx] = int(ra + d[idx] * inv + 0.5)
                    d[idx + 1] = int(ga + d[idx + 1] * inv + 0.5)
                    d[idx + 2] = int(ba + d[idx + 2] * inv + 0.5)
                    d[idx + 3] = 255

    def fill_rounded_rect(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        radius: float,
        color: ColorRGBA,
        border_color: Optional[ColorRGBA] = None,
        border_width: float = 0.0,
    ) -> None:
        """Rectángulo con esquinas redondeadas antialiasadas y borde opcional."""
        if x1 <= x0 or y1 <= y0:
            return
        rad = max(0.0, min(float(radius), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
        bx0 = max(0, int(math.floor(x0 - 1)))
        by0 = max(0, int(math.floor(y0 - 1)))
        bx1 = min(self.width, int(math.ceil(x1 + 1)))
        by1 = min(self.height, int(math.ceil(y1 + 1)))

        cx = (x0 + x1) * 0.5
        cy = (y0 + y1) * 0.5
        hx = (x1 - x0) * 0.5 - rad
        hy = (y1 - y0) * 0.5 - rad

        fr, fg, fb, fa = color
        fa_norm = fa / 255.0
        has_border = border_color is not None and border_width > 0.0
        br, bg, bb, ba = border_color if has_border else (0, 0, 0, 0)
        ba_norm = ba / 255.0

        for py in range(by0, by1):
            qy = abs((py + 0.5) - cy) - hy
            my = qy if qy > 0.0 else 0.0
            for px in range(bx0, bx1):
                qx = abs((px + 0.5) - cx) - hx
                mx = qx if qx > 0.0 else 0.0
                dist = math.hypot(mx, my) + min(max(qx, qy), 0.0) - rad
                if dist >= 0.75:
                    continue
                outer_cov = max(0.0, min(1.0, 0.5 - dist))
                if has_border and dist > -(border_width + 0.75):
                    inner_cov = max(0.0, min(1.0, 0.5 - (dist + border_width)))
                    if inner_cov > 0.0 and fa_norm > 0.0:
                        self.blend_pixel(px, py, fr, fg, fb, inner_cov * fa_norm)
                    border_cov = max(0.0, outer_cov - inner_cov)
                    if border_cov > 0.0 and ba_norm > 0.0:
                        self.blend_pixel(px, py, br, bg, bb, border_cov * ba_norm)
                else:
                    if fa_norm > 0.0:
                        self.blend_pixel(px, py, fr, fg, fb, outer_cov * fa_norm)

    def crop(self, x: int, y: int, w: int, h: int) -> "ImageBuffer":
        """Recorta la región seleccionada (x, y, w, h) ajustada a los límites."""
        x0 = max(0, min(self.width - 1, int(x)))
        y0 = max(0, min(self.height - 1, int(y)))
        x1 = max(x0 + 1, min(self.width, int(x + w)))
        y1 = max(y0 + 1, min(self.height, int(y + h)))
        nw = x1 - x0
        nh = y1 - y0
        out = bytearray(nw * nh * 4)
        src = self.data
        src_stride = self.width * 4
        dst_stride = nw * 4
        for row in range(nh):
            s_off = (y0 + row) * src_stride + x0 * 4
            d_off = row * dst_stride
            out[d_off : d_off + dst_stride] = src[s_off : s_off + dst_stride]
        return ImageBuffer(nw, nh, out)

    def resize_nearest_or_bilinear(self, new_w: int, new_h: int) -> "ImageBuffer":
        """Redimensionado bilineal suave (usado para ajustar vista previa en ventana)."""
        new_w = max(1, int(new_w))
        new_h = max(1, int(new_h))
        if new_w == self.width and new_h == self.height:
            return self.copy()
        out = bytearray(new_w * new_h * 4)
        sw = self.width
        sh = self.height
        src = self.data
        x_ratio = (sw - 1) / max(1, new_w - 1) if new_w > 1 else 0.0
        y_ratio = (sh - 1) / max(1, new_h - 1) if new_h > 1 else 0.0
        for dy in range(new_h):
            sy = dy * y_ratio
            y0 = int(sy)
            y1 = min(y0 + 1, sh - 1)
            fy = sy - y0
            ify = 1.0 - fy
            row0 = y0 * sw * 4
            row1 = y1 * sw * 4
            d_row = dy * new_w * 4
            for dx in range(new_w):
                sx = dx * x_ratio
                x0 = int(sx)
                x1 = min(x0 + 1, sw - 1)
                fx = sx - x0
                ifx = 1.0 - fx
                w00 = ifx * ify
                w10 = fx * ify
                w01 = ifx * fy
                w11 = fx * fy
                i00 = row0 + x0 * 4
                i10 = row0 + x1 * 4
                i01 = row1 + x0 * 4
                i11 = row1 + x1 * 4
                di = d_row + dx * 4
                out[di] = int(src[i00] * w00 + src[i10] * w10 + src[i01] * w01 + src[i11] * w11 + 0.5)
                out[di + 1] = int(
                    src[i00 + 1] * w00 + src[i10 + 1] * w10 + src[i01 + 1] * w01 + src[i11 + 1] * w11 + 0.5
                )
                out[di + 2] = int(
                    src[i00 + 2] * w00 + src[i10 + 2] * w10 + src[i01 + 2] * w01 + src[i11 + 2] * w11 + 0.5
                )
                out[di + 3] = int(
                    src[i00 + 3] * w00 + src[i10 + 3] * w10 + src[i01 + 3] * w01 + src[i11 + 3] * w11 + 0.5
                )
        return ImageBuffer(new_w, new_h, out)

    # ------------------------------------------------------------------
    # Conversión de formatos: PNG / PPM / DIB (Windows Clipboard)
    # ------------------------------------------------------------------

    def to_ppm_bytes(self) -> bytes:
        """Exporta a PPM binario (P6 RGB) para carga instantánea en tk.PhotoImage."""
        header = f"P6\n{self.width} {self.height}\n255\n".encode("ascii")
        n = self.width * self.height
        rgb = bytearray(n * 3)
        rgb[0::3] = self.data[0::4]
        rgb[1::3] = self.data[1::4]
        rgb[2::3] = self.data[2::4]
        return header + bytes(rgb)

    def to_dib_bytes(self) -> bytes:
        """
        Genera un bloque CF_DIB de 32-bit BGRA (bottom-up) compatible con el portapapeles
        nativo de Windows (SetClipboardData(CF_DIB, ...)).
        """
        w = self.width
        h = self.height
        image_size = w * h * 4
        # BITMAPINFOHEADER (40 bytes)
        header = struct.pack(
            "<IiiHHIIiiII",
            40,          # biSize
            w,           # biWidth
            h,           # biHeight (positivo = bottom-up)
            1,           # biPlanes
            32,          # biBitCount (BGRA)
            0,           # biCompression (BI_RGB)
            image_size,  # biSizeImage
            3780,        # biXPelsPerMeter (~96 DPI)
            3780,        # biYPelsPerMeter (~96 DPI)
            0,           # biClrUsed
            0,           # biClrImportant
        )
        stride = w * 4
        bgra = bytearray(image_size)
        src = self.data
        for y in range(h):
            src_y = h - 1 - y
            s_off = src_y * stride
            d_off = y * stride
            row_src = src[s_off : s_off + stride]
            # RGBA -> BGRA usando slices en C
            row_dst = bytearray(stride)
            row_dst[0::4] = row_src[2::4]
            row_dst[1::4] = row_src[1::4]
            row_dst[2::4] = row_src[0::4]
            row_dst[3::4] = row_src[3::4]
            bgra[d_off : d_off + stride] = row_dst
        return header + bytes(bgra)

    @classmethod
    def from_bgra_topdown(cls, width: int, height: int, bgra_bytes: bytes) -> "ImageBuffer":
        """Crea un ImageBuffer desde bytes BGRA top-down (salida directa de Win32 GetDIBits)."""
        expected = width * height * 4
        if len(bgra_bytes) < expected:
            raise ValueError("Datos BGRA insuficientes")
        raw = memoryview(bgra_bytes)[:expected]
        rgba = bytearray(expected)
        rgba[0::4] = raw[2::4]
        rgba[1::4] = raw[1::4]
        rgba[2::4] = raw[0::4]
        rgba[3::4] = b"\xff" * (width * height)
        return cls(width, height, rgba)

    def to_png_bytes(self, compress_level: int = 6) -> bytes:
        """Codifica la imagen como PNG RGBA estándar (filtro Sub por fila)."""
        w = self.width
        h = self.height
        stride = w * 4
        raw_rows = bytearray((stride + 1) * h)
        src = self.data
        for y in range(h):
            s_off = y * stride
            d_off = y * (stride + 1)
            raw_rows[d_off] = 1  # Filter type 1: Sub (bpp=4)
            # Primer píxel sin cambio
            raw_rows[d_off + 1 : d_off + 5] = src[s_off : s_off + 4]
            # Resto de píxeles: diferencia módulo 256 con el píxel izquierdo
            if stride > 4:
                cur = src[s_off + 4 : s_off + stride]
                prev = src[s_off : s_off + stride - 4]
                raw_rows[d_off + 5 : d_off + 1 + stride] = bytes(
                    (a - b) & 0xFF for a, b in zip(cur, prev)
                )

        def make_chunk(chunk_type: bytes, payload: bytes) -> bytes:
            crc = zlib.crc32(chunk_type)
            crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
        idat = zlib.compress(bytes(raw_rows), compress_level)
        return (
            b"\x89PNG\r\n\x1a\n"
            + make_chunk(b"IHDR", ihdr)
            + make_chunk(b"IDAT", idat)
            + make_chunk(b"IEND", b"")
        )

    def save_png(self, path: str, compress_level: int = 6) -> None:
        with open(path, "wb") as f:
            f.write(self.to_png_bytes(compress_level=compress_level))

    @classmethod
    def load_png(cls, path: str) -> "ImageBuffer":
        with open(path, "rb") as f:
            return cls.from_png_bytes(f.read())

    @classmethod
    def from_png_bytes(cls, data: bytes) -> "ImageBuffer":
        """Decodifica un PNG estándar (tipos 0, 2, 3, 4, 6; 8/16 bits; todos los filtros)."""
        if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("El archivo no tiene una firma PNG válida.")
        pos = 8
        width = height = bit_depth = color_type = interlace = 0
        idat_parts: List[bytes] = []
        palette: Optional[bytes] = None
        trns: Optional[bytes] = None

        while pos + 8 <= len(data):
            length, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
            pos += 8
            payload = data[pos : pos + length]
            pos += length + 4  # saltar payload + CRC
            if chunk_type == b"IHDR":
                width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(
                    ">IIBBBBB", payload
                )
                if comp != 0 or flt != 0:
                    raise ValueError("Compresión o filtro PNG no soportado.")
                if bit_depth not in (8, 16):
                    raise ValueError(f"Profundidad de bits PNG no soportada: {bit_depth}")
            elif chunk_type == b"PLTE":
                palette = payload
            elif chunk_type == b"tRNS":
                trns = payload
            elif chunk_type == b"IDAT":
                idat_parts.append(payload)
            elif chunk_type == b"IEND":
                break

        if width <= 0 or height <= 0:
            raise ValueError("PNG sin encabezado IHDR válido.")

        raw = zlib.decompress(b"".join(idat_parts))
        channels_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
        if color_type not in channels_map:
            raise ValueError(f"Tipo de color PNG no soportado: {color_type}")
        channels = channels_map[color_type]
        bytes_per_sample = bit_depth // 8
        bpp = channels * bytes_per_sample

        def unfilter_scanlines(buf: bytes, offset: int, w: int, h: int) -> Tuple[bytearray, int]:
            stride = w * bpp
            out = bytearray(h * stride)
            prev_row = bytearray(stride)
            for y in range(h):
                ftype = buf[offset]
                offset += 1
                row = bytearray(buf[offset : offset + stride])
                offset += stride
                if ftype == 0:
                    pass
                elif ftype == 1:  # Sub
                    for i in range(bpp, stride):
                        row[i] = (row[i] + row[i - bpp]) & 0xFF
                elif ftype == 2:  # Up
                    for i in range(stride):
                        row[i] = (row[i] + prev_row[i]) & 0xFF
                elif ftype == 3:  # Average
                    for i in range(stride):
                        left = row[i - bpp] if i >= bpp else 0
                        row[i] = (row[i] + ((left + prev_row[i]) >> 1)) & 0xFF
                elif ftype == 4:  # Paeth
                    for i in range(stride):
                        a = row[i - bpp] if i >= bpp else 0
                        b = prev_row[i]
                        c = prev_row[i - bpp] if i >= bpp else 0
                        row[i] = (row[i] + _paeth_predictor(a, b, c)) & 0xFF
                else:
                    raise ValueError(f"Tipo de filtro PNG desconocido: {ftype}")
                out[y * stride : (y + 1) * stride] = row
                prev_row = row
            return out, offset

        def pixels_to_rgba(scan: bytearray, w: int, h: int) -> bytearray:
            rgba = bytearray(w * h * 4)
            step = bytes_per_sample
            if color_type == 6 and step == 1:
                return scan
            if color_type == 2 and step == 1:
                rgba[0::4] = scan[0::3]
                rgba[1::4] = scan[1::3]
                rgba[2::4] = scan[2::3]
                rgba[3::4] = b"\xff" * (w * h)
                return rgba
            for i in range(w * h):
                di = i * 4
                si = i * bpp
                if color_type == 6:  # 16-bit RGBA
                    rgba[di] = scan[si]
                    rgba[di + 1] = scan[si + 2]
                    rgba[di + 2] = scan[si + 4]
                    rgba[di + 3] = scan[si + 6]
                elif color_type == 2:  # 16-bit RGB
                    rgba[di] = scan[si]
                    rgba[di + 1] = scan[si + 2]
                    rgba[di + 2] = scan[si + 4]
                    rgba[di + 3] = 255
                elif color_type == 0:  # Grayscale
                    v = scan[si]
                    rgba[di] = v
                    rgba[di + 1] = v
                    rgba[di + 2] = v
                    rgba[di + 3] = 255
                elif color_type == 4:  # Grayscale + Alpha
                    v = scan[si]
                    a = scan[si + step]
                    rgba[di] = v
                    rgba[di + 1] = v
                    rgba[di + 2] = v
                    rgba[di + 3] = a
                elif color_type == 3:  # Indexed palette
                    idx = scan[si]
                    if palette is None or idx * 3 + 2 >= len(palette):
                        raise ValueError("Paleta PLTE inválida.")
                    rgba[di] = palette[idx * 3]
                    rgba[di + 1] = palette[idx * 3 + 1]
                    rgba[di + 2] = palette[idx * 3 + 2]
                    rgba[di + 3] = trns[idx] if (trns is not None and idx < len(trns)) else 255
            return rgba

        if interlace == 0:
            scan, _ = unfilter_scanlines(raw, 0, width, height)
            return cls(width, height, pixels_to_rgba(scan, width, height))
        elif interlace == 1:
            # Soporte Adam7 interlaced
            out = bytearray(width * height * 4)
            passes = [
                (0, 0, 8, 8),
                (4, 0, 8, 8),
                (0, 4, 4, 8),
                (2, 0, 4, 4),
                (0, 2, 2, 4),
                (1, 0, 2, 2),
                (0, 1, 1, 2),
            ]
            off = 0
            for x0, y0, dx, dy in passes:
                pw = (width - x0 + dx - 1) // dx if width > x0 else 0
                ph = (height - y0 + dy - 1) // dy if height > y0 else 0
                if pw <= 0 or ph <= 0:
                    continue
                pscan, off = unfilter_scanlines(raw, off, pw, ph)
                prgba = pixels_to_rgba(pscan, pw, ph)
                for py in range(ph):
                    ty = y0 + py * dy
                    for px in range(pw):
                        tx = x0 + px * dx
                        si = (py * pw + px) * 4
                        di = (ty * width + tx) * 4
                        out[di : di + 4] = prgba[si : si + 4]
            return cls(width, height, out)
        else:
            raise ValueError(f"Entrelazado PNG desconocido: {interlace}")


# ======================================================================
# Algoritmos de Difuminado Real (Gaussian 3-pass & Pixelado)
# ======================================================================


def apply_gaussian_blur_region(
    img: ImageBuffer,
    x: int,
    y: int,
    w: int,
    h: int,
    radius: int = 14,
    passes: int = 3,
) -> None:
    """
    Aplica un difuminado gaussiano real (aproximado con 3 pasadas de box blur separable
    mediante sumas prefijas en O(W*H)) sobre el rectángulo (x, y, w, h).
    Modifica `img` in-place para que el difuminado quede grabado de forma permanente
    en los píxeles del PNG exportado y del portapapeles.
    """
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(img.width, int(x + w))
    y1 = min(img.height, int(y + h))
    rw = x1 - x0
    rh = y1 - y0
    if rw <= 1 or rh <= 1:
        return

    rad = max(2, int(radius))
    # Extraer canales R, G, B de la región en listas planas de enteros para velocidad óptima
    d = img.data
    img_w = img.width
    size = rw * rh
    ch_r = [0] * size
    ch_g = [0] * size
    ch_b = [0] * size

    for row in range(rh):
        src_base = ((y0 + row) * img_w + x0) * 4
        dst_base = row * rw
        for col in range(rw):
            si = src_base + col * 4
            di = dst_base + col
            ch_r[di] = d[si]
            ch_g[di] = d[si + 1]
            ch_b[di] = d[si + 2]

    def box_blur_channel(buf: List[int], r: int) -> List[int]:
        # Pasada horizontal con suma prefija
        horiz = [0] * size
        for row in range(rh):
            base = row * rw
            # Construir suma prefija de longitud rw + 1
            pref = [0] * (rw + 1)
            acc = 0
            for col in range(rw):
                acc += buf[base + col]
                pref[col + 1] = acc
            for col in range(rw):
                a = col - r
                if a < 0:
                    a = 0
                b = col + r
                if b >= rw:
                    b = rw - 1
                horiz[base + col] = (pref[b + 1] - pref[a]) // (b - a + 1)

        # Pasada vertical con suma prefija
        vert = [0] * size
        for col in range(rw):
            pref = [0] * (rh + 1)
            acc = 0
            for row in range(rh):
                acc += horiz[row * rw + col]
                pref[row + 1] = acc
            for row in range(rh):
                a = row - r
                if a < 0:
                    a = 0
                b = row + r
                if b >= rh:
                    b = rh - 1
                vert[row * rw + col] = (pref[b + 1] - pref[a]) // (b - a + 1)
        return vert

    # Radio por pasada para aproximar sigma deseada con 3 pasadas
    pass_r = max(2, int(round(rad * 0.65)))
    for _ in range(max(1, passes)):
        ch_r = box_blur_channel(ch_r, pass_r)
        ch_g = box_blur_channel(ch_g, pass_r)
        ch_b = box_blur_channel(ch_b, pass_r)

    # Escribir los píxeles difuminados de vuelta al buffer RGBA
    for row in range(rh):
        dst_base = ((y0 + row) * img_w + x0) * 4
        src_base = row * rw
        for col in range(rw):
            si = src_base + col
            di = dst_base + col * 4
            d[di] = ch_r[si]
            d[di + 1] = ch_g[si]
            d[di + 2] = ch_b[si]
            d[di + 3] = 255


def apply_pixelate_region(
    img: ImageBuffer,
    x: int,
    y: int,
    w: int,
    h: int,
    block_size: int = 12,
) -> None:
    """Aplica difuminado tipo mosaico/pixelado real in-place sobre (x, y, w, h)."""
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(img.width, int(x + w))
    y1 = min(img.height, int(y + h))
    if x1 <= x0 or y1 <= y0:
        return
    bs = max(4, int(block_size))
    d = img.data
    img_w = img.width

    for by in range(y0, y1, bs):
        by_end = min(y1, by + bs)
        for bx in range(x0, x1, bs):
            bx_end = min(x1, bx + bs)
            sr = sg = sb = cnt = 0
            for py in range(by, by_end):
                row_off = py * img_w * 4
                for px in range(bx, bx_end):
                    idx = row_off + px * 4
                    sr += d[idx]
                    sg += d[idx + 1]
                    sb += d[idx + 2]
                    cnt += 1
            if cnt == 0:
                continue
            ar = sr // cnt
            ag = sg // cnt
            ab = sb // cnt
            for py in range(by, by_end):
                row_off = py * img_w * 4
                for px in range(bx, bx_end):
                    idx = row_off + px * 4
                    d[idx] = ar
                    d[idx + 1] = ag
                    d[idx + 2] = ab
                    d[idx + 3] = 255


# ======================================================================
# Tipografía Vectorial SDF Antialiasada (A-Z, 0-9) + Marcadores CleanShot
# ======================================================================

# Primitivas en coordenadas normalizadas: x en [-0.55, 0.55], y en [-0.75, 0.75] (y hacia abajo)
# ("L", x1, y1, x2, y2) -> segmento
# ("A", cx, cy, rx, ry, deg_start, deg_end) -> arco elíptico muestreado suavemente en polilínea
Primitive = Tuple


def _arc_segments(
    cx: float, cy: float, rx: float, ry: float, deg_start: float, deg_end: float, steps: int = 16
) -> List[Tuple[float, float, float, float]]:
    segs: List[Tuple[float, float, float, float]] = []
    rad0 = math.radians(deg_start)
    rad1 = math.radians(deg_end)
    prev_x = cx + rx * math.cos(rad0)
    prev_y = cy + ry * math.sin(rad0)
    for i in range(1, steps + 1):
        t = i / steps
        ang = rad0 + (rad1 - rad0) * t
        nx = cx + rx * math.cos(ang)
        ny = cy + ry * math.sin(ang)
        segs.append((prev_x, prev_y, nx, ny))
        prev_x, prev_y = nx, ny
    return segs


def _build_glyph_table() -> Dict[str, List[Tuple[float, float, float, float]]]:
    """Construye trazos vectoriales limpios tipo sans-serif geométrica para A-Z y 0-9."""
    L = lambda x1, y1, x2, y2: [(x1, y1, x2, y2)]
    A = _arc_segments

    raw: Dict[str, List[Tuple[float, float, float, float]]] = {
        "A": L(0.0, -0.72, -0.52, 0.72) + L(0.0, -0.72, 0.52, 0.72) + L(-0.31, 0.22, 0.31, 0.22),
        "B": (
            L(-0.44, -0.72, -0.44, 0.72)
            + L(-0.44, -0.72, 0.06, -0.72)
            + L(-0.44, -0.04, 0.08, -0.04)
            + L(-0.44, 0.72, 0.10, 0.72)
            + A(0.06, -0.38, 0.34, 0.34, -90, 90)
            + A(0.10, 0.34, 0.38, 0.38, -90, 90)
        ),
        "C": A(0.04, 0.0, 0.50, 0.72, 38, 322, 24),
        "D": (
            L(-0.46, -0.72, -0.46, 0.72)
            + L(-0.46, -0.72, -0.04, -0.72)
            + L(-0.46, 0.72, -0.04, 0.72)
            + A(-0.04, 0.0, 0.52, 0.72, -90, 90, 20)
        ),
        "E": (
            L(-0.42, -0.72, -0.42, 0.72)
            + L(-0.42, -0.72, 0.44, -0.72)
            + L(-0.42, 0.0, 0.32, 0.0)
            + L(-0.42, 0.72, 0.44, 0.72)
        ),
        "F": (
            L(-0.42, -0.72, -0.42, 0.72)
            + L(-0.42, -0.72, 0.44, -0.72)
            + L(-0.42, 0.02, 0.32, 0.02)
        ),
        "G": (
            A(0.02, 0.0, 0.50, 0.72, 20, 322, 24)
            + L(0.49, 0.24, 0.49, 0.06)
            + L(0.06, 0.06, 0.49, 0.06)
        ),
        "H": L(-0.44, -0.72, -0.44, 0.72) + L(0.44, -0.72, 0.44, 0.72) + L(-0.44, 0.0, 0.44, 0.0),
        "I": L(0.0, -0.72, 0.0, 0.72) + L(-0.26, -0.72, 0.26, -0.72) + L(-0.26, 0.72, 0.26, 0.72),
        "J": L(0.30, -0.72, 0.30, 0.30) + A(-0.08, 0.30, 0.38, 0.42, 0, 175, 16),
        "K": L(-0.44, -0.72, -0.44, 0.72) + L(0.44, -0.72, -0.40, 0.06) + L(-0.14, -0.18, 0.46, 0.72),
        "L": L(-0.40, -0.72, -0.40, 0.72) + L(-0.40, 0.72, 0.44, 0.72),
        "M": (
            L(-0.54, 0.72, -0.54, -0.72)
            + L(-0.54, -0.72, 0.0, 0.26)
            + L(0.0, 0.26, 0.54, -0.72)
            + L(0.54, -0.72, 0.54, 0.72)
        ),
        "N": L(-0.46, 0.72, -0.46, -0.72) + L(-0.46, -0.72, 0.46, 0.72) + L(0.46, 0.72, 0.46, -0.72),
        "O": A(0.0, 0.0, 0.50, 0.72, 0, 360, 28),
        "P": (
            L(-0.42, -0.72, -0.42, 0.72)
            + L(-0.42, -0.72, 0.08, -0.72)
            + L(-0.42, 0.06, 0.08, 0.06)
            + A(0.08, -0.33, 0.38, 0.39, -90, 90, 16)
        ),
        "Q": A(0.0, -0.02, 0.48, 0.70, 0, 360, 28) + L(0.14, 0.34, 0.54, 0.76),
        "R": (
            L(-0.44, -0.72, -0.44, 0.72)
            + L(-0.44, -0.72, 0.06, -0.72)
            + L(-0.44, 0.04, 0.06, 0.04)
            + A(0.06, -0.34, 0.38, 0.38, -90, 90, 16)
            + L(0.06, 0.04, 0.46, 0.72)
        ),
        "S": (
            A(0.0, -0.36, 0.40, 0.36, 110, 335, 16)
            + A(0.0, 0.36, 0.42, 0.36, -70, 160, 16)
            + L(-0.14, -0.02, 0.14, 0.02)
        ),
        "T": L(-0.50, -0.72, 0.50, -0.72) + L(0.0, -0.72, 0.0, 0.72),
        "U": (
            L(-0.44, -0.72, -0.44, 0.24)
            + L(0.44, -0.72, 0.44, 0.24)
            + A(0.0, 0.24, 0.44, 0.48, 0, 180, 16)
        ),
        "V": L(-0.50, -0.72, 0.0, 0.72) + L(0.50, -0.72, 0.0, 0.72),
        "W": (
            L(-0.58, -0.72, -0.30, 0.72)
            + L(-0.30, 0.72, 0.0, -0.18)
            + L(0.0, -0.18, 0.30, 0.72)
            + L(0.30, 0.72, 0.58, -0.72)
        ),
        "X": L(-0.46, -0.72, 0.46, 0.72) + L(0.46, -0.72, -0.46, 0.72),
        "Y": L(-0.48, -0.72, 0.0, 0.04) + L(0.48, -0.72, 0.0, 0.04) + L(0.0, 0.04, 0.0, 0.72),
        "Z": L(-0.46, -0.72, 0.46, -0.72) + L(0.46, -0.72, -0.46, 0.72) + L(-0.46, 0.72, 0.46, 0.72),
        "0": A(0.0, 0.0, 0.44, 0.72, 0, 360, 24),
        "1": L(-0.26, -0.46, 0.04, -0.72) + L(0.04, -0.72, 0.04, 0.72) + L(-0.28, 0.72, 0.34, 0.72),
        "2": A(0.0, -0.34, 0.42, 0.38, 195, 390, 16) + L(0.36, -0.14, -0.44, 0.72) + L(-0.44, 0.72, 0.46, 0.72),
        "3": A(-0.02, -0.36, 0.38, 0.36, 210, 450, 16) + A(-0.02, 0.36, 0.40, 0.36, -90, 160, 16),
        "4": L(0.24, 0.72, 0.24, -0.72) + L(0.24, -0.72, -0.46, 0.26) + L(-0.46, 0.26, 0.48, 0.26),
        "5": L(0.38, -0.72, -0.36, -0.72) + L(-0.36, -0.72, -0.40, -0.06) + A(-0.02, 0.28, 0.44, 0.44, -120, 155, 18),
        "6": A(0.02, 0.26, 0.42, 0.46, 0, 360, 20) + A(0.06, -0.04, 0.46, 0.68, 155, 315, 14),
        "7": L(-0.46, -0.72, 0.46, -0.72) + L(0.46, -0.72, -0.14, 0.72),
        "8": A(0.0, -0.36, 0.36, 0.36, 0, 360, 18) + A(0.0, 0.34, 0.42, 0.38, 0, 360, 20),
        "9": A(-0.02, -0.26, 0.42, 0.46, 0, 360, 20) + A(-0.06, 0.04, 0.46, 0.68, -25, 135, 14),
    }
    return raw


_GLYPH_SEGMENTS = _build_glyph_table()


def _dist_point_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    vx = x2 - x1
    vy = y2 - y1
    wx = px - x1
    wy = py - y1
    c1 = vx * wx + vy * wy
    if c1 <= 0.0:
        return math.hypot(px - x1, py - y1)
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return math.hypot(px - x2, py - y2)
    b = c1 / c2
    return math.hypot(px - (x1 + b * vx), py - (y1 + b * vy))


def draw_aa_line(
    img: ImageBuffer,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    thickness: float,
    color: ColorRGBA,
) -> None:
    """Dibuja un segmento con extremos redondeados y antialiasing SDF."""
    half = max(0.5, thickness * 0.5)
    pad = int(math.ceil(half + 2.0))
    bx0 = max(0, int(math.floor(min(x1, x2))) - pad)
    by0 = max(0, int(math.floor(min(y1, y2))) - pad)
    bx1 = min(img.width, int(math.ceil(max(x1, x2))) + pad)
    by1 = min(img.height, int(math.ceil(max(y1, y2))) + pad)
    r, g, b, a = color
    a_norm = a / 255.0
    for py in range(by0, by1):
        fy = py + 0.5
        for px in range(bx0, bx1):
            d = _dist_point_to_segment(px + 0.5, fy, x1, y1, x2, y2)
            cov = max(0.0, min(1.0, (half + 0.6 - d) / 1.2))
            if cov > 0.0:
                img.blend_pixel(px, py, r, g, b, cov * a_norm)


def draw_letter_marker(
    img: ImageBuffer,
    cx: float,
    cy: float,
    letter: str = "A",
    color_hex: str = "#FF3B30",
    radius: float = 19.0,
    pointer: Optional[Tuple[float, float]] = None,
) -> None:
    """
    Dibuja un marcador circular con letra estilo CleanShot:
    - Flecha opcional hacia el detalle (si `pointer` está definido)
    - Sombra suave proyectada
    - Borde blanco nítido de 2.5px
    - Relleno circular de alto contraste
    - Letra vectorial antialiasada centrada (A-Z / 0-9)
    """
    r, g, b = hex_to_rgb(color_hex)
    ch = (letter.strip().upper()[:1] or "A")
    if ch not in _GLYPH_SEGMENTS:
        ch = "A"

    # 1) Flecha indicadora opcional desde el marcador hasta el detalle señalado
    if pointer is not None:
        tx, ty = float(pointer[0]), float(pointer[1])
        dx = tx - cx
        dy = ty - cy
        dist = math.hypot(dx, dy)
        if dist > radius + 8.0:
            ux = dx / dist
            uy = dy / dist
            # Iniciar en el borde del círculo y terminar justo en el objetivo
            sx = cx + ux * (radius - 2.0)
            sy = cy + uy * (radius - 2.0)
            # Cabeza de flecha
            head_len = max(11.0, radius * 0.65)
            ang = math.atan2(uy, ux)
            a1 = ang + math.radians(150)
            a2 = ang - math.radians(150)
            hx1 = tx + math.cos(a1) * head_len
            hy1 = ty + math.sin(a1) * head_len
            hx2 = tx + math.cos(a2) * head_len
            hy2 = ty + math.sin(a2) * head_len

            # Sombra sutil de la flecha
            draw_aa_line(img, sx, sy + 2.0, tx, ty + 2.0, 6.2, (0, 0, 0, 65))
            # Contorno blanco para legibilidad sobre cualquier fondo
            draw_aa_line(img, sx, sy, tx, ty, 6.2, (255, 255, 255, 245))
            draw_aa_line(img, tx, ty, hx1, hy1, 6.2, (255, 255, 255, 245))
            draw_aa_line(img, tx, ty, hx2, hy2, 6.2, (255, 255, 255, 245))
            # Trazo principal del color del marcador
            draw_aa_line(img, sx, sy, tx, ty, 3.4, (r, g, b, 255))
            draw_aa_line(img, tx, ty, hx1, hy1, 3.4, (r, g, b, 255))
            draw_aa_line(img, tx, ty, hx2, hy2, 3.4, (r, g, b, 255))

    # 2) Círculo con sombra suave + borde blanco + relleno
    border_w = max(2.2, radius * 0.13)
    outer_r = radius + border_w
    shadow_offset_y = max(2.0, radius * 0.14)
    shadow_blur = max(4.0, radius * 0.30)

    bx0 = max(0, int(math.floor(cx - outer_r - shadow_blur - 2)))
    by0 = max(0, int(math.floor(cy - outer_r - shadow_blur - 2)))
    bx1 = min(img.width, int(math.ceil(cx + outer_r + shadow_blur + 2)))
    by1 = min(img.height, int(math.ceil(cy + outer_r + shadow_blur + shadow_offset_y + 2)))

    for py in range(by0, by1):
        fy = py + 0.5
        dy_s = fy - (cy + shadow_offset_y)
        dy_c = fy - cy
        for px in range(bx0, bx1):
            fx = px + 0.5
            # Sombra proyectada gaussiana
            ds = math.hypot(fx - cx, dy_s)
            if ds < outer_r + shadow_blur:
                if ds <= outer_r - 1.0:
                    s_alpha = 0.32
                else:
                    t = (ds - (outer_r - 1.0)) / (shadow_blur + 1.0)
                    s_alpha = 0.32 * math.exp(-3.2 * t * t)
                if s_alpha > 0.005:
                    img.blend_pixel(px, py, 0, 0, 0, s_alpha)

            # Borde blanco + círculo relleno
            dc = math.hypot(fx - cx, dy_c)
            if dc < outer_r + 0.8:
                outer_cov = max(0.0, min(1.0, (outer_r + 0.6 - dc) / 1.2))
                inner_cov = max(0.0, min(1.0, (radius + 0.6 - dc) / 1.2))
                if outer_cov > 0.0:
                    # Mezclar blanco del borde y color del relleno sin halo oscuro
                    cr = int(r * inner_cov + 255 * (1.0 - inner_cov) + 0.5)
                    cg = int(g * inner_cov + 255 * (1.0 - inner_cov) + 0.5)
                    cb = int(b * inner_cov + 255 * (1.0 - inner_cov) + 0.5)
                    img.blend_pixel(px, py, cr, cg, cb, outer_cov)

    # 3) Letra vectorial SDF antialiasada en blanco puro
    segs = _GLYPH_SEGMENTS[ch]
    scale = radius * 0.72
    stroke_half = max(1.35, radius * 0.135)
    # Transformar segmentos a espacio de píxeles
    px_segs = [
        (cx + x1 * scale, cy + y1 * scale, cx + x2 * scale, cy + y2 * scale)
        for (x1, y1, x2, y2) in segs
    ]

    gx0 = max(0, int(math.floor(cx - radius)))
    gy0 = max(0, int(math.floor(cy - radius)))
    gx1 = min(img.width, int(math.ceil(cx + radius)))
    gy1 = min(img.height, int(math.ceil(cy + radius)))

    for py in range(gy0, gy1):
        fy = py + 0.5
        for px in range(gx0, gx1):
            fx = px + 0.5
            min_d = 1e9
            for x1, y1, x2, y2 in px_segs:
                d = _dist_point_to_segment(fx, fy, x1, y1, x2, y2)
                if d < min_d:
                    min_d = d
            cov = max(0.0, min(1.0, (stroke_half + 0.6 - min_d) / 1.2))
            if cov > 0.0:
                img.blend_pixel(px, py, 255, 255, 255, cov)


# ======================================================================
# Modelo de Anotaciones y Sesión de Captura (Undo / Redo / Render)
# ======================================================================


@dataclass
class BlurRegion:
    x: int
    y: int
    w: int
    h: int
    mode: str = "gaussian"  # "gaussian" | "pixelate"
    strength: int = 16


@dataclass
class LetterMarker:
    x: float
    y: float
    letter: str = "A"
    color: str = "#FF3B30"
    radius: float = 19.0
    pointer: Optional[Tuple[float, float]] = None


Annotation = Union[BlurRegion, LetterMarker]


class CaptureSession:
    """
    Gestiona una captura recortada y su pila no destructiva de anotaciones:
    - Difuminados (`BlurRegion`)
    - Marcadores de letra (`LetterMarker`)
    - Deshacer / Rehacer
    - Renderizado unificado para vista previa, portapapeles (DIB) y exportación PNG.
    """

    def __init__(self, base_image: ImageBuffer):
        self.base_image: ImageBuffer = base_image.copy()
        self.annotations: List[Annotation] = []
        self._redo_stack: List[Annotation] = []

    @property
    def width(self) -> int:
        return self.base_image.width

    @property
    def height(self) -> int:
        return self.base_image.height

    def add_blur(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        mode: str = "gaussian",
        strength: int = 16,
    ) -> Optional[BlurRegion]:
        lx = max(0, min(x0, x1))
        ty = max(0, min(y0, y1))
        rx = min(self.width, max(x0, x1))
        by = min(self.height, max(y0, y1))
        if rx - lx < 4 or by - ty < 4:
            return None
        region = BlurRegion(
            x=int(lx),
            y=int(ty),
            w=int(rx - lx),
            h=int(by - ty),
            mode=mode,
            strength=int(strength),
        )
        self.annotations.append(region)
        self._redo_stack.clear()
        return region

    def add_letter(
        self,
        x: float,
        y: float,
        letter: str = "A",
        color: str = "#FF3B30",
        radius: float = 19.0,
        pointer: Optional[Tuple[float, float]] = None,
    ) -> LetterMarker:
        marker = LetterMarker(
            x=float(x),
            y=float(y),
            letter=(letter.strip().upper()[:1] or "A"),
            color=color,
            radius=float(radius),
            pointer=pointer,
        )
        self.annotations.append(marker)
        self._redo_stack.clear()
        return marker

    def next_auto_letter(self) -> str:
        """Calcula la siguiente letra disponible (A -> B -> C ... -> Z -> A)."""
        count = sum(1 for a in self.annotations if isinstance(a, LetterMarker))
        return chr(ord("A") + (count % 26))

    def undo(self) -> bool:
        if not self.annotations:
            return False
        self._redo_stack.append(self.annotations.pop())
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self.annotations.append(self._redo_stack.pop())
        return True

    def clear(self) -> None:
        if self.annotations:
            self._redo_stack.clear()
            self.annotations.clear()

    def render(self) -> ImageBuffer:
        """
        Compone la imagen final aplicando:
        1. Todas las regiones de difuminado (gaussian / pixelate) directamente sobre los píxeles.
        2. Todos los marcadores de letra encima para mantenerlos siempre nítidos y legibles.
        """
        out = self.base_image.copy()
        for ann in self.annotations:
            if isinstance(ann, BlurRegion):
                if ann.mode == "pixelate":
                    apply_pixelate_region(out, ann.x, ann.y, ann.w, ann.h, block_size=ann.strength)
                else:
                    apply_gaussian_blur_region(out, ann.x, ann.y, ann.w, ann.h, radius=ann.strength)
        for ann in self.annotations:
            if isinstance(ann, LetterMarker):
                draw_letter_marker(
                    out,
                    cx=ann.x,
                    cy=ann.y,
                    letter=ann.letter,
                    color_hex=ann.color,
                    radius=ann.radius,
                    pointer=ann.pointer,
                )
        return out

    def export_png(self, path: str) -> ImageBuffer:
        rendered = self.render()
        rendered.save_png(path)
        return rendered

    def export_png_bytes(self) -> bytes:
        return self.render().to_png_bytes()

    def export_dib_bytes(self) -> bytes:
        return self.render().to_dib_bytes()
