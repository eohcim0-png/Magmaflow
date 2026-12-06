import re
from tkinter import filedialog, messagebox
from mermaid_parser import parse_frontmatter

def export_to_standard_mermaid(app):
    """
    Exporteert de huidige flowchart naar een schoon, standaard Mermaid-compatibel bestand met linkStyle.
    'app' is de instantie van MiniObsidian (magmaflow6.py).
    """
    if not app.current_file:
        messagebox.showwarning("Waarschuwing", "Open eerst een bestand om te kunnen exporteren.")
        return

    file_path = filedialog.asksaveasfilename(
        defaultextension=".mmd",
        filetypes=[("Mermaid Bestand (*.mmd)", "*.mmd"), ("Markdown Bestand (*.md)", "*.md")],
        title="Exporteer naar Standaard Mermaid"
    )
    if not file_path:
        return

    current_code = app.textbox.get("1.0", "end-1c")
    frontmatter_data, mermaid_body = parse_frontmatter(current_code)

    clean_lines = []
    link_styles = []
    edge_index = 0

    # 1. Bepaal de algemene/globale lijnkleur uit YAML frontmatter of app-instellingen
    global_edge_color = frontmatter_data.get("edge_color")
    if not global_edge_color:
        color_name = getattr(app, 'free_line_color', 'Standaard')
        global_edge_color = app.color_options.get(color_name, "#38bdf8")
    if not global_edge_color.startswith("#"):
        global_edge_color = "#38bdf8"

    # Voeg de algemene stijl toe als default linkStyle
    link_styles.append(f"    linkStyle default stroke:{global_edge_color},stroke-width:2px;")

    for line in mermaid_body.splitlines():
        stripped = line.strip()
        
        # Sla markdown codeblok markeringen (```mermaid, ```) over
        if stripped.startswith("```"):
            continue
            
        # Sla interne MagmaFlow commentaren over
        if stripped.startswith("%% note:") or stripped.startswith("%% node_var:"):
            continue
            
        # Controleer of de regel een verbindingslijn is (bevat een pijl)
        arrow_match = re.search(r'(-->|-.->|---|~~~|--\s*.*?\s*-->|-\.-\s*.*?\s*\.-\>)', line)
        if arrow_match:
            # Zoek naar een specifieke kleur-tag achter de pijl (bijv. %% color:Rood)
            color_match = re.search(r'%%\s*color:(\w+)', line, re.IGNORECASE)
            if color_match:
                color_name = color_match.group(1)
                hex_color = app.color_options.get(color_name, global_edge_color)
                if not hex_color.startswith("#"):
                    hex_color = "#38bdf8"
                # Specifieke kleur voor deze specifieke lijnindex
                link_styles.append(f"    linkStyle {edge_index} stroke:{hex_color},stroke-width:2px;")
            
            # Schoon de regel op door interne tags te verwijderen
            clean_line = re.sub(r'%%\s*(?:ort|color:\w+)', '', line).strip()
            clean_lines.append(f"    {clean_line}" if not clean_line.startswith("    ") else clean_line)
            edge_index += 1
        else:
            # Overige regels (flowchart richting, classDefs, nodes, etc.)
            clean_lines.append(line)

    # Voeg de opgebouwde linkStyle regels toe aan het einde
    if link_styles:
        clean_lines.append("")
        clean_lines.append("    %% Stijlen vertaald naar standaard Mermaid linkStyle")
        clean_lines.extend(link_styles)

    final_mermaid = "\n".join(clean_lines).strip()

    # Verpak in een markdown codeblok als het om een .md bestand gaat, anders puur mmd
    if file_path.endswith(".md"):
        final_mermaid = f"```mermaid\n{final_mermaid}\n```"

    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(final_mermaid)
        messagebox.showinfo("Succes", f"Standaard Mermaid bestand opgeslagen:\n{file_path}")
    except Exception as e:
        messagebox.showerror("Fout", f"Exporteren mislukte: {e}")