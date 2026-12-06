"""
CapturG — Aplicación local para Windows inspirada en CleanShot.

Flujo de trabajo:
1. Barra flotante sencilla siempre visible encima de tus ventanas.
2. Selecciona un área de la pantalla (con pantalla congelada y medidas en vivo).
3. Marca detalles con letras (A, B, C...) mediante clic directo o arrastrando flecha.
4. Difumina datos privados (difuminado gaussiano suave o pixelado) con efecto real en el PNG.
5. Copia al portapapeles o guarda el PNG en local (100% offline, sin dependencias externas).
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional, Tuple

from capturg_engine import (
    MARKER_COLORS,
    CaptureSession,
    ImageBuffer,
)
from win32_native import (
    IS_WINDOWS,
    capture_screen_region,
    copy_image_to_clipboard,
    enable_dpi_awareness,
    get_virtual_screen_rect,
    style_windows_window,
)

# Paleta oscura limpia estilo CleanShot
THEME = {
    "bg": "#18181B",
    "surface": "#232329",
    "surface_hover": "#2F2F37",
    "border": "#3A3A44",
    "canvas_bg": "#111114",
    "text": "#F4F4F6",
    "muted": "#A1A1AA",
    "accent": "#0A84FF",
    "accent_hover": "#2693FF",
    "success": "#30D158",
    "danger": "#FF453A",
    "active_tool": "#0A84FF",
}

FONT_UI = ("Segoe UI", 9) if IS_WINDOWS else ("Helvetica", 9)
FONT_BOLD = ("Segoe UI", 9, "bold") if IS_WINDOWS else ("Helvetica", 9, "bold")
FONT_TITLE = ("Segoe UI", 10, "bold") if IS_WINDOWS else ("Helvetica", 10, "bold")
FONT_SMALL = ("Segoe UI", 8) if IS_WINDOWS else ("Helvetica", 8)


def _default_save_dir() -> str:
    home = os.path.expanduser("~")
    pics = os.path.join(home, "Pictures", "CapturG")
    try:
        os.makedirs(pics, exist_ok=True)
        return pics
    except OSError:
        return home


def _make_button(
    parent: tk.Widget,
    text: str,
    command,
    bg: str = THEME["surface"],
    fg: str = THEME["text"],
    hover_bg: str = THEME["surface_hover"],
    padx: int = 10,
    pady: int = 5,
    font=FONT_UI,
) -> tk.Button:
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover_bg,
        activeforeground=fg,
        relief="flat",
        bd=0,
        highlightthickness=0,
        cursor="hand2",
        padx=padx,
        pady=pady,
        font=font,
    )
    btn._base_bg = bg  # type: ignore[attr-defined]
    btn._hover_bg = hover_bg  # type: ignore[attr-defined]

    def on_enter(_e):
        if btn["state"] != "disabled":
            btn.configure(bg=btn._hover_bg)  # type: ignore[attr-defined]

    def on_leave(_e):
        btn.configure(bg=btn._base_bg)  # type: ignore[attr-defined]

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)
    return btn


class RegionSelectorOverlay(tk.Toplevel):
    """Overlay a pantalla completa para seleccionar un área sobre la pantalla congelada."""

    def __init__(
        self,
        master: tk.Misc,
        full_capture: ImageBuffer,
        virt_rect: Tuple[int, int, int, int],
        on_selected,
        on_cancel,
    ):
        super().__init__(master)
        self.full_capture = full_capture
        self.vx, self.vy, self.vw, self.vh = virt_rect
        self.on_selected = on_selected
        self.on_cancel = on_cancel

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")
        self.configure(bg="#000000")

        self.canvas = tk.Canvas(
            self,
            width=self.vw,
            height=self.vh,
            highlightthickness=0,
            bd=0,
            cursor="crosshair",
            bg="#000000",
        )
        self.canvas.pack(fill="both", expand=True)

        # Mostrar pantalla congelada
        self._bg_photo = tk.PhotoImage(data=full_capture.to_ppm_bytes())
        self.canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)

        # Cuatro velos oscuros alrededor del área seleccionada (sin perder nitidez dentro)
        veil_opts = dict(fill="#000000", stipple="gray50", outline="")
        self._veil_top = self.canvas.create_rectangle(0, 0, self.vw, self.vh, **veil_opts)
        self._veil_bottom = self.canvas.create_rectangle(0, 0, 0, 0, **veil_opts)
        self._veil_left = self.canvas.create_rectangle(0, 0, 0, 0, **veil_opts)
        self._veil_right = self.canvas.create_rectangle(0, 0, 0, 0, **veil_opts)

        # Borde del área y etiqueta de tamaño
        self._sel_box = self.canvas.create_rectangle(0, 0, 0, 0, outline=THEME["accent"], width=2)
        self._size_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#18181B", outline=THEME["border"])
        self._size_txt = self.canvas.create_text(0, 0, text="", fill="#FFFFFF", font=FONT_BOLD, anchor="nw")

        # Píldora de ayuda superior
        pill_x = self.vw // 2
        self._hint_bg = self.canvas.create_rectangle(
            pill_x - 210, 18, pill_x + 210, 48, fill="#18181B", outline=THEME["border"], width=1
        )
        self._hint_txt = self.canvas.create_text(
            pill_x,
            33,
            text="Arrastra para seleccionar el área  ·  ESC para cancelar",
            fill=THEME["text"],
            font=FONT_UI,
        )

        self._start: Optional[Tuple[int, int]] = None
        self._current: Optional[Tuple[int, int]] = None

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._cancel)
        self.canvas.bind("<Button-3>", self._cancel)
        self.focus_force()

    def _on_press(self, event: tk.Event) -> None:
        self._start = (event.x, event.y)
        self._current = (event.x, event.y)
        self._update_overlay(event.x, event.y, event.x, event.y)

    def _on_drag(self, event: tk.Event) -> None:
        if self._start is None:
            return
        self._current = (event.x, event.y)
        self._update_overlay(self._start[0], self._start[1], event.x, event.y)

    def _update_overlay(self, x0: int, y0: int, x1: int, y1: int) -> None:
        lx, rx = sorted((max(0, x0), min(self.vw, x1)))
        ty, by = sorted((max(0, y0), min(self.vh, y1)))

        self.canvas.coords(self._veil_top, 0, 0, self.vw, ty)
        self.canvas.coords(self._veil_bottom, 0, by, self.vw, self.vh)
        self.canvas.coords(self._veil_left, 0, ty, lx, by)
        self.canvas.coords(self._veil_right, rx, ty, self.vw, by)
        self.canvas.coords(self._sel_box, lx, ty, rx, by)

        w = max(0, rx - lx)
        h = max(0, by - ty)
        label = f" {w} × {h} px "
        tx = lx + 6
        ty_lbl = ty - 26 if ty > 32 else by + 8
        self.canvas.coords(self._size_txt, tx + 4, ty_lbl + 3)
        self.canvas.itemconfigure(self._size_txt, text=label)
        bbox = self.canvas.bbox(self._size_txt)
        if bbox:
            self.canvas.coords(self._size_bg, bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2)

    def _on_release(self, event: tk.Event) -> None:
        if self._start is None:
            return
        lx, rx = sorted((max(0, self._start[0]), min(self.vw, event.x)))
        ty, by = sorted((max(0, self._start[1]), min(self.vh, event.y)))
        w = rx - lx
        h = by - ty
        self.destroy()
        if w < 12 or h < 12:
            self.on_cancel()
            return
        cropped = self.full_capture.crop(lx, ty, w, h)
        self.on_selected(cropped)

    def _cancel(self, _event=None) -> None:
        self.destroy()
        self.on_cancel()


class CaptureEditorWindow(tk.Toplevel):
    """Ventana de edición rápida estilo CleanShot con barra superior limpia."""

    def __init__(self, master: tk.Misc, image: ImageBuffer, on_new_capture):
        super().__init__(master)
        self.session = CaptureSession(image)
        self.on_new_capture = on_new_capture

        self.title("CapturG — Editor de Captura")
        self.configure(bg=THEME["bg"])
        self.minsize(640, 380)

        # Estado de herramientas
        self.active_tool = "letter"  # "letter" | "blur"
        self.letter_var = tk.StringVar(value="A")
        self.color_hex = MARKER_COLORS["Rojo"]
        self.blur_mode = "gaussian"  # "gaussian" | "pixelate"
        self.blur_strength = 16

        # Estado de arrastre sobre lienzo
        self._drag_start: Optional[Tuple[int, int]] = None
        self._preview_item: Optional[int] = None
        self._preview_line: Optional[int] = None
        self._photo: Optional[tk.PhotoImage] = None
        self._scale = 1.0
        self._display_w = image.width
        self._display_h = image.height
        self._toast_after_id: Optional[str] = None

        self._build_ui()
        self._compute_display_scale()
        self._render_canvas()
        self._bind_shortcuts()

        self.update_idletasks()
        if IS_WINDOWS:
            try:
                style_windows_window(self.winfo_id(), rounded=True, dark_titlebar=True)
            except Exception:
                pass
        self._center_window()
        self.focus_force()

    def _build_ui(self) -> None:
        # ---- Barra de herramientas superior (sencilla y directa) ----
        top_bar = tk.Frame(self, bg=THEME["surface"], padx=10, pady=8)
        top_bar.pack(fill="x", side="top")

        tk.Frame(self, bg=THEME["border"], height=1).pack(fill="x", side="top")

        # Grupo 1: Herramientas principales (Letra / Difuminar)
        tools_frame = tk.Frame(top_bar, bg=THEME["surface"])
        tools_frame.pack(side="left")

        self.btn_letter = _make_button(
            tools_frame,
            "● Letra",
            lambda: self._select_tool("letter"),
            bg=THEME["active_tool"],
            hover_bg=THEME["accent_hover"],
            font=FONT_BOLD,
        )
        self.btn_letter.pack(side="left", padx=(0, 6))

        self.btn_blur = _make_button(
            tools_frame,
            "▦ Difuminar",
            lambda: self._select_tool("blur"),
            font=FONT_BOLD,
        )
        self.btn_blur.pack(side="left", padx=(0, 10))

        # Separador
        tk.Frame(top_bar, bg=THEME["border"], width=1, height=24).pack(side="left", padx=6)

        # Grupo 2: Opciones contextuales (cambia según herramienta activa)
        self.opts_frame = tk.Frame(top_bar, bg=THEME["surface"])
        self.opts_frame.pack(side="left", padx=4)

        # Sub-panel Letra
        self.letter_opts = tk.Frame(self.opts_frame, bg=THEME["surface"])
        tk.Label(self.letter_opts, text="Letra:", bg=THEME["surface"], fg=THEME["muted"], font=FONT_SMALL).pack(
            side="left", padx=(0, 4)
        )
        letter_choices = [chr(c) for c in range(ord("A"), ord("Z") + 1)]
        self.letter_menu = tk.OptionMenu(self.letter_opts, self.letter_var, *letter_choices)
        self.letter_menu.configure(
            bg=THEME["bg"],
            fg=THEME["text"],
            activebackground=THEME["surface_hover"],
            activeforeground=THEME["text"],
            highlightthickness=1,
            highlightbackground=THEME["border"],
            relief="flat",
            font=FONT_BOLD,
            width=2,
        )
        self.letter_menu["menu"].configure(bg=THEME["surface"], fg=THEME["text"], font=FONT_UI)
        self.letter_menu.pack(side="left", padx=(0, 8))

        self._color_buttons = {}
        for name, hx in MARKER_COLORS.items():
            cbtn = tk.Button(
                self.letter_opts,
                text="●",
                fg=hx,
                bg=THEME["surface"],
                activebackground=THEME["surface_hover"],
                activeforeground=hx,
                relief="flat",
                bd=0,
                cursor="hand2",
                font=("Segoe UI", 12) if IS_WINDOWS else ("Helvetica", 12),
                padx=2,
                command=lambda h=hx: self._set_color(h),
            )
            cbtn.pack(side="left", padx=1)
            self._color_buttons[hx] = cbtn

        # Sub-panel Difuminado
        self.blur_opts = tk.Frame(self.opts_frame, bg=THEME["surface"])
        self.btn_mode_gauss = _make_button(
            self.blur_opts,
            "Suave",
            lambda: self._set_blur_mode("gaussian"),
            bg=THEME["active_tool"],
            hover_bg=THEME["accent_hover"],
            padx=8,
            pady=4,
            font=FONT_SMALL,
        )
        self.btn_mode_gauss.pack(side="left", padx=(0, 4))

        self.btn_mode_pixel = _make_button(
            self.blur_opts,
            "Pixelado",
            lambda: self._set_blur_mode("pixelate"),
            padx=8,
            pady=4,
            font=FONT_SMALL,
        )
        self.btn_mode_pixel.pack(side="left", padx=(0, 8))

        tk.Label(self.blur_opts, text="Nivel:", bg=THEME["surface"], fg=THEME["muted"], font=FONT_SMALL).pack(
            side="left", padx=(0, 4)
        )
        self.strength_var = tk.StringVar(value="Fuerte")
        strength_menu = tk.OptionMenu(
            self.blur_opts,
            self.strength_var,
            "Suave",
            "Medio",
            "Fuerte",
            command=self._set_blur_strength,
        )
        strength_menu.configure(
            bg=THEME["bg"],
            fg=THEME["text"],
            activebackground=THEME["surface_hover"],
            activeforeground=THEME["text"],
            highlightthickness=1,
            highlightbackground=THEME["border"],
            relief="flat",
            font=FONT_SMALL,
        )
        strength_menu["menu"].configure(bg=THEME["surface"], fg=THEME["text"], font=FONT_SMALL)
        strength_menu.pack(side="left")

        # Grupo 3: Acciones a la derecha (Deshacer, Copiar, Guardar PNG, Nueva)
        right_frame = tk.Frame(top_bar, bg=THEME["surface"])
        right_frame.pack(side="right")

        _make_button(right_frame, "↶", self._undo, padx=8, pady=5, font=FONT_BOLD).pack(side="left", padx=2)
        _make_button(right_frame, "↷", self._redo, padx=8, pady=5, font=FONT_BOLD).pack(side="left", padx=2)
        _make_button(right_frame, "Limpiar", self._clear_all, padx=8, pady=5, font=FONT_SMALL).pack(
            side="left", padx=(2, 8)
        )

        tk.Frame(right_frame, bg=THEME["border"], width=1, height=24).pack(side="left", padx=4)

        _make_button(
            right_frame,
            "Copiar",
            self._copy_to_clipboard,
            bg="#2B2B33",
            hover_bg="#3A3A45",
            padx=12,
            pady=5,
            font=FONT_BOLD,
        ).pack(side="left", padx=4)

        _make_button(
            right_frame,
            "Guardar PNG",
            self._save_png,
            bg=THEME["accent"],
            hover_bg=THEME["accent_hover"],
            padx=12,
            pady=5,
            font=FONT_BOLD,
        ).pack(side="left", padx=4)

        _make_button(
            right_frame,
            "Nueva",
            self._trigger_new,
            padx=10,
            pady=5,
            font=FONT_UI,
        ).pack(side="left", padx=(4, 0))

        # ---- Área del lienzo ----
        canvas_holder = tk.Frame(self, bg=THEME["canvas_bg"], padx=14, pady=14)
        canvas_holder.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(
            canvas_holder,
            bg=THEME["canvas_bg"],
            highlightthickness=1,
            highlightbackground=THEME["border"],
            cursor="crosshair",
        )
        self.canvas.pack(expand=True)

        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # ---- Barra inferior de estado / instrucciones ----
        status_bar = tk.Frame(self, bg=THEME["bg"], padx=14, pady=6)
        status_bar.pack(fill="x", side="bottom")

        self.status_lbl = tk.Label(
            status_bar,
            text="",
            bg=THEME["bg"],
            fg=THEME["muted"],
            font=FONT_SMALL,
            anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.dim_lbl = tk.Label(
            status_bar,
            text=f"{self.session.width} × {self.session.height} px · 100% local",
            bg=THEME["bg"],
            fg=THEME["muted"],
            font=FONT_SMALL,
        )
        self.dim_lbl.pack(side="right")

        self._select_tool("letter")
        self._set_color(self.color_hex)

    def _bind_shortcuts(self) -> None:
        self.bind("<Control-z>", lambda _e: self._undo())
        self.bind("<Control-Z>", lambda _e: self._undo())
        self.bind("<Control-y>", lambda _e: self._redo())
        self.bind("<Control-c>", lambda _e: self._copy_to_clipboard())
        self.bind("<Control-s>", lambda _e: self._save_png())
        self.bind("<Key-b>", lambda _e: self._select_tool("blur"))
        self.bind("<Key-l>", lambda _e: self._select_tool("letter"))

    def _compute_display_scale(self) -> None:
        max_w = max(560, int(self.winfo_screenwidth() * 0.80))
        max_h = max(360, int(self.winfo_screenheight() * 0.72))
        sx = max_w / self.session.width
        sy = max_h / self.session.height
        self._scale = min(1.0, sx, sy)
        self._display_w = max(1, int(round(self.session.width * self._scale)))
        self._display_h = max(1, int(round(self.session.height * self._scale)))
        self.canvas.configure(width=self._display_w, height=self._display_h)

    def _center_window(self) -> None:
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(16, (sw - w) // 2)
        y = max(24, (sh - h) // 2)
        self.geometry(f"+{x}+{y}")

    def _to_image_coords(self, cx: int, cy: int) -> Tuple[int, int]:
        ix = int(round(cx / self._scale))
        iy = int(round(cy / self._scale))
        ix = max(0, min(self.session.width - 1, ix))
        iy = max(0, min(self.session.height - 1, iy))
        return ix, iy

    def _select_tool(self, tool: str) -> None:
        self.active_tool = tool
        if tool == "letter":
            self.btn_letter._base_bg = THEME["active_tool"]  # type: ignore[attr-defined]
            self.btn_letter._hover_bg = THEME["accent_hover"]  # type: ignore[attr-defined]
            self.btn_letter.configure(bg=THEME["active_tool"])

            self.btn_blur._base_bg = THEME["surface"]  # type: ignore[attr-defined]
            self.btn_blur._hover_bg = THEME["surface_hover"]  # type: ignore[attr-defined]
            self.btn_blur.configure(bg=THEME["surface"])

            self.blur_opts.pack_forget()
            self.letter_opts.pack(side="left")
            self._set_status("Modo Letra: haz clic para colocar la letra o arrastra desde un detalle para añadir flecha.")
        else:
            self.btn_blur._base_bg = THEME["active_tool"]  # type: ignore[attr-defined]
            self.btn_blur._hover_bg = THEME["accent_hover"]  # type: ignore[attr-defined]
            self.btn_blur.configure(bg=THEME["active_tool"])

            self.btn_letter._base_bg = THEME["surface"]  # type: ignore[attr-defined]
            self.btn_letter._hover_bg = THEME["surface_hover"]  # type: ignore[attr-defined]
            self.btn_letter.configure(bg=THEME["surface"])

            self.letter_opts.pack_forget()
            self.blur_opts.pack(side="left")
            self._set_status("Modo Difuminar: arrastra un rectángulo sobre datos privados para ocultarlos permanentemente.")

    def _set_color(self, hex_color: str) -> None:
        self.color_hex = hex_color
        for hx, btn in self._color_buttons.items():
            btn.configure(bg=THEME["surface_hover"] if hx == hex_color else THEME["surface"])

    def _set_blur_mode(self, mode: str) -> None:
        self.blur_mode = mode
        if mode == "gaussian":
            self.btn_mode_gauss._base_bg = THEME["active_tool"]  # type: ignore[attr-defined]
            self.btn_mode_gauss._hover_bg = THEME["accent_hover"]  # type: ignore[attr-defined]
            self.btn_mode_gauss.configure(bg=THEME["active_tool"])
            self.btn_mode_pixel._base_bg = THEME["surface"]  # type: ignore[attr-defined]
            self.btn_mode_pixel._hover_bg = THEME["surface_hover"]  # type: ignore[attr-defined]
            self.btn_mode_pixel.configure(bg=THEME["surface"])
        else:
            self.btn_mode_pixel._base_bg = THEME["active_tool"]  # type: ignore[attr-defined]
            self.btn_mode_pixel._hover_bg = THEME["accent_hover"]  # type: ignore[attr-defined]
            self.btn_mode_pixel.configure(bg=THEME["active_tool"])
            self.btn_mode_gauss._base_bg = THEME["surface"]  # type: ignore[attr-defined]
            self.btn_mode_gauss._hover_bg = THEME["surface_hover"]  # type: ignore[attr-defined]
            self.btn_mode_gauss.configure(bg=THEME["surface"])

    def _set_blur_strength(self, label: str) -> None:
        mapping = {"Suave": 10, "Medio": 14, "Fuerte": 20}
        self.blur_strength = mapping.get(label, 16)

    def _set_status(self, text: str, fg: str = THEME["muted"], temporary: bool = False) -> None:
        if self._toast_after_id is not None:
            try:
                self.after_cancel(self._toast_after_id)
            except Exception:
                pass
            self._toast_after_id = None
        self.status_lbl.configure(text=text, fg=fg)
        if temporary:
            self._toast_after_id = self.after(
                3200,
                lambda: self._select_tool(self.active_tool),
            )

    def _render_canvas(self) -> None:
        rendered = self.session.render()
        if self._scale < 0.999:
            display_img = rendered.resize_nearest_or_bilinear(self._display_w, self._display_h)
        else:
            display_img = rendered
        self._photo = tk.PhotoImage(data=display_img.to_ppm_bytes())
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

    def _on_canvas_press(self, event: tk.Event) -> None:
        self._drag_start = (event.x, event.y)
        if self.active_tool == "blur":
            self._preview_item = self.canvas.create_rectangle(
                event.x,
                event.y,
                event.x,
                event.y,
                outline=THEME["accent"],
                width=2,
                dash=(5, 3),
            )
        elif self.active_tool == "letter":
            self._preview_line = self.canvas.create_line(
                event.x,
                event.y,
                event.x,
                event.y,
                fill=self.color_hex,
                width=3,
                arrow=tk.FIRST,
            )

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        if self.active_tool == "blur" and self._preview_item is not None:
            self.canvas.coords(self._preview_item, x0, y0, event.x, event.y)
        elif self.active_tool == "letter" and self._preview_line is not None:
            self.canvas.coords(self._preview_line, x0, y0, event.x, event.y)

    def _on_canvas_release(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        self._drag_start = None

        if self._preview_item is not None:
            self.canvas.delete(self._preview_item)
            self._preview_item = None
        if self._preview_line is not None:
            self.canvas.delete(self._preview_line)
            self._preview_line = None

        ix0, iy0 = self._to_image_coords(x0, y0)
        ix1, iy1 = self._to_image_coords(event.x, event.y)

        if self.active_tool == "blur":
            region = self.session.add_blur(
                ix0,
                iy0,
                ix1,
                iy1,
                mode=self.blur_mode,
                strength=self.blur_strength,
            )
            if region is not None:
                self._render_canvas()
                self._set_status(
                    f"✓ Zona difuminada ({region.w}×{region.h} px · {region.mode}).",
                    fg=THEME["success"],
                    temporary=True,
                )
        else:
            letter = self.letter_var.get().strip().upper()[:1] or "A"
            dist = ((ix1 - ix0) ** 2 + (iy1 - iy0) ** 2) ** 0.5
            # Si arrastró > 22px: el inicio señala el detalle (punta de flecha) y el final coloca la letra
            if dist >= 22.0:
                self.session.add_letter(
                    x=ix1,
                    y=iy1,
                    letter=letter,
                    color=self.color_hex,
                    pointer=(ix0, iy0),
                )
            else:
                self.session.add_letter(
                    x=ix0,
                    y=iy0,
                    letter=letter,
                    color=self.color_hex,
                )
            # Avanzar letra automáticamente (A -> B -> C...)
            next_ord = ((ord(letter) - ord("A") + 1) % 26) + ord("A") if "A" <= letter <= "Z" else ord("A")
            self.letter_var.set(chr(next_ord))
            self._render_canvas()
            self._set_status(
                f"✓ Marcador '{letter}' añadido.",
                fg=THEME["success"],
                temporary=True,
            )

    def _undo(self) -> None:
        if self.session.undo():
            self._render_canvas()
            self._set_status("↶ Último cambio deshecho.", fg=THEME["text"], temporary=True)

    def _redo(self) -> None:
        if self.session.redo():
            self._render_canvas()
            self._set_status("↷ Cambio rehecho.", fg=THEME["text"], temporary=True)

    def _clear_all(self) -> None:
        if self.session.annotations:
            self.session.clear()
            self.letter_var.set("A")
            self._render_canvas()
            self._set_status("Anotaciones limpiadas.", fg=THEME["text"], temporary=True)

    def _copy_to_clipboard(self) -> None:
        try:
            rendered = self.session.render()
            copy_image_to_clipboard(rendered)
            self._set_status("✓ Captura copiada al portapapeles (con difuminado y marcas).", fg=THEME["success"], temporary=True)
        except Exception as exc:
            messagebox.showerror("CapturG — Portapapeles", f"No se pudo copiar al portapapeles:\n{exc}", parent=self)

    def _save_png(self) -> None:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"CapturG_{ts}.png"
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Guardar captura como PNG",
            initialdir=_default_save_dir(),
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("Imagen PNG", "*.png")],
        )
        if not path:
            return
        try:
            self.session.export_png(path)
            self._set_status(f"✓ PNG guardado en: {os.path.basename(path)}", fg=THEME["success"], temporary=True)
        except Exception as exc:
            messagebox.showerror("CapturG — Guardar PNG", f"Error al guardar el archivo PNG:\n{exc}", parent=self)

    def _trigger_new(self) -> None:
        self.destroy()
        self.on_new_capture()


class CapturGFloatingBar(tk.Tk):
    """Barra flotante sencilla siempre visible para lanzar capturas al instante."""

    def __init__(self, initial_image_path: Optional[str] = None):
        super().__init__()
        self.title("CapturG")
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=THEME["border"])

        self._drag_offset = (0, 0)
        self._editor: Optional[CaptureEditorWindow] = None

        self._build_bar()
        self._place_top_center()

        if IS_WINDOWS:
            self.update_idletasks()
            try:
                style_windows_window(self.winfo_id(), rounded=True, dark_titlebar=True)
            except Exception:
                pass

        if initial_image_path:
            self.after(150, lambda: self.open_image_file(initial_image_path))

    def _build_bar(self) -> None:
        container = tk.Frame(self, bg=THEME["bg"], padx=10, pady=7)
        container.pack(padx=1, pady=1)

        # Zona arrastrable (grip + nombre)
        grip = tk.Label(
            container,
            text="⠿ CapturG",
            bg=THEME["bg"],
            fg=THEME["text"],
            font=FONT_TITLE,
            cursor="fleur",
            padx=4,
        )
        grip.pack(side="left", padx=(0, 8))
        grip.bind("<ButtonPress-1>", self._start_move)
        grip.bind("<B1-Motion>", self._do_move)

        tk.Frame(container, bg=THEME["border"], width=1, height=22).pack(side="left", padx=4)

        btn_capture = _make_button(
            container,
            "✂ Capturar área",
            self.start_screen_capture,
            bg=THEME["accent"],
            hover_bg=THEME["accent_hover"],
            padx=12,
            pady=5,
            font=FONT_BOLD,
        )
        btn_capture.pack(side="left", padx=4)

        btn_open = _make_button(
            container,
            "Abrir PNG",
            self.open_png_dialog,
            padx=10,
            pady=5,
            font=FONT_UI,
        )
        btn_open.pack(side="left", padx=4)

        btn_close = _make_button(
            container,
            "✕",
            self.destroy,
            bg=THEME["bg"],
            fg=THEME["muted"],
            hover_bg=THEME["danger"],
            padx=8,
            pady=5,
            font=FONT_BOLD,
        )
        btn_close.pack(side="left", padx=(6, 0))

    def _place_top_center(self) -> None:
        self.update_idletasks()
        w = self.winfo_reqwidth()
        sw = self.winfo_screenwidth()
        x = max(16, (sw - w) // 2)
        self.geometry(f"+{x}+18")

    def _start_move(self, event: tk.Event) -> None:
        self._drag_offset = (event.x, event.y)

    def _do_move(self, event: tk.Event) -> None:
        x = self.winfo_x() + event.x - self._drag_offset[0]
        y = self.winfo_y() + event.y - self._drag_offset[1]
        self.geometry(f"+{x}+{y}")

    def start_screen_capture(self) -> None:
        if not IS_WINDOWS:
            messagebox.showinfo(
                "CapturG",
                "La captura directa de pantalla utiliza Win32 GDI en Windows.\n"
                "Usa 'Abrir PNG' para probar el editor con cualquier captura local.",
                parent=self,
            )
            return

        # Ocultar barra flotante y editor brevemente para que no salgan en la captura
        self.withdraw()
        if self._editor and self._editor.winfo_exists():
            self._editor.withdraw()
        self.update()
        self.after(140, self._capture_and_show_selector)

    def _capture_and_show_selector(self) -> None:
        try:
            vx, vy, vw, vh = get_virtual_screen_rect()
            full_img = capture_screen_region(vx, vy, vw, vh)
        except Exception as exc:
            self.deiconify()
            messagebox.showerror("CapturG — Error de captura", str(exc), parent=self)
            return

        RegionSelectorOverlay(
            self,
            full_capture=full_img,
            virt_rect=(vx, vy, vw, vh),
            on_selected=self._open_editor_with_image,
            on_cancel=self._restore_bar,
        )

    def _restore_bar(self) -> None:
        self.deiconify()
        self.attributes("-topmost", True)

    def _open_editor_with_image(self, img: ImageBuffer) -> None:
        self.deiconify()
        self.attributes("-topmost", True)
        if self._editor and self._editor.winfo_exists():
            self._editor.destroy()
        self._editor = CaptureEditorWindow(self, img, on_new_capture=self.start_screen_capture)

    def open_png_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Abrir captura PNG",
            filetypes=[("Imágenes PNG", "*.png")],
        )
        if path:
            self.open_image_file(path)

    def open_image_file(self, path: str) -> None:
        try:
            img = ImageBuffer.load_png(path)
        except Exception as exc:
            messagebox.showerror("CapturG — Abrir PNG", f"No se pudo abrir la imagen:\n{exc}", parent=self)
            return
        self._open_editor_with_image(img)


def main() -> None:
    parser = argparse.ArgumentParser(description="CapturG — Captura y anotación rápida local para Windows.")
    parser.add_argument("--open", dest="open_path", help="Abrir directamente una imagen PNG en el editor.")
    args = parser.parse_args()

    enable_dpi_awareness()
    app = CapturGFloatingBar(initial_image_path=args.open_path)
    app.mainloop()


if __name__ == "__main__":
    main()
