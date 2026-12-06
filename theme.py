# ==============================================================================
# MAGMAFLOW - KLEUREN EN STIJLEN VOOR HET TEKENEN VAN DE FLOWCHART
# ==============================================================================

# Standaardkleuren per blokvorm (vulling, rand). Een classDef kan deze overschrijven[cite: 2].
NODE_COLORS = {
    "start":         {"fill": "#14532d", "stroke": "#4ade80"},  # Altijd groen voor start
    "rect":          {"fill": "#1e3a8a", "stroke": "#3b82f6"},
    "rhombus":       {"fill": "#854d0e", "stroke": "#eab308"},
    "parallelogram": {"fill": "#0f766e", "stroke": "#2dd4bf"},
    "round":         {"fill": "#581c87", "stroke": "#a855f7"},  # Vrij per thema
    "stadium":       {"fill": "#7f1d1d", "stroke": "#ef4444"},  # Altijd rood passend bij thema
    "circle":        {"fill": "#581c87", "stroke": "#a855f7"},
    "subroutine":    {"fill": "#312e81", "stroke": "#818cf8"},
    "database":      {"fill": "#065f46", "stroke": "#34d399"},
    "hexagon":       {"fill": "#701a75", "stroke": "#e879f9"},
    "trapezoid":     {"fill": "#7c2d12", "stroke": "#fb923c"},
    "flag":          {"fill": "#14532d", "stroke": "#4ade80"},
    "image":         {"fill": "#1f2937", "stroke": "#3b82f6"},
}

# Keuzes voor de kleur van pijlen[cite: 2].
EDGE_COLORS = {
    "Standaard": "#38bdf8",
    "Grijs": "#94a3b8",
    "Blauw": "#3b82f6",
    "Groen": "#22c55e",
    "Oranje": "#f97316",
    "Rood": "#ef4444",
}
DEFAULT_FREE_LINE_COLOR = "#94a3b8"

# Streepstijlen voor vrije lijnen (-.-> / --- / %% ort)[cite: 2].
FREE_DASH_MAP = {
    "Stippellijn": (6, 4),
    "Ononderbroken": None,
    "Punten": (2, 4),
}
DEFAULT_FREE_DASH = (6, 4)

# Losse kleuren op het canvas[cite: 2]
TEXT_ON_NODE = "#ffffff"
EDGE_LABEL_BG = "#1e293b"
ACCENT_BLUE = "#3b82f6"
IMAGE_CAPTION = "#93c5fd"
ERROR_RED = "#ef4444"
STATUS_OK = "#22c55e"
STATUS_WARNING = "orange"

NODE_ID_BADGE_BG = "#1f2937"
NODE_VAR_BG = "#0f172a"
NODE_VAR_BORDER = "#0284c7"
NODE_VAR_TEXT = "#38bdf8"

NOTE_FILL = "#fef08a"
NOTE_BORDER = "#ca8a04"
NOTE_TEXT = "#1e293b"

HOVER_RHOMBUS = "#a16207"
HOVER_PARALLELOGRAM = "#115e59"

AVAILABLE_THEMES = {
    "Standaard": {
        "canvas_bg": "#111827",
        "edge_color": "#38bdf8",
        "font_family": "Segoe UI",
        "subgraph": "fill:#1e293b,stroke:#334155,stroke-width:2px,color:#38bdf8",
        "start": "fill:#14532d,stroke:#4ade80,stroke-width:2px,color:#ffffff",
        "rect": "fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#ffffff",
        "image": "fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#ffffff",
        "rhombus": "fill:#854d0e,stroke:#eab308,stroke-width:2px,color:#ffffff",
        "parallelogram": "fill:#0f766e,stroke:#2dd4bf,stroke-width:2px,color:#ffffff",
        "round": "fill:#581c87,stroke:#a855f7,stroke-width:2px,color:#ffffff",
        "stadium": "fill:#7f1d1d,stroke:#ef4444,stroke-width:2px,color:#ffffff",
        "circle": "fill:#581c87,stroke:#a855f7,stroke-width:2px,color:#ffffff",
        "subroutine": "fill:#312e81,stroke:#818cf8,stroke-width:2px,color:#ffffff",
        "database": "fill:#065f46,stroke:#34d399,stroke-width:2px,color:#ffffff",
        "hexagon": "fill:#701a75,stroke:#e879f9,stroke-width:2px,color:#ffffff",
        "trapezoid": "fill:#7c2d12,stroke:#fb923c,stroke-width:2px,color:#ffffff",
        "flag": "fill:#14532d,stroke:#4ade80,stroke-width:2px,color:#ffffff",
    },
    "Modern Dark (Neon)": {
        "canvas_bg": "#09090b",
        "edge_color": "#06b6d4",
        "font_family": "Trebuchet MS",
        "subgraph": "fill:#27272a,stroke:#3f3f46,stroke-width:2px,color:#a1a1aa",
        "start": "fill:#09090b,stroke:#4ade80,stroke-width:2px,color:#ffffff",
        "rect": "fill:#09090b,stroke:#a855f7,stroke-width:2px,color:#ffffff",
        "image": "fill:#09090b,stroke:#a855f7,stroke-width:2px,color:#ffffff",
        "rhombus": "fill:#18181b,stroke:#ec4899,stroke-width:2px,color:#ffffff",
        "parallelogram": "fill:#09090b,stroke:#06b6d4,stroke-width:2px,color:#ffffff",
        "round": "fill:#18181b,stroke:#3b82f6,stroke-width:2px,color:#ffffff",
        "stadium": "fill:#18181b,stroke:#f43f5e,stroke-width:2px,color:#ffffff",
        "circle": "fill:#09090b,stroke:#a855f7,stroke-width:2px,color:#ffffff",
        "subroutine": "fill:#09090b,stroke:#818cf8,stroke-width:2px,color:#ffffff",
        "database": "fill:#18181b,stroke:#34d399,stroke-width:2px,color:#ffffff",
        "hexagon": "fill:#09090b,stroke:#e879f9,stroke-width:2px,color:#ffffff",
        "trapezoid": "fill:#18181b,stroke:#fb923c,stroke-width:2px,color:#ffffff",
        "flag": "fill:#09090b,stroke:#4ade80,stroke-width:2px,color:#ffffff",
    },
    "Clean Corporate": {
        "canvas_bg": "#f8fafc",
        "edge_color": "#0284c7",
        "font_family": "Calibri",
        "subgraph": "fill:#e2e8f0,stroke:#94a3b8,stroke-width:1px,color:#475569",
        "start": "fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#065f46",
        "rect": "fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0f172a",
        "image": "fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0f172a",
        "rhombus": "fill:#fef9c3,stroke:#ca8a04,stroke-width:1px,color:#713f12",
        "parallelogram": "fill:#ccfbf1,stroke:#0d9488,stroke-width:1px,color:#042f2e",
        "round": "fill:#f3e8ff,stroke:#9333ea,stroke-width:1px,color:#3b0764",
        "stadium": "fill:#fee2e2,stroke:#dc2626,stroke-width:1px,color:#7f1d1d",
        "circle": "fill:#f3e8ff,stroke:#9333ea,stroke-width:1px,color:#3b0764",
        "subroutine": "fill:#e0e7ff,stroke:#4f46e5,stroke-width:1px,color:#312e81",
        "database": "fill:#dcfce7,stroke:#16a34a,stroke-width:1px,color:#065f46",
        "hexagon": "fill:#fae8ff,stroke:#d946ef,stroke-width:1px,color:#701a75",
        "trapezoid": "fill:#ffedd5,stroke:#f97316,stroke-width:1px,color:#7c2d12",
        "flag": "fill:#dcfce7,stroke:#22c55e,stroke-width:1px,color:#14532d",
    },
    "Forest Nature": {
        "canvas_bg": "#0f201a",
        "edge_color": "#6ee7b7",
        "font_family": "Georgia",
        "subgraph": "fill:#1b382f,stroke:#2d5a4c,stroke-width:2px,color:#86efac",
        "start": "fill:#047857,stroke:#6ee7b7,stroke-width:2px,color:#ffffff",
        "image": "fill:#047857,stroke:#6ee7b7,stroke-width:2px,color:#ffffff",
        "rect": "fill:#14532d,stroke:#4ade80,stroke-width:2px,color:#ffffff",
        "rhombus": "fill:#78350f,stroke:#fbbf24,stroke-width:2px,color:#ffffff",
        "parallelogram": "fill:#115e59,stroke:#2dd4bf,stroke-width:2px,color:#ffffff",
        "round": "fill:#3b0764,stroke:#c084fc,stroke-width:2px,color:#ffffff",
        "stadium": "fill:#7f1d1d,stroke:#f87171,stroke-width:2px,color:#ffffff",
        "circle": "fill:#3b0764,stroke:#c084fc,stroke-width:2px,color:#ffffff",
        "subroutine": "fill:#1e3a5f,stroke:#93c5fd,stroke-width:2px,color:#ffffff",
        "database": "fill:#065f46,stroke:#34d399,stroke-width:2px,color:#ffffff",
        "hexagon": "fill:#581c87,stroke:#e879f9,stroke-width:2px,color:#ffffff",
        "trapezoid": "fill:#7c2d12,stroke:#fdba74,stroke-width:2px,color:#ffffff",
        "flag": "fill:#047857,stroke:#6ee7b7,stroke-width:2px,color:#ffffff",
    },
    "Sunset Warm": {
        "canvas_bg": "#1c1214",
        "edge_color": "#fb923c",
        "font_family": "Trebuchet MS",
        "subgraph": "fill:#3a2024,stroke:#5c3338,stroke-width:2px,color:#fdba74",
        "start": "fill:#166534,stroke:#86efac,stroke-width:2px,color:#ffffff",
        "rect": "fill:#7c2d12,stroke:#fb923c,stroke-width:2px,color:#ffffff",
        "image": "fill:#7c2d12,stroke:#fb923c,stroke-width:2px,color:#ffffff",
        "rhombus": "fill:#854d0e,stroke:#facc15,stroke-width:2px,color:#ffffff",
        "parallelogram": "fill:#831843,stroke:#f472b6,stroke-width:2px,color:#ffffff",
        "round": "fill:#581c87,stroke:#d8b4fe,stroke-width:2px,color:#ffffff",
        "stadium": "fill:#881337,stroke:#fb7185,stroke-width:2px,color:#ffffff",
        "circle": "fill:#581c87,stroke:#d8b4fe,stroke-width:2px,color:#ffffff",
        "subroutine": "fill:#4c1d95,stroke:#a78bfa,stroke-width:2px,color:#ffffff",
        "database": "fill:#0f766e,stroke:#5eead4,stroke-width:2px,color:#ffffff",
        "hexagon": "fill:#701a75,stroke:#f0abfc,stroke-width:2px,color:#ffffff",
        "trapezoid": "fill:#7f1d1d,stroke:#fca5a5,stroke-width:2px,color:#ffffff",
        "flag": "fill:#166534,stroke:#86efac,stroke-width:2px,color:#ffffff",
    },
    "Nordic Minimal": {
        "canvas_bg": "#f1f5f9",
        "edge_color": "#64748b",
        "font_family": "Helvetica",
        "subgraph": "fill:#cbd5e1,stroke:#94a3b8,stroke-width:1px,color:#334155",
        "start": "fill:#dcfce7,stroke:#15803d,stroke-width:1px,color:#14532d",
        "rect": "fill:#e2e8f0,stroke:#64748b,stroke-width:1px,color:#0f172a",
        "image": "fill:#e2e8f0,stroke:#64748b,stroke-width:1px,color:#0f172a",
        "rhombus": "fill:#fef3c7,stroke:#d97706,stroke-width:1px,color:#78350f",
        "parallelogram": "fill:#e0f2fe,stroke:#0284c7,stroke-width:1px,color:#0c4a6e",
        "round": "fill:#f3e8ff,stroke:#a855f7,stroke-width:1px,color:#581c87",
        "stadium": "fill:#fee2e2,stroke:#ef4444,stroke-width:1px,color:#7f1d1d",
        "circle": "fill:#f3e8ff,stroke:#a855f7,stroke-width:1px,color:#581c87",
        "subroutine": "fill:#e2e8f0,stroke:#475569,stroke-width:1px,color:#1e293b",
        "database": "fill:#dcfce7,stroke:#15803d,stroke-width:1px,color:#14532d",
        "hexagon": "fill:#fae8ff,stroke:#c084fc,stroke-width:1px,color:#581c87",
        "trapezoid": "fill:#ffedd5,stroke:#c2410c,stroke-width:1px,color:#7c2d12",
        "flag": "fill:#f0fdf4,stroke:#22c55e,stroke-width:1px,color:#166534",
    },
    "Black & White": {
        "canvas_bg": "#000000",
        "edge_color": "#ffffff",
        "font_family": "Consolas",
        "image_filter": "grayscale",
        "subgraph": "fill:#1a1a1a,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "start": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "image": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "rect": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "rhombus": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "parallelogram": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "round": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "stadium": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "circle": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "subroutine": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "database": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "hexagon": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "trapezoid": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
        "flag": "fill:#000000,stroke:#ffffff,stroke-width:1px,color:#ffffff",
    },
    "Retro Monitor": {
        "canvas_bg": "#000000",
        "edge_color": "#33ff33",
        "font_family": "Courier New",
        "image_filter": "retro_green",
        "subgraph": "fill:#001100,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "start": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "image": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "rect": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "rhombus": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "parallelogram": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "round": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "stadium": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "circle": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "subroutine": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "database": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "hexagon": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "trapezoid": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
        "flag": "fill:#000000,stroke:#33ff33,stroke-width:1px,color:#33ff33",
    },
    "Filmscript": {
        "canvas_bg": "#fbf8f2",
        "edge_color": "#2c2c2c",
        "font_family": "Courier New",
        "subgraph": "fill:#f0ebe1,stroke:#d3cbbd,stroke-width:1px,color:#2c2c2c",
        "start": "fill:#fbf8f2,stroke:#2c2c2c,stroke-width:2px,color:#2c2c2c",
        "rect": "fill:#ffffff,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "image": "fill:#ffffff,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "rhombus": "fill:#f5efe6,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "parallelogram": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "round": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "stadium": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "circle": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "subroutine": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "database": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "hexagon": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "trapezoid": "fill:#f0ebe1,stroke:#2c2c2c,stroke-width:1px,color:#2c2c2c",
        "flag": "fill:#fbf8f2,stroke:#2c2c2c,stroke-width:2px,color:#2c2c2c",
    }
}

AVAILABLE_SYSTEM_THEMES = {
    "Dark (Standaard)": {
        "canvas_bg": "#111827",
        "edge_color": "#38bdf8",
        "node_fill": "#1e293b",
        "node_stroke": "#334155",
        "text_color": "#f8fafc",
        "edge_label_bg": "#1e293b",
        "status_ok": "#34d399",
        "status_warning": "#fbbf24",
        "error_red": "#f87171",
        "note_fill": "#fef08a",
        "note_border": "#eab308",
        "note_text": "#713f12",
        "node_id_badge_bg": "#0f172a",
        "node_var_bg": "#1e293b",
        "node_var_border": "#334155",
        "node_var_text": "#38bdf8",
        "image_caption": "#94a3b8",
        "font_family": "Arial",
    },
    "Light": {
        "canvas_bg": "#f8fafc",
        "edge_color": "#0284c7",
        "node_fill": "#ffffff",
        "node_stroke": "#cbd5e1",
        "text_color": "#0f172a",
        "edge_label_bg": "#ffffff",
        "status_ok": "#059669",
        "status_warning": "#d97706",
        "error_red": "#dc2626",
        "note_fill": "#fef9c3",
        "note_border": "#facc15",
        "note_text": "#713f12",
        "node_id_badge_bg": "#e2e8f0",
        "node_var_bg": "#f1f5f9",
        "node_var_border": "#cbd5e1",
        "node_var_text": "#0284c7",
        "image_caption": "#64748b",
        "font_family": "Arial",
    }
}