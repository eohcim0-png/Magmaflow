# ==============================================================================
# MAGMAFLOW - LOCAL OFFLINE FLOWCHART EDITOR & RENDER ENGINE
# ==============================================================================
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import math
import tkinter as tk
import tkinter.font as tkfont
from functools import partial
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk
from PIL import Image

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

import i18n
from i18n import (
    DEFAULT_LANGUAGE,
    canonical_color_name,
    canonical_free_line_style,
    canonical_theme_name,
    get_allowed_empty_click_keywords,
    get_direction_options,
    get_language,
    set_language,
    t,
)
import theme
from exporter import export_to_standard_mermaid
from mermaid_parser import (
    build_frontmatter,
    next_node_id,
    parse_frontmatter,
    parse_mermaid,
    parse_mermaid_document,
)
from render import RenderMixin
from sim_engine import SimulationEngine
from ui import (
    SidebarFrame,
    EditorFrame,
    PreviewFrame,
    StartWindow,
    CustomEditDialog,
    DropConnectChoiceDialog,
    AddNodeDialog,
    SubgraphEditDialog,
    BASE_BLUE,
    BLUE_HOVER,
    TEXT_PRIMARY,
    TEXT_ON_BLUE,
    TEXT_MUTED,
    MENU_BG,
    FILE_BORDER,
    get_theme_color,
    get_ui_font,
    apply_font_to_tree,
)

_RE_SYNTAX_COMMENT = re.compile(r'%%.*')
_RE_SYNTAX_KEYWORD = re.compile(r'\b(flowchart|classDef|class|TD|LR|BT|RL)\b')
_RE_SYNTAX_ARROW = re.compile(r'(-->|==>|-.->|---|~~~|--\s*.*?\s*(?:-->|==>)|-\.-\s*.*?\s*\.->)')
_RE_SYNTAX_STRING = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"')

_IGNORED_KEYSYMS = frozenset({
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
    "Meta_L", "Meta_R", "Super_L", "Super_R", "Caps_Lock", "Num_Lock",
    "Scroll_Lock", "Escape", "Tab",
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
})


def resource_path(relative_path):
    """Bepaalt het juiste pad, zowel voor de ontwikkelomgeving als de gebouwde .exe."""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


def _install_dialog_icon_patch():
    """Geeft dialoogvensters het icoon en dimt de app uitsluitend bij het startvenster."""
    if getattr(ctk.CTkToplevel, "_magmaflow_icon_patched", False):
        return
    original_init = ctk.CTkToplevel.__init__
    original_destroy = ctk.CTkToplevel.destroy

    def patched_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)

        parent = kwargs.get("master") or (args[0] if args else getattr(self, "master", None))

        if self.__class__.__name__ == "StartWindow":
            app = parent
            while app and not isinstance(app, ctk.CTk):
                app = getattr(app, "master", None)
            if app and hasattr(app, "darken_app_window"):
                self._app_ref = app
                app.darken_app_window()

        if platform.system() == "Windows":
            try:
                icon_path = resource_path(os.path.join("images", "Magmaflowfavicon.ico"))
                if os.path.exists(icon_path):
                    self.iconbitmap(icon_path)
            except Exception:
                pass

    def patched_destroy(self):
        if hasattr(self, "_app_ref") and hasattr(self._app_ref, "restore_app_window"):
            self._app_ref.restore_app_window()
        original_destroy(self)

    ctk.CTkToplevel.__init__ = patched_init
    ctk.CTkToplevel.destroy = patched_destroy
    ctk.CTkToplevel._magmaflow_icon_patched = True

_install_dialog_icon_patch()


# ==============================================================================
# HOOFDAPPLICATIE
# ==============================================================================
class MiniObsidian(RenderMixin, ctk.CTk):

    def __init__(self):
        super().__init__()

        self.language = DEFAULT_LANGUAGE
        self.vault_path = os.path.join(os.path.expanduser("~"), "MagmaFlowVault")
        if not os.path.exists(self.vault_path):
            os.makedirs(self.vault_path)

        self.config_path = os.path.join(self.vault_path, "settings.json")

        self.node_width = 220
        self.flow_direction = t("direction.td")
        self.ortho_lines = True
        self.corner_radius = 40
        self.use_classdef = True
        self.show_node_ids = False
        self.show_node_vars = True
        self.show_notes = True
        self.center_parents = True
        self.free_line_style = "Stippellijn"
        self.free_line_color = "Grijs"
        self.free_line_curve = 50
        self.settings_section_open = True
        self.free_section_open = False
        self.sort_whish = False

        self.color_options = dict(theme.EDGE_COLORS)

        self.image_cache = []
        self.node_levels = {}
        self.edge_cache = {}
        self._route_batch_cache = {}

        self.flow_direction = t("direction.td")
        self.load_settings()

        self.title(t("app.title"))
        self.geometry("1150x750")
        
        self.shapes_section_open = True
        self._dragging_shape_type = None
        self._drag_ghost_window = None

        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('magmaflow.flowchart.editor.6.03')
        except Exception:
            pass

        try:
            icon_path = resource_path(os.path.join("images", "Magmaflowfavicon.ico")).replace("\\", "/")
            self.iconbitmap(icon_path)
        except Exception as e:
            print(t("log.icon_load_failed", error=e))

        self.current_file = None
        self.parsed_nodes = {}
        self.last_node_positions = {}

        self.history = []
        self.redo_stack = []
        self.is_internal_update = False

        self.zoom_scale = 1.0
        self.pan_start_x = 0
        self.pan_start_y = 0
        self.last_click_x = 0
        self.last_click_y = 0
        self.dragging_note_id = None
        self.drag_start_x = 0
        self.drag_start_y = 0

        self._last_motion_update = 0.0
        self._last_motion_text = None
        self._last_highlighted_content = None
        self._last_rendered_content = None

        self.grid_columnconfigure(0, weight=0, minsize=400)
        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, weight=2)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar_frame = SidebarFrame(self, self)
        self.sidebar_frame.grid(row=0, column=0, sticky="nsew")

        self.editor_frame = EditorFrame(self, self)
        self.editor_frame.grid(row=0, column=1, sticky="nsew")

        self.preview_frame = PreviewFrame(self, self)
        self.preview_frame.grid(row=0, column=2, sticky="nsew")

        self.textbox = self.editor_frame.textbox
        self.setup_syntax_highlighting()
        self.canvas = self.preview_frame.canvas
        self.status_label = self.preview_frame.status_label
        self.stats_label = self.preview_frame.stats_label

        self.update_color_selection_ui()
        self.refresh_file_list()

        self.bind("<Control-z>", lambda e: self.undo())
        self.bind("<Control-y>", lambda e: self.redo())
        self.bind("<Control-Shift-Z>", lambda e: self.redo())
        self.bind("<Control-s>", lambda event: self.save_and_render())
        self.bind("<Control-n>", lambda event: self.prompt_add_node())
        self.bind("<Control-e>", lambda event: self.toggle_code_window())
        self.bind("<Control-g>", self.toggle_sleep_select_mode)
        self.bind("<Control-G>", self.toggle_sleep_select_mode)
        self.bind("<Control-d>", self.toggle_node_ids)
        self.bind("<Control-D>", self.toggle_node_ids)
        # Blokvariabelen (Ctrl+B)
        self.bind("<Control-b>", self.toggle_node_vars)
        self.bind("<Control-B>", self.toggle_node_vars)
        # Notities (Ctrl+N)
        self.bind("<Control-n>", self.toggle_notes)
        self.bind("<Control-N>", self.toggle_notes)   
        
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_press)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        self.canvas.bind("<Motion>", self.on_canvas_motion)
        # Horizontaal scrollen met Shift + scrollwiel (Windows / macOS)
        self.canvas.bind("<Shift-MouseWheel>", self._on_horizontal_scroll)

        # Horizontaal scrollen met Shift + scrollwiel (Linux)
        self.canvas.bind("<Shift-Button-4>", self._on_horizontal_scroll)
        self.canvas.bind("<Shift-Button-5>", self._on_horizontal_scroll)

        self.editor_frame.grid_remove()
        self.grid_columnconfigure(1, weight=0)

        self.editor_frame.undo_sidebar.pack_forget()
        self.editor_frame.redo_sidebar.pack_forget()

        self.preview_frame.undo_render.pack(side="left", padx=2)
        self.preview_frame.redo_render.pack(side="left", padx=2)
        self.preview_frame.toggle_btn.configure(text=t("btn.show_code"))

        self.mouse_mode = "pan"
        self.selection_rect = None
        self.selection_start_x = 0
        self.selection_start_y = 0
        self.selected_node_ids = set()
        self.lijnanim = False

        self.set_mouse_mode("pan")

        self._render_timer = None
        self.layout_mode = "ortho"
        self.sim_positions_cache = {}
        self.node_scale = 1.0

        self.bind_all("<Button-1>", self.on_global_click, add="+")
        self.after(100, lambda: StartWindow(self))

        self.update_sidebar_theme()
        self.refresh_ui_texts()
        self._last_state = self.state()
        self.bind("<Configure>", self.on_window_resize)

        self.canvas.configure(xscrollincrement=50)

    def set_ui_language(self, language_code_or_name):
        """Wijzigt de actieve UI-taal, slaat deze op in settings.json en ververst de UI."""
        normalized = set_language(language_code_or_name)
        self.language = normalized
        self.save_settings()
        self.refresh_ui_texts()

    def on_language_change(self, language_code_or_name):
        self.set_ui_language(language_code_or_name)

    def refresh_ui_texts(self):
        """Werkt alle door magmaflow.py beheerde UI-teksten bij na een taalwissel."""
        self.title(t("app.title"))

        if "LR" in self.flow_direction:
            self.flow_direction = t("direction.lr")
        elif "BT" in self.flow_direction:
            self.flow_direction = t("direction.bt")
        elif "RL" in self.flow_direction:
            self.flow_direction = t("direction.rl")
        else:
            self.flow_direction = t("direction.td")

        if hasattr(self, "sidebar_frame"):
            sf = self.sidebar_frame
            if hasattr(sf, "combo_direction"):
                try:
                    sf.combo_direction.configure(values=get_direction_options())
                    sf.combo_direction.set(self.flow_direction)
                except Exception:
                    pass
            if hasattr(sf, "lbl_free_curve"):
                sf.lbl_free_curve.configure(text=t("label.curve_value", value=int(self.free_line_curve)))
            if hasattr(sf, "lbl_radius_val"):
                sf.lbl_radius_val.configure(text=t("label.corner_radius_value", value=self.corner_radius))
            if hasattr(sf, "lbl_width_val"):
                sf.lbl_width_val.configure(text=t("label.block_width_value", value=self.node_width))
            if hasattr(sf, "refresh_language"):
                sf.refresh_language()

        if hasattr(self, "editor_frame") and hasattr(self.editor_frame, "refresh_language"):
            self.editor_frame.refresh_language()

        if hasattr(self, "preview_frame"):
            pf = self.preview_frame
            if hasattr(pf, "toggle_btn") and hasattr(self, "editor_frame"):
                btn_key = "btn.hide_code" if self.editor_frame.winfo_ismapped() else "btn.show_code"
                pf.toggle_btn.configure(text=t(btn_key))
            if hasattr(pf, "btn_sim_mode"):
                is_sim = getattr(self, "layout_mode", "ortho") == "sim"
                pf.btn_sim_mode.configure(
                    text=t("btn.layout_flowchart") if is_sim else t("btn.layout_network_graph")
                )
            if hasattr(pf, "refresh_language"):
                pf.refresh_language()

        if hasattr(self, "status_label") and hasattr(self, "mouse_mode"):
            self.set_mouse_mode(self.mouse_mode)
            
        self.update_stats_label()

    def _replace_or_add_edge_in_code(
        self, mermaid_code, src, dst, arrow_type, label="", is_free=False, comments="", color="Standaard"
    ):
        """Zoekt naar 'src <willekeurige pijl> dst' in de Mermaid-code en vervangt de pijlkeuze."""
        shape_opt = (
            r"(?:\s*(?:\(\(.*?\)\)|\(\[.*?\]\)|\[\[.*?\]\]|\[\(.*?\)\]|\{\{.*?\}\}"
            r"|\[/.*?/\]|\[\\.*?\\\]|\{.*?\}|\(.*?\)|>.*?\]|\[.*?\]))?"
            r"(?:\s*::(?::)?\w+)?"
        )
        any_arrow = (
            r"(?:--\s*[^-\n]+?\s*(?:-->|==>)"
            r"|-\.\s*[^.\n]+?\s*\.->"
            r"|(?:-->|==>|-.->|---|~~~)(?:\s*\|[^|]*\|)?)"
        )

        pattern = re.compile(
            rf"^(\s*{re.escape(src)}{shape_opt})\s*{any_arrow}\s*({re.escape(dst)}{shape_opt})(?=\s|$|;|%%)"
        )

        # Nieuwe pijl + optioneel label opbouwen
        if label and arrow_type != "~~~":
            new_arrow = f"{arrow_type}|{label}|"
        else:
            new_arrow = arrow_type

        # Comments (%%*, %% loop, color:...) opschonen en samenvoegen
        clean_comment = re.sub(r"color:\w+", "", str(comments or "")).strip()
        clean_comment = re.sub(r"^%%\s*", "", clean_comment).strip()
        comment_parts = [clean_comment] if clean_comment else []
        if is_free and "*" not in clean_comment:
            comment_parts.insert(0, "*")
        canonical_color = canonical_color_name(color) if color else "Standaard"
        if canonical_color and canonical_color != "Standaard":
            comment_parts.append(f"color:{canonical_color}")
        comment_suffix = f" %% {' '.join(comment_parts)}" if comment_parts else ""

        lines = mermaid_code.splitlines()
        replaced = False

        for i, line in enumerate(lines):
            code_part = line.split("%%", 1)[0]
            if "&" in code_part:
                continue

            match = pattern.match(code_part)
            if match:
                lines[i] = f"{match.group(1)} {new_arrow} {match.group(2)}{comment_suffix}"
                replaced = True
                break

        if not replaced:
            lines.append(f"    {src} {new_arrow} {dst}{comment_suffix}")

        return "\n".join(lines)

    @staticmethod
    def _format_node_definition(nid, ntype, label, class_name=None, img_filename="", caption=""):
        """Bouwt een gestandaardiseerde Mermaid node-definitie op."""
        class_suffix = f" ::: {class_name}" if class_name else f" ::: {ntype}"

        if ntype == "image":
            if label.startswith("img:"):
                return f'{nid}["{label}"]{class_suffix}'
            if caption:
                return f'{nid}["img:{img_filename}|{caption}"]{class_suffix}'
            return f'{nid}["img:{img_filename}"]{class_suffix}'
        if ntype == "rhombus":
            return f'{nid}{{"{label}"}}{class_suffix}'
        if ntype == "hexagon":
            return f'{nid}{{{{ "{label}" }}}}{class_suffix}'
        if ntype == "round":
            return f'{nid}("{label}"){class_suffix}'
        if ntype == "stadium":
            return f'{nid}(["{label}"]){class_suffix}'
        if ntype == "subroutine":
            return f'{nid}[["{label}"]]{class_suffix}'
        if ntype == "database":
            return f'{nid}[("{label}")]{class_suffix}'
        if ntype == "circle":
            return f'{nid}(("{label}")){class_suffix}'
        if ntype == "parallelogram":
            return f'{nid}[/{label}/]{class_suffix}'
        if ntype == "trapezoid":
            return f'{nid}[\\{label}\\]{class_suffix}'
        if ntype == "flag":
            return f'{nid}>{label}]{class_suffix}'
        return f'{nid}["{label}"]{class_suffix}'

    def toggle_sleep_select_mode(self, event=None):
        """Sneltoets Ctrl+G: Schakelt tussen sleepmodus ('pan') en selectiemodus ('select')."""
        new_mode = "select" if self.mouse_mode == "pan" else "pan"
        self.set_mouse_mode(new_mode)

    def set_mouse_mode(self, mode):
        """Stelt de muismodus in en ververst het uiterlijk van de knoppen in de toolbar."""
        self.mouse_mode = mode
        if hasattr(self, "preview_frame") and hasattr(self.preview_frame, "update_mouse_mode_buttons"):
            self.preview_frame.update_mouse_mode_buttons(mode)

        self._last_motion_text = None
        if mode == "pan":
            self.status_label.configure(text=t("status.mode_pan"), text_color="#38bdf8")
        else:
            self.status_label.configure(text=t("status.mode_select"), text_color="#38bdf8")

    def trigger_debounced_render(self, delay_ms=300):
        if self._render_timer:
            self.after_cancel(self._render_timer)
        self._render_timer = self.after(delay_ms, self._do_debounced_render)

    def _do_debounced_render(self):
        self._render_timer = None
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            if content == self._last_rendered_content:
                return
            self._last_rendered_content = content
            self.invalidate_route_cache()
            self.render_mermaid(content)

    def darken_app_window(self):
        if not hasattr(self, "_black_overlay") or self._black_overlay is None:
            self._black_overlay = ctk.CTkFrame(self, fg_color="#000000", corner_radius=0)
            self._black_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
            self._black_overlay.lift()

    def restore_app_window(self):
        if hasattr(self, "_black_overlay") and self._black_overlay:
            self._black_overlay.place_forget()

    def _ensure_flowchart_loaded(self):
        if not self.current_file:
            messagebox.showwarning(
                t("dialog.no_flowchart.title"),
                t("dialog.no_flowchart.message"),
            )
            self._last_motion_text = None
            self.status_label.configure(
                text=t("status.select_or_create_flowchart"),
                text_color="#ef4444",
            )
            return False

        if self.textbox.compare("end-1c", "==", "1.0") or not self.textbox.get("1.0", "end-1c").strip():
            messagebox.showwarning(
                t("dialog.empty_flowchart.title"),
                t("dialog.empty_flowchart.message"),
            )
            self._last_motion_text = None
            self.status_label.configure(
                text=t("status.select_or_create_flowchart"),
                text_color="#ef4444",
            )
            return False
        return True

    def on_window_resize(self, event):
        if event.widget == self:
            current_state = self.state()
            last_state = getattr(self, "_last_state", "normal")

            if current_state != last_state:
                if (current_state == "zoomed" and last_state != "zoomed") or \
                   (current_state == "normal" and last_state == "zoomed"):
                    self._last_state = current_state
                    if self.current_file and getattr(self, "layout_mode", "ortho") == "ortho":
                        self.after(50, self.fit_flowchart_to_screen)
                else:
                    self._last_state = current_state

    def update_sidebar_theme(self):
        current_mode = ctk.get_appearance_mode()
        if current_mode == "Dark":
            ui_bg = "#111827"
            inner_bg = "#1e293b"
            border_col = "#334155"
            hover_bg = "#1f2937"
        else:
            ui_bg = "#f1f5f9"
            inner_bg = "#ffffff"
            border_col = "#cbd5e1"
            hover_bg = "#e2e8f0"

        header_text = TEXT_MUTED

        if hasattr(self, "sidebar_frame"):
            sf = self.sidebar_frame
            if hasattr(sf, "settings_outer_frame"):
                sf.settings_outer_frame.configure(fg_color=ui_bg, border_color=border_col)
            if hasattr(sf, "free_container"):
                sf.free_container.configure(fg_color=inner_bg, border_color=border_col)
            if hasattr(sf, "settings_header_btn"):
                sf.settings_header_btn.configure(text_color=header_text, hover_color=hover_bg)
            if hasattr(sf, "shapes_outer_frame"):
                sf.shapes_outer_frame.configure(fg_color=ui_bg, border_color=border_col)
            if hasattr(sf, "shapes_header_btn"):
                sf.shapes_header_btn.configure(text_color=header_text, hover_color=hover_bg)

    def on_global_click(self, event):
        if self.current_file and self.textbox.compare("end-1c", "!=", "1.0"):
            return

        curr = event.widget
        while curr:
            if hasattr(self, "sidebar_frame") and curr == self.sidebar_frame:
                return
            curr = getattr(curr, "master", None)

        try:
            widget_text = event.widget.cget("text").lower()
            allowed_keywords = get_allowed_empty_click_keywords()
            if any(kw in widget_text for kw in allowed_keywords):
                return
        except Exception:
            pass

        self._last_motion_text = None
        self.status_label.configure(
            text=t("status.select_in_list_or_create"),
            text_color="#94a3b8",
        )

    def load_settings(self):
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                self.language = set_language(data.get("language", DEFAULT_LANGUAGE))
                self.ortho_lines = data.get("ortho_lines", True)
                self.corner_radius = data.get("corner_radius", 40)
                self.use_classdef = data.get("use_classdef", True)
                self.show_node_ids = data.get("show_node_ids", False)
                self.show_node_vars = data.get("show_node_vars", True)
                self.show_notes = data.get("show_notes", True)
                self.free_line_style = canonical_free_line_style(data.get("free_line_style", "Stippellijn"))
                self.free_line_color = canonical_color_name(data.get("free_line_color", "Grijs"))
                self.free_line_curve = data.get("free_line_curve", 50)
                self.settings_section_open = data.get("settings_section_open", True)
                self.free_section_open = data.get("free_section_open", False)
                self.shapes_section_open = data.get("shapes_section_open", True)
                appearance = data.get("appearance_mode", "Dark")
                ctk.set_appearance_mode(appearance)

                saved_vault = data.get("vault_path")
                if saved_vault and os.path.exists(saved_vault):
                    self.vault_path = saved_vault
                    self.config_path = os.path.join(self.vault_path, "settings.json")
            except Exception:
                pass

    def save_settings(self):
        data = {
            "language": getattr(self, "language", get_language()),
            "ortho_lines": self.ortho_lines,
            "corner_radius": self.corner_radius,
            "use_classdef": self.use_classdef,
            "show_node_ids": self.show_node_ids,
            "show_node_vars": self.show_node_vars,
            "show_notes": self.show_notes,
            "free_line_style": self.free_line_style,
            "free_line_color": self.free_line_color,
            "free_line_curve": self.free_line_curve,
            "settings_section_open": self.settings_section_open,
            "free_section_open": self.free_section_open,
            "appearance_mode": ctk.get_appearance_mode(),
            "vault_path": getattr(self, "vault_path", ""),
            "shapes_section_open": getattr(self, "shapes_section_open", True),
        }
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(t("log.save_settings_failed", error=e))

    def on_canvas_motion(self, event):
        if not self.current_file:
            return

        sim_tooltips = getattr(self, "_sim_node_tooltips", None)
        if sim_tooltips:
            current_items = self.canvas.find_withtag("current")
            found_text = None
            for item in current_items:
                if item in sim_tooltips:
                    found_text = sim_tooltips[item]
                    break

            if found_text:
                self.show_sim_tooltip(event, found_text)
            else:
                self.hide_sim_tooltip()

        now = time.monotonic()
        if now - self._last_motion_update < 0.04:
            return
        self._last_motion_update = now

        s = self.zoom_scale
        canvas_width = max(self.canvas.winfo_width(), 800)
        center_x = canvas_width // 2

        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)

        if "LR" in self.flow_direction or "RL" in self.flow_direction:
            wx = cx / s
            wy = (cy - center_x) / s
        else:
            wx = (cx - center_x) / s
            wy = cy / s

        status_text = t("status.zoom_coords", zoom=int(s * 100), x=f"{wx:.1f}", y=f"{wy:.1f}")
        if status_text != self._last_motion_text:
            self._last_motion_text = status_text
            self.status_label.configure(text=status_text, text_color="#94a3b8")

    def show_sim_tooltip(self, event, text):
        if hasattr(self, "_active_sim_tooltip_text") and self._active_sim_tooltip_text == text:
            if hasattr(self, "_active_sim_tooltip") and self._active_sim_tooltip:
                x = self.canvas.winfo_rootx() + event.x + 15
                y = self.canvas.winfo_rooty() + event.y + 15
                self._active_sim_tooltip.wm_geometry(f"+{x}+{y}")
                return

        self.hide_sim_tooltip()
        self._active_sim_tooltip_text = text

        x = self.canvas.winfo_rootx() + event.x + 15
        y = self.canvas.winfo_rooty() + event.y + 15

        self._active_sim_tooltip = tk.Toplevel(self.canvas)
        self._active_sim_tooltip.wm_overrideredirect(True)
        self._active_sim_tooltip.wm_geometry(f"+{x}+{y}")

        border_frame = ctk.CTkFrame(
            self._active_sim_tooltip,
            fg_color="#444444",
            corner_radius=2,
        )
        border_frame.pack(fill="both", expand=True)

        lbl = ctk.CTkLabel(
            border_frame,
            text=text,
            justify="left",
            fg_color="#1e293b",
            text_color="#ffffff",
            font=("Arial", 13),
            wraplength=220,
            padx=10,
            pady=8,
            corner_radius=1,
        )
        lbl.pack(padx=2, pady=2, fill="both", expand=True)

    def hide_sim_tooltip(self):
        if hasattr(self, "_active_sim_tooltip") and self._active_sim_tooltip:
            try:
                self._active_sim_tooltip.destroy()
            except Exception:
                pass
        self._active_sim_tooltip = None
        self._active_sim_tooltip_text = None

    def _apply_layout_mode(self, is_sim):
        self.layout_mode = "sim" if is_sim else "ortho"
        self.invalidate_route_cache()

        if hasattr(self, "preview_frame") and hasattr(self.preview_frame, "btn_sim_mode"):
            new_image = getattr(self, "img_ortho", None) if is_sim else getattr(self, "img_sim", None)
            new_text = t("btn.layout_flowchart") if is_sim else t("btn.layout_network_graph")
            self.preview_frame.btn_sim_mode.configure(image=new_image, text=new_text)

        if hasattr(self, "preview_frame") and self.preview_frame:
            self.preview_frame.update_sim_controls_visibility()

        if not is_sim:
            self.node_scale = 1.0
            if hasattr(self.preview_frame, "slider_sim_scale"):
                self.preview_frame.slider_sim_scale.set(1.0)
                if hasattr(self.preview_frame, "lbl_slider_val"):
                    self.preview_frame.lbl_slider_val.configure(text="1.0x")

            if self.current_file:
                self.fit_flowchart_to_screen()
        else:
            content = self.textbox.get("1.0", "end-1c") if self.current_file else ""
            doc = parse_mermaid_document(content) if content else None
            node_count = len(doc.nodes) if (doc and doc.nodes) else 1
	
	        # --- FIX ISSUE #6: Schaal node_scale op basis van het aantal nodes ---
	        # Kleine flowcharts (<= 4 nodes) starten op 0.85x - 1.0x zodat ze niet te groot ogen;
	        # grotere netwerken schalen mee tot maximaal 2.0x.
            auto_node_scale = round(min(1.0, max(0.85, math.sqrt(node_count / 6.0))), 2)
            self.node_scale = auto_node_scale
	
            if hasattr(self.preview_frame, "slider_sim_scale"):
                self.preview_frame.slider_sim_scale.set(auto_node_scale)              
            if hasattr(self.preview_frame, "lbl_slider_val"):
                self.preview_frame.lbl_slider_val.configure(text=f"{auto_node_scale:.1f}x")
            self.zoom_scale = 2.0

            if self.current_file:
                content = self.textbox.get("1.0", "end-1c")
                self._last_rendered_content = content
                doc = parse_mermaid_document(content)
                global_color = getattr(self, "_current_global_edge_color", "#38bdf8")

                self.current_sim_engine = SimulationEngine(
                    doc.nodes,
                    doc.edges,
                    global_edge_color=global_color,
                    color_options=self.color_options,
                )
                self.run_sim_animation()

    def toggle_layout_mode(self):
        is_sim = getattr(self, "layout_mode", "ortho") != "sim"
        self._apply_layout_mode(is_sim)

    def on_layout_mode_change(self):
        is_sim = bool(self.sidebar_frame.switch_layout_mode.get())
        self._apply_layout_mode(is_sim)

    def open_note_variables_dialog(self):
        if not self.current_file:
            messagebox.showwarning(t("dialog.warning"), t("dialog.open_note_first"))
            return

        filepath = os.path.join(self.vault_path, self.current_file)
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            messagebox.showerror(t("dialog.error"), t("dialog.file_read_error", error=e))
            return

        frontmatter, mermaid_code = parse_frontmatter(content)

        top = ctk.CTkToplevel(self)
        top.title(t("dialog.note_vars.title", filename=self.current_file))
        top.geometry("500x450")
        top.transient(self)
        top.attributes("-topmost", True)
        top.lift()
        top.focus_force()

        lbl_info = ctk.CTkLabel(
            top,
            text=t("dialog.note_vars.info"),
            wraplength=450,
            font=("Arial", 12, "bold"),
        )
        lbl_info.pack(pady=10, padx=15)

        entries_frame = ctk.CTkScrollableFrame(top, width=460, height=260)
        entries_frame.pack(pady=5, padx=15, fill="both", expand=True)

        row_entries = []

        def add_variable_row(key="", val=""):
            row_f = ctk.CTkFrame(entries_frame)
            row_f.pack(fill="x", pady=4, padx=5)

            k_entry = ctk.CTkEntry(row_f, placeholder_text=t("dialog.note_vars.key_placeholder"), width=180)
            k_entry.insert(0, key)
            k_entry.pack(side="left", padx=5)

            v_entry = ctk.CTkEntry(row_f, placeholder_text=t("dialog.note_vars.val_placeholder"), width=200)
            v_entry.insert(0, val)
            v_entry.pack(side="left", padx=5)

            del_btn = ctk.CTkButton(
                row_f,
                text="✕",
                width=30,
                fg_color="#ef4444",
                hover_color="#dc2626",
                command=lambda: remove_variable_row(row_f),
            )
            del_btn.pack(side="right", padx=5)

            row_entries.append((row_f, k_entry, v_entry))

        def remove_variable_row(row_frame):
            nonlocal row_entries
            row_entries = [r for r in row_entries if r[0] != row_frame]
            row_frame.destroy()

        has_mv_vars = False
        if frontmatter:
            for k, v in frontmatter.items():
                if k.startswith("MV_"):
                    add_variable_row(k[3:], v)
                    has_mv_vars = True

        if not has_mv_vars:
            add_variable_row(t("dialog.note_vars.default_key_1"), "T-01")
            add_variable_row(t("dialog.note_vars.default_key_2"), t("dialog.note_vars.default_val_2"))
            add_variable_row(t("dialog.note_vars.default_key_3"), t("dialog.note_vars.default_val_3"))

        btn_add = ctk.CTkButton(top, text=t("dialog.note_vars.add_btn"), command=lambda: add_variable_row("", ""))
        btn_add.pack(pady=5)

        def save_variables():
            new_frontmatter = {}
            system_vars = ["canvas_bg", "edge_color", "block_width", "center_parents", "sort_whish", "ortho_lines"]
            if frontmatter:
                for k, v in frontmatter.items():
                    if k in system_vars:
                        new_frontmatter[k] = v

            for _, k_entry, v_entry in row_entries:
                key = k_entry.get().strip()
                val = v_entry.get().strip()
                if key and key != "MV_":
                    if not key.startswith("MV_"):
                        key = f"MV_{key}"
                    new_frontmatter[key] = val

            new_content = build_frontmatter(new_frontmatter, mermaid_code)
            try:
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(new_content)
                self.invalidate_route_cache()
                self._last_rendered_content = new_content
                self.textbox.delete("1.0", "end")
                self.textbox.insert("1.0", new_content)
                self.highlight_code()
                self.render_mermaid(new_content)
                messagebox.showinfo(t("dialog.success"), t("dialog.note_vars.saved"))
                top.destroy()
            except Exception as e:
                messagebox.showerror(t("dialog.error"), t("dialog.file_save_error", error=e))

        btn_save = ctk.CTkButton(top, text=t("btn.save"), fg_color="#22c55e", hover_color="#16a34a", command=save_variables)
        btn_save.pack(pady=10)

    def setup_syntax_highlighting(self):
        self.textbox.tag_config("keyword", foreground="#38bdf8")
        self.textbox.tag_config("arrow", foreground="#f97316")
        self.textbox.tag_config("comment", foreground="#64748b")
        self.textbox.tag_config("string", foreground="#22c55e")

        def _on_key_release(event):
            if event and event.keysym in _IGNORED_KEYSYMS:
                return
            content = self.textbox.get("1.0", "end-1c")
            if content == self._last_highlighted_content:
                return
            self.highlight_code(event, content=content)
            self.trigger_debounced_render()
            self.trigger_debounced_push_state()

        self.textbox.bind("<KeyRelease>", _on_key_release)
        self.textbox.bind("<FocusOut>", lambda e: self.push_state())

    def highlight_code(self, event=None, content=None):
        if content is None:
            content = self.textbox.get("1.0", "end-1c")
        self._last_highlighted_content = content

        for tag in ("keyword", "arrow", "comment", "string"):
            self.textbox.tag_remove(tag, "1.0", "end")

        for match in _RE_SYNTAX_COMMENT.finditer(content):
            self.textbox.tag_add("comment", f"1.0 + {match.start()} chars", f"1.0 + {match.end()} chars")

        for match in _RE_SYNTAX_KEYWORD.finditer(content):
            self.textbox.tag_add("keyword", f"1.0 + {match.start()} chars", f"1.0 + {match.end()} chars")

        for match in _RE_SYNTAX_ARROW.finditer(content):
            self.textbox.tag_add("arrow", f"1.0 + {match.start()} chars", f"1.0 + {match.end()} chars")

        for match in _RE_SYNTAX_STRING.finditer(content):
            self.textbox.tag_add("string", f"1.0 + {match.start()} chars", f"1.0 + {match.end()} chars")

    def toggle_system_theme(self):
        current_mode = ctk.get_appearance_mode()
        new_mode = "Light" if current_mode == "Dark" else "Dark"
        ctk.set_appearance_mode(new_mode)

        self.save_settings()

        if new_mode == "Dark":
            ui_bg = "#111827"
            inner_bg = "#1e293b"
            border_col = "#334155"
        else:
            ui_bg = "#f1f5f9"
            inner_bg = "#ffffff"
            border_col = "#cbd5e1"

        if hasattr(self, "sidebar_frame"):
            if hasattr(self.sidebar_frame, "shapes_outer_frame"):
                self.sidebar_frame.shapes_outer_frame.configure(
                    fg_color=ui_bg, border_color=border_col
                )
            if hasattr(self.sidebar_frame, "shapes_separator"):
                self.sidebar_frame.shapes_separator.configure(fg_color=border_col)
            if hasattr(self.sidebar_frame, "shapes_header_btn"):
                self.sidebar_frame.shapes_header_btn.configure(
                    text_color=TEXT_MUTED, hover_color=BLUE_HOVER
                )
            if hasattr(self.sidebar_frame, "settings_outer_frame"):
                self.sidebar_frame.settings_outer_frame.configure(
                    fg_color=ui_bg, border_color=border_col
                )
            if hasattr(self.sidebar_frame, "free_container"):
                self.sidebar_frame.free_container.configure(
                    fg_color=inner_bg, border_color=border_col
                )
                
        if hasattr(self, "preview_frame"):
            if hasattr(self.preview_frame, "btn_theme_toggle"):
                icon = "☀" if new_mode == "Dark" else "🌙"
                self.preview_frame.btn_theme_toggle.configure(text=icon, text_color=TEXT_PRIMARY)
            if hasattr(self.preview_frame, "context_menu"):
                self.preview_frame.context_menu.configure(
                    bg=get_theme_color(MENU_BG, new_mode),
                    fg=get_theme_color(TEXT_PRIMARY, new_mode),
                    activebackground=get_theme_color(BASE_BLUE, new_mode),
                    activeforeground=get_theme_color(TEXT_ON_BLUE, new_mode),
                )

        sys_theme_name = "Dark (Standaard)" if new_mode == "Dark" else "Light"
        if hasattr(theme, "AVAILABLE_SYSTEM_THEMES") and sys_theme_name in theme.AVAILABLE_SYSTEM_THEMES:
            theme_dict = theme.AVAILABLE_SYSTEM_THEMES[sys_theme_name]
            self.canvas.configure(bg=theme_dict["canvas_bg"])
            if self.current_file:
                content = self.textbox.get("1.0", "end-1c")
                self.render_mermaid(content)

    def on_theme_change(self, theme_name):
        self.invalidate_route_cache()
        canonical_theme = canonical_theme_name(theme_name)
        self.current_theme_name = canonical_theme
        theme_data = theme.AVAILABLE_THEMES.get(canonical_theme, {})

        canvas_bg = theme_data.get("canvas_bg", "#111827")
        edge_color = theme_data.get("edge_color", "#38bdf8")
        theme_classes = {
            k: v for k, v in theme_data.items()
            if k not in ("canvas_bg", "edge_color", "font_family", "image_filter")
        }

        content = self.textbox.get("1.0", "end-1c")
        frontmatter, mermaid_body = parse_frontmatter(content)

        frontmatter["canvas_bg"] = canvas_bg
        frontmatter["edge_color"] = edge_color

        new_classdefs = "\n".join([f"    classDef {k} {v};" for k, v in theme_classes.items()])
        mermaid_body = re.sub(r'^\s*(?:%%\s*)?classDef\s+.*$', '', mermaid_body, flags=re.MULTILINE)

        flowchart_match = re.search(r'(flowchart\s+(?:TD|TB|LR|BT|RL))', mermaid_body, re.IGNORECASE)
        if flowchart_match:
            fc_str = flowchart_match.group(1)
            replacement = f"{fc_str}\n    %% {t('mermaid.section.styles')}\n{new_classdefs}"
            mermaid_body = re.sub(
                r'flowchart\s+(?:TD|TB|LR|BT|RL)',
                replacement,
                mermaid_body,
                count=1,
                flags=re.IGNORECASE,
            )

        mermaid_body = re.sub(r'\n\s*\n\s*\n', '\n\n', mermaid_body)
        new_content = build_frontmatter(frontmatter, mermaid_body)

        if hasattr(self, "sidebar_frame") and hasattr(self.sidebar_frame, "refresh_shape_palette"):
            self.sidebar_frame.refresh_shape_palette(
                mermaid_code=new_content,
                theme_name=self.current_theme_name,
            )

        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)

        if self.current_file:
            self.clean_and_format_code()
        else:
            self.push_state()
            self.highlight_code(content=new_content)

    def export_to_standard_mermaid(self):
        export_to_standard_mermaid(self)

    def toggle_settings_section(self):
        self.sidebar_frame.toggle_settings_section()

    def toggle_free_section(self):
        self.sidebar_frame.toggle_free_section()

    def on_direction_change(self, choice):
        self.invalidate_route_cache()
        self.flow_direction = choice
        if not self.current_file:
            return

        current_code = self.textbox.get("1.0", "end-1c")
        if "LR" in choice:
            dir_code = "flowchart LR"
        elif "BT" in choice:
            dir_code = "flowchart BT"
        elif "RL" in choice:
            dir_code = "flowchart RL"
        else:
            dir_code = "flowchart TD"

        updated_code = re.sub(r'flowchart\s+(TD|TB|LR|BT|RL)', dir_code, current_code, flags=re.IGNORECASE)

        if updated_code != current_code:
            self.push_state()
            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", updated_code)
            self.highlight_code(content=updated_code)
            self.save_and_render()

    def on_free_curve_change(self, value):
        new_val = int(value)
        if new_val == self.free_line_curve:
            return
        self.invalidate_route_cache()
        self.free_line_curve = new_val
        self.sidebar_frame.lbl_free_curve.configure(text=t("label.curve_value", value=self.free_line_curve))
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def on_free_style_change(self, choice):
        self.invalidate_route_cache()
        self.free_line_style = canonical_free_line_style(choice)
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def on_free_color_click(self, color_name):
        self.invalidate_route_cache()
        canonical_color = canonical_color_name(color_name)
        self.free_line_color = canonical_color
        self.update_color_selection_ui()
        self.save_settings()

        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            lines = content.splitlines()
            updated_lines = []
            in_frontmatter = False

            for idx, line in enumerate(lines):
                stripped = line.strip()
                if idx == 0 and stripped == "---":
                    in_frontmatter = True
                    updated_lines.append(line)
                    continue
                if in_frontmatter:
                    if stripped == "---":
                        in_frontmatter = False
                    updated_lines.append(line)
                    continue

                is_free_line = (
                    stripped != "---"
                    and (
                        bool(re.search(r'%%\s*\*', line))
                        or '-.->' in line
                        or ('---' in line and '-->' not in line)
                    )
                )
                if is_free_line:
                    indent = line[:len(line) - len(line.lstrip())]
                    clean_line = re.sub(r'%%\s*color:[^\s%]+', '', line).strip()
                    if canonical_color != "Standaard":
                        line = f"{indent}{clean_line} %% color:{canonical_color}"
                    else:
                        line = f"{indent}{clean_line}"
                updated_lines.append(line)

            new_content = "\n".join(updated_lines)
            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", new_content)
            self.highlight_code(content=new_content)
            self.save_and_render()

    def update_color_selection_ui(self):
        for name, btn in self.sidebar_frame.color_btn_widgets.items():
            if canonical_color_name(name) == self.free_line_color:
                btn.configure(border_width=3, border_color="#ffffff")
            else:
                btn.configure(border_width=2, border_color="#1e293b")

    def on_classdef_switch_change(self):
        self.invalidate_route_cache()
        self.use_classdef = bool(self.sidebar_frame.switch_classdef.get())
        self.save_settings()
        if self.current_file:
            self.clean_and_format_code()

    def on_node_ids_switch_change(self):
        self.show_node_ids = bool(self.sidebar_frame.switch_node_ids.get())
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)
            
    def toggle_node_ids(self, event=None):
        """Sneltoets Ctrl+D: Schakelt het tonen van blok-ID's aan of uit."""
        if self.show_node_ids:
            self.sidebar_frame.switch_node_ids.deselect()
        else:
            self.sidebar_frame.switch_node_ids.select()
        self.on_node_ids_switch_change()
        return "break"
       
    def toggle_node_vars(self, event=None):
        """Sneltoets Ctrl+B: Schakelt het tonen van blokvariabelen aan of uit."""
        if self.show_node_vars:
            self.sidebar_frame.switch_node_vars.deselect()
        else:
            self.sidebar_frame.switch_node_vars.select()
        self.on_node_vars_switch_change()
        return "break"

    def toggle_notes(self, event=None):
        """Sneltoets Ctrl+M: Schakelt het tonen van notities aan of uit."""
        if self.show_notes:
            self.sidebar_frame.switch_notes.deselect()
        else:
            self.sidebar_frame.switch_notes.select()
        self.on_notes_switch_change()
        return "break"

    def on_node_vars_switch_change(self):
        self.show_node_vars = bool(self.sidebar_frame.switch_node_vars.get())
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def on_notes_switch_change(self):
        self.show_notes = bool(self.sidebar_frame.switch_notes.get())
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def on_center_parents_switch_change(self):
        if getattr(self, "is_internal_update", False):
            return
        self.invalidate_route_cache()
        self.center_parents = bool(self.sidebar_frame.switch_center_parents.get())
        self.update_frontmatter_property("center_parents", self.center_parents)

    def on_sort_whish_switch_change(self):
        if getattr(self, "is_internal_update", False):
            return
        self.invalidate_route_cache()
        self.sort_whish = bool(self.sidebar_frame.switch_sort_whish.get())
        self.update_frontmatter_property("sort_whish", self.sort_whish)

    def update_frontmatter_property(self, key, value):
        if not self.current_file:
            return
        current_code = self.textbox.get("1.0", "end-1c")
        frontmatter, mermaid_code = parse_frontmatter(current_code)

        frontmatter[key] = value
        new_content = build_frontmatter(frontmatter, mermaid_code)

        self.is_internal_update = True
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)
        self.is_internal_update = False

        self.highlight_code(content=new_content)
        self.save_and_render()

    def on_line_style_change(self):
        if getattr(self, "is_internal_update", False):
            return
        self.invalidate_route_cache()
        self.ortho_lines = bool(self.sidebar_frame.switch_ortho.get())
        self.update_frontmatter_property("ortho_lines", self.ortho_lines)
        if self.current_file or self.textbox.compare("end-1c", "!=", "1.0"):
            self.clean_and_format_code()

    def on_radius_change(self, value):
        new_val = int(value)
        if new_val == self.corner_radius:
            return
        self.invalidate_route_cache()
        self.corner_radius = new_val
        self.sidebar_frame.lbl_radius_val.configure(text=t("label.corner_radius_value", value=self.corner_radius))
        self.save_settings()
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def on_width_change(self, value):
        new_val = int(value)
        if new_val == self.node_width:
            return
        self.invalidate_route_cache()
        self.node_width = new_val
        self.sidebar_frame.lbl_width_val.configure(text=t("label.block_width_value", value=self.node_width))

        if self.current_file:
            self.update_frontmatter_property("block_width", self.node_width)

    def open_vault_folder_in_os(self):
        if not os.path.exists(self.vault_path):
            os.makedirs(self.vault_path)

        system = platform.system()
        try:
            if system == "Windows":
                os.startfile(self.vault_path)
            elif system == "Darwin":
                subprocess.Popen(["open", self.vault_path])
            else:
                subprocess.Popen(["xdg-open", self.vault_path])
        except Exception as e:
            print(t("log.open_folder_failed", error=e))

    def change_vault(self):
        new_path = ctk.filedialog.askdirectory(title=t("dialog.select_vault_folder"))
        if new_path:
            self.invalidate_route_cache()
            self.vault_path = new_path
            self.config_path = os.path.join(self.vault_path, "settings.json")

            self.load_settings()
            self.save_settings()
            self.refresh_ui_texts()

            self.current_file = None
            self._last_rendered_content = None
            self._last_highlighted_content = None
            if hasattr(self, "textbox"):
                self.textbox.delete("1.0", "end")
            if hasattr(self, "canvas"):
                self.canvas.delete("all")

            self.refresh_file_list()

    def clean_and_format_code(self):
        if not self._ensure_flowchart_loaded():
            return

        self.invalidate_route_cache()
        current_code = self.textbox.get("1.0", "end-1c")
        if not current_code.strip():
            return

        self.push_state()

        if "---" in current_code:
            parts = current_code.split("---", 2)
            if len(parts) >= 3:
                fm_text = parts[1]
                if not self.use_classdef:
                    fm_text = re.sub(r'^\s*canvas_bg\s*:', '%%canvas_bg:', fm_text, flags=re.MULTILINE)
                    fm_text = re.sub(r'^\s*%%\s*canvas_bg\s*:', '%%canvas_bg:', fm_text, flags=re.MULTILINE)
                else:
                    fm_text = re.sub(r'^\s*%%\s*canvas_bg\s*:', 'canvas_bg:', fm_text, flags=re.MULTILINE)
                current_code = f"---{fm_text}---{parts[2]}"

        frontmatter, mermaid_body = parse_frontmatter(current_code)

        classdef_lines = []
        note_lines = []
        node_var_lines = []
        for line in mermaid_body.splitlines():
            stripped = line.strip()
            clean_line = stripped.lstrip("%").strip()

            if clean_line.startswith("classDef"):
                if not self.use_classdef:
                    classdef_lines.append(f"    %% {clean_line}")
                else:
                    classdef_lines.append(f"    {clean_line}")
            elif stripped.startswith("%% note:"):
                note_lines.append(f"    {stripped}")
            elif stripped.startswith("%% node_var:"):
                node_var_lines.append(f"    {stripped}")

        current_theme_name = getattr(self, "current_theme_name", "Standaard")
        theme_classes = theme.AVAILABLE_THEMES.get(current_theme_name, theme.AVAILABLE_THEMES["Standaard"])
        if not classdef_lines and self.use_classdef:
            for c_name, c_props in theme_classes.items():
                if c_name not in ("canvas_bg", "edge_color", "font_family", "image_filter"):
                    classdef_lines.append(f"    classDef {c_name} {c_props};")
        elif not classdef_lines and not self.use_classdef:
            for c_name, c_props in theme_classes.items():
                if c_name not in ("canvas_bg", "edge_color", "font_family", "image_filter"):
                    classdef_lines.append(f"    %% classDef {c_name} {c_props};")

        doc = parse_mermaid_document(current_code)
        nodes = doc.nodes
        edges = doc.edges
        subgraphs = doc.subgraphs

        subgraph_lines = []
        for sub_id, sub_data in subgraphs.items():
            sub_label = str(sub_data.get("label", sub_id)).strip('"\'')
            subgraph_lines.append(f'    subgraph {sub_id} [{sub_label}]')

            sub_node_ids = sub_data.get("nodes", [])
            if sub_node_ids:
                sub_node_set = set(sub_node_ids)
                sub_out_edges = {}
                sub_in_degree = {n: 0 for n in sub_node_ids}

                for src, _, dst, _, _, _, _, _, _ in edges:
                    if src in sub_node_set and dst in sub_node_set:
                        sub_out_edges.setdefault(src, []).append(dst)
                        sub_in_degree[dst] = sub_in_degree.get(dst, 0) + 1

                sub_roots = [n for n in sub_node_ids if sub_in_degree.get(n, 0) == 0] or [sub_node_ids[0]]
                ordered_sub_nodes = []
                visited_sub_nodes = set()

                def traverse_sub(n):
                    if n in visited_sub_nodes or n not in sub_node_set:
                        return
                    visited_sub_nodes.add(n)
                    ordered_sub_nodes.append(n)
                    for nxt in sub_out_edges.get(n, []):
                        traverse_sub(nxt)

                for r in sub_roots:
                    traverse_sub(r)
                for nid in sub_node_ids:
                    if nid not in visited_sub_nodes:
                        ordered_sub_nodes.append(nid)

                sub_node_ids = ordered_sub_nodes

            for nid in sub_node_ids:
                if nid in nodes:
                    subgraph_lines.append(f'        {nid}')

            subgraph_lines.append('    end')
            subgraph_lines.append('')

        node_lines = [
            "    " + self._format_node_definition(
                nid,
                data["type"],
                data["label"],
                class_name=data.get("class") or data["type"],
                img_filename=data.get("img_filename", ""),
                caption=data.get("caption", ""),
            )
            for nid, data in nodes.items()
        ]

        out_edges_map = {}
        for edge in edges:
            out_edges_map.setdefault(edge[0], []).append(edge)

        all_nodes = list(nodes.keys())
        dst_set = {e[2] for e in edges}
        roots = [n for n in all_nodes if n not in dst_set]
        if not roots and all_nodes:
            roots = [all_nodes[0]]

        ordered_edges = []
        visited_edges = set()

        def traverse_branch(node):
            for edge in out_edges_map.get(node, []):
                edge_key = (edge[0], edge[1], edge[2], edge[4])
                if edge_key not in visited_edges:
                    visited_edges.add(edge_key)
                    ordered_edges.append(edge)
                    traverse_branch(edge[2])

        for r in roots:
            traverse_branch(r)

        for edge in edges:
            edge_key = (edge[0], edge[1], edge[2], edge[4])
            if edge_key not in visited_edges:
                visited_edges.add(edge_key)
                ordered_edges.append(edge)

        edge_lines = []
        seen_edge_keys = set()
        for src, label, dst, is_free, arrow_type, is_struct, edge_color, is_ort, raw_comment in ordered_edges:
            key = (src, label, dst, arrow_type)
            if key in seen_edge_keys:
                continue
            seen_edge_keys.add(key)

            clean_comm = str(raw_comment or "")
            has_free_tag = is_free or bool(re.search(r'%%\s*\*', clean_comm))
            has_loop_tag = bool(re.search(r'\bloop\b', clean_comm, re.IGNORECASE))

            clean_comm = re.sub(r'%%\s*\*', '', clean_comm)
            clean_comm = re.sub(r'%%\s*loop\b', '', clean_comm, flags=re.IGNORECASE)
            clean_comm = re.sub(r'\bloop\b', '', clean_comm, flags=re.IGNORECASE)
            clean_comm = re.sub(r'%%\s*ort\b', '', clean_comm, flags=re.IGNORECASE)
            clean_comm = re.sub(r'%%\s*straight\b', '', clean_comm, flags=re.IGNORECASE)
            clean_comm = re.sub(r'%%\s*color:\w+', '', clean_comm, flags=re.IGNORECASE)
            clean_comm = re.sub(r'%%\s*%', '%%', clean_comm).strip()
            if clean_comm == "%%":
                clean_comm = ""

            comment_tags = []
            if has_free_tag:
                comment_tags.append("%%*")
            if not self.ortho_lines:
                comment_tags.append("%% straight")
            if has_loop_tag:
                comment_tags.append("%% loop")

            canonical_edge_color = canonical_color_name(edge_color) if edge_color else "Standaard"
            if canonical_edge_color and canonical_edge_color != "Standaard":
                comment_tags.append(f"%% color:{canonical_edge_color}")

            parts = []
            if clean_comm:
                cleaned_text = clean_comm.lstrip('%').strip()
                if cleaned_text:
                    parts.append(f"%% {cleaned_text}")
            if comment_tags:
                parts.append(" ".join(comment_tags))

            comment_suffix = f" {' '.join(parts)}" if parts else ""

            if label:
                edge_lines.append(f"    {src} {arrow_type}|{label}| {dst}{comment_suffix}")
            else:
                edge_lines.append(f"    {src} {arrow_type} {dst}{comment_suffix}")

        if "LR" in self.flow_direction:
            dir_code = "flowchart LR"
        elif "BT" in self.flow_direction:
            dir_code = "flowchart BT"
        elif "RL" in self.flow_direction:
            dir_code = "flowchart RL"
        else:
            dir_code = "flowchart TD"

        formatted_mermaid = [
            "```mermaid",
            dir_code,
            "    %% ==========================",
            f"    %% {t('mermaid.section.styles')}",
            "    %% ==========================",
        ]
        formatted_mermaid.extend(classdef_lines)

        if subgraph_lines:
            formatted_mermaid.extend([
                "",
                "    %% ==========================",
                f"    %% {t('mermaid.section.subgraphs')}",
                "    %% ==========================",
            ])
            formatted_mermaid.extend(subgraph_lines)

        if note_lines:
            formatted_mermaid.extend([
                "    %% ==========================",
                f"    %% {t('mermaid.section.notes')}",
                "    %% ==========================",
            ])
            formatted_mermaid.extend(note_lines)

        formatted_mermaid.extend([
            "",
            "    %% ==========================",
            f"    %% {t('mermaid.section.nodes')}",
            "    %% ==========================",
        ])
        formatted_mermaid.extend(node_lines)
        if node_var_lines:
            formatted_mermaid.extend([
                "",
                "    %% ==========================",
                f"    %% {t('mermaid.section.node_vars')}",
                "    %% ==========================",
            ])
            formatted_mermaid.extend(node_var_lines)
        formatted_mermaid.extend([
            "",
            "    %% ==========================",
            f"    %% {t('mermaid.section.edges')}",
            "    %% ==========================",
        ])
        formatted_mermaid.extend(edge_lines)
        formatted_mermaid.append("```")

        new_mermaid_code = "\n".join(formatted_mermaid)
        new_content = build_frontmatter(frontmatter, new_mermaid_code)

        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)
        self.highlight_code(content=new_content)
        self.save_and_render()
        self._last_motion_text = None
        self.status_label.configure(text=t("status.code_cleaned"), text_color="#0284c7")

    def push_state(self):
        if getattr(self, "is_internal_update", False):
            return
        content = self.textbox.get("1.0", "end-1c")

        if not self.history or self.history[-1] != content:
            if len(self.history) >= 2 and self.history[-2] == content:
                self.history.pop()
            else:
                self.history.append(content)
            self.redo_stack.clear()
            if len(self.history) > 50:
                self.history.pop(0)

    def _write_content_to_file(self, content):
        if not self.current_file:
            return
        filepath = os.path.join(self.vault_path, self.current_file)
        if os.path.exists(filepath):
            try:
                shutil.copyfile(filepath, filepath + ".bak")
            except Exception as e:
                print(t("log.bak_create_failed", error=e))
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)

    def trigger_debounced_push_state(self, delay_ms=1000):
        if hasattr(self, "_push_state_timer") and self._push_state_timer:
            try:
                self.after_cancel(self._push_state_timer)
            except Exception:
                pass
        self._push_state_timer = self.after(delay_ms, self._do_debounced_push_state)

    def _do_debounced_push_state(self):
        self._push_state_timer = None
        if not getattr(self, "is_internal_update", False):
            self.push_state()

    def _restore_history_state(self, state_text, status_msg):
        self.invalidate_route_cache()
        try:
            cursor_pos = self.textbox.index("insert")
            yview = self.textbox.yview()
        except Exception:
            cursor_pos = "1.0"
            yview = (0.0, 1.0)

        self.is_internal_update = True
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", state_text)
        self.highlight_code(content=state_text)

        try:
            self.textbox.mark_set("insert", cursor_pos)
            self.textbox.yview_moveto(yview[0])
        except Exception:
            pass

        self.after_idle(lambda: setattr(self, 'is_internal_update', False))
        self._write_content_to_file(state_text)
        self._last_rendered_content = state_text
        self.render_mermaid(state_text)
        self._last_motion_text = None
        self.status_label.configure(text=status_msg, text_color="#38bdf8")

    def undo(self):
        if len(self.history) > 1:
            current = self.history.pop()
            self.redo_stack.append(current)
            self._restore_history_state(self.history[-1], t("status.undo_done"))

    def redo(self):
        if self.redo_stack:
            next_state = self.redo_stack.pop()
            self.history.append(next_state)
            self._restore_history_state(next_state, t("status.redo_done"))

    def adjust_zoom_scale_only(self, factor_or_func):
        if callable(factor_or_func):
            factor_or_func()
        else:
            self.zoom_scale *= factor_or_func
        min_zoom = 0.05 if getattr(self, "layout_mode", "ortho") == "sim" else 0.2
        self.zoom_scale = max(min_zoom, min(self.zoom_scale, 5.0))

    def animate_spring_curve(self, target_curve, current_curve=None):
        if hasattr(self, "_anim_after_id") and self._anim_after_id:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
        self._anim_after_id = None

        if not getattr(self, "lijnanim", True):
            self.invalidate_route_cache()
            self.free_line_curve = target_curve
            self._animating_curve = False
            self._spring_velocity = 0.0

            if hasattr(self.sidebar_frame, 'slider_free_curve'):
                self.sidebar_frame.slider_free_curve.configure(command=lambda _: None)
                self.sidebar_frame.slider_free_curve.set(target_curve)
                self.sidebar_frame.slider_free_curve.configure(command=self.on_slider_curve_change)

            if hasattr(self.sidebar_frame, 'lbl_free_curve'):
                self.sidebar_frame.lbl_free_curve.configure(text=t("label.curve_value", value=int(target_curve)))

            if self.current_file:
                content = self.textbox.get("1.0", "end-1c")
                self.render_mermaid(content)
            return

        if current_curve is None:
            current_curve = self.free_line_curve

        if not hasattr(self, "_animating_curve") or not self._animating_curve:
            self._spring_velocity = 0.0

        self._animating_curve = True

        stiffness = 0.9
        damping = 0.65

        force = (target_curve - current_curve) * stiffness
        self._spring_velocity = (self._spring_velocity + force) * damping
        current_curve += self._spring_velocity

        self.free_line_curve = current_curve

        if hasattr(self.sidebar_frame, 'lbl_free_curve'):
            self.sidebar_frame.lbl_free_curve.configure(text=t("label.curve_value", value=int(round(current_curve))))

        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

        if abs(target_curve - current_curve) > 0.02 or abs(self._spring_velocity) > 0.02:
            self._anim_after_id = self.after(33, lambda: self.animate_spring_curve(target_curve, current_curve))
        else:
            self.invalidate_route_cache()
            self.free_line_curve = target_curve
            self._spring_velocity = 0.0
            self._animating_curve = False
            self._anim_after_id = None

            if hasattr(self.sidebar_frame, 'slider_free_curve'):
                self.sidebar_frame.slider_free_curve.configure(command=lambda _: None)
                self.sidebar_frame.slider_free_curve.set(target_curve)
                self.sidebar_frame.slider_free_curve.configure(command=self.on_slider_curve_change)

            if self.current_file:
                content = self.textbox.get("1.0", "end-1c")
                self.render_mermaid(content)

    def on_slider_curve_change(self, value):
        self.invalidate_route_cache()
        self.animate_spring_curve(target_curve=int(value))

    def toggle_code_window(self):
        if self.editor_frame.winfo_ismapped():
            self.editor_frame.grid_remove()
            self.grid_columnconfigure(1, weight=0)

            self.editor_frame.undo_sidebar.pack_forget()
            self.editor_frame.redo_sidebar.pack_forget()

            self.preview_frame.undo_render.pack(side="left", padx=2)
            self.preview_frame.redo_render.pack(side="left", padx=2)
            self.preview_frame.toggle_btn.configure(text=t("btn.show_code"))
        else:
            self.editor_frame.grid()
            self.grid_columnconfigure(1, weight=1)

            self.preview_frame.undo_render.pack_forget()
            self.preview_frame.redo_render.pack_forget()

            self.editor_frame.undo_sidebar.pack(side="left", padx=2)
            self.editor_frame.redo_sidebar.pack(side="left", padx=2)
            self.preview_frame.toggle_btn.configure(text=t("btn.hide_code"))

    def show_context_menu(self, event):
        if getattr(self, '_subgraph_dialog_active', False) or getattr(self, '_node_dialog_active', False):
            return "break"
        if getattr(self, "layout_mode", "ortho") == "sim":
            return
        self.last_click_x = self.canvas.canvasx(event.x)
        self.last_click_y = self.canvas.canvasy(event.y)
        self.preview_frame.context_menu.tk_popup(event.x_root, event.y_root)

    def start_pan(self, event):
        clicked_items = self.canvas.find_withtag("current")
        if any("note" in self.canvas.gettags(item) for item in clicked_items):
            return
        self.canvas.scan_mark(event.x, event.y)

    def do_pan(self, event):
        if self.dragging_note_id:
            return
        self.canvas.scan_dragto(event.x, event.y, gain=1)

    def prompt_add_note(self):
        dialog = ctk.CTkInputDialog(text=t("dialog.new_note.prompt"), title=t("dialog.new_note.title"))
        text = dialog.get_input()
        if text:
            self.push_state()
            s = self.zoom_scale
            canvas_width = max(self.canvas.winfo_width(), 800)
            center_x = canvas_width // 2

            is_horizontal = ("LR" in self.flow_direction or "RL" in self.flow_direction)
            if is_horizontal:
                wx = self.last_click_x / s
                wy = (self.last_click_y - center_x) / s
            else:
                wx = (self.last_click_x - center_x) / s
                wy = self.last_click_y / s

            current_code = self.textbox.get("1.0", "end-1c")
            nodes, _, _, notes = parse_mermaid(current_code)
            counter = 1
            while f"NOTE_{counter}" in notes or f"NOTE_{counter}" in nodes:
                counter += 1
            note_id = f"NOTE_{counter}"

            note_line = f"    %% note: {note_id} | x:{wx:.1f} | y:{wy:.1f} | {text}"

            if "```" in current_code:
                last_backticks = current_code.rfind("```")
                current_code = current_code[:last_backticks] + note_line + "\n" + current_code[last_backticks:]
            else:
                current_code += "\n" + note_line

            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", current_code)
            self.clean_and_format_code()

    def start_drag_note(self, event, note_id):
        self.dragging_note_id = note_id
        self._note_was_dragged = False
        self.drag_start_x = self.canvas.canvasx(event.x)
        self.drag_start_y = self.canvas.canvasy(event.y)
        self._note_drag_origin_x = self.drag_start_x
        self._note_drag_origin_y = self.drag_start_y

    def do_drag_note(self, event):
        if not self.dragging_note_id:
            return
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        dx = cx - self.drag_start_x
        dy = cy - self.drag_start_y
        if dx == 0 and dy == 0:
            return

        self._note_was_dragged = True
        self.drag_start_x = cx
        self.drag_start_y = cy
        self.canvas.move(self.dragging_note_id, dx, dy)

    def end_drag_note(self, event):
        if not self.dragging_note_id:
            return
        note_id = self.dragging_note_id
        self.dragging_note_id = None

        if not getattr(self, "_note_was_dragged", False):
            return

        total_dx = self.drag_start_x - getattr(self, "_note_drag_origin_x", self.drag_start_x)
        total_dy = self.drag_start_y - getattr(self, "_note_drag_origin_y", self.drag_start_y)
        s = self.zoom_scale or 1.0

        current_code = self.textbox.get("1.0", "end-1c")
        match = re.search(
            rf'%%\s*note:\s*{re.escape(note_id)}\s*\|\s*x:\s*([-+]?\d*\.?\d+)\s*\|\s*y:\s*([-+]?\d*\.?\d+)',
            current_code,
        )
        if match:
            wx = float(match.group(1)) + (total_dx / s)
            wy = float(match.group(2)) + (total_dy / s)
            self.update_note_coordinates(note_id, wx, wy)

    def update_note_coordinates(self, note_id, wx, wy):
        current_code = self.textbox.get("1.0", "end-1c")
        lines = current_code.splitlines()
        updated_lines = []
        pattern = re.compile(rf'(%%\s*note:\s*{re.escape(note_id)}\s*\|\s*x:)[^|]+(\|\s*y:)[^|]+(\|.*)')

        for line in lines:
            match = pattern.search(line)
            if match:
                rest = line.split('|', 3)[3] if len(line.split('|')) >= 4 else ""
                new_line = f"    %% note: {note_id} | x:{wx:.1f} | y:{wy:.1f} |{rest}"
                updated_lines.append(new_line)
            else:
                updated_lines.append(line)

        new_code = "\n".join(updated_lines)
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_code)
        self.clean_and_format_code()

    def edit_note(self, note_id, current_text):
        dialog = ctk.CTkInputDialog(text=t("dialog.edit_note.prompt"), title=t("dialog.edit_note.title"))
        new_text = dialog.get_input()
        if new_text is not None:
            self.push_state()
            current_code = self.textbox.get("1.0", "end-1c")
            lines = current_code.splitlines()
            updated_lines = []
            for line in lines:
                if f"note: {note_id}" in line:
                    if new_text.strip() == "":
                        continue
                    parts = line.split('|')
                    if len(parts) >= 4:
                        new_line = f"{parts[0]}|{parts[1]}|{parts[2]}| {new_text}"
                        updated_lines.append(new_line)
                        continue
                updated_lines.append(line)
            new_code = "\n".join(updated_lines)
            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", new_code)
            self.clean_and_format_code()

    def _get_canvas_anchor(self):
        """Geeft het middelpunt (cx, cy) van de eerste zichtbare node (of fallback bbox)."""
        for nid in getattr(self, "parsed_nodes", ()):
            bbox = self.canvas.bbox(nid)
            if bbox:
                return (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
        bbox = self.canvas.bbox("all")
        if bbox:
            return (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
        return None

    def _apply_padded_scrollregion_and_view(self, target_view_x, target_view_y, canvas_width, canvas_height):
        bbox = self.canvas.bbox("all")
        if not bbox:
            return
        bx1, by1, bx2, by2 = bbox
        padx = max(bx2 - bx1, canvas_width * 2)
        pady = max(by2 - by1, canvas_height * 2)
        sr_x1, sr_y1 = bx1 - padx, by1 - pady
        sr_x2, sr_y2 = bx2 + padx, by2 + pady
        self.canvas.configure(scrollregion=(sr_x1, sr_y1, sr_x2, sr_y2))

        sr_w = sr_x2 - sr_x1
        sr_h = sr_y2 - sr_y1
        if sr_w > 0:
            self.canvas.xview_moveto((target_view_x - sr_x1) / sr_w)
        if sr_h > 0:
            self.canvas.yview_moveto((target_view_y - sr_y1) / sr_h)

    def adjust_zoom(self, factor, event=None):
        old_scale = self.zoom_scale

        is_sim = getattr(self, "layout_mode", "ortho") == "sim"
        min_scale = 0.05 if is_sim else 0.2
        bbox = self.canvas.bbox("all")
        if bbox:
            content_w = (bbox[2] - bbox[0]) / old_scale
            content_h = (bbox[3] - bbox[1]) / old_scale
            canvas_w = max(self.canvas.winfo_width() - 80, 200)
            canvas_h = max(self.canvas.winfo_height() - 80, 200)
            if content_w > 0 and content_h > 0:
                scale_fit_w = canvas_w / content_w
                scale_fit_h = canvas_h / content_h
                min_scale = max(0.05 if is_sim else 0.15, min(scale_fit_w, scale_fit_h))

        new_scale = max(min_scale, min(5.0, old_scale * factor))
        if new_scale == old_scale:
            return

        actual_factor = new_scale / old_scale
        self.zoom_scale = new_scale

        canvas_width = max(self.canvas.winfo_width(), 800)
        canvas_height = max(self.canvas.winfo_height(), 600)

        if event is not None and hasattr(event, "x_root") and hasattr(event, "y_root"):
            mx = event.x_root - self.canvas.winfo_rootx()
            my = event.y_root - self.canvas.winfo_rooty()
        elif event is not None:
            mx, my = event.x, event.y
        else:
            mx, my = canvas_width / 2.0, canvas_height / 2.0

        zoom_x = self.canvas.canvasx(mx)
        zoom_y = self.canvas.canvasy(my)

        self.canvas.scale("all", zoom_x, zoom_y, actual_factor, actual_factor)
        self.canvas.itemconfigure("image_node", state="hidden")

        if not hasattr(self, "_zoom_orig_fonts"):
            self._zoom_orig_fonts = {}

        all_items = self.canvas.find_all()
        if len(all_items) <= 600:
            new_line_width = max(0.5, 2.5 * self.zoom_scale)
            thick_line_width = new_line_width * 2.0
            new_border_width = max(0.5, 2.0 * self.zoom_scale)

            for item in all_items:
                item_type = self.canvas.type(item)
                if item_type == "text":
                    if item not in self._zoom_orig_fonts:
                        f_obj = tkfont.Font(font=self.canvas.itemcget(item, "font"))
                        base_size = abs(f_obj.cget("size")) / old_scale
                        self._zoom_orig_fonts[item] = (
                            f_obj.cget("family"),
                            base_size,
                            f_obj.cget("weight"),
                            f_obj.cget("slant"),
                        )
                    family, base_size, weight, slant = self._zoom_orig_fonts[item]
                    new_size = max(2, int(round(base_size * self.zoom_scale)))
                    self.canvas.itemconfigure(item, font=(family, new_size, weight, slant))
                elif item_type == "line":
                    line_w = thick_line_width if "thick_line" in self.canvas.gettags(item) else new_line_width
                    self.canvas.itemconfigure(item, width=line_w)
                elif item_type in ("rectangle", "polygon", "oval"):
                    self.canvas.itemconfigure(item, width=new_border_width)

        # Houd (zoom_x, zoom_y) op exact dezelfde schermpositie (mx, my) na update van scrollregion
        self._apply_padded_scrollregion_and_view(zoom_x - mx, zoom_y - my, canvas_width, canvas_height)

        zoom_text = t("status.zoom_only", zoom=int(self.zoom_scale * 100))
        self._last_motion_text = zoom_text
        self.status_label.configure(text=zoom_text, text_color="#94a3b8")

        if hasattr(self, "_zoom_timer") and self._zoom_timer:
            self.after_cancel(self._zoom_timer)
        self._zoom_timer = self.after(200, self._finish_zoom_render)

    def _finish_zoom_render(self):
        self._zoom_timer = None
        if not self.current_file:
            return

        # Meet waar de anker-node nu op het scherm staat vóór het hertekenen
        old_anchor = self._get_canvas_anchor()
        screen_offset = None
        if old_anchor is not None:
            screen_offset = (
                old_anchor[0] - self.canvas.canvasx(0),
                old_anchor[1] - self.canvas.canvasy(0),
            )

        content = self.textbox.get("1.0", "end-1c")
        self._zoom_orig_fonts = {}
        self.render_mermaid(content)
        self.canvas.update_idletasks()

        # Lijn het viewport zo uit dat de anker-node op exact dezelfde schermpositie terugkomt
        new_anchor = self._get_canvas_anchor()
        if screen_offset is not None and new_anchor is not None:
            canvas_width = max(self.canvas.winfo_width(), 800)
            canvas_height = max(self.canvas.winfo_height(), 600)
            target_view_x = new_anchor[0] - screen_offset[0]
            target_view_y = new_anchor[1] - screen_offset[1]
            self._apply_padded_scrollregion_and_view(target_view_x, target_view_y, canvas_width, canvas_height)

    def on_mouse_wheel_pc(self, event):
        if event.state & 0x0004:
            factor = 1.15 if event.delta > 0 else 0.85
            self.adjust_zoom(factor, event=event)
        else:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def on_mouse_wheel_mac(self, event):
        if event.state & 0x0004:
            factor = 1.15 if event.delta > 0 else 0.85
            self.adjust_zoom(factor, event=event)
        else:
            self.canvas.yview_scroll(int(-1 * event.delta), "units")

    def reset_zoom(self):
        self.zoom_scale = 1.0
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def render_flowchart(self):
        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

    def fit_flowchart_to_screen(self):
        old_zoom = self.zoom_scale
        self.zoom_scale = 1.0
        content = self.textbox.get("1.0", "end-1c")
        self._last_rendered_content = content
        self.render_mermaid(content)

        self.canvas.update_idletasks()
        bbox = self.canvas.bbox("all")
        if not bbox:
            self.zoom_scale = old_zoom
            return

        canvas_width = self.canvas.winfo_width()
        canvas_height = self.canvas.winfo_height()
        content_width = bbox[2] - bbox[0]
        content_height = bbox[3] - bbox[1]

        if content_width <= 0 or content_height <= 0 or canvas_width <= 1 or canvas_height <= 1:
            self.zoom_scale = old_zoom
            return

        padding = 80
        scale_x = (canvas_width - padding) / content_width
        scale_y = (canvas_height - padding) / content_height

        scale = max(0.2, min(5.0, min(scale_x, scale_y, 1.0)))

        self.zoom_scale = scale
        self.regular_fit_scale = scale

        if abs(scale - 1.0) > 1e-6:
            self.render_mermaid(content)
            self.canvas.update_idletasks()

            new_bbox = self.canvas.bbox("all")
            if new_bbox:
                nx1, ny1, nx2, ny2 = new_bbox
                content_cx = (nx1 + nx2) / 2
                content_cy = (ny1 + ny2) / 1.55

                dx = (canvas_width / 2) - content_cx
                dy = (canvas_height / 2) - content_cy

                self.canvas.move("all", dx, dy)
                self.canvas.config(scrollregion=self.canvas.bbox("all"))

        self.center_flowchart()

    def export_canvas(self):
        if not self.current_file:
            messagebox.showwarning(t("dialog.warning"), t("dialog.open_file_to_export"))
            return

        file_path = filedialog.asksaveasfilename(
            defaultextension=".ps",
            filetypes=[(t("dialog.export_ps.filetype"), "*.ps")],
            title=t("dialog.export_ps.title"),
        )
        if not file_path:
            return

        dx, dy = 0, 0
        bbox = None
        try:
            self.canvas.update_idletasks()
            bbox = self.canvas.bbox("all")
            if bbox:
                padding = 80
                dx = -bbox[0] + padding
                dy = -bbox[1] + padding
                self.canvas.move("all", dx, dy)
                self.canvas.update_idletasks()
                new_bbox = self.canvas.bbox("all")
                width = int(new_bbox[2] + padding)
                height = int(new_bbox[3] + padding)
            else:
                width = max(int(self.canvas.winfo_width()), 1000)
                height = max(int(self.canvas.winfo_height()), 1000)

            self.canvas.postscript(
                file=file_path,
                colormode='color',
                x=0,
                y=0,
                width=width,
                height=height,
                pagewidth=width,
                pageheight=height,
            )
            if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                messagebox.showinfo(t("dialog.success"), t("dialog.export_ps.saved", path=file_path))
            else:
                messagebox.showerror(t("dialog.error"), t("dialog.export_ps.empty"))
        except Exception as e:
            messagebox.showerror(t("dialog.error"), t("dialog.export_failed", error=e))
        finally:
            if bbox and (dx != 0 or dy != 0):
                try:
                    self.canvas.move("all", -dx, -dy)
                    self.canvas.update_idletasks()
                except Exception:
                    pass

    def open_full_image(self, path):
        if not os.path.isfile(path):
            messagebox.showerror(t("dialog.error"), t("dialog.image.not_found", path=path))
            return

        top = ctk.CTkToplevel(self)
        top.title(t("dialog.image.title"))
        top.geometry("800x800")
        top.resizable(True, True)
        top.transient(self)
        top.attributes("-topmost", True)
        top.lift()
        top.focus_force()

        try:
            pil_img = Image.open(path)
            display_img = pil_img.copy()
            display_img.thumbnail((760, 740), Image.Resampling.LANCZOS)
            disp_w, disp_h = display_img.size

            ctk_img = ctk.CTkImage(light_image=display_img, dark_image=display_img, size=(disp_w, disp_h))
            self.image_cache.append(ctk_img)

            lbl = ctk.CTkLabel(top, text="", image=ctk_img)
            lbl.pack(fill="both", expand=True, padx=20, pady=20)
        except Exception as e:
            messagebox.showerror(t("dialog.error"), t("dialog.image.load_failed", error=e))

    def prompt_add_node(self, target_node_id=None):
        if target_node_id is not None:
            self._node_dialog_active = True

        try:
            self.invalidate_route_cache()
            available = {nid: data["label"] for nid, data in self.parsed_nodes.items()}
            node_types = {nid: data["type"] for nid, data in self.parsed_nodes.items()}

            dialog = AddNodeDialog(self, available, node_types, target_node_id)

            if dialog.result:
                self.push_state()
                dialog_label = dialog.result["label"]
                caption_text = dialog.result.get("caption", "")
                node_type = dialog.result["node_type"]
                parent_id = dialog.result["parent_id"]
                is_split = dialog.result.get("is_split", False)
                arrow_label = dialog.result["arrow_label"]
                edge_type = dialog.result["edge_type"]

                if node_type == "image":
                    source_path = dialog_label
                    assets_dir = os.path.join(self.vault_path, "assets")
                    os.makedirs(assets_dir, exist_ok=True)

                    filename = os.path.basename(source_path)
                    if not filename:
                        return

                    dest_path = os.path.join(assets_dir, filename)
                    try:
                        shutil.copy(source_path, dest_path)
                    except Exception as e:
                        print(t("log.image_copy_failed", error=e))

                    new_label_content = f"img:{filename}|{caption_text}" if caption_text else f"img:{filename}"
                else:
                    new_label_content = dialog_label

                current_code = self.textbox.get("1.0", "end-1c")
                nodes, edges, _, _ = parse_mermaid(current_code)

                new_node_defs = []
                new_edge_defs = []

                parent_edges = [
                    e for e in edges
                    if e[0] == parent_id and not e[3] and e[4] in ["-->", "~~~"]
                ] if parent_id else []

                if node_type == "rhombus":
                    r_id = next_node_id(set(nodes.keys()))
                    new_node_defs.append(self._format_node_definition(r_id, "rhombus", new_label_content, class_name="rhombus"))

                    current_ids_set = set(nodes.keys()) | {r_id}
                    ja_id = next_node_id(current_ids_set)
                    current_ids_set.add(ja_id)
                    nee_id = next_node_id(current_ids_set)

                    new_node_defs.extend([
                        self._format_node_definition(ja_id, "rect", t("node.default.yes_action"), class_name="rect"),
                        self._format_node_definition(nee_id, "rect", t("node.default.no_action"), class_name="rect"),
                    ])

                    new_edge_defs.append(f"    {r_id} -->|{t('edge.default.yes')}| {ja_id}")
                    new_edge_defs.append(f"    {r_id} -->|{t('edge.default.no')}| {nee_id}")

                    if parent_id:
                        if len(parent_edges) == 1 and not is_split:
                            old_src, old_label, old_dst = parent_edges[0][0], parent_edges[0][1], parent_edges[0][2]
                            edge_p_to_n = f"    {old_src} {edge_type}|{arrow_label}| {r_id}" if arrow_label else (
                                f"    {old_src} {edge_type}|{old_label}| {r_id}" if old_label else f"    {old_src} {edge_type} {r_id}"
                            )
                            new_edge_defs.insert(0, edge_p_to_n)
                            new_edge_defs.append(f"    {r_id} --> {old_dst}")
                        else:
                            edge_line = f"    {parent_id} {edge_type}|{arrow_label}| {r_id}" if arrow_label else f"    {parent_id} {edge_type} {r_id}"
                            new_edge_defs.insert(0, edge_line)

                    new_id = r_id
                else:
                    new_id = next_node_id(set(nodes.keys()))
                    effective_type = "rect" if node_type == "image" else node_type
                    new_node_defs.append(
                        self._format_node_definition(new_id, effective_type, new_label_content, class_name=effective_type)
                    )

                    if parent_id:
                        if len(parent_edges) == 1 and not is_split:
                            old_src, old_label, old_dst = parent_edges[0][0], parent_edges[0][1], parent_edges[0][2]
                            edge_p_to_n = f"    {old_src} {edge_type}|{arrow_label}| {new_id}" if arrow_label else (
                                f"    {old_src} {edge_type}|{old_label}| {new_id}" if old_label else f"    {old_src} {edge_type} {new_id}"
                            )
                            new_edge_defs.append(edge_p_to_n)
                            new_edge_defs.append(f"    {new_id} --> {old_dst}")
                        else:
                            edge_line = f"    {parent_id} {edge_type}|{arrow_label}| {new_id}" if arrow_label else f"    {parent_id} {edge_type} {new_id}"
                            new_edge_defs.append(edge_line)

                lines = current_code.splitlines()
                updated_lines = []
                replaced_edge = False
                node_inserted = False

                for line in lines:
                    if parent_id and len(parent_edges) == 1 and not is_split and not replaced_edge:
                        old_src, old_label, old_dst = parent_edges[0][0], parent_edges[0][1], parent_edges[0][2]
                        pattern = (
                            r'^\s*' + re.escape(old_src)
                            + r'\s*(?:-->|--\s*.*?\s*-->|-.->|-(?:\s*.*?\s*)\.->|---|~~~)'
                            + r'\s*(?:\|[^|]*\|)?\s*' + re.escape(old_dst)
                            + r'\s*(?:::\S[^\s%]*)?\s*(?:%%.*)?$'
                        )
                        if re.match(pattern, line):
                            edge_p_to_n = f"    {old_src} {edge_type}|{arrow_label}| {new_id}" if arrow_label else (
                                f"    {old_src} {edge_type}|{old_label}| {new_id}" if old_label else f"    {old_src} {edge_type} {new_id}"
                            )
                            updated_lines.append(edge_p_to_n)
                            if node_type != "rhombus":
                                updated_lines.append(f"    {new_id} --> {old_dst}")
                            replaced_edge = True
                            continue

                    updated_lines.append(line)

                    if parent_id and not node_inserted and re.search(r'^\s*' + re.escape(parent_id) + r'\b', line):
                        for nd in new_node_defs:
                            updated_lines.append(f"    {nd}")
                        node_inserted = True

                if not node_inserted and new_node_defs:
                    for nd in new_node_defs:
                        updated_lines.append(f"    {nd}")

                if (not parent_id or len(parent_edges) != 1 or is_split) and new_edge_defs:
                    updated_lines.extend(new_edge_defs)

                current_code = "\n".join(updated_lines)

                self.textbox.delete("1.0", "end")
                self.textbox.insert("1.0", current_code)
                self.clean_and_format_code()
        finally:
            if target_node_id is not None:
                self.after(300, lambda: setattr(self, '_node_dialog_active', False))

    def refresh_file_list(self):
        for widget in self.sidebar_frame.file_list_frame.winfo_children():
            widget.destroy()

        files = [f for f in os.listdir(self.vault_path) if f.endswith(".md")]
        for file in files:
            is_selected = (file == self.current_file)
            btn = ctk.CTkButton(
                self.sidebar_frame.file_list_frame,
                text=f"📄 {file}",
                anchor="w",
                fg_color=BASE_BLUE if is_selected else "transparent",
                hover_color=BLUE_HOVER if is_selected else ("#e2e8f0", "#334155"),
                text_color=TEXT_ON_BLUE if is_selected else TEXT_PRIMARY,
                border_width=1 if is_selected else 0,
                border_color="#555555",
                command=lambda f=file: self.open_file(f),
            )
            btn.pack(fill="x", pady=2)

    def create_new_file(self):
        self.invalidate_route_cache()
        self.refresh_file_list()
        dialog = ctk.CTkInputDialog(text=t("dialog.new_flowchart.prompt"), title=t("dialog.new_flowchart.title"))
        name = dialog.get_input()
        if name:
            filename = f"{name}.md"
            filepath = os.path.join(self.vault_path, filename)

            if os.path.exists(filepath):
                messagebox.showerror(t("dialog.error"), t("dialog.new_flowchart.exists"))
                return

            default_text = (
                "---\n"
                f"{t('template.frontmatter_timestamp_key')}: T-01\n"
                "---\n"
                "```mermaid\n"
                "flowchart TD\n"
                "    %% ==========================\n"
                f"    %% {t('mermaid.section.styles')}\n"
                "    %% ==========================\n"
                "    classDef subgraph fill:#1e293b,stroke:#334155,stroke-width:2px,color:#38bdf8;\n"
                "    classDef start fill:#14532d,stroke:#4ade80,stroke-width:2px,color:#ffffff;\n"
                "    classDef rect fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#ffffff;\n"
                "    classDef image fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#ffffff;\n"
                "    classDef rhombus fill:#854d0e,stroke:#eab308,stroke-width:2px,color:#ffffff;\n"
                "    classDef parallelogram fill:#0f766e,stroke:#2dd4bf,stroke-width:2px,color:#ffffff;\n"
                "    classDef round fill:#581c87,stroke:#a855f7,stroke-width:2px,color:#ffffff;\n"
                "    classDef stadium fill:#7f1d1d,stroke:#ef4444,stroke-width:2px,color:#ffffff;\n"
                "    classDef circle fill:#581c87,stroke:#a855f7,stroke-width:2px,color:#ffffff;\n"
                "    classDef subroutine fill:#312e81,stroke:#818cf8,stroke-width:2px,color:#ffffff;\n"
                "    classDef database fill:#065f46,stroke:#34d399,stroke-width:2px,color:#ffffff;\n"
                "    classDef hexagon fill:#701a75,stroke:#e879f9,stroke-width:2px,color:#ffffff;\n"
                "    classDef trapezoid fill:#7c2d12,stroke:#fb923c,stroke-width:2px,color:#ffffff;\n"
                "    classDef flag fill:#14532d,stroke:#4ade80,stroke-width:2px,color:#ffffff;\n\n"
                
                "    %% ==========================\n"
                f"    %% {t('mermaid.section.nodes')}\n"
                "    %% ==========================\n"
                f'    A(["{t("template.node.start")}"]) ::: start\n'
                f'    B{{{{ "{t("template.node.situation")}" }}}} ::: hexagon\n'
                f'    C{{"{t("template.node.question")}"}} ::: rhombus\n'
                f'    D["{t("template.node.action_yes")}"] ::: rect\n'
                f'    E["{t("template.node.action_no")}"] ::: rect\n\n'
                "    %% ==========================\n"
                f"    %% {t('mermaid.section.edges')}\n"
                "    %% ==========================\n"
                "    A --> B\n"
                "    B --> C\n"
                f"    C -- {t('edge.default.yes')} --> D\n"
                f"    C -- {t('edge.default.no')} --> E\n"
                "```"
            )
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(default_text)

            self.refresh_file_list()
            self.open_file(filename)

    def open_file(self, filename):
        self.invalidate_route_cache()

        self.layout_mode = "ortho"
        self.node_scale = 1.0
        if hasattr(self, "preview_frame") and hasattr(self.preview_frame, "slider_sim_scale"):
            self.preview_frame.slider_sim_scale.set((1.0 - 0.01) / (7.5 - 0.01))

        if hasattr(self, "current_sim_engine"):
            delattr(self, "current_sim_engine")
        if hasattr(self.sidebar_frame, "switch_layout_mode"):
            self.sidebar_frame.switch_layout_mode.deselect()

        if hasattr(self, "preview_frame") and hasattr(self.preview_frame, "btn_sim_mode"):
            self.preview_frame.btn_sim_mode.configure(
                image=getattr(self, "img_sim", None),
                text=t("btn.layout_network_graph"),
            )

        if hasattr(self, "preview_frame") and self.preview_frame:
            self.preview_frame.update_sim_controls_visibility()

        self.current_file = filename

        filepath = os.path.join(self.vault_path, filename)
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        frontmatter, mermaid_code = parse_frontmatter(content)

        raw_bg = frontmatter.get("canvas_bg") or frontmatter.get("%%canvas_bg") or "#111827"
        canvas_bg = str(raw_bg).replace("%%", "").strip()
        if not canvas_bg.startswith("#"):
            canvas_bg = "#111827"

        self.canvas.configure(bg=canvas_bg)

        matched_theme = "Standaard"
        raw_edge_color = frontmatter.get("edge_color") or frontmatter.get("%%edge_color")

        rect_fill_match = re.search(r'classDef\s+rect\s+fill:\s*([^,\s]+)', mermaid_code, re.IGNORECASE)
        file_rect_fill = rect_fill_match.group(1).strip().lower() if rect_fill_match else None

        for t_name, t_data in theme.AVAILABLE_THEMES.items():
            if t_data.get("canvas_bg", "").lower() != canvas_bg.lower():
                continue
            if raw_edge_color and t_data.get("edge_color", "").lower() != raw_edge_color.lower():
                continue
            if file_rect_fill and "rect" in t_data and file_rect_fill not in t_data["rect"].lower():
                continue

            matched_theme = t_name
            break

        self.current_theme_name = matched_theme
        current_theme_dict = theme.AVAILABLE_THEMES.get(matched_theme, {})

        self._current_global_edge_color = (
            frontmatter.get("edge_color")
            or current_theme_dict.get("edge_color")
            or self.color_options.get(getattr(self, 'free_line_color', 'Standaard'), "#38bdf8")
        )

        if hasattr(self, "sidebar_frame") and hasattr(self.sidebar_frame, "combo_theme"):
            self.sidebar_frame.combo_theme.set(matched_theme)
            
        if hasattr(self, "sidebar_frame") and hasattr(self.sidebar_frame, "refresh_shape_palette"):
            self.sidebar_frame.refresh_shape_palette(
                mermaid_code=content,
                theme_name=self.current_theme_name,
            )

        if hasattr(self, "update_sidebar_theme"):
            self.update_sidebar_theme()

        self.is_internal_update = True

        cp_raw = frontmatter.get("center_parents", True)
        self.center_parents = cp_raw if isinstance(cp_raw, bool) else (str(cp_raw).lower() == "true")
        if self.center_parents:
            self.sidebar_frame.switch_center_parents.select()
        else:
            self.sidebar_frame.switch_center_parents.deselect()

        sw_raw = frontmatter.get("sort_whish", False)
        self.sort_whish = sw_raw if isinstance(sw_raw, bool) else (str(sw_raw).lower() == "true")
        if self.sort_whish:
            self.sidebar_frame.switch_sort_whish.select()
        else:
            self.sidebar_frame.switch_sort_whish.deselect()

        ortho_raw = frontmatter.get("ortho_lines", True)
        self.ortho_lines = ortho_raw if isinstance(ortho_raw, bool) else (str(ortho_raw).lower() == "true")
        if self.ortho_lines:
            self.sidebar_frame.switch_ortho.select()
        else:
            self.sidebar_frame.switch_ortho.deselect()

        self.is_internal_update = False

        bw_val = frontmatter.get("block_width", 220)
        try:
            self.node_width = int(bw_val)
        except (ValueError, TypeError):
            self.node_width = 220

        if hasattr(self, "sidebar_frame") and hasattr(self.sidebar_frame, "slider_width"):
            self.sidebar_frame.slider_width.set(self.node_width)
        if hasattr(self.sidebar_frame, "lbl_width_val"):
            self.sidebar_frame.lbl_width_val.configure(text=t("label.block_width_value", value=self.node_width))

        if re.search(r'flowchart\s+LR', content, re.IGNORECASE):
            self.flow_direction = t("direction.lr")
        elif re.search(r'flowchart\s+BT', content, re.IGNORECASE):
            self.flow_direction = t("direction.bt")
        elif re.search(r'flowchart\s+RL', content, re.IGNORECASE):
            self.flow_direction = t("direction.rl")
        elif re.search(r'flowchart\s+(TD|TB)', content, re.IGNORECASE):
            self.flow_direction = t("direction.td")

        self.sidebar_frame.combo_direction.set(self.flow_direction)

        self.history.clear()
        self.redo_stack.clear()
        self.history.append(content)

        self.is_internal_update = True
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", content)
        self.is_internal_update = False

        self.highlight_code(content=content)
        self.fit_flowchart_to_screen()
        self.refresh_file_list()

    def save_and_render(self):
        self.invalidate_route_cache()
        if not self.current_file:
            return

        anchor_state = self._capture_viewport_anchor()
        self.push_state()
        content = self.textbox.get("1.0", "end-1c")
        self._last_rendered_content = content
        self._write_content_to_file(content)
        self.render_mermaid(content)
        self._restore_viewport_anchor(anchor_state)

    def edit_node_text(self, node_id, old_text):
        if getattr(self, "layout_mode", "ortho") == "sim":
            return
        self.invalidate_route_cache()
        current_code = self.textbox.get("1.0", "end-1c")
        nodes, edges, _, _ = parse_mermaid(current_code)
        frontmatter, _ = parse_frontmatter(current_code)

        related_edges = [e for e in edges if e[0] == node_id or e[2] == node_id]
        all_nodes_summary = {nid: data["label"] for nid, data in nodes.items()}
        is_root_node = (node_id == "A")

        current_vars = nodes.get(node_id, {}).get("vars", {})
        initial_node_type = nodes.get(node_id, {}).get("type", "rect")
        filtered_note_keys = [k for k in frontmatter.keys() if k.startswith("MV_")] if frontmatter else []

        dialog = CustomEditDialog(
            self,
            title=t("dialog.edit_node.title", node_id=node_id),
            prompt=t("dialog.edit_node.prompt", node_id=node_id),
            current_node_id=node_id,
            initial_text=old_text,
            related_edges=related_edges,
            all_nodes=all_nodes_summary,
            is_root=is_root_node,
            initial_vars=current_vars,
            note_keys=filtered_note_keys,
            initial_node_type=initial_node_type,
        )

        if dialog.action == "delete":
            self.push_state()
            parents = [e for e in edges if e[2] == node_id]
            children = [e for e in edges if e[0] == node_id]

            node_ref_pattern = re.compile(r'\b' + re.escape(node_id) + r'\b')
            new_lines = [
                line for line in current_code.splitlines()
                if not node_ref_pattern.search(line)
            ]

            replacement_edges = []
            for p_info in parents:
                p_src, p_label = p_info[0], p_info[1]
                for c_info in children:
                    c_label, c_dst = c_info[1], c_info[2]
                    label = p_label or c_label
                    if label:
                        replacement_edges.append(f"    {p_src} -->|{label}| {c_dst}")
                    else:
                        replacement_edges.append(f"    {p_src} --> {c_dst}")

            updated_code = "\n".join(new_lines)
            if replacement_edges:
                insertion = "\n" + "\n".join(replacement_edges)
                if "```" in updated_code:
                    last_backticks = updated_code.rfind("```")
                    updated_code = updated_code[:last_backticks] + insertion + "\n" + updated_code[last_backticks:]
                else:
                    updated_code += insertion

            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", updated_code)
            self.clean_and_format_code()

        elif dialog.action == "save":
            self.push_state()
            new_node_type = getattr(dialog, "selected_node_type", initial_node_type)

            collected_vars = getattr(dialog, "collected_vars", {})
            if collected_vars:
                var_items_str = ", ".join([f"{k}: {v}" for k, v in collected_vars.items()])
                var_comment = f"    %% node_var: {node_id} | {var_items_str}"
            else:
                var_comment = ""

            var_pattern = re.compile(rf'%%\s*node_var:\s*{re.escape(node_id)}\b[^\n]*')
            has_var_comment = bool(var_pattern.search(current_code))

            if has_var_comment:
                if var_comment:
                    current_code = var_pattern.sub(var_comment.strip(), current_code)
                else:
                    lines = [l for l in current_code.splitlines() if not var_pattern.search(l)]
                    current_code = "\n".join(lines)
            elif var_comment:
                if "```" in current_code:
                    last_bt = current_code.rfind("```")
                    current_code = current_code[:last_bt] + var_comment + "\n" + current_code[last_bt:]
                else:
                    current_code += "\n" + var_comment

            # 1. Verwijderde verbindingen eerst weghalen uit current_code
            if getattr(dialog, "deleted_edges", None):
                any_arrow_del = (
                    r"(?:--\s*[^-\n]+?\s*(?:-->|==>)"
                    r"|-\.\s*[^.\n]+?\s*\.->"
                    r"|(?:-->|==>|-.->|---|~~~)(?:\s*\|[^|]*\|)?)"
                )
                lines = current_code.splitlines()
                for del_edge in dialog.deleted_edges:
                    d_src, d_dst = del_edge[0], del_edge[2]
                    del_re = re.compile(
                        rf"^\s*{re.escape(d_src)}\s*{any_arrow_del}\s*{re.escape(d_dst)}(?=\s|$|;|%%)"
                    )
                    lines = [
                        ln for ln in lines
                        if "&" in ln.split("%%", 1)[0] or not del_re.match(ln.split("%%", 1)[0])
                    ]
                current_code = "\n".join(lines)

            # 2. Bestaande pijlen bijwerken of nieuwe toevoegen
            orig_straight_dict = {
                (e[0], e[2]): bool(re.search(r"\bstraight\b", e[8], re.IGNORECASE))
                for e in edges
            }
            for edge in dialog.modified_edges:
                src, lbl_val, dst, is_free, arrow_type, clean_comments, color_val = edge[:7]
                if orig_straight_dict.get((src, dst), False) and not re.search(
                    r"\bstraight\b", str(clean_comments or ""), re.IGNORECASE
                ):
                    clean_comments = f"{clean_comments} %% straight".strip()

                current_code = self._replace_or_add_edge_in_code(
                    current_code,
                    src=src,
                    dst=dst,
                    arrow_type=arrow_type,
                    label=lbl_val,
                    is_free=is_free,
                    comments=clean_comments,
                    color=color_val,
                )

            updated_code = current_code

            if dialog.result is not None and (dialog.result != old_text.strip() or new_node_type != initial_node_type):
                clean_label = dialog.result.strip().replace("\n", "<br>")
                new_def = self._format_node_definition(
                    node_id,
                    new_node_type,
                    clean_label,
                    class_name=new_node_type,
                    img_filename=nodes.get(node_id, {}).get("img_filename", ""),
                    caption=nodes.get(node_id, {}).get("caption", ""),
                )

                # Matcht uitsluitend een echte node-definitie met vormhaakjes,
                # zodat een losse referentie binnen een 'subgraph ... end' blok wordt overgeslagen.
                node_def_regex = re.compile(
                    r'^\s*' + re.escape(node_id)
                    + r'\s*(?:\(\(.*?\)\)|\(\[.*?\]\)|\[\[.*?\]\]|\[\(.*?\)\]|\{\{.*?\}\}|\[/.*?/\]|\[\\.*?\\\]|\{.*?\}|\(.*?\)|>.*?\]|\[.*?\])'
                    + r'(?:\s*::(?::)?\s*\w+)?\s*$'
                )

                lines = updated_code.splitlines()
                new_lines = []
                node_line_replaced = False
                for line in lines:
                    if not node_line_replaced and node_def_regex.match(line):
                        new_lines.append(f"    {new_def}")
                        node_line_replaced = True
                    else:
                        new_lines.append(line)

                if not node_line_replaced:
                    # Fallback als de node nog geen eigen definitieregel met vorm had:
                    # voeg hem netjes vóór de sluitende ``` in.
                    inserted = False
                    for i in range(len(new_lines) - 1, -1, -1):
                        if new_lines[i].strip().startswith("```"):
                            new_lines.insert(i, f"    {new_def}")
                            inserted = True
                            break
                    if not inserted:
                        new_lines.append(f"    {new_def}")

                updated_code = "\n".join(new_lines)

            self.textbox.delete("1.0", "end")
            self.textbox.insert("1.0", updated_code)
            self.clean_and_format_code()

    def show_selection_menu(self, event):
        """Toont een compact contextmenu met opties voor de geselecteerde nodes."""
        if not self.selected_node_ids:
            return

        menu = tk.Menu(
            self,
            tearoff=0,
            font=get_ui_font(11),
            bg=get_theme_color(MENU_BG),
            fg=get_theme_color(TEXT_PRIMARY),
            activebackground=get_theme_color(BASE_BLUE),
            activeforeground=get_theme_color(TEXT_ON_BLUE),
        )
        menu.add_command(label=t("menu.selection.delete"), command=self.delete_selected_nodes)
        menu.add_command(label=t("menu.selection.create_subgraph"), command=self.create_subgraph_from_selection)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def delete_selected_nodes(self):
        """Verwijdert de geselecteerde nodes in één doorgang, behoudt de verbindingen en verwijdert de labels."""
        if not self.selected_node_ids:
            return

        current_code = self.textbox.get("1.0", "end-1c")
        doc = parse_mermaid_document(current_code)
        nodes, edges = doc.nodes, doc.edges

        to_delete = set(self.selected_node_ids) & set(nodes.keys())
        if not to_delete:
            self.canvas.delete("selection_box")
            self.canvas.delete("selection_highlight")
            self.selected_node_ids.clear()
            return

        self.push_state()

        out_map = {}
        in_map = {}
        for e in edges:
            src, dst = e[0], e[2]
            out_map.setdefault(src, []).append(dst)
            in_map.setdefault(dst, []).append(src)

        surviving_parents = set()
        for nid in to_delete:
            for p in in_map.get(nid, []):
                if p not in to_delete:
                    surviving_parents.add(p)

        replacement_edges = []
        seen_replacements = set()
        for p in surviving_parents:
            stack = [nxt for nxt in out_map.get(p, []) if nxt in to_delete]
            visited_del = set()
            while stack:
                curr = stack.pop()
                if curr in visited_del:
                    continue
                visited_del.add(curr)
                for nxt in out_map.get(curr, []):
                    if nxt in to_delete:
                        stack.append(nxt)
                    elif nxt != p and (p, nxt) not in seen_replacements:
                        seen_replacements.add((p, nxt))
                        replacement_edges.append(f"    {p} --> {nxt}")

        remove_pattern = re.compile(r'\b(?:' + '|'.join(re.escape(n) for n in to_delete) + r')\b')
        new_lines = [
            line for line in current_code.splitlines()
            if not remove_pattern.search(line)
        ]

        updated_code = "\n".join(new_lines)
        if replacement_edges:
            insertion = "\n" + "\n".join(replacement_edges)
            if "```" in updated_code:
                last_backticks = updated_code.rfind("```")
                updated_code = updated_code[:last_backticks] + insertion + "\n" + updated_code[last_backticks:]
            else:
                updated_code += insertion

        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", updated_code)

        self.canvas.delete("selection_box")
        self.canvas.delete("selection_highlight")
        self.selected_node_ids.clear()
        self.clean_and_format_code()

    def create_subgraph_from_selection(self):
        """Groepeert de geselecteerde nodes in een nieuwe subgraph."""
        if not self.selected_node_ids:
            return

        dialog = ctk.CTkInputDialog(
            text=t("dialog.new_subgraph.prompt"),
            title=t("dialog.new_subgraph.title"),
        )
        dialog.after(20, lambda: apply_font_to_tree(dialog))
        title = dialog.get_input() or t("dialog.new_subgraph.default_title")
        
        self.push_state()
        current_code = self.textbox.get("1.0", "end-1c")

        doc = parse_mermaid_document(current_code)
        existing_sgs = doc.subgraphs
        counter = 1
        while f"sg{counter}" in existing_sgs:
            counter += 1
        sg_id = f"sg{counter}"

        subgraph_lines = [f"    subgraph {sg_id} [{title}]"]
        for nid in sorted(self.selected_node_ids):
            subgraph_lines.append(f"        {nid}")
        subgraph_lines.extend(["    end", ""])

        insertion = "\n".join(subgraph_lines)

        if "```" in current_code:
            last_backticks = current_code.rfind("```")
            current_code = current_code[:last_backticks] + "\n" + insertion + current_code[last_backticks:]
        else:
            current_code += "\n" + insertion

        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", current_code)
        self.canvas.delete("selection_box")
        self.canvas.delete("selection_highlight")
        self.selected_node_ids.clear()
        self.clean_and_format_code()

    def run_sim_animation(self):
        if getattr(self, "layout_mode", "ortho") != "sim" or not hasattr(self, "current_sim_engine"):
            return

        still_running = self.current_sim_engine.step()

        if hasattr(self, "canvas") and self.canvas.winfo_width() > 1:
            pos = self.current_sim_engine.positions
            if pos:
                min_x = min(p[0] for p in pos.values())
                max_x = max(p[0] for p in pos.values())
                min_y = min(p[1] for p in pos.values())
                max_y = max(p[1] for p in pos.values())
                content_w = max_x - min_x + 300
                content_h = max_y - min_y + 300

                canvas_w = self.canvas.winfo_width()
                canvas_h = self.canvas.winfo_height()

                needed_scale_x = canvas_w / max(1, content_w)
                needed_scale_y = canvas_h / max(1, content_h)
                target_auto_scale = min(needed_scale_x, needed_scale_y)

                if target_auto_scale < self.zoom_scale and target_auto_scale >= 0.05:
                    self.zoom_scale = max(0.05, target_auto_scale)

        if self.current_file:
            content = self.textbox.get("1.0", "end-1c")
            self.render_mermaid(content)

        if still_running:
            if hasattr(self, "_sim_anim_timer") and self._sim_anim_timer:
                try:
                    self.after_cancel(self._sim_anim_timer)
                except Exception:
                    pass
            self._sim_anim_timer = self.after(16, self.run_sim_animation)

    def on_subgraph_clicked(self, sg_id, event=None):
        self._subgraph_dialog_active = True

        try:
            doc = parse_mermaid_document(self.textbox.get("1.0", "end-1c"))
            current_data = doc.subgraphs.get(sg_id, {})
            current_title = current_data.get('label', sg_id)

            dialog = SubgraphEditDialog(self, sg_id, current_title, event=event)

            if dialog.action == "save" and dialog.result is not None:
                self.update_mermaid_source_subgraph(sg_id, dialog.result, action="update")
                self.save_and_render()
            elif dialog.action == "delete":
                self.update_mermaid_source_subgraph(sg_id, "", action="delete")
                self.clean_and_format_code()
        finally:
            self.after(300, lambda: setattr(self, '_subgraph_dialog_active', False))

    def update_mermaid_source_subgraph(self, sg_id, new_title, action="update"):
        """Herschrijft de Mermaid-code in de editor om de subgraph titel te wijzigen of te verwijderen."""
        if not hasattr(self, "textbox"):
            return

        code = self.textbox.get("1.0", "end-1c")
        lines = code.splitlines()
        new_lines = []
        inside_target_subgraph = False
        sg_header_pattern = re.compile(
            rf"^subgraph\s+{re.escape(sg_id)}(?:\s|\[|$)", re.IGNORECASE
        )

        for line in lines:
            stripped = line.strip()
            if stripped.lower().startswith("subgraph"):
                if sg_header_pattern.match(stripped):
                    inside_target_subgraph = True
                    if action == "update":
                        indent = line[:line.index("subgraph")]
                        new_lines.append(f"{indent}subgraph {sg_id} [{new_title}]")
                    continue
                else:
                    inside_target_subgraph = False
            elif inside_target_subgraph and stripped.lower() == "end":
                inside_target_subgraph = False
                if action == "delete":
                    continue

            new_lines.append(line)

        updated_code = "\n".join(new_lines)
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", updated_code)
        self.highlight_code(content=updated_code)

    def on_canvas_press(self, event):
        if getattr(self, "_shape_click_armed", False) and getattr(self, "_dragging_shape_type", None):
            shape_type = self._dragging_shape_type
            self._finalize_shape_placement(event.x_root, event.y_root, shape_type)
            return "break"
        if self.mouse_mode == "pan":
            clicked_items = self.canvas.find_withtag("current")
            if any("note" in self.canvas.gettags(item) for item in clicked_items):
                return
            self.canvas.scan_mark(event.x, event.y)
        elif self.mouse_mode == "select":
            self.canvas.delete("selection_box")
            self.canvas.delete("selection_highlight")
            self.selected_node_ids.clear()

            self.selection_start_x = self.canvas.canvasx(event.x)
            self.selection_start_y = self.canvas.canvasy(event.y)

            self.selection_rect = self.canvas.create_rectangle(
                self.selection_start_x,
                self.selection_start_y,
                self.selection_start_x,
                self.selection_start_y,
                outline="#38bdf8",
                width=2,
                dash=(4, 4),
                tags="selection_box",
            )

    def on_canvas_drag(self, event):
        if self.mouse_mode == "pan":
            if self.dragging_note_id:
                return
            self.canvas.scan_dragto(event.x, event.y, gain=1)
        elif self.mouse_mode == "select":
            if not self.selection_rect:
                return
            cur_x = self.canvas.canvasx(event.x)
            cur_y = self.canvas.canvasy(event.y)
            self.canvas.coords(self.selection_rect, self.selection_start_x, self.selection_start_y, cur_x, cur_y)

    def on_canvas_release(self, event):
        if self.mouse_mode == "select":
            if not self.selection_rect:
                return

            box_coords = self.canvas.coords(self.selection_rect)
            self.selection_rect = None

            if len(box_coords) == 4:
                x1, y1, x2, y2 = box_coords
                min_x, max_x = min(x1, x2), max(x1, x2)
                min_y, max_y = min(y1, y2), max(y1, y2)

                overlapping_items = self.canvas.find_overlapping(min_x, min_y, max_x, max_y)

                self.selected_node_ids.clear()
                for item in overlapping_items:
                    for tag in self.canvas.gettags(item):
                        if tag in self.parsed_nodes:
                            self.selected_node_ids.add(tag)
                        elif tag.startswith("node_"):
                            nid = tag.replace("node_", "")
                            if nid in self.parsed_nodes:
                                self.selected_node_ids.add(nid)

                count = len(self.selected_node_ids)
                self._last_motion_text = None
                if count > 0:
                    self.apply_selection_highlights()
                    nodes_str = ", ".join(self.selected_node_ids)
                    self.status_label.configure(
                        text=t("status.selected_nodes", count=count, nodes=nodes_str),
                        text_color="#22c55e",
                    )
                    self.show_selection_menu(event)
                else:
                    self.canvas.delete("selection_box")
                    self.canvas.delete("selection_highlight")
                    self.status_label.configure(text=t("status.no_nodes_in_selection"), text_color="#94a3b8")

    def apply_selection_highlights(self):
        """Tekent een omlijning rondom alle geselecteerde nodes op basis van hun bounding box."""
        self.canvas.delete("selection_highlight")
        for nid in self.selected_node_ids:
            bbox = self.canvas.bbox(nid)
            if bbox:
                x1, y1, x2, y2 = bbox
                self.canvas.create_rectangle(
                    x1 - 4,
                    y1 - 4,
                    x2 + 4,
                    y2 + 4,
                    outline="#38bdf8",
                    width=2,
                    dash=(3, 3),
                    tags=("selection_highlight",),
                )

    def _on_horizontal_scroll(self, event):
        """Scrollt het canvas horizontaal bij Shift + scrollwiel."""
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            self.canvas.xview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
            self.canvas.xview_scroll(1, "units")
        return "break"
        
    def _find_nearest_higher_node(self, canvas_x, canvas_y):
        """
        Zoekt de dichtstbijzijnde node op het canvas waarvan het middelpunt
        hoger ligt (kleinere Y-waarde op het scherm) dan `canvas_y`.
        """
        best_nid = None
        best_dist = float("inf")
        best_center = None

        for nid in getattr(self, "parsed_nodes", {}):
            bbox = self.canvas.bbox(nid)
            if not bbox:
                continue
            nx = (bbox[0] + bbox[2]) / 2.0
            ny = (bbox[1] + bbox[3]) / 2.0

            # Alleen nodes die Hoger op het canvas staan dan de drop-locatie
            if ny < canvas_y:
                dist = math.hypot(nx - canvas_x, ny - canvas_y)
                if dist < best_dist:
                    best_dist = dist
                    best_nid = nid
                    best_center = (nx, ny)

        return best_nid, best_center

    def _bind_shape_place_motion(self):
        """Borgt dat verplaatsen zonder ingedrukte muisknop ook het zwevende blok en de pijllijn bijwerkt."""
        if not getattr(self, "_motion_place_bound_id", None):
            self._motion_place_bound_id = self.bind_all("<Motion>", self.do_shape_drag, add="+")
        if not getattr(self, "_esc_place_bound_id", None):
            self._esc_place_bound_id = self.bind_all("<Escape>", lambda e: self._cleanup_shape_drag(), add="+")

    def _unbind_shape_place_motion(self):
        if getattr(self, "_motion_place_bound_id", None):
            try:
                self.unbind_all("<Motion>")
                # Herstel eventuele eerdere algemene <Motion>-bindingen via re-bind indien nodig
            except Exception:
                pass
            self._motion_place_bound_id = None
        if getattr(self, "_esc_place_bound_id", None):
            try:
                self.unbind_all("<Escape>")
            except Exception:
                pass
            self._esc_place_bound_id = None

    def _cleanup_shape_drag(self):
        """Ruimt het zwevende sleep-label, de voorbeeldfijn en de klik-plaatsingsstatus netjes op."""
        self._dragging_shape_type = None
        self._dragging_shape_label = None
        self._shape_click_armed = False
        self._shape_drag_start_pos = None
        self._unbind_shape_place_motion()

        if getattr(self, "_drag_ghost_window", None):
            try:
                self._drag_ghost_window.destroy()
            except Exception:
                pass
            self._drag_ghost_window = None
        if hasattr(self, "canvas"):
            try:
                self.canvas.delete("drag_preview_line")
            except Exception:
                pass

    def start_shape_drag(self, event, shape_type, display_label):
        if not self.current_file:
            return

        # Als we al in klik-plaatsmodus zaten en opnieuw op een blokvorm klikken: wissel of annuleer netjes
        if getattr(self, "_shape_click_armed", False) and getattr(self, "_dragging_shape_type", None) == shape_type:
            self._cleanup_shape_drag()
            return

        self._cleanup_shape_drag()

        self._dragging_shape_type = shape_type
        self._dragging_shape_label = display_label
        self._shape_click_armed = False
        self._shape_drag_start_pos = (event.x_root, event.y_root)

        # Zwevend preview-venstertje tijdens slepen of verplaatsen
        self._drag_ghost_window = tk.Toplevel(self)
        self._drag_ghost_window.wm_overrideredirect(True)
        self._drag_ghost_window.attributes("-topmost", True)
        try:
            self._drag_ghost_window.attributes("-alpha", 0.85)
        except Exception:
            pass

        lbl = tk.Label(
            self._drag_ghost_window,
            text=f" {display_label} ",
            bg="#1e3a8a",
            fg="#ffffff",
            font=("Arial", 10, "bold"),
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=4,
        )
        lbl.pack()
        self._drag_ghost_window.wm_geometry(f"+{event.x_root + 12}+{event.y_root + 12}")

    def do_shape_drag(self, event):
        if not self._dragging_shape_type:
            return

        if self._drag_ghost_window:
            self._drag_ghost_window.wm_geometry(f"+{event.x_root + 12}+{event.y_root + 12}")

        self.canvas.delete("drag_preview_line")

        # Controleer of de cursor zich boven het canvas bevindt
        cx_root = self.canvas.winfo_rootx()
        cy_root = self.canvas.winfo_rooty()
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()

        if cx_root <= event.x_root <= cx_root + cw and cy_root <= event.y_root <= cy_root + ch:
            canvas_x = self.canvas.canvasx(event.x_root - cx_root)
            canvas_y = self.canvas.canvasy(event.y_root - cy_root)

            parent_id, parent_center = self._find_nearest_higher_node(canvas_x, canvas_y)
            if parent_id and parent_center:
                self.canvas.create_line(
                    parent_center[0],
                    parent_center[1],
                    canvas_x,
                    canvas_y,
                    fill="#38bdf8",
                    width=2,
                    dash=(5, 4),
                    tags=("drag_preview_line",),
                )

    def end_shape_drag(self, event):
        """Rondt een sleep af óf schakelt bij een korte klik over naar klik-verplaats-klik."""
        shape_type = getattr(self, "_dragging_shape_type", None)
        if not shape_type:
            self._cleanup_shape_drag()
            return

        start_pos = getattr(self, "_shape_drag_start_pos", None)
        moved_dist = math.hypot(event.x_root - start_pos[0], event.y_root - start_pos[1]) if start_pos else 999

        # Korte klik (< 6 px verplaatst): laat blok 'zweven' tot de volgende klik op het canvas
        if not getattr(self, "_shape_click_armed", False) and moved_dist < 6:
            self._shape_click_armed = True
            self._bind_shape_place_motion()
            if hasattr(self, "status_label"):
                self._last_motion_text = None
                self.status_label.configure(
                    text="Klik op het canvas om het blok te plaatsen (Esc = annuleren)",
                    text_color="#38bdf8",
                )
            return

        self._finalize_shape_placement(event.x_root, event.y_root, shape_type)

    def _finalize_shape_placement(self, x_root, y_root, shape_type):
        """Plaatst `shape_type` op de schermcoördinaten (`x_root`, `y_root`) en ruimt de sleep-UI op."""
        self._cleanup_shape_drag()

        canvas = self.preview_frame.canvas
        cx_root = canvas.winfo_rootx()
        cy_root = canvas.winfo_rooty()
        cw = canvas.winfo_width()
        ch = canvas.winfo_height()

        if not (cx_root <= x_root <= cx_root + cw and cy_root <= y_root <= cy_root + ch):
            return

        canvas_x = canvas.canvasx(x_root - cx_root)
        canvas_y = canvas.canvasy(y_root - cy_root)

        target_node_id = self._find_node_at_canvas_pos(canvas_x, canvas_y)
        if not target_node_id:
            target_node_id, _ = self._find_nearest_higher_node(canvas_x, canvas_y)

        if not target_node_id:
            self._create_standalone_node_from_drop(shape_type)
            return

        content = self.textbox.get("1.0", "end-1c")
        doc = parse_mermaid_document(content)

        outgoing_edges = [
            e for e in doc.edges
            if e.src == target_node_id and not getattr(e, "is_free", False)
        ]

        if not outgoing_edges:
            self._create_forked_node_from_drop(target_node_id, shape_type)
            return

        target_label = doc.nodes.get(target_node_id, {}).get("label", "")
        dlg = DropConnectChoiceDialog(self, target_node_id, target_label)

        if dlg.choice == "insert":
            self._insert_node_between_from_drop(target_node_id, shape_type, outgoing_edges)
        elif dlg.choice == "fork":
            self._create_forked_node_from_drop(target_node_id, shape_type)

    def _find_node_at_canvas_pos(self, canvas_x: float, canvas_y: float) -> Optional[str]:
        """Geeft de node_id terug onder (canvas_x, canvas_y), of None."""
        canvas = self.preview_frame.canvas
        overlapping = canvas.find_overlapping(
            canvas_x - 4, canvas_y - 4, canvas_x + 4, canvas_y + 4
        )
        known_nodes = getattr(self, "parsed_nodes", {})
        for item_id in reversed(overlapping):
            for tag in canvas.gettags(item_id):
                if tag in known_nodes:
                    return tag
                if tag.startswith("node_"):
                    nid = tag[len("node_"):]
                    if nid in known_nodes:
                        return nid
        return None

    def _insert_dropped_node(self, node_type, parent_id):
        """Voegt het gesleepte blok toe aan de Mermaid-code, verbindt met parent_id en rendert het grid."""
        self.invalidate_route_cache()
        self.push_state()

        current_code = self.textbox.get("1.0", "end-1c")
        nodes, _, _, _ = parse_mermaid(current_code)
        existing_ids = set(nodes.keys())

        new_id = next_node_id(existing_ids)
        existing_ids.add(new_id)

        default_label = t("node.default.label", default="Nieuw blok")
        new_node_defs = [
            self._format_node_definition(new_id, node_type, default_label, class_name=node_type)
        ]
        new_edge_defs = []

        if parent_id:
            new_edge_defs.append(f"    {parent_id} --> {new_id}")

        # Bij een beslissingsruit (rhombus) ook direct standaard JA/NEE-takken aanmaken
        if node_type == "rhombus":
            ja_id = next_node_id(existing_ids)
            existing_ids.add(ja_id)
            nee_id = next_node_id(existing_ids)
            new_node_defs.extend([
                self._format_node_definition(ja_id, "rect", t("node.default.yes_action"), class_name="rect"),
                self._format_node_definition(nee_id, "rect", t("node.default.no_action"), class_name="rect"),
            ])
            new_edge_defs.append(f"    {new_id} -->|{t('edge.default.yes')}| {ja_id}")
            new_edge_defs.append(f"    {new_id} -->|{t('edge.default.no')}| {nee_id}")

        lines = current_code.splitlines()
        insertion_lines = [f"    {nd}" for nd in new_node_defs] + new_edge_defs

        if "```" in current_code:
            for i in range(len(lines) - 1, -1, -1):
                if lines[i].strip().startswith("```"):
                    lines[i:i] = insertion_lines
                    break
        else:
            lines.extend(insertion_lines)

        updated_code = "\n".join(lines)
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", updated_code)

        # Herformatteer en render direct zodat het blok zich netjes in het layout-grid settelt
        self.clean_and_format_code()
        
    def _format_new_node_declaration(self, new_id: str, shape_type: str, label: str) -> str:
        """Genereert de juiste Mermaid-syntaxis voor het nieuwe blok op basis van vormtype."""
        safe_label = label.replace('"', "'")
        shape_templates = {
            "rect": f'{new_id}["{safe_label}"]',
            "round": f'{new_id}("{safe_label}")',
            "stadium": f'{new_id}(["{safe_label}"])',
            "subroutine": f'{new_id}[["{safe_label}"]]',
            "database": f'{new_id}[("{safe_label}")]',
            "circle": f'{new_id}(("{safe_label}"))',
            "rhombus": f'{new_id}{{"{safe_label}"}}',
            "hexagon": f'{new_id}{{{{"{safe_label}"}}}}',
            "parallelogram": f'{new_id}[/"{safe_label}"/]',
            "trapezoid": f'{new_id}[\\"{safe_label}"\\]',
            "flag": f'{new_id}>"{safe_label}"]',
        }
        decl = shape_templates.get(shape_type, f'{new_id}["{safe_label}"]')
        return f"{decl} ::: {shape_type}"

    def _create_standalone_node_from_drop(self, shape_type: str):
        """Voegt een los nieuw blok toe zonder ouderverbinding."""
        self.push_state()
        content = self.textbox.get("1.0", "end-1c")
        doc = parse_mermaid_document(content)
        new_id = next_node_id(set(doc.nodes.keys()))
        default_lbl = t("node.default.label", default="Nieuw blok")
        node_line = f"    {self._format_new_node_declaration(new_id, shape_type, default_lbl)}"

        new_content = self._append_mermaid_lines(content, [node_line])
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)
        self.save_and_render()

    def _create_forked_node_from_drop(self, parent_id: str, shape_type: str):
        """
        VORKEN: Voegt een nieuw blok toe als extra uitgaande tak vanaf parent_id.
        Bestaande uitgaande verbindingen van parent_id blijven ongewijzigd.
        """
        self.push_state()
        content = self.textbox.get("1.0", "end-1c")
        doc = parse_mermaid_document(content)
        existing_ids = set(doc.nodes.keys())

        new_id = next_node_id(existing_ids)
        existing_ids.add(new_id)
        default_lbl = t("node.default.label", default="Nieuw blok")

        lines_to_add = [
            f"    {self._format_new_node_declaration(new_id, shape_type, default_lbl)}",
            f"    {parent_id} --> {new_id}",
        ]

        # Als het nieuwe blok een ruit (beslissing) is, direct JA/NEE-takken aanmaken
        if shape_type == "rhombus":
            ja_id = next_node_id(existing_ids)
            existing_ids.add(ja_id)
            nee_id = next_node_id(existing_ids)
            yes_lbl = t("edge.default.yes", default="JA")
            no_lbl = t("edge.default.no", default="NEE")
            lines_to_add.extend([
                f'    {ja_id}["{yes_lbl}"] ::: rect',
                f'    {nee_id}["{no_lbl}"] ::: rect',
                f"    {new_id} -->|{yes_lbl}| {ja_id}",
                f"    {new_id} -->|{no_lbl}| {nee_id}",
            ])

        new_content = self._append_mermaid_lines(content, lines_to_add)
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)
        self.save_and_render()

    def _insert_node_between_from_drop(self, parent_id: str, shape_type: str, outgoing_edges: list):
        """
        TUSSENVOEGEN: Plaatst het nieuwe blok tussen parent_id en de bestaande doelblok(ken).
        - parent_id --> new_id
        - new_id --> oorspronkelijke doelblok(ken) (met behoud van labels/pijltype)
        """
        self.push_state()
        content = self.textbox.get("1.0", "end-1c")
        doc = parse_mermaid_document(content)
        existing_ids = set(doc.nodes.keys())

        new_id = next_node_id(existing_ids)
        default_lbl = t("node.default.label", default="Nieuw blok")

        # Verwijder de oude directe verbindingen vanuit parent_id uit de code
        updated_lines = []
        edge_pattern = re.compile(
            rf"^\s*{re.escape(parent_id)}\s*(?:-->|==>|-\.->|---|~~~)(?:\|[^|]*\|)?\s*([A-Za-z0-9_]+)"
        )
        replaced_dsts = {e.dst for e in outgoing_edges}

        for line in content.splitlines():
            m = edge_pattern.match(line)
            if m and m.group(1) in replaced_dsts and "%%*" not in line and "%% *" not in line:
                continue
            updated_lines.append(line)

        base_content = "\n".join(updated_lines)

        # Bouw de nieuwe node-declaratie en de vervangende verbindingen
        lines_to_add = [
            f"    {self._format_new_node_declaration(new_id, shape_type, default_lbl)}",
            f"    {parent_id} --> {new_id}",
        ]

        for old_edge in outgoing_edges:
            arrow = getattr(old_edge, "arrow_type", "-->") or "-->"
            lbl = (old_edge.label or "").strip()
            extra = (getattr(old_edge, "comment", "") or "").strip()
            suffix = f" {extra}" if extra else ""
            if lbl:
                lines_to_add.append(f"    {new_id} {arrow}|{lbl}| {old_edge.dst}{suffix}")
            else:
                lines_to_add.append(f"    {new_id} {arrow} {old_edge.dst}{suffix}")

        new_content = self._append_mermaid_lines(base_content, lines_to_add)
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", new_content)
        self.save_and_render()

    def _append_mermaid_lines(self, content: str, new_lines: list) -> str:
        """Voegt nieuwe regels netjes toe vóór een eventueel sluitend ``` codeblok."""
        lines = content.splitlines()
        insert_idx = len(lines)
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "```":
                insert_idx = i
                break
        lines[insert_idx:insert_idx] = new_lines
        return "\n".join(lines)


if __name__ == "__main__":
    app = MiniObsidian()
    app.mainloop()
