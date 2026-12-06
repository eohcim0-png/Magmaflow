# ==============================================================================
# MAGMAFLOW - VORMGEOMETRIE: waar zitten de aansluitpunten van een blok?
# ==============================================================================
# Pure Python: geen Tkinter. Elke pijl begint en eindigt in het MIDDEN van een
# werkelijke blokrand (of op een hoekpunt bij ruit en zeshoek), niet in het midden
# van het omhullende vak. Bij schuine vormen verschilt dat.

PARALLELOGRAM_SKEW = 25     # px bij schaal 1: scheefstand van boven- en onderrand
TRAPEZOID_INSET = 20        # px bij schaal 1: inspringing van de bovenrand
FLAG_POINT = 20             # px bij schaal 1: lengte van de vlagpunt


def node_ports(node_type, x, y, w, h, s=1.0):
    """Geeft {'top','bottom','left','right': (x, y)}: het midden van elke rand van het getekende blok."""
    x1, y1, x2, y2 = x - w / 2, y - h / 2, x + w / 2, y + h / 2
    ports = {"top": (x, y1), "bottom": (x, y2), "left": (x1, y), "right": (x2, y)}
    if node_type == "parallelogram":
        skew = int(PARALLELOGRAM_SKEW * s)
        ports["top"] = (x + skew, y1)         # bovenrand ligt `skew` naar rechts
        ports["bottom"] = (x - skew, y2)      # onderrand ligt `skew` naar links
    elif node_type == "trapezoid":
        inset = int(TRAPEZOID_INSET * s)
        ports["left"] = (x1 + inset / 2, y)   # schuine zijranden: midden op halve hoogte
        ports["right"] = (x2 - inset / 2, y)
    elif node_type == "flag":
        point = int(FLAG_POINT * s)
        ports["top"] = (x - point / 2, y1)    # boven- en onderrand eindigen bij de vlagpunt
        ports["bottom"] = (x - point / 2, y2)
    return ports
