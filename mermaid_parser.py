# ==============================================================================
# MAGMAFLOW - PARSER (Mermaid-subset + frontmatter + notities + subgraphs)
# ==============================================================================
import re
from dataclasses import dataclass, field
from typing import NamedTuple, Optional, List, Dict, Any


# ------------------------------------------------------------------------------
# Datamodel
# ------------------------------------------------------------------------------
def has_loop_tag(raw_comment):
    return bool(re.search(r'\bloop\b', str(raw_comment or ""), re.IGNORECASE))


class Edge(NamedTuple):
    """Eén verbinding. Is een tuple, dus uitpakken als 9-tuple blijft werken."""
    src: str
    label: Optional[str]
    dst: str
    is_free: bool
    arrow_type: str
    is_layout_structural: bool
    color: str
    is_ort: bool
    raw_comment: str

    @property
    def is_loop(self) -> bool:
        return has_loop_tag(self.raw_comment)


@dataclass
class SubGraphNode:
    """Representatie van een subgraph zonder overbodige level-prefixes."""
    id: str                                  # Originele ID (bijv. ACT_1)
    label: str                               # Schone label/titel
    parent_subgraph: Optional[str] = None    # Parent ID indien genest
    nodes: List[str] = field(default_factory=list)             # Gewone node ID's direct in deze subgraph
    child_subgraphs: List[str] = field(default_factory=list)    # Kinderen (ID's van geneste subgraphs)


@dataclass
class ParsedDocument:
    nodes: dict = field(default_factory=dict)
    edges: list = field(default_factory=list)
    class_defs: dict = field(default_factory=dict)
    notes: dict = field(default_factory=dict)
    subgraphs: dict = field(default_factory=dict)  # subgraph_id -> dict of SubGraphNode
    graphnodes: dict = field(default_factory=dict) # Geindexeerd op subgraph_id
    warnings: list = field(default_factory=list)


# ------------------------------------------------------------------------------
# Frontmatter & Hulpfuncties (ongewijzigd)
# ------------------------------------------------------------------------------
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def parse_frontmatter(content):
    frontmatter = {}
    mermaid_code = content
    match = _FRONTMATTER_RE.match(content)
    if match:
        yaml_text = match.group(1)
        mermaid_code = content[match.end():]
        for line in yaml_text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                key = k.strip()
                val = v.strip().strip('"\'')
                if key in ["canvas_bg", "edge_color", "block_width", "center_parents", "sort_whish", "ortho_lines"] or key.startswith("MV_"):
                    frontmatter[key] = val
    return frontmatter, mermaid_code


def build_frontmatter(frontmatter, mermaid_code):
    if not frontmatter:
        return mermaid_code
    yaml_lines = ["---"]
    for k, v in frontmatter.items():
        yaml_lines.append(f"{k}: {v}")
    yaml_lines.append("---\n")
    return "\n".join(yaml_lines) + mermaid_code


_RESERVED_IDS = frozenset({"JA", "NEE"})


def next_node_id(current_ids):
    letters = [chr(c) for c in range(ord("A"), ord("Z") + 1)]
    for nid in letters:
        if nid not in current_ids and nid not in _RESERVED_IDS:
            return nid
    number = 1
    while True:
        for letter in letters:
            nid = f"{letter}{number}"
            if nid not in current_ids and nid not in _RESERVED_IDS:
                return nid
        number += 1


def _shape(open_, close, stop):
    return (r'\s*' + open_ + r'\s*(?:["\'](.*?)["\']|([^' + stop + r']*?))\s*' + close)


SHAPE_SPECS = [
    ("circle",        _shape(r'\(\(',   r'\)\)',  r')')),
    ("stadium",       _shape(r'\(\[',   r'\]\)',  r'\]')),
    ("subroutine",    _shape(r'\[\[',   r'\]\]',  r'\]')),
    ("database",      _shape(r'\[\(',   r'\)\]',  r')')),
    ("hexagon",       _shape(r'\{\{',   r'\}\}',  r'}')),
    ("parallelogram", _shape(r'\[/',    r'/\]',   r'/')),
    ("trapezoid",     _shape(r'\[\\',   r'\\\]',  r'\]')),
    ("rhombus",       _shape(r'\{',     r'\}',    r'}')),
    ("round",         _shape(r'\(',     r'\)',    r')')),
    ("flag",          _shape(r'>',      r'\]',    r'\]')),
    ("rect",          _shape(r'\[',     r'\]',    r'\]')),
]
_SHAPES = [(name, re.compile(pattern)) for name, pattern in SHAPE_SPECS]

_ID_RE = re.compile(r'\s*([-\w]+)')
_CLASS_SUFFIX_RE = re.compile(r'\s*::(?::)?\s*(\w+)')
_AMP_RE = re.compile(r'\s*&')
_PIPE_LABEL_RE = re.compile(r'\s*\|([^|]*)\|')
_TAIL_RE = re.compile(r'\s*;?\s*$')

_ARROW_PLAIN_RE = re.compile(r'\s*(-->|==>|-\.->|---|~~~)')
_ARROW_SOLID_LABEL_RE = re.compile(r'\s*--\s*(.+?)\s*(-->|==>)')
_ARROW_DOTTED_LABEL_RE = re.compile(r'\s*-\.\s*(.+?)\s*\.->')

_SUBGRAPH_RE = re.compile(r'^subgraph\s+(?:([-\w]+)\s*\[(.*?)\]|([-\w]+)|\[(.*?)\]|(.+?))\s*$', re.IGNORECASE)
_END_RE = re.compile(r'^end\b', re.IGNORECASE)

_DIRECTIVE_RE = re.compile(
    r'^(?:graph|flowchart|subgraph|direction|style|linkStyle|click|classDef|class|end)\b'
)

_NOTE_RE = re.compile(
    r'%%\s*note:\s*(\w+)\s*\|\s*x:(-?\d+(?:\.\d+)?)\s*\|\s*y:(-?\d+(?:\.\d+)?)\s*\|\s*(.*)'
)
_CLASSDEF_RE = re.compile(r'classDef\s+(\w+)\s+(.+)')
_CLASSDEF_PROP_RE = re.compile(r'([\w-]+)\s*:\s*([^,\s;]+)')
_CLASS_STMT_RE = re.compile(r'^[ \t]*class[ \t]+([\w \t,]+?)[ \t]+(\w+)[ \t]*;?[ \t]*$', re.MULTILINE)


class _NodeRef(NamedTuple):
    id: str
    type: Optional[str]
    label: Optional[str]
    cls: Optional[str]


def _split_comment(line):
    in_quote = False
    for idx, ch in enumerate(line):
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote and line.startswith("%%", idx):
            return line[:idx], "%% " + line[idx + 2:].strip()
    if in_quote and "%%" in line:
        code, comment = line.split("%%", 1)
        return code, "%% " + comment.strip()
    return line, ""


def _parse_node_ref(code, pos):
    match = _ID_RE.match(code, pos)
    if not match:
        return None, pos
    node_id = match.group(1)
    pos = match.end()

    node_type = label = None
    for shape_name, pattern in _SHAPES:
        shape_match = pattern.match(code, pos)
        if shape_match:
            quoted, unquoted = shape_match.group(1), shape_match.group(2)
            raw = quoted if quoted is not None else (unquoted or "")
            node_type, label = shape_name, raw.strip()
            pos = shape_match.end()
            break

    class_name = None
    class_match = _CLASS_SUFFIX_RE.match(code, pos)
    if class_match:
        class_name = class_match.group(1)
        pos = class_match.end()
    return _NodeRef(node_id, node_type, label, class_name), pos


def _parse_group(code, pos):
    ref, pos = _parse_node_ref(code, pos)
    if ref is None:
        return [], pos
    refs = [ref]
    while True:
        amp = _AMP_RE.match(code, pos)
        if not amp:
            break
        ref, new_pos = _parse_node_ref(code, amp.end())
        if ref is None:
            break
        refs.append(ref)
        pos = new_pos
    return refs, pos


def _match_arrow(code, pos):
    match = _ARROW_PLAIN_RE.match(code, pos)
    if match:
        return match.group(1), None, match.end()
    match = _ARROW_SOLID_LABEL_RE.match(code, pos)
    if match:
        return "-->", match.group(1).strip(), match.end()
    match = _ARROW_DOTTED_LABEL_RE.match(code, pos)
    if match:
        return "-.->", match.group(1).strip(), match.end()
    return None


class _Statement(NamedTuple):
    groups: list
    links: list
    dangling: bool
    tail_ok: bool


def _parse_statement(code):
    group, pos = _parse_group(code, 0)
    if not group:
        return None
    groups, links, dangling = [group], [], False
    while True:
        arrow = _match_arrow(code, pos)
        if not arrow:
            break
        arrow_type, inline_label, pos = arrow
        pipe_label = None
        pipe = _PIPE_LABEL_RE.match(code, pos)
        if pipe:
            pipe_label, pos = pipe.group(1), pipe.end()
        target_group, new_pos = _parse_group(code, pos)
        if not target_group:
            dangling = True
            break
        label = pipe_label or inline_label
        links.append((arrow_type, label.strip() if label else label))
        groups.append(target_group)
        pos = new_pos
    return _Statement(groups, links, dangling, bool(_TAIL_RE.match(code, pos)))


def _make_node(node_type, label, class_name, subgraph_id=None):
    node = {"label": label, "type": node_type, "class": class_name, "vars": {}}
    if subgraph_id:
        node["subgraph"] = subgraph_id
    if label.startswith("img:"):
        raw_img = label[4:]
        if "|" in raw_img:
            img_filename, caption = raw_img.split("|", 1)
            img_filename, caption = img_filename.strip(), caption.strip()
        else:
            img_filename, caption = raw_img.strip(), ""
        node["type"] = "image"
        node["img_filename"] = img_filename
        node["caption"] = caption
    return node


# ------------------------------------------------------------------------------
# Hoofdfunctie
# ------------------------------------------------------------------------------
def parse_mermaid_document(text):
    doc = ParsedDocument()
    _, mermaid_text = parse_frontmatter(text)
    line_offset = text.count("\n") - mermaid_text.count("\n")

    for class_name, props_str in _CLASSDEF_RE.findall(mermaid_text):
        doc.class_defs[class_name.strip()] = {
            key.strip(): val.strip() for key, val in _CLASSDEF_PROP_RE.findall(props_str)
        }

    node_vars = {}
    definitions = []
    implicit_node_subgraphs = []
    inline_classes = []
    seen_edges = set()
    
    subgraph_stack: List[SubGraphNode] = []

    for lineno, line in enumerate(mermaid_text.splitlines(), start=1 + line_offset):
        if line.strip().startswith("%% node_var:"):
            raw_content = line.strip().replace("%% node_var:", "")
            if "|" in raw_content:
                node_id, vars_part = raw_content.split("|", 1)
                vars_dict = {}
                for pair in vars_part.strip().split(","):
                    if ":" in pair:
                        k, v = pair.split(":", 1)
                        vars_dict[k.strip()] = v.strip()
                node_vars[node_id.strip()] = vars_dict
            continue

        note_match = _NOTE_RE.search(line)
        if note_match:
            note_id, x_str, y_str, note_text = note_match.groups()
            doc.notes[note_id] = {"x": float(x_str), "y": float(y_str), "text": note_text.strip()}
            continue

        code, raw_comment = _split_comment(line)
        code = code.strip()
        if not code or code.startswith("```"):
            continue

        # 1. Controleer op subgraph start
        sub_match = _SUBGRAPH_RE.match(code)
        if sub_match:
            g1, g2, g3, g4, g5 = sub_match.groups()
            if g1:
                sub_id, sub_label = g1, (g2 if g2 is not None else g1)
            elif g3:
                sub_id, sub_label = g3, g3
            elif g4:
                sub_id, sub_label = re.sub(r'\W+', '_', g4).lower(), g4
            elif g5:
                sub_id, sub_label = re.sub(r'\W+', '_', g5).strip().lower(), g5.strip()
            else:
                sub_id, sub_label = "sub", "Subgraph"
            
            sub_label = str(sub_label).strip('"\'')
            parent_id = subgraph_stack[-1].id if subgraph_stack else None

            sub_node_obj = SubGraphNode(
                id=sub_id,
                label=sub_label,
                parent_subgraph=parent_id
            )

            if parent_id and subgraph_stack:
                subgraph_stack[-1].child_subgraphs.append(sub_id)

            doc.graphnodes[sub_id] = sub_node_obj
            doc.subgraphs[sub_id] = {
                "id": sub_id,
                "label": sub_label,
                "nodes": sub_node_obj.nodes,
                "parent": parent_id
            }

            subgraph_stack.append(sub_node_obj)
            continue

        # 2. Controleer op subgraph einde (end)
        if _END_RE.match(code):
            if subgraph_stack:
                subgraph_stack.pop()
            continue

        current_subgraph_obj = subgraph_stack[-1] if subgraph_stack else None
        current_sub_id = current_subgraph_obj.id if current_subgraph_obj else None

        statement = _parse_statement(code)
        if statement is None:
            if not _DIRECTIVE_RE.match(code):
                doc.warnings.append((lineno, code))
            continue

        first_group = statement.groups[0]
        has_shape = any(ref.type for group in statement.groups for ref in group)
        if not statement.links and not has_shape:
            if _DIRECTIVE_RE.match(code):
                continue
            if len(first_group) == 1 and statement.tail_ok:
                ref = first_group[0]
                implicit_node_subgraphs.append((ref.id, current_sub_id))
                if ref.cls:
                    inline_classes.append((ref.id, ref.cls))
            else:
                doc.warnings.append((lineno, code))
            continue

        for group in statement.groups:
            for ref in group:
                if ref.type:
                    definitions.append((ref.id, ref.type, ref.label, ref.cls, current_sub_id))
                if ref.cls:
                    inline_classes.append((ref.id, ref.cls))

        if not statement.tail_ok or statement.dangling:
            doc.warnings.append((lineno, code))

        edge_color = "Standaard"
        color_match = re.search(r'color:(\w+)', raw_comment)
        if color_match:
            edge_color = color_match.group(1)
            
        # Een lijn is pas een vrije lijn als de tag %%* in de comment staat
        is_free = bool(re.search(r'%%\s*\*', raw_comment))
        
        # Vrije lijnen zijn in orto-modus standaard orthogonaal, tenzij %% straight is opgegeven
        is_straight = bool(re.search(r'\bstraight\b', raw_comment, re.IGNORECASE))
        is_ort = is_free and not is_straight

        for index, (arrow_type, label) in enumerate(statement.links):
            is_structural = arrow_type == "~~~"
            
            for src_ref in statement.groups[index]:
                for dst_ref in statement.groups[index + 1]:
                    key = (src_ref.id, label, dst_ref.id, arrow_type)
                    if key in seen_edges:
                        continue
                    seen_edges.add(key)
                    doc.edges.append(Edge(
                        src_ref.id, label, dst_ref.id, is_free, arrow_type,
                        is_structural, edge_color, is_ort, raw_comment
                    ))
                    
                    if src_ref.id not in doc.subgraphs:
                        implicit_node_subgraphs.append((src_ref.id, current_sub_id))
                    if dst_ref.id not in doc.subgraphs:
                        implicit_node_subgraphs.append((dst_ref.id, current_sub_id))

    nodes = doc.nodes
    for node_id, node_type, label, class_name, sub_id in definitions:
        nodes[node_id] = _make_node(node_type, label, class_name, sub_id)
        if sub_id:
            if sub_id in doc.subgraphs:
                if node_id not in doc.subgraphs[sub_id]["nodes"]:
                    doc.subgraphs[sub_id]["nodes"].append(node_id)
            if sub_id in doc.graphnodes and node_id not in doc.graphnodes[sub_id].nodes:
                doc.graphnodes[sub_id].nodes.append(node_id)

    for node_id, sub_id in implicit_node_subgraphs:
        if node_id in doc.subgraphs:
            continue  # Sla subgraphs over als gewone nodes
        if node_id not in nodes:
            nodes[node_id] = {"label": node_id, "type": "rect", "class": None, "vars": {}}
        if sub_id:
            nodes[node_id]["subgraph"] = sub_id
            if sub_id in doc.subgraphs and node_id not in doc.subgraphs[sub_id]["nodes"]:
                doc.subgraphs[sub_id]["nodes"].append(node_id)
            if sub_id in doc.graphnodes and node_id not in doc.graphnodes[sub_id].nodes:
                doc.graphnodes[sub_id].nodes.append(node_id)

    for node_id, vars_dict in node_vars.items():
        if node_id in nodes:
            nodes[node_id]["vars"] = dict(vars_dict)

    for nodes_str, class_name in _CLASS_STMT_RE.findall(mermaid_text):
        for target in (n.strip() for n in nodes_str.split(",")):
            if target in nodes:
                nodes[target]["class"] = class_name
    for node_id, class_name in inline_classes:
        if node_id in nodes:
            nodes[node_id]["class"] = class_name

    return doc


def parse_mermaid(text):
    """Compatibele wrapper: (nodes, edges, class_defs, notes)."""
    doc = parse_mermaid_document(text)
    return doc.nodes, doc.edges, doc.class_defs, doc.notes