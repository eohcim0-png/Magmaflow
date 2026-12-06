# MagmaFlow - Local Offline Flowchart Editor

![MagmaFlow screenshot](images/screenshotmagma1.png)

**MagmaFlow** is a local, multilingual, and completely offline graphical editor and visualization tool for **Mermaid.js-based flowcharts**. It combines structured plain-text editing (Markdown & YAML frontmatter) with an interactive rendering engine and a physics-based simulation mode (Network Graph).

---

## Table of Contents

1. [Features & Capabilities](#1featurescapabilities)
2. [System Requirements & Installation](#2system-requirementsinstallation)
3. [Project Structure](#3projectstructure)
4. [User Interface](#4userinterface)
5. [Mermaid & MagmaFlow Syntax](#5mermaidmagmaflowsyntax)
   * [Block Shapes](#blockshapes)
   * [Subgraphs](#subgraphs)
   * [Styles & Coloring](#stylescoloring)
   * [Orthogonal Routing (`%% ort`) & Free Lines](#orthogonalroutingortfreelines)
   * [Note Labeling & Variables](#notelabelingvariables)
6. [Settings & Multilingual Support (`i18n`)](#6settingsmultilingualsupporti18n)
7. [Keyboard Shortcuts](#7keyboardshortcuts)
8. [Exporting & Saving](#8exportingsaving)
9. [Building to `.exe` (PyInstaller)](#9buildingtoexepyinstaller)

---

## 1. Features & Capabilities

* **100% Offline & Local:** All flowcharts, assets, and settings (`settings.json`) stay locally on your machine inside your chosen Vault directory (defaults to `~/MagmaFlowVault`).
* **Multilingual Interface & Custom Fonts:** Built-in language switching (`i18n.py` + extensible `locales/*.json` files) supporting English, Dutch, French, German, Spanish, Italian, Japanese, Arabic, Indonesian, Portuguese, Frisian, Limburgish, Sranantongo, Swedish, Finnish, Walloon, Flemish, and specialized writing systems (such as Javanese, Sindarin/Tengwar, and Klingon pIqaD) with custom `.ttf` fonts in `assets/fonts/`.
* **Interactive Canvas & Selection Mode:** Zoom in/out toward the mouse cursor, pan across the canvas, drag floating note cards, or switch to Selection Mode (`Ctrl + G`) to box-select multiple nodes to delete them at once or group them into a subgraph.
* **Subgraph Management:** Visually group related nodes into labeled containers directly from the canvas selection menu or in code, double-click/click subgraph headers to rename or ungroup them without losing blocks, and nest subgraphs cleanly.
* **Advanced Orthogonal Routing:** Automatic right-angle alignment of connecting edges with obstacle avoidance, configurable corner radius, and automatic line-crossing bridges (`bridges`).
* **Network Graph / Simulation Mode:** Toggle seamlessly between the structured **Flowchart** layout and an interactive physics-driven **Network Graph** (`sim_engine.py`) with hover tooltips and a live node-scale slider (`0.01x` to `7.5x`).
* **YAML Frontmatter & Block Variables:** Store per-diagram display settings (`block_width`, `center_parents`, `sort_whish`, `ortho_lines`, `canvas_bg`, `edge_color`) and custom `MV_` variables at the top of your Markdown file.
* **Dynamic Code Highlighting & Auto-Cleanup:** Real-time syntax highlighting in the editor with debounced rendering and a one-click cleanup tool that organizes your Mermaid code into structured sections (including subgraphs).

---

## 2. System Requirements & Installation

### Requirements
* **Python 3.10** or higher.
* Required Python packages: `customtkinter`, `pillow`.

### Installing Dependencies
Run the following command in your terminal or command prompt:

```bash
pip install customtkinter pillow
```

### Running the Application
```bash
python magmaflow.py
```

---

## 3. Project Structure

```text
magmaflow/
├── assets/
│   └── fonts/           # Custom fonts for specialized scripts
├── images/              # Icons, UI graphics, screenshots, and favicon
├── locales/             # Additional language packs (*.json)
├── blokvormen.py        # Rendering and sizing of all 12 block shapes
├── exporter.py          # Export to standard Mermaid syntax
├── i18n.py              # Core translation engine and language switcher
├── layout.py            # Level and column calculation for flowcharts
├── locales.py           # Loader for external language packs in locales/
├── magmaflow.py         # Main application and file/canvas management
├── mermaid_parser.py    # Parser for frontmatter, nodes, edges, subgraphs, and notes
├── render.py            # Canvas rendering engine for blocks, edges, subgraphs, and notes
├── router.py            # Orthogonal routing, corner rounding, and crossing bridges
├── shapes.py            # Drawing helpers for rounded shapes and capsules
├── sim_engine.py        # Physics engine for Network Graph simulation mode
├── theme.py             # Color themes for canvas, blocks, and connections
└── ui.py                # Sidebar, code editor, preview toolbar, and dialogs
```

---

## 4. User Interface

The MagmaFlow interface is divided into three main sections:

1. **Left Sidebar:**
   * **Vault & File Management:** Create a new flowchart (`+ New`), open the current Vault folder in your file explorer, edit note variables (`⚙ Var`), switch to a different Vault folder, or browse `.md` files.
   * **Settings:** Toggle block IDs, block variables, and notes on/off, select a color theme, change flow direction, center parent blocks, enable smart branch sorting, and adjust block width.
   * **Free Lines & Routing:** Toggle between orthogonal and free-form lines and configure corner radius, curve intensity (`free_line_curve`), line style, and color.
2. **Center Column (Editor Frame):**
   * Collapsible code editor (`Ctrl + E`) with syntax highlighting for YAML frontmatter and Mermaid code, complete with Undo/Redo buttons, code cleanup (`✨`), and standard Mermaid export.
3. **Right Column (Preview Frame):**
   * Interactive canvas with a toolbar for **Pan Mode** and **Selection Mode**, **Dark/Light** theme toggle, **Language** selector, toggle between **Flowchart** and **Network Graph** (including the node-size slider), and **Export**.

---

## 5. Mermaid & MagmaFlow Syntax

### Block Shapes
MagmaFlow supports twelve block shapes that are automatically parsed and drawn on the canvas:

| Syntax | Shape Type | Description |
| :--- | :--- | :--- |
| `A["Text"]` | Rectangle | Standard action block |
| `A("Text")` | Rounded | Block with rounded corners |
| `A(["Text"])` | Stadium | Pill / Start & End point |
| `A[["Text"]]` | Subroutine | Process block with double side borders |
| `A[("Text")]` | Database | Cylinder / Data storage |
| `A(("Text"))` | Circle | Circular node |
| `A{"Text"}` | Rhombus | Decision / Question (automatically generates Yes/No branches when added via wizard) |
| `A{{ "Text" }}` | Hexagon | Preparation or iteration step |
| `A[/Text/]` | Parallelogram | Input / Output |
| `A[\Text\]` | Trapezoid | Manual operation |
| `A>Text]` | Flag | Notification / Signal |
| `A["img:photo.png\|Caption"]` | Image | Image card loaded from `vault/assets/` with optional caption |

### Subgraphs
Group related blocks visually inside a titled container:

* **From the Canvas (Selection Mode):** Press `Ctrl + G` (or click the selection tool in the toolbar), drag a selection box around the blocks you want to group, and choose **Create subgraph from selection**.
* **Editing & Deleting Subgraphs:** Click a subgraph header on the canvas to rename its title or delete the subgraph container while keeping all inner blocks intact.
* **In Mermaid Code:** Define or nest subgraphs directly using standard Mermaid `subgraph ... end` syntax (the **Clean up** button automatically preserves and formats subgraph sections):

```mermaid
subgraph sg1 [Group Title]
    A
    B
end
```

### Styles & Coloring
Assign predefined or theme-based `classDef` styles to blocks:

```mermaid
classDef rect fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#fff;
classDef rhombus fill:#854d0e,stroke:#eab308,stroke-width:2px,color:#fff;
classDef stadium fill:#7f1d1d,stroke:#ef4444,stroke-width:2px,color:#fff;

A(["Start"]) ::: stadium
B["Process data"] ::: rect
C{"Approved?"} ::: rhombus
```

### Orthogonal Routing (`%% ort`) & Free Lines
* **Orthogonal:** Right-angle connectors with automatic obstacle avoidance and bridges at line intersections.
* **Free Lines & Tags:** Use `%%*` for free-form lines, `%% straight` for straight non-orthogonal lines, `%% loop` for feedback loops, and `%% color:<Color>` to customize edge colors:

```mermaid
A --> B
A -.-> C %%* color:Red
C --> A %% loop
```

### Note Labeling & Variables
Floating canvas notes and block-specific variables are stored as structured Mermaid comments:

```mermaid
%% note: NOTE_1 | x:150.0 | y:200.0 | This is a floating note on the canvas
%% node_var: A | status: Active, priority: High
```

---

## 6. Settings & Multilingual Support (`i18n`)

* **Global Settings (`settings.json`):** Preferences such as UI language (`language`), appearance mode (`Dark`/`Light`), corner radius, free-line settings, visibility toggles, and the active Vault path are saved in `settings.json` inside your Vault folder.
* **File-Specific Settings (YAML Frontmatter):** Properties such as `block_width`, `center_parents`, `sort_whish`, `ortho_lines`, `canvas_bg`, `edge_color`, and `MV_` variables are stored per `.md` file.
* **Adding Custom Languages:** Drop a new `.json` file into the `locales/` directory (following the existing templates in `locales/`) to make additional languages immediately available in the language switcher.

---

## 7. Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + S` | Save & re-render flowchart |
| `Ctrl + N` | Add a new block via the wizard |
| `Ctrl + E` | Toggle code editor panel |
| `Ctrl + G` | Switch between Pan Mode and Selection Mode |
| `Ctrl + Z` | Undo |
| `Ctrl + Y` / `Ctrl + Shift + Z` | Redo |
| `Mouse Wheel` | Scroll canvas vertically |
| `Shift + Mouse Wheel` | Scroll canvas horizontally |
| `Ctrl + Mouse Wheel` | Zoom in/out at cursor position |

---

## 8. Exporting & Saving

* **Automatic Backups (`.bak`):** Saving changes to an existing flowchart automatically creates a `.bak` backup file alongside it.
* **Standard Mermaid Export:** Strip MagmaFlow-specific metadata and export clean, standard Mermaid syntax for external tools (`exporter.py`).
* **PostScript Export (`.ps`):** Export the entire canvas to a vector `.ps` file via the Export button in the preview toolbar.

---

## 9. Building to `.exe` (PyInstaller)

To package MagmaFlow as a standalone Windows executable (`.exe`) with all images, language packs, and custom fonts bundled inside, use **PyInstaller**.

### Step-by-Step Build:

1. Open a command prompt or terminal in the project root directory (where `magmaflow.py` is located).
2. Run the following command:

```bash
pyinstaller --noconsole --onefile --icon "images/Magmaflowfavicon.ico" --add-data "images;images" --add-data "locales;locales" --add-data "assets;assets" magmaflow.py
```

> **Note:** The `--add-data` flags ensure that the `images`, `locales`, and `assets` directories (including custom fonts and the application icon) are bundled into the temporary runtime directory (`sys._MEIPASS`) of the executable.

The compiled `.exe` will be placed in the `dist/` folder.