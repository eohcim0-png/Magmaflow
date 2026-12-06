# ==============================================================================
# MAGMAFLOW - CANVAS VORMHELPERS (afgeronde vormen)
# ==============================================================================
import tkinter as tk


def create_round_rectangle(canvas, x1, y1, x2, y2, radius=25, **kwargs):
    if radius <= 0:
        return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)

    r = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


def create_capsule(canvas, x1, y1, x2, y2, fill, outline, width=2.5):
    """Stadionvorm: rechthoek met twee halve cirkels. Geeft alle canvas-items terug."""
    r = min((y2 - y1) / 2, (x2 - x1) / 2)

    rect_fill = canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="")
    arc1_fill = canvas.create_arc(x1, y1, x1 + 2 * r, y2, start=90, extent=180, fill=fill, outline="", style=tk.CHORD)
    arc2_fill = canvas.create_arc(x2 - 2 * r, y1, x2, y2, start=270, extent=180, fill=fill, outline="", style=tk.CHORD)

    line1 = canvas.create_line(x1 + r, y1, x2 - r, y1, fill=outline, width=width)
    line2 = canvas.create_line(x1 + r, y2, x2 - r, y2, fill=outline, width=width)
    arc1_line = canvas.create_arc(x1, y1, x1 + 2 * r, y2, start=90, extent=180, fill="", outline=outline, width=width, style=tk.ARC)
    arc2_line = canvas.create_arc(x2 - 2 * r, y1, x2, y2, start=270, extent=180, fill="", outline=outline, width=width, style=tk.ARC)

    return [rect_fill, arc1_fill, arc2_fill, line1, line2, arc1_line, arc2_line]


def create_delay_node(canvas, x1, y1, x2, y2, fill, outline, width=2.5):
    """Delay-blok: rechte linkerkant en een halfronde rechterkant."""
    h = y2 - y1
    r = min(h / 2, x2 - x1)

    rect_fill = canvas.create_rectangle(x1, y1, x2 - r, y2, fill=fill, outline="")
    arc_fill = canvas.create_arc(x2 - 2 * r, y1, x2, y2, start=270, extent=180, fill=fill, outline="", style=tk.CHORD)

    line_top = canvas.create_line(x1, y1, x2 - r, y1, fill=outline, width=width)
    line_bot = canvas.create_line(x1, y2, x2 - r, y2, fill=outline, width=width)
    line_left = canvas.create_line(x1, y1, x1, y2, fill=outline, width=width)
    arc_line = canvas.create_arc(x2 - 2 * r, y1, x2, y2, start=270, extent=180, fill="", outline=outline, width=width, style=tk.ARC)

    return [rect_fill, arc_fill, line_top, line_bot, line_left, arc_line]
