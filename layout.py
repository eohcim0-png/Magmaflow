# ==============================================================================
# MAGMAFLOW - LAYOUT (niveaus, kolommen en posities van de blokken)
# ==============================================================================
# Pure Python: geen Tkinter. Alle getallen zijn schermpixels bij schaal `scale`.
#
# Werkwijze
#   1. Niveaus: langste-pad-indeling. Terugwaartse pijlen (lussen) worden eerst
#      gevonden en tellen niet mee, zodat een lus nooit een blok omlaag duwt.
#   2. Kolommen: elke boom krijgt relatieve kolommen; ouders worden desgewenst
#      gecentreerd boven hun kinderen.
#   3. Posities: niveaus krijgen een afstand die meegroeit met de blokgrootte,
#      de afronding van de lijnen en vertakkingen/samenvoegingen.
import math
from collections import deque
from dataclasses import dataclass, field


@dataclass
class LayoutOptions:
    is_horizontal: bool
    is_reversed: bool
    scale: float
    node_width: float            # ingestelde (onzoomde) blokbreedte
    corner_radius: float         # ingestelde (onzoomde) afronding
    center_parents: bool = True
    sort_whish: bool = False
    canvas_width: int = 800
    subgraph_padding: float = 25.0


@dataclass
class LayoutResult:
    levels: dict = field(default_factory=dict)
    columns: dict = field(default_factory=dict)
    positions: dict = field(default_factory=dict)         # schermcoördinaten
    world_positions: dict = field(default_factory=dict)   # zoom- en pan-onafhankelijk
    center_x: int = 0
    back_edges: list = field(default_factory=list)        # [(bron, doel)] lussen


# ------------------------------------------------------------------------------
# 0. Subgraph-filtering (geïsoleerde vs. hiërarchisch verbonden subgraphs)
# ------------------------------------------------------------------------------
def _collect_subgraph_member_ids(sub_id, subgraphs, valid_nodes):
    members = []
    visited = set()
    stack = [sub_id]
    while stack:
        curr = stack.pop()
        if curr in visited or curr not in subgraphs:
            continue
        visited.add(curr)
        for nid in subgraphs[curr].get("nodes", ()):
            if nid in valid_nodes and nid not in members:
                members.append(nid)
        for child_id, child_data in subgraphs.items():
            if child_data.get("parent") == curr:
                stack.append(child_id)
    return members


def get_isolated_subgraphs(nodes, edges, subgraphs):
    """
    Geeft alleen de subgraphs terug waarvan geen enkele interne node een
    hiërarchische verbinding heeft met een node buiten die subgraph.
    """
    if not subgraphs:
        return {}

    isolated = {}
    for sub_id, sub_data in subgraphs.items():
        member_set = set(_collect_subgraph_member_ids(sub_id, subgraphs, nodes))
        if not member_set:
            continue

        has_hierarchical_crossing = False
        for edge in edges:
            is_non_hierarchical = (
                getattr(edge, "is_free", False)
                and not getattr(edge, "is_layout_structural", False)
            )
            if is_non_hierarchical or edge.arrow_type == "~~~":
                continue
            # Verbindingen op subgraph-niveau (bijv. SG1 --> SG2) tellen niet als kruising
            if edge.src in subgraphs or edge.dst in subgraphs:
                continue
            src_inside = edge.src in member_set
            dst_inside = edge.dst in member_set
            if src_inside != dst_inside:
                has_hierarchical_crossing = True
                break

        if not has_hierarchical_crossing:
            isolated[sub_id] = sub_data

    return isolated


# ------------------------------------------------------------------------------
# 1. Graaf en niveaus
# ------------------------------------------------------------------------------
@dataclass
class _Graph:
    adj: dict            # bron -> [(label, doel)] voor alle structurele pijlen
    in_degree: dict
    out_degree: dict


def _build_graph(nodes, edges, subgraphs=None):
    adj = {nid: [] for nid in nodes}
    in_degree = {nid: 0 for nid in nodes}
    out_degree = {nid: 0 for nid in nodes}

    subgraphs = subgraphs or {}

    sub_entries = {}
    sub_exits = {}
    for sub_id in subgraphs:
        members = _collect_subgraph_member_ids(sub_id, subgraphs, nodes)
        member_set = set(members)
        has_internal_in = set()
        has_internal_out = set()
        for edge in edges:
            if edge.is_free and not edge.is_layout_structural:
                continue
            if edge.src in member_set and edge.dst in member_set and edge.src != edge.dst:
                has_internal_out.add(edge.src)
                has_internal_in.add(edge.dst)
        sub_entries[sub_id] = [n for n in members if n not in has_internal_in] or members
        sub_exits[sub_id] = [n for n in members if n not in has_internal_out] or members

    for edge in edges:
        # Vrije lijnen (-.->, ---) beïnvloeden de hiërarchische lay-out niet
        if edge.is_free and not edge.is_layout_structural:
            continue

        src_nodes = sub_exits.get(edge.src, []) if edge.src in subgraphs else ([edge.src] if edge.src in nodes else [])
        dst_nodes = sub_entries.get(edge.dst, []) if edge.dst in subgraphs else ([edge.dst] if edge.dst in nodes else [])

        if not src_nodes or not dst_nodes:
            continue

        # Koppel de exit-nodes van de bron aan de entry-nodes van het doel
        for sn in src_nodes:
            for dn in dst_nodes:
                if sn in adj and dn in adj and sn != dn:
                    # Voorkom dubbele toevoeging in adj
                    if not any(target == dn for _, target in adj[sn]):
                        adj[sn].append((edge.label, dn))
                        in_degree[dn] += 1
                        out_degree[sn] += 1

    return _Graph(adj, in_degree, out_degree)


def _find_roots(nodes, graph):
    roots = [nid for nid, degree in graph.in_degree.items() if degree == 0]
    if roots:
        return roots
    if nodes:
        return [next(iter(nodes))]
    return roots


def _find_back_edges(nodes, graph, roots):
    """Iteratieve diepte-eerst-zoektocht; geeft {(bron, index_in_adj)} van lus-pijlen."""
    white, grey, black = 0, 1, 2
    color = dict.fromkeys(nodes, white)
    back = set()
    for start in list(roots) + list(nodes):
        if color[start] != white:
            continue
        color[start] = grey
        stack = [(start, 0)]
        while stack:
            node, index = stack.pop()
            children = graph.adj[node]
            if index < len(children):
                stack.append((node, index + 1))
                child = children[index][1]
                if color[child] == grey:
                    back.add((node, index))
                elif color[child] == white:
                    color[child] = grey
                    stack.append((child, 0))
            else:
                color[node] = black
    return back


def assign_levels(nodes, graph, roots, edges=None, subgraphs=None):
    """Geeft (levels, depth, back_edges).

    levels: langste afstand tot een bron, zonder lus-pijlen (Kahn).
    depth:  aantal blokken op het langste pad vanaf het blok naar beneden.
    """
    back = _find_back_edges(nodes, graph, roots)
    forward = {nid: [] for nid in nodes}
    pending = dict.fromkeys(nodes, 0)
    for nid in nodes:
        for index, (_, dst) in enumerate(graph.adj[nid]):
            if (nid, index) in back:
                continue
            forward[nid].append(dst)
            pending[dst] += 1

    levels = dict.fromkeys(nodes, 0)
    order = []
    queue = deque(nid for nid in nodes if pending[nid] == 0)
    while queue:
        current = queue.popleft()
        order.append(current)
        for dst in forward[current]:
            if levels[dst] < levels[current] + 1:
                levels[dst] = levels[current] + 1
            pending[dst] -= 1
            if pending[dst] == 0:
                queue.append(dst)

    # --------------------------------------------------------------------------
    # Subgraph Rij-bepaling (Y-as / level sturing op basis van --> tussen subgraphs)
    # --------------------------------------------------------------------------
    if subgraphs and edges:
        subgraph_levels = {}
        for sub_id, sub_data in subgraphs.items():
            sub_nodes = _collect_subgraph_member_ids(sub_id, subgraphs, nodes)
            if sub_nodes:
                node_lvls = [levels.get(n, 0) for n in sub_nodes if n in levels]
                subgraph_levels[sub_id] = min(node_lvls) if node_lvls else 0

        for edge in edges:
            if not edge.is_free and edge.src in subgraphs and edge.dst in subgraphs:
                src_lvl = subgraph_levels.get(edge.src, 0)
                dst_lvl = subgraph_levels.get(edge.dst, 0)
                if dst_lvl <= src_lvl:
                    new_lvl = src_lvl + 1
                    subgraph_levels[edge.dst] = new_lvl
                    for dn in _collect_subgraph_member_ids(edge.dst, subgraphs, nodes):
                        if dn in levels:
                            levels[dn] = max(levels[dn], new_lvl * 2)

    depth = dict.fromkeys(nodes, 1)
    for nid in reversed(order):
        for dst in forward[nid]:
            if depth[nid] < 1 + depth[dst]:
                depth[nid] = 1 + depth[dst]

    back_pairs = [(src, graph.adj[src][i][1]) for src, i in sorted(back)]
    return levels, depth, back_pairs


# ------------------------------------------------------------------------------
# 2. Kolommen
# ------------------------------------------------------------------------------
def _assign_subtree_columns(node, graph, depth, options, visited, node_to_sub=None):
    if node in visited:
        return {}
    visited.add(node)

    curr_sub = node_to_sub.get(node) if node_to_sub else None
    out_list = [
        (lbl, dst) for lbl, dst in graph.adj[node]
        if (node_to_sub.get(dst) if node_to_sub else None) == curr_sub
    ]
    if not out_list:
        return {node: 0}

    rel_cols = {}
    if len(out_list) == 1:
        _, child = out_list[0]
        child_rel = _assign_subtree_columns(child, graph, depth, options, visited, node_to_sub)
        rel_cols.update(child_rel)
        if options.center_parents:
            child_cols = list(child_rel.values())
            rel_cols[node] = sum(child_cols) / len(child_cols) if child_cols else 0
        else:
            rel_cols[node] = 0
        return rel_cols

    if options.sort_whish:
        def sort_key(item):
            label, dst = item
            is_ja = 1 if (label and label.upper() == "JA") else 0
            return (is_ja, depth[dst])
        ordered = sorted(out_list, key=sort_key, reverse=True)
    else:
        ordered = out_list

    current_offset = 0
    all_child_cols = []
    for _, child in ordered:
        child_rel = _assign_subtree_columns(child, graph, depth, options, visited, node_to_sub)
        if not child_rel:
            continue
        min_c = min(child_rel.values())
        shift = current_offset - min_c
        for c_nid, c_col in child_rel.items():
            rel_cols[c_nid] = c_col + shift
            all_child_cols.append(c_col + shift)
        max_c = max(child_rel.values())
        current_offset = shift + max_c + 1

    if options.center_parents and all_child_cols:
        rel_cols[node] = (min(all_child_cols) + max(all_child_cols)) / 2
    else:
        rel_cols[node] = 0
    return rel_cols


def assign_columns(nodes, graph, depth, roots, levels, options, subgraphs=None):
    node_to_sub = {}
    for sub_id, sub_data in (subgraphs or {}).items():
        if sub_data.get("parent") in (subgraphs or {}):
            continue
        for nid in _collect_subgraph_member_ids(sub_id, subgraphs, nodes):
            node_to_sub[nid] = sub_id

    # Verzamel zowel globale startnodes als interne startnodes van geïsoleerde subgraphs
    all_roots = list(roots)
    for nid in nodes:
        curr_sub = node_to_sub.get(nid)
        if curr_sub is not None:
            has_same_sub_parent = any(
                node_to_sub.get(src) == curr_sub
                for src, adj_list in graph.adj.items()
                for _, dst in adj_list
                if dst == nid
            )
            if not has_same_sub_parent and nid not in all_roots:
                all_roots.append(nid)

    columns = {}
    occupied_by_level = {}
    visited_global = set()
    start_offset = 0

    for root in all_roots:
        if root in visited_global:
            continue
        root_rel = _assign_subtree_columns(root, graph, depth, options, visited_global, node_to_sub)
        if not root_rel:
            continue
        min_col = min(root_rel.values())
        max_col = max(root_rel.values())

        curr_sub = node_to_sub.get(root)
        parent_cols = [
            columns[src]
            for src, adj_list in graph.adj.items()
            if src in columns and node_to_sub.get(src) != curr_sub
            for _, dst in adj_list
            if dst == root
        ]
        if parent_cols:
            target_mid = (min(parent_cols) + max(parent_cols)) / 2.0
            rel_mid = (min_col + max_col) / 2.0
            base_shift = target_mid - rel_mid
        else:
            base_shift = start_offset - min_col
            start_offset += (max_col - min_col) + 1

        # Verschuif een hele subgraph/subboom als blok bij overlap op een gedeeld niveau
        while any(
            (rel + base_shift) in occupied_by_level.get(levels[nid], ())
            for nid, rel in root_rel.items()
        ):
            base_shift += 1.0

        for nid, rel in root_rel.items():
            col = rel + base_shift
            columns[nid] = col
            occupied_by_level.setdefault(levels[nid], set()).add(col)

    for nid in nodes:
        columns.setdefault(nid, 0)

    # Twee blokken op hetzelfde niveau mogen niet dezelfde kolom delen.
    by_level = {}
    for nid in nodes:
        by_level.setdefault(levels[nid], []).append(nid)
    for members in by_level.values():
        members.sort(key=lambda n: columns[n])
        used = set()
        for nid in members:
            col = columns[nid]
            if col in used:
                shift = 1
                while (col + shift) in used:
                    shift += 1
                col += shift
                columns[nid] = col
            used.add(col)
    return columns


# ------------------------------------------------------------------------------
# 3. Posities
# ------------------------------------------------------------------------------
def compute_layout(nodes, edges, node_dimensions, options, subgraphs=None):
    """Berekent het complete layout. `node_dimensions` = {id: (breedte, hoogte)}."""
    result = LayoutResult()
    s = options.scale
    subgraphs = subgraphs or {}

    # De aangepaste subgraph-layout geldt uitsluitend voor subgraphs zonder
    # hiërarchische verbindingen met nodes buiten de subgraph.
    layout_subgraphs = get_isolated_subgraphs(nodes, edges, subgraphs)

    graph = _build_graph(nodes, edges, subgraphs)
    roots = _find_roots(nodes, graph)

    # Geef edges en geïsoleerde subgraphs mee zodat rij-bepaling direct plaatsvindt
    levels, depth, back_pairs = assign_levels(nodes, graph, roots, edges=edges, subgraphs=layout_subgraphs)
    columns = assign_columns(nodes, graph, depth, roots, levels, options, subgraphs=layout_subgraphs)
    result.levels, result.columns, result.back_edges = levels, columns, back_pairs

    nodes_by_level = {}
    for nid, level in levels.items():
        nodes_by_level.setdefault(level, []).append(nid)

    node_to_subgraph = {}
    for sub_id, sub_data in layout_subgraphs.items():
        if sub_data.get("parent") in layout_subgraphs:
            continue
        for nid in _collect_subgraph_member_ids(sub_id, layout_subgraphs, nodes):
            node_to_subgraph[nid] = sub_id

    # Een vork vanuit een gewoon blok naar gewone blokken krijgt extra ademruimte.
    regular_branch_levels = set()
    for source_id in nodes:
        if graph.out_degree.get(source_id, 0) <= 1:
            continue
        if nodes[source_id].get("type") == "rhombus":
            continue
        has_regular_target = any(
            child_id in nodes and nodes[child_id].get("type") != "rhombus"
            for _, child_id in graph.adj.get(source_id, [])
        )
        if has_regular_target:
            regular_branch_levels.add(levels[source_id])
    has_regular_branch = bool(regular_branch_levels)

    scaled_radius = max(0.0, float(options.corner_radius) * s)
    corner_clearance = int(math.ceil((2.0 * scaled_radius) + (24 * s)))

    # Voldoende verticale ruimte voor onderste padding + bovenste padding + koptekst
    extra_boundary_space = int((options.subgraph_padding * 2.0 + 65.0) * s)

    # Per niveau: de grootste afmeting langs de stroomrichting en de ruimte tot het volgende niveau.
    level_size, gap_after = {}, {}
    sorted_levels = sorted(nodes_by_level)
    for i, level in enumerate(sorted_levels):
        members = nodes_by_level[level]
        if options.is_horizontal:
            level_size[level] = max(node_dimensions[n][0] for n in members)
            extra_gap = int(120 * s)
        else:
            level_size[level] = max(node_dimensions[n][1] for n in members)
            extra_gap = int(90 * s)
            if any(graph.out_degree[n] > 1 for n in members):
                extra_gap = max(extra_gap, int(130 * s))
            if any(graph.in_degree[n] > 1 for n in members):
                extra_gap = max(extra_gap, int(160 * s))
        if level in regular_branch_levels:
            extra_gap = max(extra_gap, int(200 * s))

        if i < len(sorted_levels) - 1:
            next_level = sorted_levels[i + 1]
            next_members = nodes_by_level[next_level]
            current_subs = {node_to_subgraph.get(n) for n in members if n in node_to_subgraph}
            next_subs = {node_to_subgraph.get(n) for n in next_members if n in node_to_subgraph}
            if current_subs != next_subs:
                extra_gap += extra_boundary_space

        gap_after[level] = max(extra_gap, corner_clearance)

    ordered_levels = sorted(nodes_by_level)
    if options.is_reversed:
        ordered_levels.reverse()
    level_positions = {}
    current_pos = int(30 * s)
    previous = None
    for level in ordered_levels:
        if previous is not None:
            lower = min(previous, level)
            current_pos += int(level_size[previous] + gap_after[lower])
        level_positions[level] = current_pos
        previous = level

    center_x = max(options.canvas_width, 800) // 2
    result.center_x = center_x

    min_col = min(columns.values()) if columns else 0
    max_col = max(columns.values()) if columns else 0
    total_cols = max_col - min_col

    if nodes:
        secondary_idx = 1 if options.is_horizontal else 0
        widest = max(node_dimensions[n][secondary_idx] for n in nodes)
        base_secondary = max(options.node_width * s, widest)
    else:
        base_secondary = options.node_width * s

    secondary_gap = max(
        int(80 * s),
        corner_clearance,
        int(135 * s) if has_regular_branch else int(80 * s),
    )
    spacing = int(math.ceil(base_secondary + secondary_gap))
    start_offset = center_x if options.is_horizontal else (center_x - int((total_cols / 2) * spacing))

    for nid in nodes:
        level = levels[nid]
        level_pos = level_positions[level]
        col = columns[nid]
        width, height = node_dimensions[nid]
        if options.is_horizontal:
            x = level_pos + (width / 2)
            y = center_x + int((col - min_col) * spacing)
            world = (x / s, (y - center_x) / s)
        else:
            x = start_offset + int((col - min_col) * spacing)
            y = level_pos + (height / 2)
            world = ((x - center_x) / s, y / s)
        result.positions[nid] = (x, y)
        result.world_positions[nid] = world
    return result


def calculate_subgraph_layouts(subgraphs, node_positions):
    subgraph_boxes = {}
    for sg_id, data in subgraphs.items():
        n_list = data['nodes']
        if not n_list:
            continue

        min_x = min(node_positions[n]['x'] for n in n_list if n in node_positions)
        min_y = min(node_positions[n]['y'] for n in n_list if n in node_positions)
        max_x = max(node_positions[n]['x'] + node_positions[n]['width'] for n in n_list if n in node_positions)
        max_y = max(node_positions[n]['y'] + node_positions[n]['height'] for n in n_list if n in node_positions)

        padding = 20
        subgraph_boxes[sg_id] = {
            'title': data['title'],
            'x1': min_x - padding,
            'y1': min_y - padding - 20,
            'x2': max_x + padding,
            'y2': max_y + padding
        }
    return subgraph_boxes