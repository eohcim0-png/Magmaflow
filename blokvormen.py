# ==============================================================================
# MAGMAFLOW - BLOKVORMEN & CANVAS RENDER LOGICA
# ==============================================================================
import os
import textwrap
import tkinter as tk
from PIL import Image

from shapes import create_capsule, create_delay_node
from theme import TEXT_ON_NODE, HOVER_RHOMBUS, HOVER_PARALLELOGRAM

_image_aspect_cache = {}
_node_dim_cache = {}  # Cache voor berekende blokafmetingen en gewrapte tekst


def _image_aspect(path):
    """Hoogte/breedte-verhouding van een afbeelding (met mtime caching)."""
    try:
        if not os.path.isfile(path):
            return None
        key = (path, os.path.getmtime(path))
        if key not in _image_aspect_cache:
            with Image.open(path) as pil_img:
                orig_w, orig_h = pil_img.size
            _image_aspect_cache[key] = (orig_h / orig_w) if orig_w > 0 else None
        return _image_aspect_cache[key]
    except Exception:
        return None


def _wrap(label, chars):
    lines = textwrap.wrap(label, width=chars) or [label]
    return lines, "\n".join(lines)


def get_node_dimensions_and_text(nid, data, current_node_width, s, vault_path):
    """Breedte/hoogte van een blok en de gewrapte tekst, inclusief caching."""
    node_type = data.get("type", "rect")
    base_label = data.get("label", "")
    caption = data.get("caption", "")
    img_filename = data.get("img_filename", "")

    cache_key = (nid, base_label, node_type, current_node_width, s, caption, img_filename)
    if cache_key in _node_dim_cache:
        return _node_dim_cache[cache_key]

    if node_type == "image":
        img_box_h = current_node_width
        aspect = _image_aspect(os.path.join(vault_path, "assets", img_filename))
        if aspect is not None:
            img_box_h = min(current_node_width, current_node_width * aspect)
        h = img_box_h + (int(35 * s) if caption else 0)
        res = ((current_node_width, h), base_label)
        _node_dim_cache[cache_key] = res
        return res

    if node_type == "rhombus":
        lines, wrapped = _wrap(base_label, max(10, int(current_node_width / (14 * s))))
        h = max(80 * s, (40 + len(lines) * 18) * s)
        res = ((current_node_width + int(40 * s), h), wrapped)
        _node_dim_cache[cache_key] = res
        return res

    if node_type == "circle":
        lines, wrapped = _wrap(base_label, max(8, int(current_node_width / (12 * s))))
        diam = max(90 * s, (40 + len(lines) * 18) * s)
        res = ((diam, diam), wrapped)
        _node_dim_cache[cache_key] = res
        return res

    lines, wrapped = _wrap(base_label, max(12, int(current_node_width / (9 * s))))
    h = max(42 * s, (22 + len(lines) * 18) * s)
    res = ((current_node_width, h), wrapped)
    _node_dim_cache[cache_key] = res
    return res


# ------------------------------------------------------------------------------
# Tekenen van de vormen
# ------------------------------------------------------------------------------
class _Shape:
    def __init__(self, canvas, x, y, w, h, label, fill, stroke, text_col, line_width, font_size, font_bold, s):
        self.canvas, self.x, self.y, self.w, self.h = canvas, x, y, w, h
        self.label, self.fill, self.stroke, self.text_col, self.line_width, self.s = label, fill, stroke, text_col, line_width, s
        self.x1, self.y1 = x - (w / 2), y - (h / 2)
        self.x2, self.y2 = x + (w / 2), y + (h / 2)
        self.font_normal = ("Arial", font_size)
        self.font_bold = ("Arial", font_bold, "bold")

    def polygon(self, points, hover=None):
        kwargs = {"activefill": hover} if hover else {}
        return self.canvas.create_polygon(points, fill=self.fill, outline=self.stroke,
                                          width=self.line_width, **kwargs)

    def text(self, bold, y_offset=0):
        return self.canvas.create_text(self.x, self.y + y_offset, text=self.label, fill=self.text_col,
                                       font=self.font_bold if bold else self.font_normal, justify="center")


def _draw_rhombus(sh):
    points = [sh.x, sh.y - (sh.h / 2), sh.x + (sh.w / 2), sh.y, sh.x, sh.y + (sh.h / 2), sh.x - (sh.w / 2), sh.y]
    return [sh.polygon(points, HOVER_RHOMBUS), sh.text(True)]


def _draw_circle(sh):
    oval = sh.canvas.create_oval(sh.x1, sh.y1, sh.x2, sh.y2, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    return [oval, sh.text(True)]


def _draw_parallelogram(sh):
    skew = int(25 * sh.s)
    points = [sh.x1 + skew, sh.y1, sh.x2 + skew, sh.y1, sh.x2 - skew, sh.y2, sh.x1 - skew, sh.y2]
    return [sh.polygon(points, HOVER_PARALLELOGRAM), sh.text(True)]


def _draw_round(sh):
    items = create_delay_node(sh.canvas, sh.x1, sh.y1, sh.x2, sh.y2, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    return items + [sh.text(False)]


def _draw_stadium(sh):
    items = create_capsule(sh.canvas, sh.x1, sh.y1, sh.x2, sh.y2, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    return items + [sh.text(False)]


def _draw_subroutine(sh):
    inset = int(12 * sh.s)
    c = sh.canvas
    rect = c.create_rectangle(sh.x1, sh.y1, sh.x2, sh.y2, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    left = c.create_line(sh.x1 + inset, sh.y1, sh.x1 + inset, sh.y2, fill=sh.stroke, width=sh.line_width)
    right = c.create_line(sh.x2 - inset, sh.y1, sh.x2 - inset, sh.y2, fill=sh.stroke, width=sh.line_width)
    return [rect, left, right, sh.text(True)]


def _draw_database(sh):
    c = sh.canvas
    ellipse_h = int(16 * sh.s)
    half = ellipse_h // 2
    body = c.create_rectangle(sh.x1, sh.y1 + half, sh.x2, sh.y2 - half, fill=sh.fill, outline="", width=0)
    side1 = c.create_line(sh.x1, sh.y1 + half, sh.x1, sh.y2 - half, fill=sh.stroke, width=sh.line_width)
    side2 = c.create_line(sh.x2, sh.y1 + half, sh.x2, sh.y2 - half, fill=sh.stroke, width=sh.line_width)
    top = c.create_oval(sh.x1, sh.y1, sh.x2, sh.y1 + ellipse_h, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    bot_fill = c.create_arc(sh.x1, sh.y2 - ellipse_h, sh.x2, sh.y2, start=180, extent=180,
                            fill=sh.fill, outline="", style=tk.CHORD)
    bot_line = c.create_arc(sh.x1, sh.y2 - ellipse_h, sh.x2, sh.y2, start=180, extent=180,
                            fill="", outline=sh.stroke, width=sh.line_width, style=tk.ARC)
    return [body, side1, side2, top, bot_fill, bot_line, sh.text(True, y_offset=int(4 * sh.s))]


def _draw_hexagon(sh):
    hx = int(15 * sh.s)
    points = [sh.x1 + hx, sh.y1, sh.x2 - hx, sh.y1, sh.x2, sh.y, sh.x2 - hx, sh.y2, sh.x1 + hx, sh.y2, sh.x1, sh.y]
    return [sh.polygon(points), sh.text(True)]


def _draw_trapezoid(sh):
    tx = int(20 * sh.s)
    points = [sh.x1, sh.y1, sh.x2, sh.y1, sh.x2 - tx, sh.y2, sh.x1 + tx, sh.y2]
    return [sh.polygon(points), sh.text(True)]

def _draw_flag(sh):
    fx = int(20 * sh.s)
    points = [sh.x1, sh.y1, sh.x2 - fx, sh.y1, sh.x2, sh.y, sh.x2 - fx, sh.y2, sh.x1, sh.y2]
    return [sh.polygon(points), sh.text(True)]


def _draw_rect(sh):
    rect = sh.canvas.create_rectangle(sh.x1, sh.y1, sh.x2, sh.y2, fill=sh.fill, outline=sh.stroke, width=sh.line_width)
    return [rect, sh.text(False)]


_SHAPE_DRAWERS = {
    "rhombus": _draw_rhombus,
    "circle": _draw_circle,
    "parallelogram": _draw_parallelogram,
    "round": _draw_round,
    "stadium": _draw_stadium,
    "subroutine": _draw_subroutine,
    "database": _draw_database,
    "hexagon": _draw_hexagon,
    "trapezoid": _draw_trapezoid,
    "flag": _draw_flag,
}


def draw_node_shape(canvas, node_type, x, y, w, h, label_text, fill_col, stroke_col, text_col,
                    line_width, font_size_nodes, font_size_bold, s):
    shape = _Shape(canvas, x, y, w, h, label_text, fill_col, stroke_col, text_col, line_width,
                   font_size_nodes, font_size_bold, s)
    return _SHAPE_DRAWERS.get(node_type, _draw_rect)(shape)