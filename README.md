# 🌋 MagmaFlow - Local Offline Flowchart Editor

![MagmaFlow screenshot](images/screenshotmagma1.png)

MagmaFlow is a local, offline graphical editor and visualization tool for **Mermaid.js-based flowcharts**. It combines structured plain-text editing with an interactive canvas and a local Markdown file vault. No account or internet connection is required.

## Table of Contents

1. [Features](#features)
2. [Requirements](#requirements)
3. [Installation](#installation)
4. [Running MagmaFlow](#running-magmaflow)
5. [User Interface](#user-interface)
6. [Mermaid and MagmaFlow Syntax](#mermaid-and-magmaflow-syntax)
7. [Settings](#settings)
8. [Keyboard Shortcuts](#keyboard-shortcuts)
9. [Exporting and Saving](#exporting-and-saving)
10. [Building a Windows Executable](#building-a-windows-executable)
11. [Project Structure](#project-structure)

## Features

- **Fully offline and local:** Data remains on your machine inside a configurable vault folder.
- **Interactive canvas:** Pan, zoom, move nodes, and drag notes directly on the canvas.
- **Advanced orthogonal routing:** Automatically routes lines around blocks with rounded corners and bridge-style crossings.
- **YAML frontmatter:** Store per-flowchart settings and variables at the top of Markdown files.
- **Simulation mode:** Switch to a force-directed network graph and scale nodes independently.
- **Dynamic code highlighting:** Edit Mermaid code with immediate syntax highlighting and debounced rendering.
- **Rich node content:** Support for actions, decisions, subroutines, databases, image cards, and notes.
- **Multiple themes and languages:** Choose from built-in themes and interface translations.
- **Undo and redo:** Restore previous versions of the current flowchart.

## Requirements

- Python 3.10 or newer
- Tkinter
- CustomTkinter
- Pillow

Python installations on Linux may require the system Tkinter package. For example, on Debian/Ubuntu:

```bash
sudo apt install python3-tk
```

## Installation

Clone the repository and move into the project directory:

```bash
git clone https://github.com/eohcim0-png/Magmaflow.git
cd Magmaflow
```

Create and activate a virtual environment:

### Windows

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install customtkinter pillow
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install customtkinter pillow
```

## Running MagmaFlow

From the project directory:

### Windows

```powershell
python magmaflow.py
```

### Linux / macOS

```bash
python3 magmaflow.py
```

On its first run, MagmaFlow creates a vault directory at:

- Windows: `%USERPROFILE%\MagmaFlowVault`
- Linux / macOS: `~/MagmaFlowVault`

You can change the vault folder from the sidebar.

## User Interface

The interface consists of three main areas:

1. **Sidebar:** Manage vault files, themes, flow direction, routing, node display, and line settings.
2. **Editor:** Edit Mermaid code and YAML frontmatter with syntax highlighting.
3. **Preview:** View and interact with the rendered flowchart on a canvas.

The preview toolbar provides code visibility, undo/redo, pan, selection, zoom, export, and network layout controls.

## Mermaid and MagmaFlow Syntax

### Node Shapes

| Syntax | Shape | Description |
| :--- | :--- | :--- |
| `A["Text"]` | Rectangle | Standard action block |
| `A("Text")` | Rounded rectangle / delay | Rounded action |
| `A(["Text"])` | Stadium | Start or endpoint |
| `A[["Text"]]` | Subroutine | Process block with double borders |
| `A[("Text")]` | Database | Cylindrical storage |
| `A(("Text"))` | Circle | Circular node |
| `A{"Text"}` | Diamond | Decision or question |
| `A{{ "Text" }}` | Hexagon | Preparation or iteration |
| `A[/Text/]` | Parallelogram | Input or output |
| `A[\Text\]` | Trapezoid | Manual operation |
| `A>Text]` | Flag | Notification or signal |
| `A["img:photo.png\|Caption"]` | Image | Image card with an optional caption |

### Styles and Colors

Assign predefined classes to nodes:

```mermaid
classDef action fill:#1e3a8a,stroke:#3b82f6,stroke-width:2px,color:#fff;
classDef decision fill:#854d0e,stroke:#eab308,stroke-width:2px,color:#fff;
classDef start fill:#7f1d1d,stroke:#ef4444,stroke-width:2px,color:#fff;

A["Start"] ::: start
B["Process data"] ::: action
C{"Approved?"} ::: decision
```

### Orthogonal Routing

Use the `%% ort` comment tag to request orthogonal routing:

```mermaid
A -.-> B %% ort
A --- C %% ort color:Rood
```

Free lines can also use color and style tags:

```mermaid
A --> B %%*
C -.-> D %%* color:Blue
```

### Notes and Node Variables

Notes can be placed and moved directly on the canvas:

```mermaid
%% note: N1 | x:150.0 | y:200.0 | This is a loose canvas note
```

Node variables can be attached as comments:

```mermaid
%% node_var: A | status: Active, priority: High
```

For repeated frontmatter variables, use keys beginning with `MV_`:

```yaml
---
MV_status: Active
MV_owner: Michael
---
```

## Settings

### Vault

Flowcharts are stored as Markdown files inside the active vault folder.

### Themes

Choose a theme from the sidebar. Themes control:

- Canvas background
- Node colors
- Edge color
- Subgraph appearance
- Font family
- Image filters

### Flow Direction

Available directions:

- `TD` / `TB`: Top to bottom
- `LR`: Left to right
- `BT`: Bottom to top
- `RL`: Right to left

### Block Width

The block width is stored as `block_width` in the file's YAML frontmatter.

### Corner Radius

The corner radius controls rounded orthogonal routing corners.

### Free Lines

Free lines support:

- Curve adjustment
- Dashed, solid, or dotted styles
- Default, gray, blue, green, orange, or red colors

### Layout

The flowchart layout can center parent blocks and intelligently sort decision branches. A separate simulation layout can also be enabled for a force-directed network view.

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + S` | Save and render the flowchart |
| `Ctrl + N` | Add a new node |
| `Ctrl + E` | Show or hide the code editor |
| `Ctrl + Z` | Undo |
| `Ctrl + Y` | Redo |
| `Ctrl + Shift + Z` | Redo |
| `Mouse wheel` | Scroll vertically |
| `Ctrl + Mouse wheel` | Zoom in or out |
| `Shift + Mouse wheel` | Scroll horizontally |

## Exporting and Saving

### Markdown and YAML Frontmatter

Flowcharts are saved as `.md` files in the vault. File-specific settings such as `block_width`, `center_parents`, `ortho_lines`, canvas theme, and variables are written to YAML frontmatter.

### Mermaid Export

Use **Mermaid export** in the editor toolbar to save a cleaned, standard Mermaid-compatible `.mmd` or `.md` file. Internal MagmaFlow comments and node variables are not included as drawing instructions.

### PostScript Export

Use **Export** in the preview toolbar to save the rendered canvas as a `.ps` PostScript file.

## Building a Windows Executable

Install PyInstaller:

```powershell
pip install pyinstaller
```

Build the application from the project directory:

```powershell
pyinstaller --noconsole --onefile --add-data "images;images" --add-data "assets;assets" magmaflow.py
```

The `--add-data` arguments package the application icons and asset fonts inside the executable.

After the build completes, the executable is available in:

```text
dist\magmaflow.exe
```

> PyInstaller's `;` separator is used on Windows. On Linux or macOS, the separator is `:`.

## Project Structure

```text
magmaflow.py       Application entry point and main controller
ui.py              CustomTkinter widgets and dialogs
mermaid_parser.py  Mermaid-subset, frontmatter, node, edge, and subgraph parser
layout.py          Hierarchical flowchart layout
router.py          Orthogonal edge routing and collision avoidance
render.py          Canvas rendering pipeline
sim_engine.py      Force-directed simulation layout
blokvormen.py      Node shape drawing and dimensions
geometry.py        Shape-specific edge ports
shapes.py          Low-level Tkinter shape helpers
exporter.py        Standard Mermaid export
theme.py           Themes and drawing colors
i18n.py            Runtime translations and language selection
locales.py         Built-in translation data
locales/           External JSON language packs
assets/fonts/      Custom language fonts
images/            Application icons and interface artwork
```

## Troubleshooting

- If Tkinter is missing, install the Tkinter package provided by your operating system or Python distribution.
- If an image node cannot be loaded, verify that the image exists inside the vault's `assets` folder.
- If a flowchart is not rendered, open the code editor and check for malformed Mermaid nodes or edges.
- If external locale files are missing, MagmaFlow falls back to the built-in translations.
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
"# Magmaflow" 
