# ==============================================================================
# MAGMAFLOW - USER INTERFACE COMPONENTS & DIALOGS
# ==============================================================================
import ctypes
import os
from pathlib import Path
import platform
import re
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional
import customtkinter as ctk
from PIL import Image
import textwrap

from blokvormen import draw_node_shape
from mermaid_parser import next_node_id, parse_mermaid_document
from shapes import create_round_rectangle, create_capsule  # noqa: F401
import theme

from i18n import (
    SUPPORTED_LANGUAGES,
    canonical_color_name,
    canonical_free_line_style,
    get_direction_options,
    get_language,
    get_language_display_name,
    set_language,
    t,
    translate_color_name,
    translate_free_line_style,
)

_CUSTOM_LANGUAGE_FONTS = {
    "tlh-piqd": ("Klingon pIqaD HaSta", "Klingon-pIqaD-HaSta.ttf"),
    "jv-java": ("Noto Sans Javanese", "noto-sans-javanese-javanese-400-normal.ttf"),
    "sjn": ("Tengwar Annatar", "tngan.ttf"),
}
_REGISTERED_FONT_FILES = set()


def _parse_mermaid_style_props(style_def):
    if not style_def:
        return {}
    if isinstance(style_def, dict):
        return {str(k).strip(): str(v).strip() for k, v in style_def.items()}
    if not isinstance(style_def, str):
        return {}

    props = {}
    for part in style_def.split(","):
        if ":" in part:
            key, val = part.split(":", 1)
            props[key.strip()] = val.strip()
    return props


def _mute_hex_50(hex_color: str, factor: float = 0.5, target: str = "#808080") -> str:
    """Mengt een hex-kleur 50% richting neutraal grijs voor een rustiger, fletser palet."""
    if not isinstance(hex_color, str) or not hex_color.startswith("#"):
        return hex_color
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return hex_color
    t = target.lstrip("#")
    r1, g1, b1 = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r2, g2, b2 = int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16)
    r = round(r1 + (r2 - r1) * factor)
    g = round(g1 + (g2 - g1) * factor)
    b = round(b1 + (b2 - b1) * factor)
    return f"#{r:02x}{g:02x}{b:02x}"


def _set_tile_fill(canvas_widget, shape_items, fill_color: str):
    canvas_widget._current_fill = fill_color
    for item_id in shape_items:
        try:
            if canvas_widget.type(item_id) != "text":
                canvas_widget.itemconfigure(item_id, fill=fill_color)
        except tk.TclError:
            pass


def _resolve_shape_palette_spec(
    app,
    mermaid_code: str,
    shape_type: str,
    theme_name: Optional[str] = None,
    tile_w: Optional[int] = None,
    tile_h: int = 76,
) -> dict:
    doc = parse_mermaid_document(mermaid_code) if mermaid_code else None
    active_theme = (
        theme_name
        or getattr(app, "current_theme_name", None)
        or "Standaard"
    )
    theme_cfg = theme.AVAILABLE_THEMES.get(
        active_theme, theme.AVAILABLE_THEMES.get("Standaard", {})
    )
    fallback_node = theme.NODE_COLORS.get(
        shape_type, {"fill": "#1e3a8a", "stroke": "#3b82f6"}
    )

    base_props = _parse_mermaid_style_props(theme_cfg.get(shape_type, ""))
    fill = base_props.get("fill", fallback_node["fill"])
    stroke = base_props.get("stroke", fallback_node["stroke"])
    text_col = base_props.get("color", "#ffffff")
    raw_sw = base_props.get("stroke-width", "1.5")

    class_defs = getattr(doc, "class_defs", {}) if doc else {}
    if shape_type in class_defs:
        cd_props = _parse_mermaid_style_props(class_defs[shape_type])
        fill = cd_props.get("fill", fill)
        stroke = cd_props.get("stroke", stroke)
        text_col = cd_props.get("color", text_col)
        if "stroke-width" in cd_props:
            raw_sw = cd_props["stroke-width"]

    raw_fill = fill
    # Maak alleen de vul- en randkleur van de blokvorm-knoppen 50% fletser
    fill = _mute_hex_50(fill, factor=0.75)
    stroke = _mute_hex_50(stroke, factor=0.5)

    sw_match = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(raw_sw))
    stroke_w = float(sw_match.group(1)) if sw_match else 1.5
    mini_line_width = max(1.0, min(2.5, stroke_w * 0.85))

    if tile_w is None:
        tile_w = 88

    label_font_size = 8 if tile_w >= 80 else 7

    # Vorm vrijwel over de gehele breedte van de knop (minus kleine binnenmarge)
    if shape_type == "circle":
        diam = min(tile_w - 8, tile_h - 8)
        shape_w = diam
        shape_h = diam
    elif shape_type in ("rhombus"):
        shape_w = tile_w - 6
        shape_h = tile_h - 10
    else:
        shape_w = tile_w - 26
        shape_h = tile_h - 42

    canvas_bg = None
    if doc and getattr(doc, "frontmatter", None):
        canvas_bg = doc.frontmatter.get("canvas_bg")
    if not canvas_bg:
        canvas_bg = theme_cfg.get("canvas_bg", "#111827")

    return {
        "fill": fill,
        "raw_fill": raw_fill,
        "stroke": stroke,
        "text_col": text_col,
        "line_width": mini_line_width,
        "tile_w": tile_w,
        "tile_h": tile_h,
        "shape_w": shape_w,
        "shape_h": shape_h,
        "label_font_size": label_font_size,
        "canvas_bg": canvas_bg,
    }


def _get_active_custom_font_family() -> Optional[str]:
    lang_code = get_language()
    font_info = _CUSTOM_LANGUAGE_FONTS.get(lang_code)
    if not font_info:
        return None
    register_custom_fonts(lang_code)
    return font_info[0]


def register_custom_fonts(lang_code: Optional[str] = None):
    if sys.platform != "win32":
        return
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    targets = (
        {lang_code: _CUSTOM_LANGUAGE_FONTS[lang_code]}
        if lang_code in _CUSTOM_LANGUAGE_FONTS
        else _CUSTOM_LANGUAGE_FONTS
    )
    FR_PRIVATE = 0x10
    for _, (_, filename) in targets.items():
        if filename in _REGISTERED_FONT_FILES:
            continue
        font_path = base_dir / "assets" / "fonts" / filename
        if font_path.exists():
            ctypes.windll.gdi32.AddFontResourceExW(str(font_path), FR_PRIVATE, 0)
            _REGISTERED_FONT_FILES.add(filename)


def get_ui_font(size: int = 11, weight: str = "normal", monospace: bool = False):
    custom_family = _get_active_custom_font_family()
    if custom_family:
        return (custom_family, size, weight)
    base = "Consolas" if monospace else "Arial"
    return (base, size, weight)


def apply_font_to_tree(root_widget):
    family = _get_active_custom_font_family() or "Arial"

    def _walk(widget):
        try:
            current_font = widget.cget("font")
            if isinstance(current_font, ctk.CTkFont):
                current_font.configure(family=family)
            elif isinstance(current_font, tuple) and len(current_font) >= 2:
                size = current_font[1]
                style = current_font[2] if len(current_font) > 2 else "normal"
                widget.configure(font=(family, size, style))
        except Exception:
            pass
        for child in widget.winfo_children():
            _walk(child)

    _walk(root_widget)


def resource_path(relative_path):
    """Bepaalt het juiste pad, zowel voor de ontwikkelomgeving als de gebouwde .exe"""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


def adjust_hex_color(hex_color, factor: float):
    """
    Maakt een hex-kleur (of (light, dark)-tuple) lichter (factor > 0, bijv. 0.2 voor +20%)
    of donkerder (factor < 0, bijv. -0.2 voor -20%).
    """
    if isinstance(hex_color, (tuple, list)):
        return tuple(adjust_hex_color(c, factor) for c in hex_color)

    hex_color = hex_color.lstrip("#")
    if len(hex_color) == 3:
        hex_color = "".join(c * 2 for c in hex_color)

    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)

    if factor < 0:
        scale = max(0.0, 1.0 + factor)
        r = int(r * scale)
        g = int(g * scale)
        b = int(b * scale)
    else:
        scale = min(1.0, factor)
        r = int(r + (255 - r) * scale)
        g = int(g + (255 - g) * scale)
        b = int(b + (255 - b) * scale)

    return f"#{r:02X}{g:02X}{b:02X}"


# ==============================================================================
# CENTRALE KLEURINSTELLINGEN VOOR KNOPPEN, MENU'S & FONTS
# ==============================================================================
# Tuple: (Light mode kleur, Dark mode kleur)
BASE_BLUE = ("#e4daca", "#1F6AA5")

BLUE_HOVER = adjust_hex_color(BASE_BLUE, -0.18)
BLUE_LIGHT = adjust_hex_color(BASE_BLUE, 0.20)
BLUE_LIGHT_HOVER = adjust_hex_color(BLUE_LIGHT, -0.15)
BLUE_DARK = adjust_hex_color(BASE_BLUE, -0.45)
BLUE_DARK_HOVER = adjust_hex_color(BASE_BLUE, -0.32)

# Font- en menu-kleuren: (Light mode, Dark mode)
TEXT_PRIMARY = ("#0F172A", "#F8FAFC")     # Standaard tekst in menu's, switches en labels
TEXT_MUTED = ("#64748B", "#94A3B8")       # Subtiele kopjes (zoals "Bestanden")
TEXT_ON_BLUE = ("#444444", "#FFFFFF")     # Tekst op blauwe knoppen & geselecteerde items
DROPDOWN_TEXT = ("#0F172A", "#F8FAFC")    # Tekst in de uitklaplijst van CTkOptionMenu
MENU_BG = ("#F8FAFC", "#1F2937")          # Achtergrond van rechtermuisknop-menu's (tk.Menu)
FILE_BORDER = ("222222", "#1F6AA5")

# Randinstellingen voor knoppen: (Light mode, Dark mode)
BTN_BORDER_WIDTH = 1
BTN_BORDER_COLOR = ("#0F172A", "#1F6AA5")


def apply_global_button_borders():
    border_col = list(BTN_BORDER_COLOR) if isinstance(BTN_BORDER_COLOR, tuple) else BTN_BORDER_COLOR
    ctk.ThemeManager.theme["CTkButton"]["border_width"] = BTN_BORDER_WIDTH
    ctk.ThemeManager.theme["CTkButton"]["border_color"] = border_col


apply_global_button_borders()


def _to_theme_list(color):
    if isinstance(color, (tuple, list)):
        return list(color)
    return [color, color]


ctk.ThemeManager.theme["CTkOptionMenu"]["text_color"] = _to_theme_list(TEXT_ON_BLUE)
ctk.ThemeManager.theme["DropdownMenu"]["text_color"] = _to_theme_list(DROPDOWN_TEXT)


def get_theme_color(color, mode=None) -> str:
    """Geeft de juiste enkele hex-kleur terug voor standaard tkinter-widgets zoals tk.Menu."""
    if isinstance(color, (tuple, list)):
        active_mode = mode or ctk.get_appearance_mode()
        return color[0] if active_mode == "Light" else color[1]
    return color


def apply_global_dropdown_colors():
    option_text = list(TEXT_ON_BLUE) if isinstance(TEXT_ON_BLUE, (tuple, list)) else [TEXT_ON_BLUE, TEXT_ON_BLUE]
    combo_text = list(TEXT_PRIMARY) if isinstance(TEXT_PRIMARY, (tuple, list)) else [TEXT_PRIMARY, TEXT_PRIMARY]
    drop_text = list(DROPDOWN_TEXT) if isinstance(DROPDOWN_TEXT, (tuple, list)) else [DROPDOWN_TEXT, DROPDOWN_TEXT]

    ctk.ThemeManager.theme["CTkOptionMenu"]["text_color"] = option_text
    ctk.ThemeManager.theme["CTkComboBox"]["text_color"] = combo_text
    ctk.ThemeManager.theme["DropdownMenu"]["text_color"] = drop_text


# ==============================================================================
# CENTRALE DEFINITIE VAN BLOKVORMEN (Dynamisch vertaald via i18n)
# ==============================================================================
def get_block_type_options() -> dict:
    """Retourneert de dictionary van weergavenaam -> interne vormcode in de actieve taal."""
    return {
        f"▭  {t('shape.rect', default='Rechthoek (Standaard)')}": "rect",
        f"◇  {t('shape.rhombus', default='Ruit (Beslissing / Vraag)')}": "rhombus",
        f"⧴  {t('shape.round', default='Afgeronde rechthoek')}": "round",
        f"⬭  {t('shape.stadium', default='Stadium (Pilvorm)')}": "stadium",
        f"▥  {t('shape.subroutine', default='Subroutine (Dubbele rand)')}": "subroutine",
        f"⛁  {t('shape.database', default='Database (Cilinder)')}": "database",
        f"⬡  {t('shape.hexagon', default='Zeshoek (Hexagon)')}": "hexagon",
        f"▱  {t('shape.parallelogram', default='Parallellogram (In-/Uitvoer)')}": "parallelogram",
        f"⏢  {t('shape.trapezoid', default='Trapezium')}": "trapezoid",
        f"◯  {t('shape.circle', default='Cirkel')}": "circle",
        f"▶  {t('shape.flag', default='Vlag (Asymmetrisch)')}": "flag",
        f"🖼  {t('shape.image', default='Afbeelding')}": "image",
    }


def normalize_direction_label(direction_value: str) -> str:
    """Zet een opgeslagen richtingstring (ongeacht taal) om naar het label in de actieve taal."""
    if not direction_value:
        return t("direction.td")
    upper = direction_value.upper()
    if "LR" in upper:
        return t("direction.lr")
    if "BT" in upper:
        return t("direction.bt")
    if "RL" in upper:
        return t("direction.rl")
    return t("direction.td")


def get_free_style_options() -> list:
    return [
        t("free_style.dashed"),
        t("free_style.solid"),
        t("free_style.dotted"),
    ]


def get_edge_color_options() -> list:
    return [
        t("color.default"),
        t("color.gray"),
        t("color.blue"),
        t("color.green"),
        t("color.orange"),
        t("color.red"),
    ]


# ==============================================================================
# 1A. TOOLTIP HELPERS
# ==============================================================================
class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip_window = None
        self.widget.bind("<Enter>", self.show_tip)
        self.widget.bind("<Leave>", self.hide_tip)

    def show_tip(self, event=None):
        if self.tip_window or not self.text:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5

        self.tip_window = tk.Toplevel(self.widget)
        self.tip_window.wm_overrideredirect(True)
        self.tip_window.wm_geometry(f"+{x}+{y}")

        label = tk.Label(
            self.tip_window,
            text=self.text,
            justify=tk.LEFT,
            background="#1e293b",
            foreground="#ffffff",
            relief="solid",
            borderwidth=1,
            font=("Arial", 10),
            padx=5,
            pady=3,
        )
        label.pack(ipadx=1)

    def hide_tip(self, event=None):
        if self.tip_window:
            self.tip_window.destroy()
            self.tip_window = None


# ==============================================================================
# 2. DIALOOGVENSTERS
# ==============================================================================
class AddEdgeSubDialog(ctk.CTkToplevel):
    def __init__(self, parent, current_node_id, available_nodes, node_levels=None):
        super().__init__(parent)
        self.title(
            t(
                "dialog.add_edge.title",
                default="Verbinding toevoegen vanaf [{node_id}]",
                node_id=current_node_id,
            )
        )
        self.geometry("380x370")
        self.resizable(False, False)
        self.result = None
        self.current_node_id = current_node_id
        self.node_levels = node_levels or {}

        title_txt = t(
            "dialog.add_edge.title",
            default="Verbinding toevoegen vanaf [{node_id}]",
            node_id=current_node_id,
        )
        target_txt = t("dialog.add_edge.target", default="Doelblok")
        self.lbl_title = ctk.CTkLabel(
            self,
            text=f"{title_txt} → {target_txt}",
            font=("Arial", 12, "bold"),
        )
        self.lbl_title.pack(pady=(15, 5), padx=15, anchor="w")

        valid_targets = [
            f"{nid}: {lbl}" for nid, lbl in available_nodes.items() if nid != current_node_id
        ]
        self._no_targets_label = t(
            "dialog.add_edge.no_targets", default="Geen andere blokken beschikbaar"
        )
        if not valid_targets:
            valid_targets = [self._no_targets_label]

        self.combo_target = ctk.CTkOptionMenu(
            self,
            values=valid_targets,
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            command=self.on_target_change,
        )
        self.combo_target.pack(fill="x", padx=15, pady=(0, 10))

        self.lbl_edge_style = ctk.CTkLabel(
            self,
            text=t("dialog.add_edge.type", default="Type verbinding:"),
            font=("Arial", 11),
        )
        self.lbl_edge_style.pack(padx=15, anchor="w")

        self.edge_type_options = {
            t("dialog.add_edge.opt_std_arrow", default="Standaard pijl (-->)"): "-->",
            t("dialog.add_edge.opt_invis_line", default="Onzichtbare lijn (~~~)"): "~~~",
            t("dialog.add_edge.opt_dash_arrow", default="Vrije stippelpijl (-.-> %%*)"): "-.->",
            t("dialog.add_edge.opt_std_line", default="Standaard lijn (---)"): "---",
            t("dialog.add_edge.opt_free_arrow", default="Vrije pijl (--> %%*)"): "-->",
            t("dialog.add_edge.opt_free_line", default="Vrije lijn (--- %%*)"): "---",
        }
        default_edge_label = t("dialog.add_edge.opt_free_arrow", default="Vrije pijl (--> %%*)")

        self.combo_edge_type = ctk.CTkOptionMenu(
            self,
            values=list(self.edge_type_options.keys()),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
        )
        self.combo_edge_type.pack(fill="x", padx=15, pady=(0, 10))
        self.combo_edge_type.set(default_edge_label)

        self.lbl_arrow = ctk.CTkLabel(
            self,
            text=t("dialog.add_edge.label", default="Label op lijn (optioneel):"),
            font=("Arial", 11),
        )
        self.lbl_arrow.pack(padx=15, anchor="w")

        self.txt_arrow = ctk.CTkEntry(
            self,
            font=("Arial", 12),
            placeholder_text=t("dialog.add_edge.label_ph", default="Bijv. JA, NEE of tekst..."),
        )
        self.txt_arrow.pack(fill="x", padx=15, pady=(0, 15))

        self.btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=15, pady=5)

        self.btn_cancel = ctk.CTkButton(
            self.btn_frame,
            text=t("dialog.cancel", default="Annuleren"),
            fg_color="transparent",
            border_width=1,
            command=self.destroy,
        )
        self.btn_cancel.pack(side="right", padx=(5, 0))

        self.btn_ok = ctk.CTkButton(
            self.btn_frame,
            text=f"+ {t('dialog.add', default='Toevoegen')}",
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            command=self.on_ok,
        )
        self.btn_ok.pack(side="right")

        apply_font_to_tree(self)
        self.transient(parent)
        self.grab_set()
        self.wait_window()

    def on_target_change(self, target_opt):
        pass

    def on_ok(self):
        target_selection = self.combo_target.get()
        if not target_selection or target_selection == self._no_targets_label:
            messagebox.showwarning(
                t("dialog.warning"),
                t("dialog.add_edge.invalid_target", default="Selecteer eerst een geldig doelblok."),
            )
            return

        dst_id = target_selection.split(":")[0].strip()
        edge_type_name = self.combo_edge_type.get()
        edge_type = self.edge_type_options.get(edge_type_name, "-->")

        extra_comment = "%%*" if "%%*" in edge_type_name else ""
        label = self.txt_arrow.get().strip()

        self.result = (dst_id, label, edge_type, "Standaard", extra_comment)

        self.grab_release()
        self.after(50, self.destroy_dialog)

    def destroy_dialog(self):
        self.destroy()


class DropConnectChoiceDialog(ctk.CTkToplevel):
    """Keuzedialoog wanneer een gesleepte vorm wordt losgelaten op een blok dat al uitgaande pijlen heeft."""

    def __init__(self, parent, target_node_id: str, target_label: str = ""):
        super().__init__(parent)
        self.title(t("dialog.drop_choice.title", default="Verbinding kiezen"))
        self.resizable(False, False)
        self.choice = None  # "insert" | "fork" | None

        try:
            x = self.winfo_pointerx() + 12
            y = self.winfo_pointery() + 12
            self.geometry(f"380x195+{x}+{y}")
        except Exception:
            self.geometry("380x195")

        display_target = f"{target_node_id}: {target_label}" if target_label else target_node_id
        lbl_info = ctk.CTkLabel(
            self,
            text=t(
                "dialog.drop_choice.msg",
                default="Blok [{target}] heeft al een uitgaande verbinding.\nHoe wil je het nieuwe blok koppelen?",
                target=display_target,
            ),
            font=("Arial", 12),
            wraplength=340,
            justify="left",
        )
        lbl_info.pack(padx=18, pady=(16, 14), anchor="w")

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=18, pady=(0, 8))

        btn_insert = ctk.CTkButton(
            btn_frame,
            text=t("dialog.drop_choice.insert", default="⇕ Tussenvoegen"),
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            font=("Arial", 12, "bold"),
            command=self._choose_insert,
        )
        btn_insert.pack(side="left", expand=True, fill="x", padx=(0, 6))

        btn_fork = ctk.CTkButton(
            btn_frame,
            text=t("dialog.drop_choice.fork", default="⑂ Vorken (nieuwe tak)"),
            fg_color=BLUE_DARK,
            hover_color=BLUE_DARK_HOVER,
            font=("Arial", 12, "bold"),
            command=self._choose_fork,
        )
        btn_fork.pack(side="left", expand=True, fill="x", padx=(6, 0))

        btn_cancel = ctk.CTkButton(
            self,
            text=t("dialog.cancel", default="Annuleren"),
            fg_color="transparent",
            border_width=1,
            height=26,
            command=self._on_cancel,
        )
        btn_cancel.pack(padx=18, pady=(4, 12), anchor="e")

        apply_font_to_tree(self)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.transient(parent)
        self.grab_set()
        self.wait_window()

    def _choose_insert(self):
        self.choice = "insert"
        self.destroy()

    def _choose_fork(self):
        self.choice = "fork"
        self.destroy()

    def _on_cancel(self):
        self.choice = None
        self.destroy()


class CustomEditDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent,
        title,
        prompt,
        current_node_id,
        initial_text="",
        related_edges=None,
        all_nodes=None,
        is_root=False,
        initial_vars=None,
        note_keys=None,
        initial_node_type="rect",
    ):
        apply_global_dropdown_colors()
        super().__init__(parent)
        self.title(title or t("dialog.edit_node.title", node_id=current_node_id))
        self.parent_app = parent
        self.geometry("740x740")
        self.resizable(False, False)
        self.result = None
        self.action = "save"
        self.current_node_id = current_node_id
        self.all_nodes = all_nodes or {}
        self.modified_edges = related_edges.copy() if related_edges else []
        self.deleted_edges = []
        self.new_edges = []
        self.is_root = is_root
        self.node_vars = initial_vars.copy() if initial_vars else {}
        self.note_keys = note_keys or []
        self.collected_vars = {}
        self.selected_node_type = initial_node_type

        self.color_choices = get_edge_color_options()

        self.btn_frame = ctk.CTkFrame(self, height=60)
        self.btn_frame.pack(side="bottom", fill="x", padx=0, pady=0)

        self.btn_ok = ctk.CTkButton(
            self.btn_frame,
            text=t("dialog.save_all", default="Alles opslaan"),
            fg_color="#22c55e",
            hover_color="#16a34a",
            font=("Arial", 12, "bold"),
            width=150,
            command=self.on_ok,
        )
        self.btn_ok.pack(side="right", padx=15, pady=12)

        self.btn_cancel = ctk.CTkButton(
            self.btn_frame,
            text=t("dialog.cancel", default="Annuleren"),
            fg_color="transparent",
            border_width=1,
            width=90,
            text_color=TEXT_ON_BLUE,
            command=self.on_cancel,
        )
        self.btn_cancel.pack(side="right", padx=(5, 0), pady=12)

        self.btn_delete = ctk.CTkButton(
            self.btn_frame,
            text=t("dialog.edit_node.delete", default="🗑 Blok verwijderen"),
            fg_color="#991b1b",
            hover_color="#7f1d1d",
            width=130,
            command=self.on_delete,
        )
        self.btn_delete.pack(side="left", padx=15, pady=12)

        if self.is_root:
            self.btn_delete.configure(state="disabled", fg_color="#374151")

        self.content_container = ctk.CTkFrame(self, fg_color="transparent")
        self.content_container.pack(fill="both", expand=True, padx=15, pady=10)

        self.lbl_type = ctk.CTkLabel(
            self.content_container,
            text=t("dialog.edit_node.shape", default="Blokvorm:"),
            font=("Arial", 12, "bold"),
        )
        self.lbl_type.pack(pady=(5, 2), anchor="w")

        self.type_options = get_block_type_options()
        self.combo_type = ctk.CTkOptionMenu(
            self.content_container,
            values=list(self.type_options.keys()),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            command=self.on_type_select_change,
        )
        self.combo_type.pack(fill="x", pady=(0, 6))

        inverse_type_options = {v: k for k, v in self.type_options.items()}
        if initial_node_type in inverse_type_options:
            self.combo_type.set(inverse_type_options[initial_node_type])

        self.lbl_prompt = ctk.CTkLabel(
            self.content_container,
            text=prompt or t("dialog.edit_node.text", default="Tekst in blok:"),
            font=("Arial", 12, "bold"),
        )
        self.lbl_prompt.pack(pady=(5, 2), anchor="w")

        self.textbox = ctk.CTkTextbox(self.content_container, height=55, font=("Arial", 12))
        self.textbox.pack(fill="x", pady=2)
        self.textbox.insert("1.0", initial_text)

        self.vars_header_frame = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.vars_header_frame.pack(fill="x", pady=(8, 2))

        self.lbl_node_vars = ctk.CTkLabel(
            self.vars_header_frame,
            text=t("dialog.edit_node.vars", default="Blok-variabelen:"),
            font=("Arial", 12, "bold"),
        )
        self.lbl_node_vars.pack(side="left")

        self.btn_add_var = ctk.CTkButton(
            self.vars_header_frame,
            text=t("dialog.edit_node.add_var", default="+ Variabele"),
            width=150,
            height=26,
            font=("Arial", 11),
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.add_var_row,
        )
        self.btn_add_var.pack(side="right")

        self.vars_frame = ctk.CTkScrollableFrame(self.content_container, height=75)
        self.vars_frame.pack(fill="x", pady=2)

        self.var_entries = []
        self._populate_node_vars()

        self.edges_header_frame = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.edges_header_frame.pack(fill="x", pady=(8, 2))

        self.lbl_edges = ctk.CTkLabel(
            self.edges_header_frame,
            text=t("dialog.edit_node.edges", default="Verbindingen:"),
            font=("Arial", 12, "bold"),
        )
        self.lbl_edges.pack(side="left")

        self.btn_add_edge = ctk.CTkButton(
            self.edges_header_frame,
            text=t("dialog.edit_node.add_edge", default="+ Verbinding"),
            width=150,
            height=26,
            font=("Arial", 11),
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.prompt_add_edge,
        )
        self.btn_add_edge.pack(side="right")

        self.edges_frame = ctk.CTkScrollableFrame(self.content_container, height=90)
        self.edges_frame.pack(fill="x", pady=2)

        self.edge_entries = []
        self._populate_edges()

        apply_font_to_tree(self)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.transient(parent)
        self.grab_set()
        self.wait_window()

    def on_type_select_change(self, choice):
        selected_type = self.type_options.get(choice, "rect")
        has_outgoing = any(e[0] == self.current_node_id for e in self.modified_edges)

        if selected_type == "rhombus" and not has_outgoing:
            existing_ids = set(self.all_nodes.keys())

            ja_id = next_node_id(existing_ids)
            existing_ids.add(ja_id)
            nee_id = next_node_id(existing_ids)

            yes_lbl = t("edge.default.yes")
            no_lbl = t("edge.default.no")

            ja_edge = (self.current_node_id, yes_lbl, ja_id, False, "-->", "", "Standaard")
            nee_edge = (self.current_node_id, no_lbl, nee_id, False, "-->", "", "Standaard")

            self.modified_edges.append(ja_edge)
            self.modified_edges.append(nee_edge)
            self.new_edges.append(ja_edge)
            self.new_edges.append(nee_edge)

            self._populate_edges()

    def _populate_node_vars(self):
        for widget in self.vars_frame.winfo_children():
            widget.destroy()
        self.var_entries.clear()

        for idx, (k, v) in enumerate(self.node_vars.items()):
            self._create_var_row(idx, k, v)
        apply_font_to_tree(self)

    def _create_var_row(self, row_idx, key="", val=""):
        display_choices = [k[3:] if k.startswith("MV_") else k for k in self.note_keys]
        self._no_vars_label = t("dialog.edit_node.no_vars", default="Geen notitie-variabelen")
        choices = display_choices if display_choices else [self._no_vars_label]

        display_key = key[3:] if key.startswith("MV_") else key

        k_combo = ctk.CTkOptionMenu(
            self.vars_frame,
            values=choices,
            width=170,
            font=("Arial", 11),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
        )
        if display_key in choices:
            k_combo.set(display_key)
        elif choices:
            k_combo.set(choices[0])
        k_combo.grid(row=row_idx, column=0, padx=5, pady=3, sticky="w")

        v_entry = ctk.CTkEntry(
            self.vars_frame,
            width=220,
            font=("Arial", 11),
            placeholder_text=t("dialog.note_vars.val_placeholder"),
        )
        if val:
            v_entry.insert(0, val)
        v_entry.grid(row=row_idx, column=1, padx=5, pady=3, sticky="ew")

        del_btn = ctk.CTkButton(
            self.vars_frame,
            text="✖",
            width=26,
            height=26,
            fg_color="#7f1d1d",
            hover_color="#991b1b",
            command=lambda r_idx=row_idx: self.remove_var_row_by_index(r_idx),
        )
        del_btn.grid(row=row_idx, column=2, padx=5, pady=3, sticky="e")

        self.var_entries.append((row_idx, k_combo, v_entry))

    def add_var_row(self, key="", val=""):
        next_idx = len(self.var_entries)
        self._create_var_row(next_idx, key, val)

    def remove_var_row_by_index(self, row_idx):
        current_data = []
        for _, k_combo, v_entry in self.var_entries:
            current_data.append((k_combo.get(), v_entry.get()))

        if 0 <= row_idx < len(current_data):
            current_data.pop(row_idx)

        for widget in self.vars_frame.winfo_children():
            widget.destroy()
        self.var_entries.clear()

        for idx, (k, v) in enumerate(current_data):
            self._create_var_row(idx, k, v)

    def prompt_add_edge(self):
        node_ids = list(self.all_nodes.keys())

        node_levels = getattr(self.parent_app, "node_levels", {})
        if not node_levels:
            node_levels = {nid: i for i, nid in enumerate(node_ids)}

        sub_dialog = AddEdgeSubDialog(
            self, self.current_node_id, self.all_nodes, node_levels=node_levels
        )
        if sub_dialog.result:
            dst_id, label, edge_type, color, extra_comment = sub_dialog.result
            is_free = edge_type in ["-.->", "---"] or bool(re.search(r"%%\s*\*", extra_comment))
            new_edge = (
                self.current_node_id,
                label,
                dst_id,
                is_free,
                edge_type,
                extra_comment,
                color,
            )
            self.modified_edges.append(new_edge)
            self.new_edges.append(new_edge)
            self._populate_edges()

    def _populate_edges(self):
        for widget in self.edges_frame.winfo_children():
            widget.destroy()

        self.edge_entries.clear()

        if not self.modified_edges:
            lbl_none = ctk.CTkLabel(
                self.edges_frame,
                text=t("dialog.edit_node.no_edges", default="Geen verbindingen gekoppeld aan dit blok."),
                font=("Arial", 11, "italic"),
            )
            lbl_none.grid(row=0, column=0, columnspan=7, pady=10, padx=5)
            return

        txt_visible = t("dialog.edit_edge.visible", default="Zichtbaar")
        txt_invisible = t("dialog.edit_edge.invisible", default="Onzichtbaar")
        txt_loop = t("dialog.edit_edge.loop", default="Loop / Terugkoppeling")

        for idx, edge_tuple in enumerate(self.modified_edges):
            src = edge_tuple[0]
            label = edge_tuple[1]
            dst = edge_tuple[2]
            is_free_val = edge_tuple[3] if len(edge_tuple) > 3 else False
            arrow_type = edge_tuple[4] if len(edge_tuple) > 4 else "-->"
            if len(edge_tuple) >= 9:
                extra_comments = str(edge_tuple[8] or "")
            elif len(edge_tuple) > 5 and isinstance(edge_tuple[5], str):
                extra_comments = edge_tuple[5]
            else:
                extra_comments = ""
            edge_color = edge_tuple[6] if len(edge_tuple) > 6 else "Standaard"

            is_free = is_free_val or bool(re.search(r"%%\s*\*", extra_comments))
            is_loop = bool(re.search(r"\bloop\b", extra_comments, re.IGNORECASE))

            if is_free:
                badge_text = t("dialog.edit_edge.badge_free", default="[VRIJ]")
                badge_color = "#854d0e"
                chk_var = None
            else:
                badge_text = "[STD]"
                badge_color = BLUE_DARK

                is_currently_invisible = arrow_type == "~~~"
                chk_var = tk.IntVar(value=1 if is_currently_invisible else 0)
                initial_text = txt_invisible if is_currently_invisible else txt_visible

            lbl_type = ctk.CTkLabel(
                self.edges_frame,
                text=badge_text,
                font=("Arial", 12, "bold"),
                text_color="#cbd5e1",
                fg_color=badge_color,
                corner_radius=4,
                width=50,
                height=22,
            )
            lbl_type.grid(row=idx, column=0, padx=(4, 2), pady=3, sticky="w")

            arrow_choices = ["-->", "-.->", "==>", "---"]

            conn_frame = ctk.CTkFrame(self.edges_frame, fg_color="transparent")
            conn_frame.grid(row=idx, column=1, padx=2, pady=3, sticky="w")

            lbl_src = ctk.CTkLabel(
                conn_frame, text=src, font=("Arial", 12, "bold"), anchor="w"
            )
            lbl_src.pack(side="left", padx=(0, 4))

            combo_arrow = ctk.CTkOptionMenu(
                conn_frame,
                values=arrow_choices,
                width=40,
                height=24,
                font=("Arial", 14, "bold"),
                fg_color=MENU_BG,
                button_color=MENU_BG,
                button_hover_color=BLUE_HOVER,
                dropdown_hover_color=BLUE_HOVER,
                text_color=TEXT_ON_BLUE,
                anchor="center",
                state="disabled" if (not is_free and arrow_type == "~~~") else "normal",
            )
            combo_arrow.set(arrow_type if arrow_type in arrow_choices else "-->")
            combo_arrow.pack(side="left", padx=2)

            def _hide_arrow_btn(widget=combo_arrow):
                widget._canvas.delete("dropdown_arrow")
                widget._text_label.grid_configure(padx=6)

            _orig_draw = combo_arrow._draw

            def _custom_draw(no_color_updates=False, orig=_orig_draw, hide=_hide_arrow_btn):
                orig(no_color_updates)
                hide()

            combo_arrow._draw = _custom_draw
            _hide_arrow_btn()

            lbl_dst = ctk.CTkLabel(
                conn_frame, text=dst, font=("Arial", 11, "bold"), anchor="w"
            )
            lbl_dst.pack(side="left", padx=(4, 0))

            loop_var = tk.IntVar(value=1 if is_loop else 0)
            chk_loop = ctk.CTkCheckBox(
                self.edges_frame,
                text=txt_loop,
                variable=loop_var,
                font=("Arial", 12),
                width=145,
                fg_color=BASE_BLUE,
                hover_color=BLUE_HOVER,
                border_color=TEXT_ON_BLUE,
                checkmark_color=TEXT_ON_BLUE,
                text_color=TEXT_PRIMARY,
                text_color_disabled=TEXT_MUTED,
                state="disabled" if arrow_type == "~~~" else "normal",
            )
            chk_loop.grid(row=idx, column=2, padx=4, pady=3, sticky="w")

            if is_free:
                placeholder = ctk.CTkFrame(
                    self.edges_frame, fg_color="transparent", width=115, height=20
                )
                placeholder.grid(row=idx, column=3, padx=2, pady=3, sticky="w")
                placeholder.grid_propagate(False)
            else:
                def make_toggle_cmd(var, cb_widget, arrow_widget, loop_widget):
                    def toggle():
                        if var.get() == 1:
                            cb_widget.configure(text=txt_invisible)
                            arrow_widget.configure(state="disabled")
                            loop_widget.configure(state="disabled")
                        else:
                            cb_widget.configure(text=txt_visible)
                            arrow_widget.configure(state="normal")
                            loop_widget.configure(state="normal")

                    return toggle

                chk_invisible = ctk.CTkCheckBox(
                    self.edges_frame,
                    text=initial_text,
                    variable=chk_var,
                    font=("Arial", 12),
                    width=115,
                    fg_color=BASE_BLUE,
                    hover_color=BLUE_HOVER,
                    border_color=TEXT_ON_BLUE,
                    checkmark_color=TEXT_ON_BLUE,
                    text_color=TEXT_PRIMARY,
                )
                chk_invisible.configure(
                    command=make_toggle_cmd(chk_var, chk_invisible, combo_arrow, chk_loop)
                )
                chk_invisible.grid(row=idx, column=3, padx=2, pady=3, sticky="w")

            combo_color = ctk.CTkOptionMenu(
                self.edges_frame,
                values=self.color_choices,
                width=95,
                font=("Arial", 12),
                fg_color=BASE_BLUE,
                button_color=BLUE_HOVER,
                button_hover_color=BLUE_DARK,
                dropdown_hover_color=BLUE_HOVER,
            )
            combo_color.set(translate_color_name(edge_color))
            combo_color.grid(row=idx, column=4, padx=4, pady=3, sticky="w")

            lbl_frame = ctk.CTkFrame(self.edges_frame, fg_color="transparent")
            lbl_frame.grid(row=idx, column=5, padx=2, pady=3, sticky="w")

            lbl_lbl = ctk.CTkLabel(
                lbl_frame,
                text=t("dialog.edit_edge.lbl", default="Label:"),
                font=("Arial", 12),
            )
            lbl_lbl.pack(side="left", padx=(0, 2))

            txt_lbl = ctk.CTkEntry(
                lbl_frame,
                width=65,
                font=("Arial", 12),
                placeholder_text=t("dialog.edit_edge.lbl_ph", default="Tekst..."),
            )
            txt_lbl.pack(side="left")
            if label:
                txt_lbl.insert(0, label)

            btn_del_edge = ctk.CTkButton(
                self.edges_frame,
                text="✖",
                width=26,
                height=26,
                fg_color="#7f1d1d",
                hover_color="#991b1b",
                command=lambda i=idx: self.remove_edge(i),
            )
            btn_del_edge.grid(row=idx, column=6, padx=(5, 4), pady=3, sticky="e")

            self.edge_entries.append(
                (
                    src,
                    txt_lbl,
                    dst,
                    "free" if is_free else "standard",
                    combo_arrow,
                    chk_var,
                    loop_var,
                    combo_color,
                    extra_comments,
                    is_free_val,
                )
            )
        apply_font_to_tree(self)

    def remove_edge(self, index):
        removed = self.modified_edges.pop(index)
        if removed in self.new_edges:
            self.new_edges.remove(removed)
        else:
            self.deleted_edges.append(removed)
        self._populate_edges()

    def on_ok(self):
        self.result = self.textbox.get("1.0", "end-1c").strip()
        self.action = "save"

        selected_type_name = self.combo_type.get()
        self.selected_node_type = self.type_options.get(selected_type_name, "rect")

        self.collected_vars = {}
        for _, k_combo, v_entry in self.var_entries:
            key = k_combo.get().strip()
            val = v_entry.get().strip()
            if key and key != getattr(self, "_no_vars_label", ""):
                if not key.startswith("MV_"):
                    key = f"MV_{key}"
                self.collected_vars[key] = val

        self.saved_edge_entries = []
        for item in self.edge_entries:
            (
                src,
                txt_entry,
                dst,
                mode,
                combo_arrow,
                chk_var,
                loop_var,
                combo_color,
                extra_comments,
                is_free_val,
            ) = item
            lbl_val = txt_entry.get().strip()
            color_val = canonical_color_name(combo_color.get())

            if mode == "standard" and chk_var and chk_var.get() == 1:
                arrow_type = "~~~"
            else:
                arrow_type = combo_arrow.get()

            is_free = bool(is_free_val or re.search(r"%%\s*\*", str(extra_comments)))
            is_loop = bool(loop_var and loop_var.get() == 1 and arrow_type != "~~~")

            clean_comments = re.sub(
                r"%%\s*loop\b", "", str(extra_comments or ""), flags=re.IGNORECASE
            )
            clean_comments = re.sub(r"\bloop\b", "", clean_comments, flags=re.IGNORECASE).strip()
            if is_loop:
                clean_comments = f"{clean_comments} %% loop".strip()

            self.saved_edge_entries.append(
                (src, lbl_val, dst, is_free, arrow_type, clean_comments, color_val)
            )

        self.modified_edges = self.saved_edge_entries.copy()
        self.destroy()

    def on_delete(self):
        self.action = "delete"
        self.destroy()

    def on_cancel(self, event=None):
        self.action = None
        self.result = None
        self.destroy()

    def destroy_dialog(self):
        self.destroy()


class AddNodeDialog(ctk.CTkToplevel):
    EDGE_TYPES = ["-->", "==>", "-.->", "---", "~~~"]

    def __init__(self, parent, available_nodes, node_types=None, target_node_id=None):
        apply_global_dropdown_colors()
        super().__init__(parent)
        self.title(t("dialog.add_node.title", default="Nieuw blok toevoegen"))
        self.geometry("480x680")
        self.transient(parent)
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()

        self.type_options = get_block_type_options()
        self.result = None
        self.selected_image_path = ""

        ctk.CTkLabel(
            self,
            text=t("dialog.add_node.title", default="Nieuw blok toevoegen"),
            font=("Arial", 14, "bold"),
        ).pack(pady=10)

        form = ctk.CTkFrame(self)
        form.pack(fill="both", expand=True, padx=15, pady=5)

        self.lbl_label = ctk.CTkLabel(
            form, text=t("dialog.add_node.text", default="Tekst in blok:"), anchor="w"
        )
        self.lbl_label.pack(fill="x", padx=10, pady=(10, 2))

        self.input_frame = ctk.CTkFrame(form, fg_color="transparent")
        self.input_frame.pack(fill="x", padx=10, pady=(0, 10))
        self.txt_label = ctk.CTkEntry(
            self.input_frame,
            placeholder_text=t("dialog.add_node.text_ph", default="Voer tekst voor het blok in..."),
            width=400,
        )
        self.txt_label.pack(side="left", fill="x", expand=True)
        self.btn_browse = ctk.CTkButton(
            self.input_frame,
            text=t("dialog.add_node.browse", default="Bladeren..."),
            width=80,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            command=self.browse_image,
        )
        self.btn_browse.pack_forget()

        self.txt_caption = ctk.CTkEntry(
            form,
            placeholder_text=t(
                "dialog.add_node.caption", default="Optioneel bijschrift onder afbeelding..."
            ),
        )

        ctk.CTkLabel(
            form, text=t("dialog.add_node.shape", default="Blokvorm:"), anchor="w"
        ).pack(fill="x", padx=10, pady=(5, 2))
        self.combo_type = ctk.CTkOptionMenu(
            form,
            values=list(self.type_options.keys()),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            command=self.on_type_change,
        )
        self.combo_type.set(list(self.type_options.keys())[0])
        self.combo_type.pack(fill="x", padx=10, pady=(0, 10))

        ctk.CTkLabel(
            form,
            text=t("dialog.add_node.parent", default="Verbinden vanaf bestaand blok:"),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(5, 2))
        self._no_parent_label = t("dialog.add_node.no_parent", default="(Geen - los blok)")
        parent_options = [self._no_parent_label] + [
            f"{nid}: {lbl}" for nid, lbl in available_nodes.items()
        ]
        default_parent = parent_options[0]
        if target_node_id:
            for option in parent_options:
                if option.startswith(target_node_id + ":") or option == target_node_id:
                    default_parent = option
                    break
        elif available_nodes:
            last_nid = list(available_nodes.keys())[-1]
            last_option = f"{last_nid}: {available_nodes[last_nid]}"
            if last_option in parent_options:
                default_parent = last_option
        self.parent_var = ctk.StringVar(value=default_parent)
        ctk.CTkOptionMenu(
            form,
            values=parent_options,
            variable=self.parent_var,
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
        ).pack(fill="x", padx=10, pady=(0, 5))

        self.split_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            form,
            text=t("dialog.add_node.split", default="Splitsen / nieuwe vertakking"),
            variable=self.split_var,
            font=("Arial", 11),
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
        ).pack(anchor="w", padx=10, pady=(0, 10))

        ctk.CTkLabel(
            form, text=t("dialog.add_node.arrow", default="Pijltype:"), anchor="w"
        ).pack(fill="x", padx=10, pady=(5, 2))
        self.edge_type_var = ctk.StringVar(value="-->")
        edge_menu = ctk.CTkOptionMenu(
            form,
            values=self.EDGE_TYPES,
            variable=self.edge_type_var,
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
        )
        edge_menu.pack(fill="x", padx=10, pady=(0, 10))
        edge_menu.set("-->")

        ctk.CTkLabel(
            form,
            text=t("dialog.add_node.label", default="Tekst op pijl (optioneel):"),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(5, 2))
        self.txt_arrow = ctk.CTkEntry(
            form,
            placeholder_text=t("dialog.add_node.label_ph", default="Bijv. JA, NEE..."),
            width=400,
        )
        self.txt_arrow.pack(fill="x", padx=10, pady=(0, 15))

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=15, pady=10)
        ctk.CTkButton(
            btn_frame,
            text=t("dialog.cancel", default="Annuleren"),
            fg_color="#ef4444",
            hover_color="#dc2626",
            command=self.on_cancel,
        ).pack(side="right", padx=5)
        ctk.CTkButton(
            btn_frame,
            text=t("dialog.add_node.btn", default="+ Blok toevoegen"),
            fg_color="#22c55e",
            hover_color="#16a34a",
            command=self.on_submit,
        ).pack(side="left", padx=5)

        apply_font_to_tree(self)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.wait_window()

    def _selected_type(self):
        return self.type_options.get(self.combo_type.get(), "rect")

    def browse_image(self):
        file_path = filedialog.askopenfilename(
            title=t("dialog.add_node.img", default="Selecteer afbeelding"),
            filetypes=[
                (
                    t("dialog.add_node.img_filter", default="Afbeeldingen"),
                    "*.png *.jpg *.jpeg *.gif *.bmp",
                )
            ],
        )
        if file_path:
            self.selected_image_path = file_path
            self.txt_label.configure(state="normal")
            self.txt_label.delete(0, "end")
            self.txt_label.insert(0, os.path.basename(file_path))
            self.txt_label.configure(state="disabled")

    def on_type_change(self, choice):
        self.txt_label.configure(state="normal")
        self.txt_label.delete(0, "end")
        if self.type_options.get(choice, "rect") == "image":
            self.lbl_label.configure(
                text=t("dialog.add_node.img", default="Selecteer afbeelding:")
            )
            self.txt_label.configure(
                placeholder_text=t("dialog.add_node.browse", default="Bladeren..."),
                state="disabled",
            )
            self.btn_browse.pack(side="left", padx=(5, 0))
            self.txt_caption.pack(fill="x", padx=10, pady=(0, 10), after=self.input_frame)
        else:
            self.lbl_label.configure(
                text=t("dialog.add_node.text", default="Tekst in blok:")
            )
            self.txt_label.configure(
                placeholder_text=t("dialog.add_node.text_ph", default="Voer tekst voor het blok in...")
            )
            self.btn_browse.pack_forget()
            self.txt_caption.pack_forget()
            self.selected_image_path = ""

    def on_submit(self):
        node_type = self._selected_type()
        if node_type == "image":
            if not self.selected_image_path or not os.path.isfile(self.selected_image_path):
                messagebox.showwarning(
                    t("dialog.warning"),
                    t(
                        "dialog.add_node.empty_text",
                        default="Voer eerst een tekst of afbeelding in voor het blok.",
                    ),
                )
                return
            label = self.selected_image_path
            caption = self.txt_caption.get().strip()
        else:
            label = self.txt_label.get().strip()
            if not label:
                messagebox.showwarning(
                    t("dialog.warning"),
                    t(
                        "dialog.add_node.empty_text",
                        default="Voer eerst een tekst of afbeelding in voor het blok.",
                    ),
                )
                return
            caption = ""

        parent_selection = self.parent_var.get()
        parent_id = None
        if parent_selection and parent_selection != self._no_parent_label:
            parent_id = parent_selection.split(":")[0].strip()

        self.result = {
            "label": label,
            "caption": caption,
            "node_type": node_type,
            "parent_id": parent_id,
            "is_split": self.split_var.get(),
            "edge_type": self.edge_type_var.get(),
            "arrow_label": self.txt_arrow.get().strip(),
        }
        self.destroy()

    def on_cancel(self, event=None):
        self.result = None
        self.destroy()


class StartWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.title(t("app.title"))

        w, h = 450, 450
        self.resizable(False, False)

        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        x = (screen_width - w) // 2
        y = (screen_height - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")

        self.protocol("WM_DELETE_WINDOW", lambda: None)

        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()

        try:
            dark_pil = Image.open(resource_path("images/magmaflowTitel.png"))
            light_path = resource_path("images/magmaflowTitel_inv.png")
            light_pil = Image.open(light_path) if os.path.exists(light_path) else dark_pil

            target_w = 250
            target_h = max(1, int(target_w * (dark_pil.height / dark_pil.width)))
            self.title_image = ctk.CTkImage(
                light_image=light_pil,
                dark_image=dark_pil,
                size=(target_w, target_h),
            )
            lbl_title = ctk.CTkLabel(self, text="", image=self.title_image)
        except Exception as e:
            print(f"Kon titelplaatje niet laden: {e}")
            lbl_title = ctk.CTkLabel(
                self,
                text=t("app.name", default="MagmaFlow"),
                font=("Arial", 22, "bold"),
                text_color=BLUE_LIGHT,
            )
        lbl_title.pack(pady=(20, 10))

        ctk.CTkLabel(
            self,
            text=t(
                "start.subtitle",
                default="Kies een bestaande flowchart uit je vault of maak een nieuwe aan.",
            ),
            font=("Arial", 12),
            text_color="#94a3b8",
            wraplength=380,
        ).pack(pady=(0, 1))

        ctk.CTkLabel(
            self,
            text=t("start.existing_files", default="Bestaande flowcharts:"),
            font=("Arial", 12, "bold"),
            anchor="w",
        ).pack(fill="x", padx=30, pady=(5, 5))

        self.file_frame = ctk.CTkScrollableFrame(self, height=180)
        self.file_frame.pack(fill="both", expand=True, padx=30, pady=(0, 20))

        self.populate_files()

        self.btn_new = ctk.CTkButton(
            self,
            text=t("start.btn_new", default="+ Nieuwe Flowchart"),
            fg_color="#22c55e",
            hover_color="#16a34a",
            font=("Arial", 13, "bold"),
            height=35,
            command=self.on_create_new,
        )
        self.btn_new.pack(fill="x", padx=30, pady=(0, 15))
        apply_font_to_tree(self)

    def populate_files(self):
        files = [f for f in os.listdir(self.parent.vault_path) if f.endswith(".md")]
        if not files:
            ctk.CTkLabel(
                self.file_frame,
                text=t("start.no_files", default="Geen .md bestanden gevonden in deze vault."),
                text_color="#64748b",
            ).pack(pady=20)
            return

        for file in files:
            btn = ctk.CTkButton(
                self.file_frame,
                text=f"📄 {file}",
                fg_color=BLUE_DARK,
                hover_color=BLUE_DARK_HOVER,
                anchor="w",
                command=lambda f=file: self.on_select_file(f),
            )
            btn.pack(fill="x", pady=3)

    def on_select_file(self, filename):
        self.parent.open_file(filename)
        self.destroy()

    def on_create_new(self):
        self.destroy()
        self.parent.create_new_file()


class SubgraphEditDialog(ctk.CTkToplevel):
    def __init__(self, parent, sg_id, current_title, event=None):
        super().__init__(parent)
        self.title(
            t("dialog.subgraph_edit.title", default="Subgraph [{sg_id}] bewerken", sg_id=sg_id)
        )

        # Open het venster direct op de huidige muispositie op het scherm
        try:
            x = self.winfo_pointerx() + 10
            y = self.winfo_pointery() + 10
            self.geometry(f"400x185+{x}+{y}")
        except Exception:
            self.geometry("400x185")

        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result = None
        self.action = "cancel"

        # Label
        self.label = ctk.CTkLabel(
            self,
            text=t(
                "dialog.subgraph_edit.label",
                default="Titel van subgraph [{sg_id}]:",
                sg_id=sg_id,
            ),
            font=("Arial", 12, "bold"),
        )
        self.label.pack(pady=(12, 2), padx=20, anchor="w")

        # Invoerveld
        self.entry = ctk.CTkEntry(self, width=350)
        self.entry.pack(pady=4, padx=20)
        self.entry.insert(0, current_title)
        self.entry.select_range(0, "end")
        self.entry.focus()

        # Vinkje
        self.delete_var = ctk.StringVar(value="off")
        self.checkbox_delete = ctk.CTkCheckBox(
            self,
            text=t(
                "dialog.subgraph_edit.delete_chk",
                default="Subgraph verwijderen (blokken blijven behouden)",
            ),
            variable=self.delete_var,
            onvalue="on",
            offvalue="off",
            fg_color="#ef4444",
            hover_color="#dc2626",
            command=self.toggle_delete_mode,
        )
        self.checkbox_delete.pack(pady=15, padx=25, anchor="w")

        # Knoppenbalk
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(pady=(6, 12), padx=20, fill="x", side="bottom")

        self.action_btn = ctk.CTkButton(
            btn_frame,
            text=t("btn.save"),
            fg_color="#22c55e",
            hover_color="#16a34a",
            command=self.on_main_action,
        )
        self.action_btn.pack(side="left")

        self.cancel_btn = ctk.CTkButton(
            btn_frame,
            text=t("dialog.cancel", default="Annuleren"),
            fg_color="#64748b",
            hover_color="#475569",
            command=self.on_cancel,
        )
        self.cancel_btn.pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        apply_font_to_tree(self)
        self.wait_window()

    def toggle_delete_mode(self):
        if self.delete_var.get() == "on":
            self.action_btn.configure(
                text=t("dialog.delete", default="Verwijderen"),
                fg_color="#ef4444",
                hover_color="#dc2626",
            )
        else:
            self.action_btn.configure(
                text=t("btn.save"), fg_color="#22c55e", hover_color="#16a34a"
            )

    def on_main_action(self):
        if self.delete_var.get() == "on":
            self.action = "delete"
        else:
            self.action = "save"
            self.result = self.entry.get().strip()
        self.destroy()

    def on_cancel(self):
        self.action = "cancel"
        self.result = None
        self.destroy()


# ==============================================================================
# 3. UI PANALEN / FRAMES
# ==============================================================================
class SidebarFrame(ctk.CTkFrame):
    def __init__(self, parent, app):
        apply_global_button_borders()
        super().__init__(parent, corner_radius=0)
        self.app = app

        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)  # Blokvormen palet
        self.grid_rowconfigure(2, weight=0)  # Instellingen
        self.grid_columnconfigure(0, weight=1)

        top_container = ctk.CTkFrame(self, fg_color="transparent")
        top_container.grid(row=0, column=0, sticky="nsew")
        top_container.grid_rowconfigure(1, weight=1)
        top_container.grid_columnconfigure(0, weight=1)

        self.vault_top_frame = ctk.CTkFrame(top_container, fg_color="transparent")
        self.vault_top_frame.grid(row=0, column=0, sticky="ew", padx=0, pady=0)

        try:
            dark_pil = Image.open(resource_path("images/magmaflowTitel.png"))
            light_path = resource_path("images/magmaflowTitel_inv.png")
            light_pil = Image.open(light_path) if os.path.exists(light_path) else dark_pil

            target_w = 220
            target_h = max(1, int(target_w * (dark_pil.height / dark_pil.width)))
            self.title_image = ctk.CTkImage(
                light_image=light_pil,
                dark_image=dark_pil,
                size=(target_w, target_h),
            )
            self.lbl_vault = ctk.CTkLabel(self.vault_top_frame, text="", image=self.title_image)
        except Exception as e:
            print(f"Kon titelplaatje niet laden: {e}")
            self.lbl_vault = ctk.CTkLabel(
                self.vault_top_frame,
                text=t("app.name", default="MagmaFlow"),
                font=("Arial", 16, "bold"),
            )
        self.lbl_vault.pack(anchor="center", pady=(5, 5), padx=10)

        self.buttons_row_frame = ctk.CTkFrame(self.vault_top_frame, fg_color="transparent")
        self.buttons_row_frame.pack(fill="x", padx=5, pady=2)

        self.btn_new = ctk.CTkButton(
            self.buttons_row_frame,
            text=t("sidebar.btn_new", default="+ Nieuw"),
            width=40,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.create_new_file,
        )
        self.btn_new.pack(side="left", padx=2, expand=True, fill="x")
        self.tip_new = ToolTip(
            self.btn_new, t("sidebar.tip_new", default="Nieuwe flowchart maken")
        )

        self.btn_open_folder = ctk.CTkButton(
            self.buttons_row_frame,
            text=t("sidebar.btn_vault", default="📁 Vault"),
            width=40,
            fg_color=BLUE_DARK,
            hover_color=BLUE_DARK_HOVER,
            command=self.app.open_vault_folder_in_os,
        )
        self.btn_open_folder.pack(side="left", padx=2, expand=True, fill="x")
        self.tip_vault = ToolTip(
            self.btn_open_folder,
            t("sidebar.tip_vault", default="Open vault-map in verkenner"),
        )

        self.btn_note_vars = ctk.CTkButton(
            self.buttons_row_frame,
            text=t("sidebar.btn_var", default="⚙ Var"),
            width=40,
            fg_color=BLUE_LIGHT,
            hover_color=BLUE_LIGHT_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.open_note_variables_dialog,
        )
        self.btn_note_vars.pack(side="left", padx=2, expand=True, fill="x")
        self.tip_var = ToolTip(
            self.btn_note_vars,
            t("sidebar.tip_var", default="Notitie-variabelen bewerken"),
        )

        self.btn_change_vault = ctk.CTkButton(
            self.vault_top_frame,
            text=t("sidebar.btn_change_vault", default="📂 Andere Vault kiezen"),
            command=self.app.change_vault,
            fg_color=BLUE_DARK,
            hover_color=BLUE_DARK_HOVER,
            height=28,
        )
        self.btn_change_vault.pack(fill="x", padx=5, pady=(4, 5))
        self.tip_change_vault = ToolTip(
            self.btn_change_vault,
            t("sidebar.tip_change_vault", default="Selecteer een andere vault-map"),
        )

        self.files_header_frame = ctk.CTkFrame(self.vault_top_frame, fg_color="transparent")
        self.files_header_frame.pack(fill="x", padx=5, pady=(8, 2))

        self.lbl_files_header = ctk.CTkLabel(
            self.files_header_frame,
            text=t("sidebar.lbl_files", default="BESTANDEN"),
            font=("Arial", 12, "bold"),
            text_color="gray",
        )
        self.lbl_files_header.pack(side="left")

        self.btn_refresh_files = ctk.CTkButton(
            self.files_header_frame,
            text="🔄",
            width=28,
            height=24,
            fg_color="transparent",
            text_color=TEXT_ON_BLUE,
            border_width=0,
            hover_color=("#e2e8f0", "#334155"),
            command=self.app.refresh_file_list,
        )
        self.btn_refresh_files.pack(side="right")
        self.tip_refresh = ToolTip(
            self.btn_refresh_files,
            t("sidebar.tip_refresh_files", default="Bestandenlijst vernieuwen"),
        )

        self.file_list_scroll = ctk.CTkScrollableFrame(top_container, fg_color="transparent")
        self.file_list_scroll.grid(row=1, column=0, sticky="nsew", padx=5, pady=2)

        self.file_list_frame = ctk.CTkFrame(self.file_list_scroll, fg_color="transparent")
        self.file_list_frame.pack(fill="x", expand=True, padx=2, pady=2)

        # ======================================================================
        # INKLAPBAAR MENU: BLOKVORMEN (3 KOLOMMEN, BOVEN INSTELLINGEN)
        # ======================================================================
        self.shapes_outer_frame = ctk.CTkFrame(
            self, fg_color="#111827", corner_radius=6, border_width=1, border_color="#334155"
        )
        self.shapes_outer_frame.grid(row=1, column=0, sticky="ew", padx=5, pady=(5, 0))

        sec_shapes_txt = t("sidebar.sec_shapes", default="BLOKVORMEN")
        is_shapes_open = getattr(self.app, "shapes_section_open", True)
        self.shapes_header_btn = ctk.CTkButton(
            self.shapes_outer_frame,
            text=f"▼ {sec_shapes_txt}" if is_shapes_open else f"▶ {sec_shapes_txt}",
            font=("Arial", 12, "bold"),
            text_color=TEXT_MUTED,
            fg_color="transparent",
            hover_color=BLUE_HOVER,
            border_width=0,
            anchor="w",
            command=self.toggle_shapes_section,
        )
        self.shapes_header_btn.pack(fill="x", padx=5, pady=4)

        self.shapes_content_frame = ctk.CTkFrame(self.shapes_outer_frame, fg_color="transparent")
        if is_shapes_open:
            self.shapes_content_frame.pack(fill="x", padx=4, pady=(0, 6))

        self.shapes_separator = ctk.CTkFrame(
            self.shapes_outer_frame,
            height=2,
            fg_color=("#334155"),
        )
        self.shapes_separator.pack(fill="x", padx=4, pady=0)

        # ======================================================================
        # INKLAPBAAR MENU: INSTELLINGEN
        # ======================================================================
        self.settings_outer_frame = ctk.CTkFrame(
            self, fg_color="#111827", corner_radius=6, border_width=1, border_color="#334155"
        )
        self.settings_outer_frame.grid(row=2, column=0, sticky="ew", padx=5, pady=5)

        sec_settings_txt = t("sidebar.sec_settings", default="INSTELLINGEN")
        self.settings_header_btn = ctk.CTkButton(
            self.settings_outer_frame,
            text=f"▼ {sec_settings_txt}" if self.app.settings_section_open else f"▶ {sec_settings_txt}",
            font=("Arial", 12, "bold"),
            text_color=TEXT_MUTED,
            fg_color="transparent",
            hover_color=BLUE_HOVER,
            border_width=0,
            anchor="w",
            command=self.toggle_settings_section,
        )
        self.settings_header_btn.pack(fill="x", padx=5, pady=4)

        self.settings_content_frame = ctk.CTkFrame(self.settings_outer_frame, fg_color="transparent")

        separator = ctk.CTkFrame(self.settings_content_frame, height=2, fg_color="#334155")
        separator.pack(fill="x", padx=4, pady=6)

        self.switch_node_ids = ctk.CTkSwitch(
            self.settings_content_frame,
            text=t("sidebar.sw_node_ids", default="Blok-ID's tonen"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_node_ids_switch_change,
        )
        self.switch_node_ids.pack(anchor="w", padx=4, pady=(2, 2))
        if self.app.show_node_ids:
            self.switch_node_ids.select()

        self.switch_node_vars = ctk.CTkSwitch(
            self.settings_content_frame,
            text=t("sidebar.sw_node_vars", default="Blok-variabelen tonen"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_node_vars_switch_change,
        )
        self.switch_node_vars.pack(anchor="w", padx=4, pady=(2, 2))
        if self.app.show_node_vars:
            self.switch_node_vars.select()

        self.switch_notes = ctk.CTkSwitch(
            self.settings_content_frame,
            text=t("sidebar.sw_notes", default="Notities tonen"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_notes_switch_change,
        )
        self.switch_notes.pack(anchor="w", padx=4, pady=(2, 6))
        if self.app.show_notes:
            self.switch_notes.select()

        separator = ctk.CTkFrame(self.settings_content_frame, height=2, fg_color="#334155")
        separator.pack(fill="x", padx=4, pady=6)

        self.lbl_theme = ctk.CTkLabel(
            self.settings_content_frame,
            text=t("sidebar.lbl_theme", default="Kleurenthema:"),
            font=("Arial", 11),
        )
        self.lbl_theme.pack(anchor="w", padx=4, pady=(2, 0))

        self.combo_theme = ctk.CTkOptionMenu(
            self.settings_content_frame,
            values=list(theme.AVAILABLE_THEMES.keys()),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            dropdown_text_color=DROPDOWN_TEXT,
            command=self.app.on_theme_change,
        )
        self.combo_theme.set(getattr(self.app, "current_theme_name", "Standaard"))
        self.combo_theme.pack(fill="x", padx=4, pady=(0, 6))

        separator = ctk.CTkFrame(self.settings_content_frame, height=2, fg_color="#334155")
        separator.pack(fill="x", padx=4, pady=6)

        self.lbl_direction = ctk.CTkLabel(
            self.settings_content_frame,
            text=t("sidebar.lbl_direction", default="Flowrichting:"),
            font=("Arial", 11),
        )
        self.lbl_direction.pack(anchor="w", padx=4, pady=(2, 0))

        self.combo_direction = ctk.CTkOptionMenu(
            self.settings_content_frame,
            values=get_direction_options(),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.on_direction_change,
        )
        self.combo_direction.set(normalize_direction_label(self.app.flow_direction))
        self.combo_direction.pack(fill="x", padx=4, pady=(0, 6))

        self.switch_center_parents = ctk.CTkSwitch(
            self.settings_content_frame,
            text=t("sidebar.sw_center_parents", default="Ouderblokken centreren"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_center_parents_switch_change,
        )
        self.switch_center_parents.pack(anchor="w", padx=4, pady=(2, 2))
        if self.app.center_parents:
            self.switch_center_parents.select()

        self.switch_sort_whish = ctk.CTkSwitch(
            self.settings_content_frame,
            text=t("sidebar.sw_sort_whish", default="Takken slim sorteren"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_sort_whish_switch_change,
        )
        self.switch_sort_whish.pack(anchor="w", padx=4, pady=(2, 6))
        if self.app.sort_whish:
            self.switch_sort_whish.select()

        self.lbl_width_val = ctk.CTkLabel(
            self.settings_content_frame,
            text=t("label.block_width_value", value=self.app.node_width),
            font=("Arial", 11),
        )
        self.lbl_width_val.pack(anchor="w", padx=4)

        self.slider_width = ctk.CTkSlider(
            self.settings_content_frame,
            from_=120,
            to=400,
            number_of_steps=28,
            progress_color=BLUE_LIGHT,
            button_color=BASE_BLUE,
            button_hover_color=BLUE_HOVER,
            command=self.app.on_width_change,
        )
        self.slider_width.set(self.app.node_width)
        self.slider_width.pack(fill="x", padx=4, pady=(0, 4))

        self.lbl_radius_val = ctk.CTkLabel(
            self.settings_content_frame,
            text=t("label.corner_radius_value", value=self.app.corner_radius),
            font=("Arial", 11),
        )
        self.lbl_radius_val.pack(anchor="w", padx=4)

        self.slider_radius = ctk.CTkSlider(
            self.settings_content_frame,
            from_=0,
            to=40,
            number_of_steps=40,
            progress_color=BLUE_LIGHT,
            button_color=BASE_BLUE,
            button_hover_color=BLUE_HOVER,
            command=self.app.on_radius_change,
        )
        self.slider_radius.set(self.app.corner_radius)
        self.slider_radius.pack(fill="x", padx=4, pady=(0, 4))

        separator = ctk.CTkFrame(self.settings_content_frame, height=2, fg_color="#334155")
        separator.pack(fill="x", padx=4, pady=6)

        self.free_container = ctk.CTkFrame(
            self.settings_content_frame,
            fg_color="#1e293b",
            border_width=1,
            border_color="#334155",
            corner_radius=6,
        )
        self.free_container.pack(fill="x", padx=4, pady=2)

        sec_free_txt = t("sidebar.sec_free_lines", default="VRIJE LIJNEN & ROUTING")
        self.free_header_btn = ctk.CTkButton(
            self.free_container,
            text=f"▼ {sec_free_txt}" if self.app.free_section_open else f"▶ {sec_free_txt}",
            font=("Arial", 11, "bold"),
            text_color=TEXT_MUTED,
            fg_color="transparent",
            hover_color=BLUE_HOVER,
            border_width=0,
            anchor="w",
            command=self.toggle_free_section,
        )
        self.free_header_btn.pack(fill="x", padx=4, pady=3)

        self.free_content_frame = ctk.CTkFrame(self.free_container, fg_color="transparent")

        self.switch_ortho = ctk.CTkSwitch(
            self.free_content_frame,
            text=t("sidebar.sw_ortho_lines", default="Orthogonale lijnen"),
            font=("Arial", 11),
            progress_color=BASE_BLUE,
            command=self.app.on_line_style_change,
        )
        self.switch_ortho.pack(anchor="w", padx=8, pady=(2, 6))
        if self.app.ortho_lines:
            self.switch_ortho.select()

        self.lbl_free_curve = ctk.CTkLabel(
            self.free_content_frame,
            text=t("label.curve_value", value=self.app.free_line_curve),
            font=("Arial", 11),
        )
        self.lbl_free_curve.pack(anchor="w", padx=8)

        self.slider_free_curve = ctk.CTkSlider(
            self.free_content_frame,
            from_=0,
            to=100,
            number_of_steps=100,
            progress_color=BLUE_LIGHT,
            button_color=BASE_BLUE,
            button_hover_color=BLUE_HOVER,
            command=self.app.on_slider_curve_change,
        )
        self.slider_free_curve.set(self.app.free_line_curve)
        self.slider_free_curve.pack(fill="x", padx=8, pady=(0, 4))

        self.lbl_free_style = ctk.CTkLabel(
            self.free_content_frame,
            text=t("sidebar.lbl_free_style", default="Stijl vrije lijnen:"),
            font=("Arial", 11),
        )
        self.lbl_free_style.pack(anchor="w", padx=8)

        self.combo_free_style = ctk.CTkOptionMenu(
            self.free_content_frame,
            values=get_free_style_options(),
            fg_color=BASE_BLUE,
            button_color=BLUE_HOVER,
            button_hover_color=BLUE_DARK,
            dropdown_hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self._on_free_style_selected,
        )
        self.combo_free_style.set(translate_free_line_style(self.app.free_line_style))
        self.combo_free_style.pack(fill="x", padx=8, pady=(0, 4))

        self.lbl_free_color = ctk.CTkLabel(
            self.free_content_frame,
            text=t("sidebar.lbl_free_color", default="Kleur vrije lijnen:"),
            font=("Arial", 11),
        )
        self.lbl_free_color.pack(anchor="w", padx=8, pady=(0, 2))

        self.color_buttons_frame = ctk.CTkFrame(self.free_content_frame, fg_color="transparent")
        self.color_buttons_frame.pack(fill="x", padx=8, pady=(0, 6))

        self.color_btn_widgets = {}
        for c_name, c_hex in self.app.color_options.items():
            btn = ctk.CTkButton(
                self.color_buttons_frame,
                text="",
                width=20,
                height=20,
                corner_radius=10,
                fg_color=c_hex,
                hover_color=c_hex,
                command=lambda name=c_name: self.app.on_free_color_click(name),
            )
            btn.pack(side="left", padx=2)
            self.color_btn_widgets[c_name] = btn

        if self.app.settings_section_open:
            self.settings_content_frame.pack(fill="x", padx=4, pady=(0, 4))
        if self.app.free_section_open:
            self.free_content_frame.pack(fill="x", padx=4, pady=(0, 4))

        apply_font_to_tree(self)

    def _configure_shape_grid_columns(self):
        for col in range(3):
            self.shapes_content_frame.grid_columnconfigure(col, weight=1, uniform="shape_cols")

    def refresh_shape_palette(
        self, mermaid_code: Optional[str] = None, theme_name: Optional[str] = None
    ):
        """Bouwt het 3-koloms vormpalet opnieuw op vanuit de actuele Mermaid-code en het thema."""
        self._populate_shape_palette(mermaid_code=mermaid_code, theme_name=theme_name)

    def _populate_shape_palette(
        self, mermaid_code: Optional[str] = None, theme_name: Optional[str] = None
    ):
        if not hasattr(self, "shapes_content_frame"):
            return

        for widget in self.shapes_content_frame.winfo_children():
            widget.destroy()
        if hasattr(self, "shape_drag_widgets"):
            self.shape_drag_widgets.clear()
        else:
            self.shape_drag_widgets = []

        self._configure_shape_grid_columns()

        code = mermaid_code
        if code is None and hasattr(self.app, "textbox"):
            try:
                if self.app.textbox.winfo_exists():
                    code = self.app.textbox.get("1.0", "end-1c")
            except Exception:
                code = ""

        tile_h = 76
        frame_w = self.shapes_content_frame.winfo_width()
        computed_tile_w = max(68, (frame_w - 16) // 3) if frame_w > 120 else 88

        block_options = get_block_type_options()
        grid_idx = 0
        configured_rows = set()

        for display_label, shape_type in block_options.items():
            if shape_type == "image":
                continue

            cleaned = display_label.split("(")[0].strip()
            parts = cleaned.split(" ", 1)
            short_label = parts[1].strip() if len(parts) > 1 else cleaned

            spec = _resolve_shape_palette_spec(
                self.app,
                code or "",
                shape_type,
                theme_name=theme_name,
                tile_w=computed_tile_w,
                tile_h=tile_h,
            )
            row_idx, col_idx = divmod(grid_idx, 3)

            if row_idx not in configured_rows:
                self.shapes_content_frame.grid_rowconfigure(
                    row_idx, weight=0, minsize=tile_h
                )
                configured_rows.add(row_idx)

            card_bg = spec["canvas_bg"]
            hover_bg = card_bg
            
            tile_border = get_theme_color(BTN_BORDER_COLOR)

            tile = tk.Canvas(
                self.shapes_content_frame,
                width=spec["tile_w"],
                height=tile_h,
                bg=card_bg,
                highlightthickness=0,
                highlightbackground=tile_border,
                relief="flat",
                cursor="hand2",
            )
            tile.grid(row=row_idx, column=col_idx, padx=2, pady=2, sticky="nsew")
            grid_idx += 1

            raw_fill = spec.get("raw_fill", spec["fill"])
            normal_fill = _mute_hex_50(raw_fill, factor=0.75)
            hover_fill = _mute_hex_50(raw_fill, factor=0.0)
            tile._normal_fill = normal_fill
            tile._hover_fill = hover_fill
            tile._current_fill = normal_fill
            tile._shape_items = ()

            def _redraw_tile(
                event=None,
                c=tile,
                st=shape_type,
                lbl=short_label,
                full_lbl=cleaned,
                sp=spec,
            ):
                w = event.width if (event and event.width > 10) else sp["tile_w"]
                h = tile_h
                c.delete("all")

                scale_x = (w / sp["tile_w"]) if sp["tile_w"] else 1.0
                sw = sp["shape_w"] * scale_x
                sh = sp["shape_h"]

                if st == "circle":
                    diam = min(sw, sh, h - 6)
                    sw, sh = diam, diam
                else:
                    sw = min(sw, w - 4)
                    sh = min(sh, h - 4)

                cx = w / 2.0
                cy = h / 2.0
                active_fill = getattr(c, "_current_fill", sp["fill"])

                items = draw_node_shape(
                    canvas=c,
                    node_type=st,
                    x=cx,
                    y=cy,
                    w=sw,
                    h=sh,
                    label_text="",
                    fill_col=active_fill,
                    stroke_col=sp["stroke"],
                    text_col=sp["text_col"],
                    line_width=sp["line_width"],
                    font_size_nodes=sp["label_font_size"],
                    font_size_bold=sp["label_font_size"],
                    s=1.0,
                )
                c._shape_items = items
                for item_id in items:
                    try:
                        c.itemconfigure(item_id, activefill="")
                    except Exception:
                        pass

                inner_text_w = (
                    int(sw * 0.62)
                    if st in ("rhombus", "circle", "hexagon", "trapezoid", "parallelogram")
                    else int(sw * 0.86)
                )
                txt_font_size = (
                    max(6, sp["label_font_size"] - 1)
                    if st in ("rhombus", "circle")
                    else sp["label_font_size"]
                )

                txt_id = c.create_text(
                    cx,
                    cy,
                    text=lbl,
                    fill=sp["text_col"],
                    font=("Arial", txt_font_size, "bold"),
                    justify="center",
                    width=max(28, inner_text_w),
                )

                for item_id in (*items, txt_id):
                    c.tag_bind(
                        item_id,
                        "<ButtonPress-1>",
                        lambda e, s_type=st, l=full_lbl: self.app.start_shape_drag(e, s_type, l),
                    )

            def _on_tile_enter(event, w=tile, bg=hover_bg):
                w.configure(bg=bg)
                _set_tile_fill(w, getattr(w, "_shape_items", ()), w._hover_fill)

            def _on_tile_leave(event, w=tile, bg=card_bg):
                w.configure(bg=bg)
                _set_tile_fill(w, getattr(w, "_shape_items", ()), w._normal_fill)

            _redraw_tile()
            tile.bind("<Configure>", _redraw_tile)
            tile.bind("<Enter>", _on_tile_enter)
            tile.bind("<Leave>", _on_tile_leave)
            tile.bind(
                "<ButtonPress-1>",
                lambda e, st=shape_type, lbl=cleaned: self.app.start_shape_drag(e, st, lbl),
            )
            tile.bind("<B1-Motion>", self.app.do_shape_drag)
            tile.bind("<ButtonRelease-1>", self.app.end_shape_drag)
            self.shape_drag_widgets.append(tile)

    def _on_free_style_selected(self, display_choice: str):
        internal_style = canonical_free_line_style(display_choice)
        self.app.on_free_style_change(internal_style)

    def refresh_translations(self):
        """Werkt alle zichtbare teksten in de zijbalk direct bij naar de huidige taal."""
        self.btn_new.configure(text=t("sidebar.btn_new", default="+ Nieuw"))
        self.tip_new.text = t("sidebar.tip_new", default="Nieuwe flowchart maken")
        self.btn_open_folder.configure(text=t("sidebar.btn_vault", default="📁 Vault"))
        self.tip_vault.text = t("sidebar.tip_vault", default="Open vault-map in verkenner")
        self.btn_note_vars.configure(text=t("sidebar.btn_var", default="⚙ Var"))
        self.tip_var.text = t("sidebar.tip_var", default="Notitie-variabelen bewerken")
        self.btn_change_vault.configure(
            text=t("sidebar.btn_change_vault", default="📂 Andere Vault kiezen")
        )
        self.tip_change_vault.text = t(
            "sidebar.tip_change_vault", default="Selecteer een andere vault-map"
        )
        self.lbl_files_header.configure(text=t("sidebar.lbl_files", default="BESTANDEN"))
        self.tip_refresh.text = t(
            "sidebar.tip_refresh_files", default="Bestandenlijst vernieuwen"
        )

        is_shapes_open = getattr(self.app, "shapes_section_open", True)
        sec_shapes_txt = t("sidebar.sec_shapes", default="BLOKVORMEN")
        self.shapes_header_btn.configure(
            text=f"▼ {sec_shapes_txt}" if is_shapes_open else f"▶ {sec_shapes_txt}"
        )
        self.refresh_shape_palette()

        arrow_settings = "▼" if self.app.settings_section_open else "▶"
        sec_settings_txt = t("sidebar.sec_settings", default="INSTELLINGEN")
        self.settings_header_btn.configure(text=f"{arrow_settings} {sec_settings_txt}")

        self.switch_node_ids.configure(text=t("sidebar.sw_node_ids", default="Blok-ID's tonen"))
        self.switch_node_vars.configure(
            text=t("sidebar.sw_node_vars", default="Blok-variabelen tonen")
        )
        self.switch_notes.configure(text=t("sidebar.sw_notes", default="Notities tonen"))
        self.lbl_theme.configure(text=t("sidebar.lbl_theme", default="Kleurenthema:"))
        self.lbl_direction.configure(text=t("sidebar.lbl_direction", default="Flowrichting:"))

        self.combo_direction.configure(values=get_direction_options())
        self.combo_direction.set(normalize_direction_label(self.app.flow_direction))

        self.switch_center_parents.configure(
            text=t("sidebar.sw_center_parents", default="Ouderblokken centreren")
        )
        self.switch_sort_whish.configure(
            text=t("sidebar.sw_sort_whish", default="Takken slim sorteren")
        )
        self.lbl_width_val.configure(
            text=t("label.block_width_value", value=self.app.node_width)
        )
        self.lbl_radius_val.configure(
            text=t("label.corner_radius_value", value=self.app.corner_radius)
        )

        arrow_free = "▼" if self.app.free_section_open else "▶"
        sec_free_txt = t("sidebar.sec_free_lines", default="VRIJE LIJNEN & ROUTING")
        self.free_header_btn.configure(text=f"{arrow_free} {sec_free_txt}")
        self.switch_ortho.configure(
            text=t("sidebar.sw_ortho_lines", default="Orthogonale lijnen")
        )
        self.lbl_free_curve.configure(
            text=t("label.curve_value", value=self.app.free_line_curve)
        )
        self.lbl_free_style.configure(
            text=t("sidebar.lbl_free_style", default="Stijl vrije lijnen:")
        )

        self.combo_free_style.configure(values=get_free_style_options())
        self.combo_free_style.set(translate_free_line_style(self.app.free_line_style))
        self.lbl_free_color.configure(
            text=t("sidebar.lbl_free_color", default="Kleur vrije lijnen:")
        )
        apply_font_to_tree(self)

    def toggle_settings_section(self):
        self.app.settings_section_open = not self.app.settings_section_open
        sec_settings_txt = t("sidebar.sec_settings", default="INSTELLINGEN")
        if self.app.settings_section_open:
            self.settings_header_btn.configure(text=f"▼ {sec_settings_txt}")
            self.settings_content_frame.pack(fill="x", padx=4, pady=(0, 4))
        else:
            self.settings_header_btn.configure(text=f"▶ {sec_settings_txt}")
            self.settings_content_frame.pack_forget()

        self.app.save_settings()

    def toggle_free_section(self):
        self.app.free_section_open = not self.app.free_section_open
        sec_free_txt = t("sidebar.sec_free_lines", default="VRIJE LIJNEN & ROUTING")
        if self.app.free_section_open:
            self.free_header_btn.configure(text=f"▼ {sec_free_txt}")
            self.free_content_frame.pack(fill="x", padx=4, pady=(0, 4))
        else:
            self.free_header_btn.configure(text=f"▶ {sec_free_txt}")
            self.free_content_frame.pack_forget()

        self.app.save_settings()
        if self.app.current_file:
            content = self.app.textbox.get("1.0", "end-1c")
            self.app.render_mermaid(content)

    def toggle_shapes_section(self):
        self.app.shapes_section_open = not getattr(self.app, "shapes_section_open", True)
        sec_shapes_txt = t("sidebar.sec_shapes", default="BLOKVORMEN")
        if self.app.shapes_section_open:
            self.shapes_header_btn.configure(text=f"▼ {sec_shapes_txt}")
            self.shapes_content_frame.pack(fill="x", padx=4, pady=(0, 6))
        else:
            self.shapes_header_btn.configure(text=f"▶ {sec_shapes_txt}")
            self.shapes_content_frame.pack_forget()
        self.app.save_settings()


class EditorFrame(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0)
        self.app = app

        self.editor_toolbar = ctk.CTkFrame(self, fg_color="transparent")
        self.editor_toolbar.pack(fill="x", padx=5, pady=5)

        self.undo_sidebar = ctk.CTkButton(
            self.editor_toolbar,
            text=t("btn.undo", default="↶ Undo"),
            width=65,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.undo,
        )
        self.undo_sidebar.pack(side="left", padx=2)

        self.redo_sidebar = ctk.CTkButton(
            self.editor_toolbar,
            text=t("btn.redo", default="↷ Redo"),
            width=65,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.redo,
        )
        self.redo_sidebar.pack(side="left", padx=2)

        self.btn_clean = ctk.CTkButton(
            self.editor_toolbar,
            text=t("btn.clean_code", default="✨ Opschonen"),
            width=120,
            height=28,
            fg_color=BLUE_LIGHT,
            hover_color=BLUE_LIGHT_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.clean_and_format_code,
        )
        self.btn_clean.pack(side="left", padx=4)

        self.btn_export_mermaid = ctk.CTkButton(
            self.editor_toolbar,
            text=t("btn.export_mermaid", default="📤 Mermaid export"),
            width=130,
            height=28,
            fg_color=BLUE_DARK,
            hover_color=BLUE_DARK_HOVER,
            command=self.app.export_to_standard_mermaid,
        )
        self.btn_export_mermaid.pack(side="left", padx=4)

        self.btn_save = ctk.CTkButton(
            self.editor_toolbar,
            text=t("btn.save"),
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.save_and_render,
        )
        self.btn_save.pack(side="right", padx=2)

        self.info_box = ctk.CTkFrame(self, fg_color="#1e293b", corner_radius=6)
        self.info_box.pack(fill="x", padx=5, pady=(2, 5))

        self.lbl_info = ctk.CTkLabel(
            self.info_box,
            text=t(
                "editor.quick_guide",
                default="Sneltoetsen: Ctrl+S = Opslaan & Renderen | Ctrl+Z = Undo | Ctrl+Y = Redo",
            ),
            font=("Consolas", 11),
            text_color="#94a3b8",
            justify="left",
        )
        self.lbl_info.pack(anchor="w", padx=10, pady=6)

        self.textbox = ctk.CTkTextbox(self, font=("Consolas", 14), undo=False)
        self.textbox.pack(fill="both", expand=True, padx=5, pady=5)
        apply_font_to_tree(self)

    def refresh_translations(self):
        self.undo_sidebar.configure(text=t("btn.undo", default="↶ Undo"))
        self.redo_sidebar.configure(text=t("btn.redo", default="↷ Redo"))
        self.btn_clean.configure(text=t("btn.clean_code", default="✨ Opschonen"))
        self.btn_export_mermaid.configure(
            text=t("btn.export_mermaid", default="📤 Mermaid export")
        )
        self.btn_save.configure(text=t("btn.save"))
        self.lbl_info.configure(
            text=t(
                "editor.quick_guide",
                default="Sneltoetsen: Ctrl+S = Opslaan & Renderen | Ctrl+Z = Undo | Ctrl+Y = Redo",
            )
        )


class PreviewFrame(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0)
        self.app = app
        self._zoom_timer = None

        try:
            self.app.img_ortho = ctk.CTkImage(
                light_image=Image.open(resource_path("images/magmaOrthomodus_light.png")),
                dark_image=Image.open(resource_path("images/magmaOrthomodus.png")),
                size=(24, 24),
            )
            self.app.img_sim = ctk.CTkImage(
                light_image=Image.open(resource_path("images/magmaSimmodus_light.png")),
                dark_image=Image.open(resource_path("images/magmaSimmodus.png")),
                size=(24, 24),
            )
        except Exception as e:
            print(f"Kon iconen niet laden: {e}")
            self.app.img_ortho = None
            self.app.img_sim = None

        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=0)
        self.grid_rowconfigure(3, weight=0)
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)

        self.preview_toolbar = ctk.CTkFrame(self, fg_color="transparent")
        self.preview_toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=5, pady=(5, 0))

        self.toggle_btn = ctk.CTkButton(
            self.preview_toolbar,
            text=t("btn.show_code"),
            width=110,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.toggle_code_window,
        )
        self.toggle_btn.pack(side="left", padx=2)

        self.undo_render = ctk.CTkButton(
            self.preview_toolbar,
            text=t("btn.undo", default="↶ Undo"),
            width=65,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.undo,
        )
        self.redo_render = ctk.CTkButton(
            self.preview_toolbar,
            text=t("btn.redo", default="↷ Redo"),
            width=65,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.redo,
        )
        self.undo_render.pack(side="left", padx=2)
        self.redo_render.pack(side="left", padx=2)

        self.btn_pan_mode = ctk.CTkButton(
            self.preview_toolbar,
            text="✋",
            width=25,
            height=28,
            fg_color=BLUE_LIGHT,
            hover_color=BLUE_LIGHT_HOVER,
            text_color=TEXT_ON_BLUE,
            command=lambda: self.app.set_mouse_mode("pan"),
        )
        self.btn_pan_mode.pack(side="left", padx=(10, 2))
        self.tip_pan_mode = ToolTip(
            self.btn_pan_mode,
            t("preview.tip_pan_mode", default="Sleepmodus (Canvas verplaatsen)"),
        )

        self.btn_select_mode = ctk.CTkButton(
            self.preview_toolbar,
            text="⿴",
            width=25,
            height=28,
            fg_color=BLUE_DARK,
            hover_color=BLUE_DARK_HOVER,
            text_color=TEXT_ON_BLUE,
            command=lambda: self.app.set_mouse_mode("select"),
        )
        self.btn_select_mode.pack(side="left", padx=2)
        self.tip_select_mode = ToolTip(
            self.btn_select_mode,
            t("preview.tip_select_mode", default="Selectiemodus (Kader trekken)"),
        )

        self.btn_export = ctk.CTkButton(
            self.preview_toolbar,
            text=f"💾 {t('preview.btn_export', default='Exporteer')}...",
            width=110,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.export_canvas,
        )
        self.btn_export.pack(side="right", padx=2)
        self.tip_export = ToolTip(
            self.btn_export,
            t("preview.tip_export", default="Exporteer flowchart als afbeelding of PostScript"),
        )

        self.btn_zoom_out = ctk.CTkButton(
            self.preview_toolbar,
            text="🔍-",
            width=35,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=lambda: self.debounced_zoom(0.8),
        )
        self.btn_zoom_out.pack(side="right", padx=2)

        self.btn_zoom_reset = ctk.CTkButton(
            self.preview_toolbar,
            text="100%",
            width=45,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=lambda: self.app.reset_zoom(),
        )
        self.btn_zoom_reset.pack(side="right", padx=2)

        self.btn_zoom_in = ctk.CTkButton(
            self.preview_toolbar,
            text="🔍+",
            width=35,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=lambda: self.debounced_zoom(1.25),
        )
        self.btn_zoom_in.pack(side="right", padx=2)

        self.btn_sim_mode = ctk.CTkButton(
            self.preview_toolbar,
            text=t("btn.layout_network_graph"),
            image=self.app.img_sim,
            compound="left",
            width=64,
            height=28,
            fg_color=BASE_BLUE,
            hover_color=BLUE_HOVER,
            text_color=TEXT_ON_BLUE,
            command=self.app.toggle_layout_mode,
        )
        self.btn_sim_mode.pack(side="right", padx=(10, 20))
        self.tip_sim_mode = ToolTip(
            self.btn_sim_mode,
            t(
                "preview.tip_sim_mode",
                default="Wissel tussen Flowchart- en Network graph-weergave",
            ),
        )

        self.canvas = tk.Canvas(self, bg="#111827", highlightthickness=0)
        self.v_scrollbar = ctk.CTkScrollbar(self, orientation="vertical", command=self.canvas.yview)
        self.h_scrollbar = ctk.CTkScrollbar(
            self, orientation="horizontal", command=self.canvas.xview
        )

        self.canvas.configure(
            yscrollcommand=self.v_scrollbar.set, xscrollcommand=self.h_scrollbar.set
        )

        self.sim_scale_frame = ctk.CTkFrame(
            self.canvas,
            fg_color="#1e293b",
            corner_radius=6,
            border_width=1,
            border_color="#334155",
        )

        self.lbl_sim_scale = ctk.CTkLabel(
            self.sim_scale_frame,
            text=t("preview.lbl_sim_node_size", default="Blokgrootte:").rstrip(":"),
            font=("Arial", 10, "bold"),
            text_color=BLUE_LIGHT,
        )
        self.lbl_sim_scale.pack(padx=8, pady=(4, 0))

        current_scale = getattr(self.app, "node_scale", 1.0)

        self.slider_sim_scale = ctk.CTkSlider(
            self.sim_scale_frame,
            from_=0.2,
            to=7.0,
            number_of_steps=68,
            width=120,
            progress_color=BLUE_LIGHT,
            button_color=BASE_BLUE,
            button_hover_color=BLUE_HOVER,
            command=self.on_sim_node_scale_change,
        )

        self.slider_sim_scale.set(current_scale)
        self.slider_sim_scale.pack(padx=8, pady=(0, 2))

        self.lbl_slider_val = ctk.CTkLabel(
            self.sim_scale_frame,
            text=f"{current_scale:.1f}x",
            font=("Arial", 10),
            text_color=TEXT_MUTED,
        )
        self.lbl_slider_val.pack(padx=8, pady=(0, 4))

        self.canvas.grid(row=1, column=0, sticky="nsew", padx=(5, 0), pady=(5, 0))
        self.v_scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 5), pady=(5, 0))
        self.h_scrollbar.grid(row=2, column=0, sticky="ew", padx=(5, 0), pady=(0, 2))

        self.status_bar_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.status_bar_frame.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=2)

        self.status_label = ctk.CTkLabel(
            self.status_bar_frame,
            text=t("status.ready", default="Gereed"),
            anchor="w",
            font=("Arial", 11),
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.btn_theme_toggle = ctk.CTkButton(
            self.status_bar_frame,
            text="☀" if ctk.get_appearance_mode() == "Dark" else "🌙",
            width=28,
            height=24,
            font=("Arial", 12),
            fg_color="transparent",
            text_color=("#0f172a", "#f8fafc"),
            hover_color=("#e2e8f0", "#334155"),
            command=self.app.toggle_system_theme,
        )
        self.btn_theme_toggle.pack(side="right", padx=(6, 0))

        self.btn_lang_toggle = ctk.CTkButton(
            self.status_bar_frame,
            text=f"🌐 {get_language().upper()}",
            width=54,
            height=24,
            font=("Arial", 11, "bold"),
            fg_color="transparent",
            text_color=("#0f172a", "#f8fafc"),
            hover_color=("#e2e8f0", "#334155"),
            command=self.show_language_menu,
        )
        self.btn_lang_toggle.pack(side="right", padx=(6, 0))
        self.tip_lang_toggle = ToolTip(
            self.btn_lang_toggle,
            f"{t('preview.lbl_language', default='Taal')} ({get_language_display_name()})",
        )

        self.stats_label = ctk.CTkLabel(
            self.status_bar_frame, text="", anchor="e", font=("Arial", 11), text_color="#94a3b8"
        )
        self.stats_label.pack(side="right")

        self.context_menu = tk.Menu(
            self,
            tearoff=0,
            font=get_ui_font(11),
            bg=get_theme_color(MENU_BG),
            fg=get_theme_color(TEXT_PRIMARY),
            activebackground=get_theme_color(BASE_BLUE),
            activeforeground=get_theme_color(TEXT_ON_BLUE),
        )
        self._build_context_menu()

        self.canvas.bind("<Button-3>", self.app.show_context_menu)
        self.canvas.bind("<Button-2>", self.app.show_context_menu)
        self.canvas.bind("<ButtonPress-1>", self.app.start_pan)
        self.canvas.bind("<B1-Motion>", self.app.do_pan)

        if platform.system() == "Darwin":
            self.canvas.bind("<MouseWheel>", self.app.on_mouse_wheel_mac)
        else:
            self.canvas.bind("<MouseWheel>", self.app.on_mouse_wheel_pc)

        apply_font_to_tree(self)

    def _build_context_menu(self):
        self.context_menu.configure(font=get_ui_font(11))
        self.context_menu.delete(0, "end")
        self.context_menu.add_command(
            label=t("ctx.add_node", default="+ Nieuw blok toevoegen"),
            command=self.app.prompt_add_node,
        )
        self.context_menu.add_command(
            label=t("ctx.add_note", default="📝 Nieuwe notitie toevoegen"),
            command=self.app.prompt_add_note,
        )
        self.context_menu.add_command(
            label=t("ctx.reset_zoom", default="🔍 Zoom herstellen (100%)"),
            command=self.app.reset_zoom,
        )

    def show_language_menu(self):
        from i18n import load_external_locales
        load_external_locales()

        lang_menu = tk.Menu(
            self,
            tearoff=0,
            bg=get_theme_color(MENU_BG),
            fg=get_theme_color(TEXT_PRIMARY),
            activebackground=get_theme_color(BASE_BLUE),
            activeforeground=get_theme_color(TEXT_ON_BLUE),
        )

        current = get_language()
        languages = SUPPORTED_LANGUAGES or {"nl": "Nederlands", "en": "English"}

        for code, name in languages.items():
            prefix = "✓ " if code == current else "    "
            lang_menu.add_command(
                label=f"{prefix}{name} ({code.upper()})",
                command=lambda c=code: self.select_language(c),
            )

        lang_menu.update_idletasks()
        menu_h = lang_menu.winfo_reqheight() or (len(languages) * 24)
        x = self.btn_lang_toggle.winfo_rootx()
        y = max(0, self.btn_lang_toggle.winfo_rooty() - menu_h)
        try:
            lang_menu.tk_popup(x, y)
        finally:
            lang_menu.grab_release()

    def select_language(self, lang_code):
        if hasattr(self.app, "set_ui_language"):
            self.app.set_ui_language(lang_code)
        elif hasattr(self.app, "on_language_change"):
            self.app.on_language_change(lang_code)
        else:
            set_language(lang_code)
            self.app.language = lang_code
            if hasattr(self.app, "save_settings"):
                self.app.save_settings()

        if hasattr(self.app, "sidebar_frame"):
            self.app.sidebar_frame.refresh_translations()
        if hasattr(self.app, "editor_frame"):
            self.app.editor_frame.refresh_translations()
        self.refresh_translations()
        self.apply_language_font()

    def apply_language_font(self):
        family = _get_active_custom_font_family() or "Arial"

        def _walk(widget):
            try:
                current_font = widget.cget("font")
                if isinstance(current_font, ctk.CTkFont):
                    current_font.configure(family=family)
                elif isinstance(current_font, tuple) and len(current_font) >= 2:
                    size = current_font[1]
                    style = current_font[2] if len(current_font) > 2 else "normal"
                    widget.configure(font=(family, size, style))
            except Exception:
                pass
            for child in widget.winfo_children():
                _walk(child)

        _walk(self.winfo_toplevel())

    def refresh_translations(self):
        is_code_open = (
            getattr(self.app, "editor_frame", None) and self.app.editor_frame.winfo_ismapped()
        )
        self.toggle_btn.configure(
            text=t("btn.hide_code") if is_code_open else t("btn.show_code")
        )
        self.undo_render.configure(text=t("btn.undo", default="↶ Undo"))
        self.redo_render.configure(text=t("btn.redo", default="↷ Redo"))
        self.tip_pan_mode.text = t("preview.tip_pan_mode", default="Sleepmodus (Canvas verplaatsen)")
        self.tip_select_mode.text = t(
            "preview.tip_select_mode", default="Selectiemodus (Kader trekken)"
        )
        self.btn_export.configure(text=f"💾 {t('preview.btn_export', default='Exporteer')}...")
        self.tip_export.text = t(
            "preview.tip_export", default="Exporteer flowchart als afbeelding of PostScript"
        )

        is_sim = getattr(self.app, "layout_mode", "ortho") == "sim"
        self.btn_sim_mode.configure(
            text=t("btn.layout_flowchart") if is_sim else t("btn.layout_network_graph")
        )
        self.tip_sim_mode.text = t(
            "preview.tip_sim_mode",
            default="Wissel tussen Flowchart- en Network graph-weergave",
        )
        self.lbl_sim_scale.configure(
            text=t("preview.lbl_sim_node_size", default="Blokgrootte:").rstrip(":")
        )
        if hasattr(self, "btn_lang_toggle"):
            cur_code = get_language()
            self.btn_lang_toggle.configure(text=f"🌐 {cur_code.upper()}")
            self.tip_lang_toggle.text = (
                f"{t('preview.lbl_language', default='Taal')} ({get_language_display_name(cur_code)})"
            )
        self._build_context_menu()

    def update_mouse_mode_buttons(self, mode):
        """Past de fg_color aan van de pan- en selectieknoppen op basis van de gekozen modus."""
        if mode == "pan":
            self.btn_pan_mode.configure(fg_color=BLUE_LIGHT, hover_color=BLUE_LIGHT_HOVER)
            self.btn_select_mode.configure(fg_color=BLUE_DARK, hover_color=BLUE_DARK_HOVER)
        else:
            self.btn_pan_mode.configure(fg_color=BLUE_DARK, hover_color=BLUE_DARK_HOVER)
            self.btn_select_mode.configure(fg_color=BLUE_LIGHT, hover_color=BLUE_LIGHT_HOVER)

    def on_sim_node_scale_change(self, value):
        val = float(value)
        self.app.node_scale = val

        if hasattr(self, "lbl_slider_val") and self.lbl_slider_val:
            self.lbl_slider_val.configure(text=f"{val:.1f}x")

        if getattr(self.app, "current_file", None):
            content = self.app.textbox.get("1.0", "end-1c")
            self.app.render_mermaid(content)

    def update_sim_controls_visibility(self):
        layout_mode = getattr(self.app, "layout_mode", "ortho")
        if layout_mode == "sim":
            self.sim_scale_frame.place(relx=0.98, rely=0.95, anchor="se")
            self.sim_scale_frame.lift()
        else:
            self.sim_scale_frame.place_forget()

    def apply_instant_pixel_zoom(self, scale_factor):
        cx = self.canvas.winfo_width() / 2
        cy = self.canvas.winfo_height() / 2
        self.canvas.scale("all", cx, cy, scale_factor, scale_factor)
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def debounced_zoom(self, zoom_factor):
        self.app.adjust_zoom_scale_only(zoom_factor)
        self.apply_instant_pixel_zoom(zoom_factor)

        if self._zoom_timer is not None:
            self.after_cancel(self._zoom_timer)

        self._zoom_timer = self.after(200, self.app.render_flowchart)
