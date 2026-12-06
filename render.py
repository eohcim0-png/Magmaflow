# ==============================================================================
# MAGMAFLOW - RENDER PIPELINE (flowchart tekenen op het canvas)
# ==============================================================================
import math
import os
import re
import textwrap
from collections import defaultdict, deque
from dataclasses import dataclass, field

from PIL import Image, ImageOps, ImageTk

import theme
from blokvormen import get_node_dimensions_and_text, draw_node_shape
from layout import LayoutOptions, compute_layout, get_isolated_subgraphs
from mermaid_parser import parse_mermaid_document, parse_frontmatter
from router import (
    RouteRequest,
    route_orthogonal_batch,
    subgraph_port,
    calculate_orthogonal_route,
    determine_ort_endpoints,
    rounded_polyline_points,
    build_rhombus_incoming_route,
    build_rhombus_outgoing_route,
    route_label_position,
    orthogonal_corner,
    build_ortho_line,
    _apply_bridges_to_path
)
from sim_engine import SimulationEngine
from i18n import t

_RE_BR = re.compile(r'<br\s*/?>', re.IGNORECASE)
_RE_BOLD = re.compile(r'<b>|<strong>', re.IGNORECASE)
_RE_ITALIC = re.compile(r'<i>|<em>', re.IGNORECASE)
_RE_HTML_TAG = re.compile(r'<[^>]+>')
_RE_STROKE_WIDTH = re.compile(r'stroke-width:\s*([0-9.]+)')
_RE_CLASS_STROKE_WIDTH = re.compile(r'([\d.]+)')

_OVERLAY_CACHE = {}
_OVERLAY_CACHE_MAX = 32
_PIL_IMAGE_CACHE = {}
_PIL_IMAGE_CACHE_MAX = 64


def parse_html_labels(text):
    """
    Vertaalt eenvoudige HTML-tags zoals <br>, <b>, <i> naar schone regels 
    en geeft aan of de tekst vet of cursief moet zijn.
    """
    if not text:
        return [""], "normal"
    
    clean_text = _RE_BR.sub('\n', text)
    
    is_bold = bool(_RE_BOLD.search(clean_text))
    is_italic = bool(_RE_ITALIC.search(clean_text))
    
    clean_text = _RE_HTML_TAG.sub('', clean_text)
    
    lines = clean_text.split('\n')
    weight = "bold" if is_bold else ("italic" if is_italic else "normal")
    
    return lines, weight    


def get_transparent_overlay(width, height, color=(21, 28, 44), alpha=60):
    w_int = max(1, int(width))
    h_int = max(1, int(height))
    cache_key = (w_int, h_int, color, alpha)
    cached = _OVERLAY_CACHE.get(cache_key)
    if cached is not None:
        return cached

    rgba_color = (*color, alpha)
    small_img = Image.new("RGBA", (16, 16), rgba_color)
    scaled_img = small_img.resize((w_int, h_int), Image.Resampling.BILINEAR)
    photo = ImageTk.PhotoImage(scaled_img)

    if len(_OVERLAY_CACHE) >= _OVERLAY_CACHE_MAX:
        _OVERLAY_CACHE.pop(next(iter(_OVERLAY_CACHE)))
    _OVERLAY_CACHE[cache_key] = photo
    return photo


def _get_cached_pil_image(full_img_path):
    try:
        mtime = os.path.getmtime(full_img_path)
    except OSError:
        return None
    cache_key = (full_img_path, mtime)
    cached = _PIL_IMAGE_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    pil_img = Image.open(full_img_path)
    pil_img.load()
    if len(_PIL_IMAGE_CACHE) >= _PIL_IMAGE_CACHE_MAX:
        _PIL_IMAGE_CACHE.pop(next(iter(_PIL_IMAGE_CACHE)))
    _PIL_IMAGE_CACHE[cache_key] = pil_img
    return pil_img.copy()
    

@dataclass
class _RenderContext:
    s: float
    is_horizontal: bool
    is_reversed: bool
    center_x: int
    line_width: float
    font_size_nodes: int
    font_size_bold: int
    font_size_edge: int
    nodes: dict
    class_defs: dict
    positions: dict
    node_dimensions: dict
    wrapped_texts: dict
    node_rects: dict
    free_color: str
    free_dash: object
    global_edge_color: str = ""
    preferred_axis: str = "vertical"
    font_family: str = "Arial"
    levels: dict = field(default_factory=dict)
    existing_ort_routes: list = field(default_factory=list)
    subgraphs: dict = field(default_factory=dict)
    subgraph_padding: float = 25.0
    subgraph_boxes: dict = field(default_factory=dict)


def _line_options(color, width, smooth=None, splinesteps=None, dash=None):
    options = {"fill": color, "width": width, "arrow": ""}
    if smooth is not None:
        options["smooth"] = smooth
    if splinesteps is not None:
        options["splinesteps"] = splinesteps
    if dash:
        options["dash"] = dash
    return options


def node_ports(node_type, x, y, w, h, s=1.0):
    """Geeft {'top','bottom','left','right': (x, y)}: het midden van elke rand van het getekende blok."""
    x1, y1, x2, y2 = x - w / 2, y - h / 2, x + w / 2, y + h / 2
    ports = {"top": (x, y1), "bottom": (x, y2), "left": (x1, y), "right": (x2, y)}
    return ports


def balance_shared_rhombus_children(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    h_gap=40.0,
    v_gap=40.0,
):
    """
    Plaatst gedeelde kinderen (zoals G en H) proportioneel onder twee of meer
    rhombussen (zoals E en F) en schuift hun onderliggende subboom (zoals I) mee,
    mits er op de betreffende niveaus voldoende vrije ruimte is.
    """
    if not positions:
        return positions

    spread_idx = 1 if is_horizontal else 0
    level_idx = 0 if is_horizontal else 1
    gap = v_gap if is_horizontal else h_gap

    def is_downstream(src_id, dst_id):
        src_lvl = positions[src_id][level_idx]
        dst_lvl = positions[dst_id][level_idx]
        return dst_lvl < src_lvl if is_reversed else dst_lvl > src_lvl

    parents_by_child = defaultdict(list)
    children_by_parent = defaultdict(list)
    for edge in edges:
        if getattr(edge, "is_free", False):
            continue
        if edge.src in positions and edge.dst in positions and edge.src != edge.dst:
            if is_downstream(edge.src, edge.dst):
                if edge.src not in parents_by_child[edge.dst]:
                    parents_by_child[edge.dst].append(edge.src)
                if edge.dst not in children_by_parent[edge.src]:
                    children_by_parent[edge.src].append(edge.dst)

    rhombus_groups = defaultdict(list)
    for child_id, p_ids in parents_by_child.items():
        # Uitzondering: als de gedeelde antwoordnode zelf een rhombus is met
        # eigen keuzetakken, weegt centreren tussen die takken zwaarder.
        if (
            nodes.get(child_id, {}).get("type") == "rhombus"
            and len(children_by_parent.get(child_id, ())) >= 2
        ):
            continue

        rhombus_parents = [
            pid for pid in p_ids
            if nodes.get(pid, {}).get("type") == "rhombus"
        ]
        if len(rhombus_parents) >= 2:
            lvl = round(positions[child_id][level_idx] / 5.0) * 5
            parent_key = tuple(sorted(rhombus_parents))
            rhombus_groups[(lvl, parent_key)].append(child_id)

    if not rhombus_groups:
        return positions

    nodes_by_lvl = defaultdict(list)
    for nid, pos in positions.items():
        nodes_by_lvl[round(pos[level_idx] / 5.0) * 5].append(nid)

    sorted_groups = sorted(
        rhombus_groups.items(),
        key=lambda item: item[0][0],
        reverse=is_reversed,
    )

    for (lvl, parent_ids), child_ids in sorted_groups:
        sorted_parents = sorted(parent_ids, key=lambda pid: positions[pid][spread_idx])
        sorted_children = sorted(child_ids, key=lambda cid: positions[cid][spread_idx])

        p_min = positions[sorted_parents[0]][spread_idx]
        p_max = positions[sorted_parents[-1]][spread_idx]
        p_mid = (p_min + p_max) / 2.0
        p_span = p_max - p_min

        child_sizes = [node_dimensions[cid][spread_idx] for cid in sorted_children]
        n = len(sorted_children)
        total_group_size = sum(child_sizes) + (n - 1) * gap

        ideal_centers = []
        if n == 1:
            ideal_centers = [p_mid]
        elif p_span > total_group_size:
            for i in range(n):
                fraction = (i + 0.5) / n
                ideal_centers.append(p_min + fraction * p_span)
        else:
            cursor = p_mid - total_group_size / 2.0
            for size in child_sizes:
                ideal_centers.append(cursor + size / 2.0)
                cursor += size + gap

        for i in range(1, n):
            min_allowed = (
                ideal_centers[i - 1]
                + child_sizes[i - 1] / 2.0
                + gap
                + child_sizes[i] / 2.0
            )
            if ideal_centers[i] < min_allowed:
                ideal_centers[i] = min_allowed

        actual_left = ideal_centers[0] - child_sizes[0] / 2.0
        actual_right = ideal_centers[-1] + child_sizes[-1] / 2.0
        shift_to_mid = p_mid - ((actual_left + actual_right) / 2.0)
        ideal_centers = [c + shift_to_mid for c in ideal_centers]

        target_left = ideal_centers[0] - child_sizes[0] / 2.0
        target_right = ideal_centers[-1] + child_sizes[-1] / 2.0

        child_set = set(sorted_children)
        left_bound = float("-inf")
        right_bound = float("inf")
        current_group_mid = (
            positions[sorted_children[0]][spread_idx]
            + positions[sorted_children[-1]][spread_idx]
        ) / 2.0

        for other_id in nodes_by_lvl.get(lvl, ()):
            if other_id in child_set:
                continue
            other_half = node_dimensions[other_id][spread_idx] / 2.0
            other_center = positions[other_id][spread_idx]

            if other_center < current_group_mid:
                left_bound = max(left_bound, other_center + other_half + gap)
            else:
                right_bound = min(right_bound, other_center - other_half - gap)

        if (right_bound - left_bound) < total_group_size:
            continue

        correction = 0.0
        if target_left < left_bound:
            correction = left_bound - target_left
        elif target_right > right_bound:
            correction = right_bound - target_right

        shifts = {}
        for cid, new_center in zip(sorted_children, ideal_centers):
            old_center = positions[cid][spread_idx]
            final_center = new_center + correction
            shifts[cid] = final_center - old_center

            x, y = positions[cid]
            if is_horizontal:
                positions[cid] = (x, final_center)
            else:
                positions[cid] = (final_center, y)

        descendants = set()
        queue = deque(sorted_children)
        while queue:
            curr = queue.popleft()
            for nxt in children_by_parent.get(curr, ()):
                if nxt not in descendants and nxt not in child_set:
                    descendants.add(nxt)
                    queue.append(nxt)

        avg_shift = sum(shifts.values()) / len(shifts) if shifts else 0.0
        ordered_descendants = sorted(
            descendants,
            key=lambda nid: (
                -positions[nid][level_idx] if is_reversed else positions[nid][level_idx],
                -positions[nid][spread_idx] if avg_shift > 0 else positions[nid][spread_idx],
            ),
        )
        for desc_id in ordered_descendants:
            moved_parents = [
                p for p in parents_by_child[desc_id] if p in shifts
            ]
            if not moved_parents:
                continue

            desired_shift = sum(shifts[p] for p in moved_parents) / len(moved_parents)
            if abs(desired_shift) < 1e-3:
                continue

            desc_lvl = round(positions[desc_id][level_idx] / 5.0) * 5
            desc_half = node_dimensions[desc_id][spread_idx] / 2.0
            old_center = positions[desc_id][spread_idx]

            d_left_bound = float("-inf")
            d_right_bound = float("inf")
            for other_id in nodes_by_lvl.get(desc_lvl, ()):
                if other_id == desc_id:
                    continue
                other_half = node_dimensions[other_id][spread_idx] / 2.0
                other_center = positions[other_id][spread_idx]
                if other_center < old_center:
                    d_left_bound = max(d_left_bound, other_center + other_half + gap)
                else:
                    d_right_bound = min(d_right_bound, other_center - other_half - gap)

            min_center = d_left_bound + desc_half
            max_center = d_right_bound - desc_half
            if min_center > max_center:
                continue

            new_center = max(min_center, min(max_center, old_center + desired_shift))
            applied_shift = new_center - old_center
            shifts[desc_id] = applied_shift

            x, y = positions[desc_id]
            if is_horizontal:
                positions[desc_id] = (x, new_center)
            else:
                positions[desc_id] = (new_center, y)

    return positions


def _solve_1d_centered_cluster(items, left_bound, right_bound, gap):
    """
    Plaatst een reeks opeenvolgende nodes op één rij zo dicht mogelijk bij hun
    ideale midden (target), zonder onderlinge overlap en binnen [left_bound, right_bound].
    """
    if not items:
        return {}

    # Pool Adjacent Violators: voeg overlappende ideale posities samen tot één blok
    clusters = []
    for nid, half, target in items:
        clusters.append({
            "nodes": [(nid, half)],
            "width": 2.0 * half,
            "center": target,
            "weight": 1.0,
        })
        while len(clusters) >= 2:
            prev = clusters[-2]
            curr = clusters[-1]
            min_dist = (prev["width"] + curr["width"]) / 2.0 + gap
            if curr["center"] - prev["center"] < min_dist:
                total_w = prev["width"] + gap + curr["width"]
                total_weight = prev["weight"] + curr["weight"]
                merged_center = (
                    prev["center"] * prev["weight"] + curr["center"] * curr["weight"]
                ) / total_weight
                clusters[-2] = {
                    "nodes": prev["nodes"] + curr["nodes"],
                    "width": total_w,
                    "center": merged_center,
                    "weight": total_weight,
                }
                clusters.pop()
            else:
                break

    # Begrens tegen left_bound en right_bound
    if clusters[0]["center"] - clusters[0]["width"] / 2.0 < left_bound:
        clusters[0]["center"] = left_bound + clusters[0]["width"] / 2.0
    for i in range(1, len(clusters)):
        min_c = clusters[i - 1]["center"] + (clusters[i - 1]["width"] + clusters[i]["width"]) / 2.0 + gap
        if clusters[i]["center"] < min_c:
            clusters[i]["center"] = min_c

    if clusters[-1]["center"] + clusters[-1]["width"] / 2.0 > right_bound:
        clusters[-1]["center"] = right_bound - clusters[-1]["width"] / 2.0
    for i in range(len(clusters) - 2, -1, -1):
        max_c = clusters[i + 1]["center"] - (clusters[i + 1]["width"] + clusters[i]["width"]) / 2.0 - gap
        if clusters[i]["center"] > max_c:
            clusters[i]["center"] = max_c

    result = {}
    for cl in clusters:
        cursor = cl["center"] - cl["width"] / 2.0
        for nid, half in cl["nodes"]:
            result[nid] = cursor + half
            cursor += 2.0 * half + gap
    return result


def _build_layout_alignment_helpers(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    gap=80.0,
    subgraphs=None,
    subgraph_padding=50.0,
    scale=1.0,
    node_scale=1.0,
):
    spread_idx = 1 if is_horizontal else 0
    level_idx = 0 if is_horizontal else 1

    node_to_sub = {}
    for sub_id, sub_data in (subgraphs or {}).items():
        for nid in sub_data.get("nodes", ()):
            node_to_sub[nid] = sub_id

    def is_downstream(src_id, dst_id):
        src_lvl = positions[src_id][level_idx]
        dst_lvl = positions[dst_id][level_idx]
        return dst_lvl < src_lvl if is_reversed else dst_lvl > src_lvl

    children_by_parent = defaultdict(list)
    parents_by_child = defaultdict(list)
    for edge in edges:
        if getattr(edge, "is_free", False) or edge.arrow_type == "~~~":
            continue
        if edge.src in positions and edge.dst in positions and edge.src != edge.dst:
            if is_downstream(edge.src, edge.dst):
                if edge.dst not in children_by_parent[edge.src]:
                    children_by_parent[edge.src].append(edge.dst)
                if edge.src not in parents_by_child[edge.dst]:
                    parents_by_child[edge.dst].append(edge.src)

    nodes_by_lvl = defaultdict(list)
    for nid, pos in positions.items():
        lvl = round(pos[level_idx] / 5.0) * 5
        nodes_by_lvl[lvl].append(nid)

    root_nodes = [
        nid for nid in positions
        if not parents_by_child.get(nid) and nid not in node_to_sub
    ]
    single_root = root_nodes[0] if len(root_nodes) == 1 else None

    def compute_current_subgraph_boxes():
        boxes = {}
        pad = int(subgraph_padding * scale)
        font_size = max(9, int(11 * scale * node_scale))
        for sub_id, sub_data in (subgraphs or {}).items():
            valid_rects = [
                (
                    positions[nid][0] - node_dimensions[nid][0] / 2.0,
                    positions[nid][1] - node_dimensions[nid][1] / 2.0,
                    positions[nid][0] + node_dimensions[nid][0] / 2.0,
                    positions[nid][1] + node_dimensions[nid][1] / 2.0,
                )
                for nid in sub_data.get("nodes", ())
                if nid in positions
            ]
            if not valid_rects:
                continue
            base_min_x = min(r[0] for r in valid_rects) - pad
            base_max_x = max(r[2] for r in valid_rects) + pad
            avail_w = max(50, (base_max_x - base_min_x) - (pad * 2))
            label = sub_data.get("label", sub_id)
            chars_per_line = max(10, int(avail_w / (font_size * 0.6)))
            num_lines = max(1, (len(label) + chars_per_line - 1) // chars_per_line)
            header_h = max(int(48 * scale), int(num_lines * font_size * 1.4 + 38 * scale))
            boxes[sub_id] = (
                base_min_x,
                min(r[1] for r in valid_rects) - pad - header_h,
                base_max_x,
                max(r[3] for r in valid_rects) + pad,
            )
        return boxes

    def align_level(row_nodes, target_fn, sub_boxes=None):
        row_sorted = sorted(row_nodes, key=lambda nid: positions[nid][spread_idx])
        n_row = len(row_sorted)
        idx = 0
        while idx < n_row:
            nid = row_sorted[idx]
            target = target_fn(nid)
            if target is None:
                idx += 1
                continue

            sub_ctx = node_to_sub.get(nid)
            block = []
            end_idx = idx
            while end_idx < n_row:
                cand = row_sorted[end_idx]
                if node_to_sub.get(cand) != sub_ctx:
                    break
                cand_target = target_fn(cand)
                if cand_target is None:
                    break
                block.append((cand, node_dimensions[cand][spread_idx] / 2.0, cand_target))
                end_idx += 1

            pad_scaled = subgraph_padding * scale
            clearance = max(20.0 * scale, gap * 0.5)

            left_bound = float("-inf")
            if idx > 0:
                left_neighbor = row_sorted[idx - 1]
                extra_pad = pad_scaled if (sub_ctx != node_to_sub.get(left_neighbor)) else 0.0
                left_bound = (
                    positions[left_neighbor][spread_idx]
                    + node_dimensions[left_neighbor][spread_idx] / 2.0
                    + (max(gap, clearance) if extra_pad > 0 else gap)
                    + extra_pad
                )

            right_bound = float("inf")
            if end_idx < n_row:
                right_neighbor = row_sorted[end_idx]
                extra_pad = pad_scaled if (sub_ctx != node_to_sub.get(right_neighbor)) else 0.0
                right_bound = (
                    positions[right_neighbor][spread_idx]
                    - node_dimensions[right_neighbor][spread_idx] / 2.0
                    - (max(gap, clearance) if extra_pad > 0 else gap)
                    - extra_pad
                )

            if sub_ctx is not None and sub_boxes and sub_ctx in sub_boxes:
                b_own = sub_boxes[sub_ctx]
                own_lvl_min = b_own[0] if is_horizontal else b_own[1]
                own_lvl_max = b_own[2] if is_horizontal else b_own[3]
                own_sp_mid = ((b_own[1] + b_own[3]) / 2.0) if is_horizontal else ((b_own[0] + b_own[2]) / 2.0)
                for other_id, (ox, oy) in positions.items():
                    if node_to_sub.get(other_id) == sub_ctx:
                        continue
                    ow, oh = node_dimensions[other_id]
                    o_lvl_min = (ox - ow / 2.0) if is_horizontal else (oy - oh / 2.0)
                    o_lvl_max = (ox + ow / 2.0) if is_horizontal else (oy + oh / 2.0)
                    if o_lvl_max + clearance > own_lvl_min and o_lvl_min - clearance < own_lvl_max:
                        o_sp_min = (oy - oh / 2.0) if is_horizontal else (ox - ow / 2.0)
                        o_sp_max = (oy + oh / 2.0) if is_horizontal else (ox + ow / 2.0)
                        if o_sp_max <= own_sp_mid:
                            left_bound = max(left_bound, o_sp_max + pad_scaled + clearance)
                        elif o_sp_min >= own_sp_mid:
                            right_bound = min(right_bound, o_sp_min - pad_scaled - clearance)

            intervals = [(left_bound, right_bound)]
            if sub_boxes:
                block_lvl_min = min(
                    positions[cid][level_idx] - node_dimensions[cid][level_idx] / 2.0
                    for cid, _, _ in block
                )
                block_lvl_max = max(
                    positions[cid][level_idx] + node_dimensions[cid][level_idx] / 2.0
                    for cid, _, _ in block
                )
                forbidden = []
                for s_id, b in sub_boxes.items():
                    if s_id == sub_ctx:
                        continue
                    b_lvl_min = b[0] if is_horizontal else b[1]
                    b_lvl_max = b[2] if is_horizontal else b[3]
                    if block_lvl_max + clearance > b_lvl_min and block_lvl_min - clearance < b_lvl_max:
                        own_pad_extra = pad_scaled if sub_ctx is not None else 0.0
                        b_sp_min = (b[1] if is_horizontal else b[0]) - clearance - own_pad_extra
                        b_sp_max = (b[3] if is_horizontal else b[2]) + clearance + own_pad_extra
                        forbidden.append((b_sp_min, b_sp_max))

                for f_min, f_max in sorted(forbidden):
                    next_intervals = []
                    for iv_l, iv_r in intervals:
                        if f_max <= iv_l or f_min >= iv_r:
                            next_intervals.append((iv_l, iv_r))
                        else:
                            if f_min > iv_l:
                                next_intervals.append((iv_l, f_min))
                            if f_max < iv_r:
                                next_intervals.append((f_max, iv_r))
                    intervals = next_intervals

            min_needed = sum(2.0 * h for _, h, _ in block) + max(0, len(block) - 1) * gap
            target_map = {cid: tgt for cid, _, tgt in block}
            best_centers = None
            best_score = float("inf")

            for iv_l, iv_r in intervals:
                if (iv_r - iv_l) < min_needed:
                    continue
                cand_centers = _solve_1d_centered_cluster(block, iv_l, iv_r, gap)
                score = sum(
                    abs(cand_centers[cid] - target_map[cid])
                    + 0.01 * abs(cand_centers[cid] - positions[cid][spread_idx])
                    for cid in cand_centers
                )
                if score < best_score:
                    best_score = score
                    best_centers = cand_centers

            if best_centers is not None:
                for moved_id, new_c in best_centers.items():
                    x, y = positions[moved_id]
                    positions[moved_id] = (x, new_c) if is_horizontal else (new_c, y)

            idx = end_idx

    def node_under_parent_target(nid):
        """
        Bepaalt de ideale uitlijnpositie onder een moedernode voor:
        1. Elke directe enkele vervolgnode onder een moedernode met één kind.
        2. Elke rhombus onder één of meerdere niet-rhombus moedernodes.
        """
        parents = parents_by_child.get(nid, ())
        if not parents:
            return None

        if len(parents) == 1 and len(children_by_parent.get(parents[0], ())) == 1:
            return positions[parents[0]][spread_idx]

        if nodes.get(nid, {}).get("type") != "rhombus":
            return None

        non_rhombus_parents = [
            pid for pid in parents
            if nodes.get(pid, {}).get("type") != "rhombus"
        ]
        if not non_rhombus_parents:
            return None
        if len(non_rhombus_parents) == 1:
            return positions[non_rhombus_parents[0]][spread_idx]
        parent_centers = [positions[pid][spread_idx] for pid in non_rhombus_parents]
        return (min(parent_centers) + max(parent_centers)) / 2.0

    def is_anchored_rhombus(nid):
        if nodes.get(nid, {}).get("type") != "rhombus":
            return False
        return nid == single_root or node_under_parent_target(nid) is not None

    return (
        spread_idx,
        node_to_sub,
        children_by_parent,
        parents_by_child,
        nodes_by_lvl,
        compute_current_subgraph_boxes,
        align_level,
        node_under_parent_target,
        is_anchored_rhombus,
        single_root,
    )


def align_rhombuses_under_parents(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    gap=80.0,
    subgraphs=None,
    subgraph_padding=50.0,
    scale=1.0,
    node_scale=1.0,
):
    """
    Plaatst directe enkele vervolgnodes en rhombussen (top-down) zo mogelijk
    direct onder hun moedernode.
    """
    if not positions:
        return positions

    (
        _,
        _,
        _,
        _,
        nodes_by_lvl,
        compute_current_subgraph_boxes,
        align_level,
        node_under_parent_target,
        _,
        _,
    ) = _build_layout_alignment_helpers(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
    top_down_levels = sorted(nodes_by_lvl.keys(), reverse=is_reversed)
    for lvl in top_down_levels:
        align_level(nodes_by_lvl[lvl], node_under_parent_target, sub_boxes=sub_boxes)

    return positions


def align_rhombuses_and_roots(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    gap=80.0,
    subgraphs=None,
    subgraph_padding=50.0,
    scale=1.0,
    node_scale=1.0,
):
    """
    1. Centreert onverankerde rhombussen (bottom-up) zo veel mogelijk tussen hun
       uitgaande keuzetakken zonder buren op dezelfde rij te overlappen.
    2. Centreert een enkele startnode (ook als dit een rhombus is)
       in het midden van de flowchart.
    3. Plaatst directe vervolgnodes en rhombussen (top-down) onder hun moedernode.
    4. Centreert beslissingstakken symmetrisch onder verankerde rhombussen.
    5. Lijnt een enkele eindnode uit op dezelfde as als de beginnode.
    """
    if not positions:
        return positions

    (
        spread_idx,
        node_to_sub,
        children_by_parent,
        parents_by_child,
        nodes_by_lvl,
        compute_current_subgraph_boxes,
        align_level,
        node_under_parent_target,
        is_anchored_rhombus,
        single_root,
    ) = _build_layout_alignment_helpers(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    level_idx = 0 if is_horizontal else 1
    bottom_up_levels = sorted(nodes_by_lvl.keys(), reverse=not is_reversed)
    top_down_levels = sorted(nodes_by_lvl.keys(), reverse=is_reversed)

    # Stap 1: Onverankerde rhombussen bottom-up tussen uitgaande beslissingstakken plaatsen
    def rhombus_target(nid):
        if nodes.get(nid, {}).get("type") != "rhombus":
            return None
        if is_anchored_rhombus(nid):
            return None
        kids = children_by_parent.get(nid, ())
        if len(kids) < 2:
            return None
        kid_centers = [positions[cid][spread_idx] for cid in kids]
        return (min(kid_centers) + max(kid_centers)) / 2.0

    for lvl in bottom_up_levels:
        align_level(nodes_by_lvl[lvl], rhombus_target)

    # Stap 2: Enkele startnode altijd in het midden van de flow zetten
    if single_root is not None:
        sub_boxes = compute_current_subgraph_boxes()
        all_min = min(positions[nid][spread_idx] - node_dimensions[nid][spread_idx] / 2.0 for nid in positions)
        all_max = max(positions[nid][spread_idx] + node_dimensions[nid][spread_idx] / 2.0 for nid in positions)
        global_mid = (all_min + all_max) / 2.0

        def start_node_target(nid):
            return global_mid if nid == single_root else None

        for lvl in bottom_up_levels:
            align_level(nodes_by_lvl[lvl], start_node_target, sub_boxes=sub_boxes)

    # Stap 3: Directe vervolgnodes en rhombussen top-down onder hun moedernode plaatsen
    sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
    for lvl in top_down_levels:
        align_level(nodes_by_lvl[lvl], node_under_parent_target, sub_boxes=sub_boxes)

    # Stap 4: Beslissingstakken symmetrisch onder verankerde rhombussen centreren
    positions = center_children_under_rhombuses(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    # Stap 4b: Controleer of de keuzetakken (kinderen van een rhombus) genoeg
    # ruimte hebben ten opzichte van aangrenzende bomen op hun rij. Zo niet,
    # schuif dan de aangrenzende bomen naar links of rechts op en hercentreer.
    positions = ensure_rhombus_children_room_and_shift_neighbors(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    # Stap 5: Enkele eindnode uitlijnen op de middenas van de beginnode
    sink_nodes = [
        nid for nid in positions
        if not children_by_parent.get(nid) and nid not in node_to_sub
    ]
    if single_root is not None and len(sink_nodes) == 1 and sink_nodes[0] != single_root:
        sink_id = sink_nodes[0]
        root_mid = positions[single_root][spread_idx]
        sink_lvl = round(positions[sink_id][level_idx] / 5.0) * 5
        sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
        align_level(
            nodes_by_lvl[sink_lvl],
            lambda nid, s_id=sink_id, tgt=root_mid: tgt if nid == s_id else None,
            sub_boxes=sub_boxes,
        )

    return positions
    
def ensure_rhombus_children_room_and_shift_neighbors(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    gap=80.0,
    subgraphs=None,
    subgraph_padding=50.0,
    scale=1.0,
    node_scale=1.0,
):
    """
    Kijkt of de kinderen van elke rhombus (met >= 2 uitgaande takken) op hun
    niveau genoeg ruimte hebben om naast/onder de rhombus te passen. Als een
    kind of de gezamenlijke kindergroep te weinig ruimte heeft omdat er bomen
    naast staan, worden de aangrenzende bomen (inclusief hun onderliggende
    subboom en buren aan diezelfde kant) naar links of rechts opgeschoven.
    Daarna worden de keuzetakken en rhombussen opnieuw gecentreerd.
    """
    if not positions:
        return positions

    (
        spread_idx,
        _,
        children_by_parent,
        parents_by_child,
        nodes_by_lvl,
        compute_current_subgraph_boxes,
        align_level,
        node_under_parent_target,
        is_anchored_rhombus,
        single_root,
    ) = _build_layout_alignment_helpers(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    level_idx = 0 if is_horizontal else 1

    def _collect_downward_tree(start_id):
        visited = set()
        queue = deque([start_id])
        while queue:
            curr = queue.popleft()
            if curr in visited:
                continue
            visited.add(curr)
            for nxt in children_by_parent.get(curr, ()):
                if nxt not in visited:
                    queue.append(nxt)
        return visited

    def _subtree_bounds(root_ids, lvl_filter_ref_id=None, check_below=True):
        tree = set()
        for rid in root_ids:
            tree |= _collect_downward_tree(rid)
        if not tree:
            return None
        s_min = min(positions[n][spread_idx] - node_dimensions[n][spread_idx] / 2.0 for n in tree)
        s_max = max(positions[n][spread_idx] + node_dimensions[n][spread_idx] / 2.0 for n in tree)
        return s_min, s_max, tree

    def _shift_nodes(node_ids, delta):
        if abs(delta) < 1e-3 or not node_ids:
            return
        for nid in node_ids:
            px, py = positions[nid]
            positions[nid] = (px, py + delta) if is_horizontal else (px + delta, py)

    rhombuses = [
        nid for nid, ndata in nodes.items()
        if ndata.get("type") == "rhombus"
        and nid in positions
        and len(children_by_parent.get(nid, ())) >= 2
    ]
    if not rhombuses:
        return positions

    bottom_up_levels = sorted(nodes_by_lvl.keys(), reverse=not is_reversed)
    top_down_levels = sorted(nodes_by_lvl.keys(), reverse=is_reversed)
    any_shifted = False

    # Controleer rhombussen van onder naar boven zodat diepe takken eerst ruimte krijgen
    rhombuses_sorted = sorted(
        rhombuses,
        key=lambda r: positions[r][level_idx],
        reverse=not is_reversed,
    )

    for r_id in rhombuses_sorted:
        kids = [cid for cid in children_by_parent.get(r_id, ()) if cid in positions]
        if len(kids) < 2:
            continue

        # Bereken de benodigde breedte voor de kinderen onder de rhombus
        sorted_kids = sorted(kids, key=lambda cid: positions[cid][spread_idx])
        kid_sizes = [node_dimensions[cid][spread_idx] for cid in sorted_kids]
        needed_kids_span = sum(kid_sizes) + (len(sorted_kids) - 1) * gap
        r_center = positions[r_id][spread_idx]
        r_half = node_dimensions[r_id][spread_idx] / 2.0
        half_span = max(needed_kids_span / 2.0, r_half)

        desired_left = r_center - half_span
        desired_right = r_center + half_span

        # Verzamel alle nodes die bij de rhombus en zijn kinderen/subbomen horen
        rhombus_and_kids_tree = _collect_downward_tree(r_id)

        # Controleer per kind-niveau of er bomen/nodes naast de gewenste kindergroep staan
        kid_levels = sorted(
            {round(positions[cid][level_idx] / 5.0) * 5 for cid in sorted_kids},
            reverse=not is_reversed,
        )

        for klvl in kid_levels:
            row_nodes = nodes_by_lvl.get(klvl, ())
            external_nodes = [n for n in row_nodes if n not in rhombus_and_kids_tree]
            if not external_nodes:
                continue

            # Links van de rhombus-as staande externe bomen -> schuif naar links (-1)
            left_neighbors = [
                n for n in external_nodes
                if positions[n][spread_idx] < r_center
            ]
            if left_neighbors:
                max_left_edge = max(
                    positions[n][spread_idx] + node_dimensions[n][spread_idx] / 2.0
                    for n in left_neighbors
                )
                required_left_edge = desired_left - gap
                if max_left_edge > required_left_edge + 1.0:
                    shift_left = required_left_edge - max_left_edge  # negatief
                    move_set = set()
                    for ln in left_neighbors:
                        move_set |= (_collect_downward_tree(ln) - rhombus_and_kids_tree)
                    # Ook alle andere nodes op dit of lagere niveaus die links van de
                    # meest rechtse linkerbuur staan meeschuiven zodat ze niet botsen
                    anchor_left = max(positions[n][spread_idx] for n in left_neighbors)
                    for other_id in list(positions.keys()):
                        if other_id in rhombus_and_kids_tree or other_id in move_set:
                            continue
                        other_lvl = positions[other_id][level_idx]
                        same_or_below = (
                            other_lvl <= positions[left_neighbors[0]][level_idx] + 5.0
                            if is_reversed
                            else other_lvl >= positions[left_neighbors[0]][level_idx] - 5.0
                        )
                        if same_or_below and positions[other_id][spread_idx] <= anchor_left + 1.0:
                            move_set |= (_collect_downward_tree(other_id) - rhombus_and_kids_tree)
                    _shift_nodes(move_set, shift_left)
                    any_shifted = True

            # Rechts van de rhombus-as staande externe bomen -> schuif naar rechts (+1)
            right_neighbors = [
                n for n in external_nodes
                if positions[n][spread_idx] >= r_center
            ]
            if right_neighbors:
                min_right_edge = min(
                    positions[n][spread_idx] - node_dimensions[n][spread_idx] / 2.0
                    for n in right_neighbors
                )
                required_right_edge = desired_right + gap
                if min_right_edge < required_right_edge - 1.0:
                    shift_right = required_right_edge - min_right_edge  # positief
                    move_set = set()
                    for rn in right_neighbors:
                        move_set |= (_collect_downward_tree(rn) - rhombus_and_kids_tree)
                    anchor_right = min(positions[n][spread_idx] for n in right_neighbors)
                    for other_id in list(positions.keys()):
                        if other_id in rhombus_and_kids_tree or other_id in move_set:
                            continue
                        other_lvl = positions[other_id][level_idx]
                        same_or_below = (
                            other_lvl <= positions[right_neighbors[0]][level_idx] + 5.0
                            if is_reversed
                            else other_lvl >= positions[right_neighbors[0]][level_idx] - 5.0
                        )
                        if same_or_below and positions[other_id][spread_idx] >= anchor_right - 1.0:
                            move_set |= (_collect_downward_tree(other_id) - rhombus_and_kids_tree)
                    _shift_nodes(move_set, shift_right)
                    any_shifted = True

    if any_shifted:
        def rhombus_target(nid):
            if nodes.get(nid, {}).get("type") != "rhombus":
                return None
            if is_anchored_rhombus(nid):
                return None
            rkids = children_by_parent.get(nid, ())
            if len(rkids) < 2:
                return None
            kid_centers = [positions[cid][spread_idx] for cid in rkids]
            return (min(kid_centers) + max(kid_centers)) / 2.0

        for lvl in bottom_up_levels:
            align_level(nodes_by_lvl[lvl], rhombus_target)

        sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
        for lvl in top_down_levels:
            align_level(nodes_by_lvl[lvl], node_under_parent_target, sub_boxes=sub_boxes)

        positions = center_children_under_rhombuses(
            positions=positions,
            nodes=nodes,
            edges=edges,
            node_dimensions=node_dimensions,
            is_horizontal=is_horizontal,
            is_reversed=is_reversed,
            gap=gap,
            subgraphs=subgraphs,
            subgraph_padding=subgraph_padding,
            scale=scale,
            node_scale=node_scale,
        )

        if single_root is not None:
            sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
            all_min = min(positions[nid][spread_idx] - node_dimensions[nid][spread_idx] / 2.0 for nid in positions)
            all_max = max(positions[nid][spread_idx] + node_dimensions[nid][spread_idx] / 2.0 for nid in positions)
            global_mid = (all_min + all_max) / 2.0
            for lvl in bottom_up_levels:
                align_level(
                    nodes_by_lvl[lvl],
                    lambda nid, r=single_root, m=global_mid: m if nid == r else None,
                    sub_boxes=sub_boxes,
                )

    return positions


def center_children_under_rhombuses(
    positions,
    nodes,
    edges,
    node_dimensions,
    is_horizontal=False,
    is_reversed=False,
    gap=140.0,
    subgraphs=None,
    subgraph_padding=50.0,
    scale=1.0,
    node_scale=1.0,
):
    """
    Centreert de directe keuzetakken van een verankerde rhombus (inclusief
    een begin-rhombus) symmetrisch onder die rhombus en schuift hun
    onderliggende subboom mee. Behoudt daarbij bestaande subboom-breedte.
    """
    if not positions:
        return positions

    (
        spread_idx,
        _,
        children_by_parent,
        parents_by_child,
        nodes_by_lvl,
        compute_current_subgraph_boxes,
        align_level,
        node_under_parent_target,
        is_anchored_rhombus,
        single_root,
    ) = _build_layout_alignment_helpers(
        positions=positions,
        nodes=nodes,
        edges=edges,
        node_dimensions=node_dimensions,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        gap=gap,
        subgraphs=subgraphs,
        subgraph_padding=subgraph_padding,
        scale=scale,
        node_scale=node_scale,
    )

    level_idx = 0 if is_horizontal else 1
    sub_boxes = compute_current_subgraph_boxes() if subgraphs else None
    top_down_levels = sorted(nodes_by_lvl.keys(), reverse=is_reversed)

    for lvl in top_down_levels:
        targets_by_child_lvl = defaultdict(dict)

        for nid in nodes_by_lvl[lvl]:
            if not is_anchored_rhombus(nid):
                continue

            all_kids = children_by_parent.get(nid, ())
            if len(all_kids) < 2:
                continue

            # Sla gedeelde kinderen met meerdere ouders over (die doet balance_shared_rhombus_children)
            if any(len(parents_by_child.get(cid, ())) != 1 for cid in all_kids):
                continue

            kid_levels = {round(positions[cid][level_idx] / 5.0) * 5 for cid in all_kids}
            sorted_kids = sorted(all_kids, key=lambda cid: positions[cid][spread_idx])
            kid_sizes = [node_dimensions[cid][spread_idx] for cid in sorted_kids]
            current_left = positions[sorted_kids[0]][spread_idx] - kid_sizes[0] / 2.0
            current_right = positions[sorted_kids[-1]][spread_idx] + kid_sizes[-1] / 2.0
            current_total_w = current_right - current_left
            rhombus_span = node_dimensions[nid][spread_idx] + (kid_sizes[0] + kid_sizes[-1]) / 2.0
            min_required_w = max(
                sum(kid_sizes) + (len(sorted_kids) - 1) * gap,
                rhombus_span,
            )

            r_center = positions[nid][spread_idx]
            if len(kid_levels) != 1 or current_total_w >= min_required_w:
                # Behoud de subboom-breedte en schuif de takken symmetrisch onder de rhombus
                shift = r_center - ((current_left + current_right) / 2.0)
                for cid in sorted_kids:
                    c_lvl = round(positions[cid][level_idx] / 5.0) * 5
                    targets_by_child_lvl[c_lvl][cid] = positions[cid][spread_idx] + shift
            else:
                child_lvl = next(iter(kid_levels))
                cursor = r_center - min_required_w / 2.0
                for cid, size in zip(sorted_kids, kid_sizes):
                    targets_by_child_lvl[child_lvl][cid] = cursor + size / 2.0
                    cursor += size + gap

        for child_lvl in sorted(targets_by_child_lvl.keys(), reverse=is_reversed):
            target_map = targets_by_child_lvl[child_lvl]
            old_pos = {cid: positions[cid][spread_idx] for cid in target_map}
            align_level(
                nodes_by_lvl[child_lvl],
                lambda cid, t=target_map: t.get(cid),
                sub_boxes=sub_boxes,
            )

            shifts = {}
            for cid in target_map:
                delta = positions[cid][spread_idx] - old_pos[cid]
                if abs(delta) > 1e-3:
                    shifts[cid] = delta

            if not shifts:
                continue

            # Schuif onderliggende nodes (zoals Q onder P) mee
            descendants = set()
            queue = deque(shifts.keys())
            while queue:
                curr = queue.popleft()
                for nxt in children_by_parent.get(curr, ()):
                    if nxt not in descendants and nxt not in target_map:
                        descendants.add(nxt)
                        queue.append(nxt)

            desc_by_lvl = defaultdict(list)
            for d_id in descendants:
                desc_by_lvl[round(positions[d_id][level_idx] / 5.0) * 5].append(d_id)

            for d_lvl in sorted(desc_by_lvl.keys(), reverse=is_reversed):
                d_targets = {}
                for d_id in desc_by_lvl[d_lvl]:
                    all_parents = parents_by_child[d_id]
                    if all(p in shifts or p in descendants for p in all_parents):
                        moved_parents = [p for p in all_parents if p in shifts]
                        if moved_parents:
                            avg_shift = sum(shifts[p] for p in moved_parents) / len(moved_parents)
                            if abs(avg_shift) > 1e-3:
                                d_targets[d_id] = positions[d_id][spread_idx] + avg_shift

                if d_targets:
                    old_d = {d_id: positions[d_id][spread_idx] for d_id in d_targets}
                    align_level(
                        nodes_by_lvl[d_lvl],
                        lambda d_id, t=d_targets: t.get(d_id),
                        sub_boxes=sub_boxes,
                    )
                    for d_id in d_targets:
                        applied = positions[d_id][spread_idx] - old_d[d_id]
                        if abs(applied) > 1e-3:
                            shifts[d_id] = applied

    return positions


def align_subgraph_chains(
    positions,
    nodes,
    edges,
    node_dimensions,
    subgraphs,
    is_horizontal=False,
    is_reversed=False,
    gap=80.0,
    subgraph_padding=50.0,
    scale=1.0,
):
    """
    Centreert geïsoleerde subgraphs die via pijlen op subgraph-niveau
    (zoals A --> sg1 --> sg2 --> ...) zijn verbonden als één geheel onder hun
    bovenliggende blok of bovenliggende subgraph, zonder de interne layout aan te tasten.
    """
    if not positions or not subgraphs:
        return positions

    spread_idx = 1 if is_horizontal else 0
    level_idx = 0 if is_horizontal else 1
    pad_scaled = subgraph_padding * scale

    sub_members = {}
    for sub_id, sub_data in subgraphs.items():
        members = [nid for nid in sub_data.get("nodes", ()) if nid in positions]
        if members:
            sub_members[sub_id] = members

    if not sub_members:
        return positions

    def _entity_bounds(entity_id):
        if entity_id in sub_members:
            mems = sub_members[entity_id]
            s_min = min(positions[n][spread_idx] - node_dimensions[n][spread_idx] / 2.0 for n in mems) - pad_scaled
            s_max = max(positions[n][spread_idx] + node_dimensions[n][spread_idx] / 2.0 for n in mems) + pad_scaled
            l_min = min(positions[n][level_idx] - node_dimensions[n][level_idx] / 2.0 for n in mems) - pad_scaled
            l_max = max(positions[n][level_idx] + node_dimensions[n][level_idx] / 2.0 for n in mems) + pad_scaled
            return s_min, s_max, l_min, l_max
        if entity_id in positions:
            cx, cy = positions[entity_id]
            w, h = node_dimensions[entity_id]
            if is_horizontal:
                return cy - h / 2.0, cy + h / 2.0, cx - w / 2.0, cx + w / 2.0
            return cx - w / 2.0, cx + w / 2.0, cy - h / 2.0, cy + h / 2.0
        return None

    parents_by_sub = defaultdict(list)
    for edge in edges:
        if getattr(edge, "is_free", False) or edge.arrow_type == "~~~":
            continue
        if edge.dst in sub_members and edge.src != edge.dst:
            if edge.src in sub_members or edge.src in positions:
                if edge.src not in parents_by_sub[edge.dst]:
                    parents_by_sub[edge.dst].append(edge.src)

    # Behandel subgraphs in top-down volgorde
    ordered_subs = sorted(
        sub_members.keys(),
        key=lambda sid: (
            -max(positions[n][level_idx] for n in sub_members[sid])
            if is_reversed
            else min(positions[n][level_idx] for n in sub_members[sid])
        ),
    )

    for sub_id in ordered_subs:
        p_ids = parents_by_sub.get(sub_id, ())
        if not p_ids:
            continue

        parent_mids = []
        for pid in p_ids:
            b = _entity_bounds(pid)
            if b is not None:
                parent_mids.append((b[0] + b[1]) / 2.0)
        if not parent_mids:
            continue

        target_mid = (min(parent_mids) + max(parent_mids)) / 2.0
        own_bounds = _entity_bounds(sub_id)
        if own_bounds is None:
            continue
        own_s_min, own_s_max, own_l_min, own_l_max = own_bounds
        own_mid = (own_s_min + own_s_max) / 2.0
        desired_shift = target_mid - own_mid
        if abs(desired_shift) < 1e-3:
            continue

        own_member_set = set(sub_members[sub_id])
        left_bound = float("-inf")
        right_bound = float("inf")

        for other_id, pos in positions.items():
            if other_id in own_member_set:
                continue
            o_half_l = node_dimensions[other_id][level_idx] / 2.0
            o_l = pos[level_idx]
            if (o_l + o_half_l + gap) > own_l_min and (o_l - o_half_l - gap) < own_l_max:
                o_half_s = node_dimensions[other_id][spread_idx] / 2.0
                o_s = pos[spread_idx]
                if (o_s + o_half_s) <= own_mid:
                    left_bound = max(left_bound, o_s + o_half_s + gap)
                elif (o_s - o_half_s) >= own_mid:
                    right_bound = min(right_bound, o_s - o_half_s - gap)

        min_shift = left_bound - own_s_min
        max_shift = right_bound - own_s_max
        if min_shift > max_shift:
            continue

        applied_shift = max(min_shift, min(max_shift, desired_shift))
        if abs(applied_shift) < 1e-3:
            continue

        for nid in sub_members[sub_id]:
            x, y = positions[nid]
            positions[nid] = (x, y + applied_shift) if is_horizontal else (x + applied_shift, y)

    return positions


class RenderMixin:

    def invalidate_route_cache(self):
        self._route_batch_cache = {}
        self._parsed_doc_cache = None
        if hasattr(self, "edge_cache"):
            self.edge_cache.clear()

    @staticmethod
    def _scale_flat_points(points, s):
        if s == 1.0:
            return list(points)
        return [coord * s for coord in points]

    def draw_custom_arrowhead(self, canvas, x, y, dx, dy, fill_color, s):
        length = math.hypot(dx, dy)
        if length == 0:
            return
        ux = dx / length
        uy = dy / length

        px = -uy
        py = ux

        arrow_len = int(14 * s)
        arrow_width = int(7 * s)

        base_x = x - ux * arrow_len
        base_y = y - uy * arrow_len

        left_x = base_x + px * arrow_width
        left_y = base_y + py * arrow_width
        right_x = base_x - px * arrow_width
        right_y = base_y - py * arrow_width

        canvas.create_polygon(x, y, left_x, left_y, right_x, right_y, fill=fill_color, outline=fill_color)
        
    def center_flowchart(self):
        self.canvas.update_idletasks()
        bbox = self.canvas.bbox("all")
        if not bbox:
            return

        sr_raw = self.canvas.cget("scrollregion")
        if not sr_raw:
            return
        sr_x1, sr_y1, sr_x2, sr_y2 = (float(v) for v in sr_raw.split())
        sr_w = sr_x2 - sr_x1
        sr_h = sr_y2 - sr_y1

        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()

        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0

        if sr_w > 0:
            target_x = cx - (canvas_w / 2.0)
            self.canvas.xview_moveto((target_x - sr_x1) / sr_w)
        if sr_h > 0:
            target_y = cy - (canvas_h / 2.0)
            self.canvas.yview_moveto((target_y - sr_y1) / sr_h)
        
    def _resolve_rgb(self, color_str):
        if not color_str:
            return (56, 189, 248)
        if color_str.startswith("rgb"):
            nums = [int(x) for x in re.findall(r"\d+", color_str)[:3]]
            if len(nums) == 3:
                return tuple(max(0, min(255, n)) for n in nums)
        try:
            r16, g16, b16 = self.canvas.winfo_rgb(color_str)
            return (r16 // 257, g16 // 257, b16 // 257)
        except Exception:
            return (56, 189, 248)

    def _get_dimmed_subgraph_line_color(self, line_color, alpha=0.30):
        theme_dict = theme.AVAILABLE_THEMES.get(
            getattr(self, "current_theme_name", "Standaard"),
            theme.AVAILABLE_THEMES["Standaard"],
        )
        bg_hex = self.canvas.cget("bg") or "#151c2c"
        for part in theme_dict.get("subgraph", "").split(","):
            part = part.strip()
            if part.startswith("fill:"):
                bg_hex = part.split(":", 1)[1].strip()
                break

        fg_r, fg_g, fg_b = self._resolve_rgb(line_color)
        bg_r, bg_g, bg_b = self._resolve_rgb(bg_hex)
        r = int(fg_r * alpha + bg_r * (1.0 - alpha))
        g = int(fg_g * alpha + bg_g * (1.0 - alpha))
        b = int(fg_b * alpha + bg_b * (1.0 - alpha))
        return f"#{r:02x}{g:02x}{b:02x}"

    @staticmethod
    def _segment_box_interval(x1, y1, x2, y2, box):
        """Geeft (t0, t1) binnen [0, 1] waar het lijnstuk door box loopt, of None."""
        bx1, by1, bx2, by2 = box
        dx = x2 - x1
        dy = y2 - y1
        t0, t1 = 0.0, 1.0

        for p, q in ((-dx, x1 - bx1), (dx, bx2 - x1), (-dy, y1 - by1), (dy, by2 - y1)):
            if abs(p) < 1e-9:
                if q < 0:
                    return None
            else:
                r = q / p
                if p < 0:
                    if r > t1:
                        return None
                    t0 = max(t0, r)
                else:
                    if r < t0:
                        return None
                    t1 = min(t1, r)

        if t0 < t1 - 1e-6:
            return (t0, t1)
        return None

    def _draw_segmented_subgraph_line(self, ctx, edge, pts, line_color, width, dash, tags, has_arrow):
        x1, y1, x2, y2 = pts
        intervals = []
        for sub_id, box in ctx.subgraph_boxes.items():
            if sub_id in (edge.src, edge.dst):
                continue
            hit = self._segment_box_interval(x1, y1, x2, y2, box)
            if hit is not None:
                intervals.append(hit)

        if not intervals:
            self.canvas.create_line(pts, fill=line_color, width=width, dash=dash, tags=tags)
            if has_arrow:
                self.draw_custom_arrowhead(self.canvas, x2, y2, x2 - x1, y2 - y1, line_color, ctx.s)
            return

        intervals.sort(key=lambda iv: iv[0])
        merged = [list(intervals[0])]
        for start, end in intervals[1:]:
            if start <= merged[-1][1] + 1e-6:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])

        dimmed_color = self._get_dimmed_subgraph_line_color(line_color, alpha=0.20)
        segments = []
        cursor = 0.0
        for start, end in merged:
            if start > cursor + 1e-6:
                segments.append((cursor, start, False))
            segments.append((start, end, True))
            cursor = end
        if cursor < 1.0 - 1e-6:
            segments.append((cursor, 1.0, False))

        dx = x2 - x1
        dy = y2 - y1
        for t_start, t_end, is_over_other in segments:
            seg_color = dimmed_color if is_over_other else line_color
            self.canvas.create_line(
                x1 + dx * t_start,
                y1 + dy * t_start,
                x1 + dx * t_end,
                y1 + dy * t_end,
                fill=seg_color,
                width=width,
                dash=dash,
                tags=tags,
            )

        if has_arrow:
            end_color = dimmed_color if segments[-1][2] else line_color
            self.draw_custom_arrowhead(self.canvas, x2, y2, dx, dy, end_color, ctx.s)
        
    @staticmethod
    def _apply_incoming_port_offset(end_x, end_y, dst_type, w, h, side, offset):
        if dst_type == "rhombus" and w > 0 and h > 0:
            if side in ("top", "bottom"):
                max_dx = min(w * 0.35, (w * h) / (2.2 * (w + h)))
                dx = max(-max_dx, min(max_dx, offset))
                dy = abs(dx) * (h / w)
                end_x += dx
                end_y += dy if side == "top" else -dy
            elif side in ("left", "right"):
                max_dy = min(h * 0.35, (w * h) / (2.2 * (w + h)))
                dy = max(-max_dy, min(max_dy, offset))
                dx = abs(dy) * (w / h)
                end_y += dy
                end_x += dx if side == "left" else -dx
            return end_x, end_y

        if side in ("top", "bottom"):
            end_x += offset
        elif side in ("left", "right"):
            end_y += offset
        return end_x, end_y

    def _capture_viewport_anchor(self):
        """Onthoudt de schermpositie van zichtbare nodes vóór het hertekenen."""
        if getattr(self, "layout_mode", "ortho") == "sim":
            return None

        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()
        if canvas_w <= 1 or canvas_h <= 1:
            return None

        view_x0 = self.canvas.canvasx(0)
        view_y0 = self.canvas.canvasy(0)
        view_cx = view_x0 + canvas_w / 2.0
        view_cy = view_y0 + canvas_h / 2.0

        candidates = []
        for nid in getattr(self, "parsed_nodes", ()):
            bbox = self.canvas.bbox(nid)
            if bbox:
                cx = (bbox[0] + bbox[2]) / 2.0
                cy = (bbox[1] + bbox[3]) / 2.0
                dist = (cx - view_cx) ** 2 + (cy - view_cy) ** 2
                candidates.append((dist, nid, (cx - view_x0, cy - view_y0)))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0])
        return [(nid, offset) for _, nid, offset in candidates]

    def _restore_viewport_anchor(self, anchor_state):
        """Zet het viewport na hertekenen terug zodat de flowchart op dezelfde plek blijft."""
        if not anchor_state:
            return

        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()
        if canvas_w <= 1 or canvas_h <= 1:
            return

        bbox = self.canvas.bbox("all")
        if not bbox:
            return

        for anchor_nid, (screen_x, screen_y) in anchor_state:
            node_bbox = self.canvas.bbox(anchor_nid)
            if node_bbox:
                new_cx = (node_bbox[0] + node_bbox[2]) / 2.0
                new_cy = (node_bbox[1] + node_bbox[3]) / 2.0
                target_view_x = new_cx - screen_x
                target_view_y = new_cy - screen_y

                bx1, by1, bx2, by2 = bbox
                padx = max(bx2 - bx1, canvas_w * 2)
                pady = max(by2 - by1, canvas_h * 2)
                sr_x1 = min(bx1 - padx, target_view_x - canvas_w)
                sr_y1 = min(by1 - pady, target_view_y - canvas_h)
                sr_x2 = max(bx2 + padx, target_view_x + canvas_w * 2)
                sr_y2 = max(by2 + pady, target_view_y + canvas_h * 2)
                self.canvas.configure(scrollregion=(sr_x1, sr_y1, sr_x2, sr_y2))

                sr_w = sr_x2 - sr_x1
                sr_h = sr_y2 - sr_y1
                if sr_w > 0:
                    self.canvas.xview_moveto((target_view_x - sr_x1) / sr_w)
                if sr_h > 0:
                    self.canvas.yview_moveto((target_view_y - sr_y1) / sr_h)
                return

    def render_mermaid(self, markdown_text, preserve_viewport=True):
        current_file = getattr(self, "current_file", None)
        same_file = current_file is not None and current_file == getattr(self, "_last_rendered_file", None)
        anchor_state = self._capture_viewport_anchor() if (preserve_viewport and same_file) else None
        self._last_rendered_file = current_file

        self.canvas.delete("all")
        self.image_cache.clear()
        if not hasattr(self, "_route_batch_cache"):
            self._route_batch_cache = {}

        cached_parse = getattr(self, "_parsed_doc_cache", None)
        if cached_parse is not None and cached_parse[0] == markdown_text:
            _, frontmatter, doc = cached_parse
        else:
            frontmatter, body_text = parse_frontmatter(markdown_text)
            doc = parse_mermaid_document(body_text)
            self._parsed_doc_cache = (markdown_text, frontmatter, doc)
        
        active_theme_name = getattr(self, 'current_theme_name', 'Standaard')
        current_theme_dict = theme.AVAILABLE_THEMES.get(active_theme_name, {})
        font_family = current_theme_dict.get("font_family", "Arial") 
        
        canvas_bg = frontmatter.get("canvas_bg", current_theme_dict.get("canvas_bg", "#111827"))
        
        global_edge_color = (
            frontmatter.get("edge_color") or 
            current_theme_dict.get("edge_color") or 
            self.color_options.get(getattr(self, 'free_line_color', 'Standaard'), "#38bdf8")
        )
        
        self.canvas.configure(bg=canvas_bg)

        nodes, edges, class_defs, notes, subgraphs = doc.nodes, doc.edges, doc.class_defs, doc.notes, doc.subgraphs
        self.parsed_nodes = nodes
        self.tempgrid = False

        if not nodes and not notes:
            self.status_label.configure(text="Geen geldige flowchart gevonden.", text_color=theme.STATUS_WARNING)
            self.canvas.update_idletasks()
            canvas_w = max(self.canvas.winfo_width(), 800)
            canvas_h = max(self.canvas.winfo_height(), 600)
            cx, cy = canvas_w / 2, canvas_h / 2
            
            box_w, box_h = 440, 140
            x1, y1 = cx - box_w / 2, cy - box_h / 2
            x2, y2 = cx + box_w / 2, cy + box_h / 2
            
            self.canvas.create_rectangle(
                x1, y1, x2, y2,
                fill="#1e1b4b",
                outline="#f59e0b",
                width=2,
                tags=("warning_box",)
            )
            self.canvas.create_text(
                cx, y1 + 30,
                text="⚠️",
                font=("Arial", 28),
                tags=("warning_box",)
            )
            self.canvas.create_text(
                cx, y1 + 75,
                text="Geen geldige flowchart gevonden",
                fill="#ffffff",
                font=("Arial", 14, "bold"),
                tags=("warning_box",)
            )
            self.canvas.create_text(
                cx, y1 + 105,
                text="Selecteer eerst een flowchart in de lijst links of maak een nieuwe aan.",
                fill="#94a3b8",
                font=("Arial", 10),
                tags=("warning_box",)
            )
            return None

        ctx = self._prepare_render(nodes, edges, class_defs, global_edge_color, font_family, subgraphs)

        ctx.subgraph_boxes = self._compute_subgraph_boxes(ctx)
        self._draw_subgraphs(ctx)
        self._draw_edges(ctx, edges)
        self._draw_nodes(ctx)
        if self.show_notes:
            self._draw_notes(ctx, notes)

        self._finish_render(ctx, nodes, edges, doc.warnings)
        if anchor_state:
            self._restore_viewport_anchor(anchor_state)
        else:
            self.center_flowchart()

        # Controleer of minstens één blok zichtbaar is in het huidige venster;
        # zo niet (bijv. na verwijderen van een blok), centreer dan direct.
        if nodes:
            vx1 = self.canvas.canvasx(0)
            vy1 = self.canvas.canvasy(0)
            vx2 = vx1 + max(1, self.canvas.winfo_width())
            vy2 = vy1 + max(1, self.canvas.winfo_height())
            visible = False
            for nid in nodes:
                nb = self.canvas.bbox(nid)
                if nb and nb[2] > vx1 and nb[0] < vx2 and nb[3] > vy1 and nb[1] < vy2:
                    visible = True
                    break
            if not visible:
                self.center_flowchart()

        return self.last_node_positions

    def _prepare_render(self, nodes, edges, class_defs, global_edge_color, font_family="Arial", subgraphs=None):
        is_horizontal = ("LR" in self.flow_direction or "RL" in self.flow_direction)
        is_reversed = ("BT" in self.flow_direction or "RL" in self.flow_direction)
        s = self.zoom_scale
        
        node_scale = getattr(self, "node_scale", 1.0)

        node_dimensions, wrapped_texts = {}, {}
        current_node_width = self.node_width * s
        font_size_approx = max(2, int(12 * s))
        char_width_approx = font_size_approx * 0.6
        max_chars = max(10, int((current_node_width - 20 * s) / char_width_approx))

        for nid, data in nodes.items():
            raw_label = data.get("label", "")
            if "<" in raw_label:
                label_with_breaks = _RE_BR.sub('\n', raw_label)
                raw_lines = label_with_breaks.split('\n')
                clean_lines = []
                line_styles = []
                has_custom_style = False

                for line in raw_lines:
                    is_bold = bool(_RE_BOLD.search(line))
                    is_italic = bool(_RE_ITALIC.search(line))
                    clean_line = _RE_HTML_TAG.sub('', line)
                    clean_lines.append(clean_line)

                    if is_bold and is_italic:
                        line_styles.append("bolditalic")
                        has_custom_style = True
                    elif is_bold:
                        line_styles.append("bold")
                        has_custom_style = True
                    elif is_italic:
                        line_styles.append("italic")
                        has_custom_style = True
                    else:
                        line_styles.append("normal")

                render_data = data.copy()
                render_data["label"] = "\n".join(clean_lines)
            else:
                clean_lines = None
                line_styles = None
                has_custom_style = False
                render_data = data

            dims, wrapped = get_node_dimensions_and_text(nid, render_data, current_node_width, s, self.vault_path)

            if has_custom_style:
                expanded_styles = []
                for idx, clean_line in enumerate(clean_lines):
                    style = line_styles[idx]
                    chunks = textwrap.wrap(clean_line, width=max_chars) if clean_line else [""]
                    if not chunks:
                        chunks = [""]
                    expanded_styles.extend([style] * len(chunks))
                data["_line_styles"] = expanded_styles
            else:
                data.pop("_line_styles", None)

            scaled_dims = (dims[0] * node_scale, dims[1] * node_scale)
            node_dimensions[nid] = scaled_dims
            wrapped_texts[nid] = wrapped

        layout_mode = getattr(self, "layout_mode", "ortho")
        subgraph_padding_val = 50.0

        if layout_mode == "sim":
            canvas_w = max(self.canvas.winfo_width(), 1200)
            canvas_h = max(self.canvas.winfo_height(), 800)
            
            if not hasattr(self, "current_sim_engine") or getattr(self, "_last_layout_mode", "") != "sim":
                self.current_sim_engine = SimulationEngine(
                    nodes, edges, width=canvas_w, height=canvas_h, subgraphs=subgraphs
                )
                self.after(10, self.run_sim_animation)
            
            self._last_layout_mode = "sim"
            world_positions = self.current_sim_engine.positions
            
            if world_positions:
                min_x = min(p[0] for p in world_positions.values()) - 300
                min_y = min(p[1] for p in world_positions.values()) - 300
                max_x = max(p[0] for p in world_positions.values()) + 300
                max_y = max(p[1] for p in world_positions.values()) + 300
                
                self.canvas.configure(scrollregion=(min_x * s, min_y * s, max_x * s, max_y * s))
            
            positions = {nid: [pos[0] * s, pos[1] * s] for nid, pos in world_positions.items()}
            center_x = int(canvas_w * s / 2)
            levels = {nid: 0 for nid in nodes}
            
            self.node_levels = levels
            self.last_node_positions = world_positions
        else:
            self._last_layout_mode = "ortho"
            if hasattr(self, "current_sim_engine"):
                delattr(self, "current_sim_engine")
            
            self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), self.canvas.winfo_height()))
            
            layout = compute_layout(nodes, edges, node_dimensions, LayoutOptions(
                is_horizontal=is_horizontal,
                is_reversed=is_reversed,
                scale=s,
                node_width=self.node_width,
                corner_radius=self.corner_radius,
                center_parents=self.center_parents,
                sort_whish=self.sort_whish,
                canvas_width=self.canvas.winfo_width(),
                subgraph_padding=subgraph_padding_val
            ), subgraphs=subgraphs)
            self.node_levels = layout.levels
            self.last_node_positions = layout.world_positions
            positions = layout.positions
            center_x = layout.center_x
            levels = layout.levels

            if self.center_parents:
                align_gap = max(45.0, self.node_width * 0.55) * s
                layout_subgraphs = get_isolated_subgraphs(nodes, edges, subgraphs)

                # 1. Zet directe enkele vervolgnodes en rhombussen onder hun moedernode
                #    zodat balance_shared_rhombus_children met hun juiste posities rekent.
                positions = align_rhombuses_under_parents(
                    positions=positions,
                    nodes=nodes,
                    edges=edges,
                    node_dimensions=node_dimensions,
                    is_horizontal=is_horizontal,
                    is_reversed=is_reversed,
                    gap=align_gap,
                    subgraphs=layout_subgraphs,
                    subgraph_padding=subgraph_padding_val,
                    scale=s,
                    node_scale=node_scale,
                )

                # 2. Balanceer gedeelde antwoordnodes (zoals G, H en subboom I, J).
                positions = balance_shared_rhombus_children(
                    positions=positions,
                    nodes=nodes,
                    edges=edges,
                    node_dimensions=node_dimensions,
                    is_horizontal=is_horizontal,
                    is_reversed=is_reversed,
                    h_gap=align_gap,
                    v_gap=align_gap,
                )

                # 2b. Centreer keuzetakken onder hun rhombus (zodat J onder H en N onder I blijft)
                positions = center_children_under_rhombuses(
                    positions=positions,
                    nodes=nodes,
                    edges=edges,
                    node_dimensions=node_dimensions,
                    is_horizontal=is_horizontal,
                    is_reversed=is_reversed,
                    gap=align_gap,
                    subgraphs=layout_subgraphs,
                    subgraph_padding=subgraph_padding_val,
                    scale=s,
                    node_scale=node_scale,
                )

                # 3. Centreer startnode (ook als rhombus) op het midden van de flow,
                #    lijn vervolgnodes en rhombussen uit, centreer keuzetakken en
                #    lijn de onderste eindnode uit op de beginnode.
                positions = align_rhombuses_and_roots(
                    positions=positions,
                    nodes=nodes,
                    edges=edges,
                    node_dimensions=node_dimensions,
                    is_horizontal=is_horizontal,
                    is_reversed=is_reversed,
                    gap=align_gap,
                    subgraphs=layout_subgraphs,
                    subgraph_padding=subgraph_padding_val,
                    scale=s,
                    node_scale=node_scale,
                )

                # 4. Centreer ketens van geïsoleerde subgraphs (zoals A --> sg1 --> sg2 ...)
                #    als geheel onder hun voorganger zonder de interne structuur te wijzigen.
                positions = align_subgraph_chains(
                    positions=positions,
                    nodes=nodes,
                    edges=edges,
                    node_dimensions=node_dimensions,
                    subgraphs=layout_subgraphs,
                    is_horizontal=is_horizontal,
                    is_reversed=is_reversed,
                    gap=align_gap,
                    subgraph_padding=subgraph_padding_val,
                    scale=s,
                )
                
            if s > 0:
                inv_s = 1.0 / s
                for nid, (px, py) in positions.items():
                    self.last_node_positions[nid] = (px * inv_s, py * inv_s)

        node_rects = {}
        for nid, (nx, ny) in positions.items():
            nw, nh = node_dimensions[nid]
            node_rects[nid] = (nx - nw / 2, ny - nh / 2, nx + nw / 2, ny + nh / 2)

        self._sim_node_tooltips = {}
        
        theme_dict = theme.AVAILABLE_THEMES.get(getattr(self, "current_theme_name", "Standaard"), theme.AVAILABLE_THEMES["Standaard"])
        default_style_str = theme_dict.get("rect", "stroke-width:2px")
        
        base_stroke_width = 2.0
        stroke_match = _RE_STROKE_WIDTH.search(default_style_str)
        if stroke_match:
            try:
                base_stroke_width = float(stroke_match.group(1))
            except ValueError:
                pass
                
        return _RenderContext(
            s=s,
            is_horizontal=is_horizontal,
            is_reversed=is_reversed,
            center_x=center_x,
            line_width=max(0.5, base_stroke_width * s * node_scale),
            font_size_nodes=max(2, int(12 * s * node_scale)),
            font_size_bold=max(2, int(11 * s * node_scale)),
            font_size_edge=max(2, int(9 * s)),
            nodes=nodes,
            class_defs=class_defs,
            positions=positions,
            node_dimensions=node_dimensions,
            wrapped_texts=wrapped_texts,
            node_rects=node_rects,
            free_color=self.color_options.get(self.free_line_color, theme.DEFAULT_FREE_LINE_COLOR),
            free_dash=theme.FREE_DASH_MAP.get(self.free_line_style, theme.DEFAULT_FREE_DASH),
            preferred_axis="horizontal" if is_horizontal else "vertical",
            levels=levels,
            global_edge_color=global_edge_color,
            font_family=font_family,
            subgraphs=subgraphs or {},
            subgraph_padding=subgraph_padding_val
        )

    def _is_loop_edge(self, edge):
        if edge.src == edge.dst or edge.arrow_type == "~~~":
            return False
        return bool(getattr(edge, "is_loop", False))

    def _is_upward_or_reverse_edge(self, ctx, edge, x1, y1, x2, y2):
        if edge.is_free or edge.src == edge.dst or edge.arrow_type == "~~~":
            return False
        if ctx.is_horizontal:
            delta = x2 - x1
        else:
            delta = y2 - y1
        if (delta >= 0 if ctx.is_reversed else delta <= 0):
            return True
        if edge.src not in ctx.subgraphs and edge.dst not in ctx.subgraphs:
            return ctx.levels.get(edge.dst, 0) <= ctx.levels.get(edge.src, 0)
        return False

    def _draw_edges(self, ctx, edges):
        if getattr(self, "layout_mode", "ortho") == "sim" and hasattr(self, "current_sim_engine"):
            sim_routes = self.current_sim_engine.get_sim_routes(
                scale=ctx.s, subgraph_boxes=ctx.subgraph_boxes
            )
            for item in sim_routes:
                edge = item["edge"]
                pts = item["points"]
                label_x, label_y = item["label_pos"]

                is_thick = edge.arrow_type == "==>"
                edge_line_width = ctx.line_width * 4.0 if is_thick else ctx.line_width
                line_tags = ("thick_line",) if is_thick else ()

                if edge.arrow_type == "~~~":
                    line_color = ""
                elif edge.color:
                    if edge.color.startswith("#") or edge.color.startswith("rgb"):
                        line_color = edge.color
                    elif edge.color in self.color_options and edge.color != "Standaard":
                        line_color = self.color_options[edge.color]
                    else:
                        line_color = ctx.global_edge_color
                else:
                    line_color = ctx.global_edge_color

                is_subgraph_edge = (edge.src in ctx.subgraphs or edge.dst in ctx.subgraphs)
                if is_subgraph_edge:
                    dash_style = ctx.free_dash or (6, 4)
                elif edge.arrow_type == "-.->":
                    dash_style = (4, 4)
                else:
                    dash_style = ctx.free_dash

                has_arrow = edge.arrow_type not in ("---", "~~~")

                if line_color:
                    if is_subgraph_edge:
                        self._draw_segmented_subgraph_line(
                            ctx, edge, pts, line_color, edge_line_width, dash_style, line_tags, has_arrow
                        )
                    else:
                        self.canvas.create_line(pts, fill=line_color, width=edge_line_width, dash=dash_style, tags=line_tags)
                        if has_arrow:
                            self.draw_custom_arrowhead(self.canvas, pts[2], pts[3], pts[2] - pts[0], pts[3] - pts[1], line_color, ctx.s)

                    if edge.label:
                        self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)
            return

        rhombus_port_overrides = {}
        outgoing_port_offsets = {}
        incoming_port_offsets = {}
        out_side_groups = defaultdict(list)
        side_groups = defaultdict(list)

        src_edges = defaultdict(list)
        for edge in edges:
            if not edge.is_free:
                src_edges[edge.src].append(edge)

        for src_id, out_edges in src_edges.items():
            src_type = ctx.nodes.get(src_id, {}).get("type")
            if src_type == "rhombus" and len(out_edges) >= 2 and src_id in ctx.positions:
                axis_idx = 1 if ctx.is_horizontal else 0
                edge_targets = []
                for e in out_edges:
                    dst_pos = None
                    if e.dst in ctx.positions:
                        dst_pos = ctx.positions[e.dst]
                    elif e.dst in ctx.subgraph_boxes:
                        b = ctx.subgraph_boxes[e.dst]
                        dst_pos = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
                    if dst_pos:
                        edge_targets.append((dst_pos[axis_idx], e))

                if len(edge_targets) >= 2:
                    edge_targets.sort(key=lambda item: item[0])
                    n_targets = len(edge_targets)
                    side_a, side_b = ("top", "bottom") if ctx.is_horizontal else ("left", "right")
                    if ctx.is_horizontal:
                        forward_side = "left" if ctx.is_reversed else "right"
                    else:
                        forward_side = "top" if ctx.is_reversed else "bottom"

                    if n_targets == 2:
                        rhombus_port_overrides[edge_targets[0][1]] = side_a
                        rhombus_port_overrides[edge_targets[1][1]] = side_b
                    else:
                        for idx, (_, e) in enumerate(edge_targets):
                            if idx == 0:
                                rhombus_port_overrides[e] = side_a
                            elif idx == n_targets - 1:
                                rhombus_port_overrides[e] = side_b
                            else:
                                rhombus_port_overrides[e] = forward_side

        rhombus_entry_side = (
            ("right" if ctx.is_reversed else "left")
            if ctx.is_horizontal
            else ("bottom" if ctx.is_reversed else "top")
        )
        pre_edge_info = {}
        get_subgraph_box = ctx.subgraph_boxes.get

        for idx, edge in enumerate(edges):
            if edge.arrow_type == "~~~":
                continue
            if edge.src == edge.dst and not edge.is_free:
                continue
            if edge.dst not in ctx.positions and edge.dst not in ctx.subgraph_boxes:
                continue

            src_is_sub = edge.src in ctx.subgraph_boxes
            dst_is_sub = edge.dst in ctx.subgraph_boxes

            if dst_is_sub:
                b = get_subgraph_box(edge.dst)
                nx1, ny1, nx2, ny2 = b[0], b[1], b[2], b[3]
                x2, y2 = (nx1 + nx2) / 2, (ny1 + ny2) / 2
                w2, h2 = nx2 - nx1, ny2 - ny1
            else:
                x2, y2 = ctx.positions[edge.dst]
                w2, h2 = ctx.node_dimensions[edge.dst]
                nx1, ny1, nx2, ny2 = x2 - w2 / 2.0, y2 - h2 / 2.0, x2 + w2 / 2.0, y2 + h2 / 2.0

            if src_is_sub:
                b1 = get_subgraph_box(edge.src)
                x1, y1 = (b1[0] + b1[2]) / 2, (b1[1] + b1[3]) / 2
                w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
                src_type = "rect"
            elif edge.src in ctx.positions:
                x1, y1 = ctx.positions[edge.src]
                w1, h1 = ctx.node_dimensions[edge.src]
                src_type = ctx.nodes.get(edge.src, {}).get("type")
            else:
                continue

            dst_type = ctx.nodes.get(edge.dst, {}).get("type") if edge.dst in ctx.nodes else "rect"
            is_loop = self._is_loop_edge(edge)
            is_upward = self._is_upward_or_reverse_edge(ctx, edge, x1, y1, x2, y2)
            effective_is_free = edge.is_free or is_upward
            is_hierarchical = (not effective_is_free) or edge.is_layout_structural

            around_tb = is_loop and ctx.is_horizontal
            eff_horiz = True if ((edge.is_ort or is_loop or (is_upward and self.ortho_lines)) and not around_tb) else ctx.is_horizontal

            forced_side = rhombus_port_overrides.get(edge)
            is_non_hier_to_rhombus = (effective_is_free or edge.is_ort or is_loop) and dst_type == "rhombus"
            forced_end = rhombus_entry_side if is_non_hier_to_rhombus else None
            sx, sy, ex, ey = determine_ort_endpoints(
                x1, y1, w1, h1, x2, y2, w2, h2,
                src_type=src_type, dst_type=dst_type, s=ctx.s,
                is_horizontal=(ctx.is_horizontal if is_non_hier_to_rhombus else eff_horiz),
                is_reversed=ctx.is_reversed, is_free=edge.is_free,
                forced_start_side=forced_side
            )
            if src_is_sub:
                sx, sy = subgraph_port(ctx.subgraph_boxes[edge.src], "out", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)
            if dst_is_sub:
                ex, ey = subgraph_port(ctx.subgraph_boxes[edge.dst], "in", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)

            pre_edge_info[idx] = (
                x1, y1, w1, h1, src_type,
                x2, y2, w2, h2, dst_type,
                is_loop, is_upward, is_hierarchical,
                forced_side, forced_end,
                sx, sy, ex, ey, eff_horiz
            )

            mx1, my1, mx2, my2 = x1 - w1 / 2.0, y1 - h1 / 2.0, x1 + w1 / 2.0, y1 + h1 / 2.0
            distances = {
                "left": abs(sx - mx1),
                "right": abs(sx - mx2),
                "top": abs(sy - my1),
                "bottom": abs(sy - my2),
            }
            out_side = min(distances, key=distances.get)
            out_side_groups[(edge.src, out_side)].append(edge)

            d_left, d_right = abs(ex - nx1), abs(ex - nx2)
            d_top, d_bottom = abs(ey - ny1), abs(ey - ny2)
            min_d = min(d_left, d_right, d_top, d_bottom)
            in_side = "top" if min_d == d_top else ("bottom" if min_d == d_bottom else ("left" if min_d == d_left else "right"))
            side_groups[(edge.dst, in_side)].append(edge)

        def _src_center(e):
            if e.src in ctx.positions:
                return ctx.positions[e.src]
            if e.src in ctx.subgraph_boxes:
                b = ctx.subgraph_boxes[e.src]
                return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
            return (0.0, 0.0)

        def _target_axis_position(edge, axis_idx):
            if edge.dst in ctx.positions:
                return ctx.positions[edge.dst][axis_idx]
            if edge.dst in ctx.subgraph_boxes:
                box = ctx.subgraph_boxes[edge.dst]
                return (box[axis_idx] + box[axis_idx + 2]) / 2.0
            return 0.0

        for (src_id, side), group_edges in out_side_groups.items():
            if len(group_edges) > 1:
                axis_idx = 0 if side in ("top", "bottom") else 1
                sorted_group = sorted(
                    group_edges,
                    key=lambda e: (_target_axis_position(e, axis_idx), str(e.dst), str(e.arrow_type))
                )
                n = len(sorted_group)
                spacing = 6.0 * ctx.s
                for i, edge in enumerate(sorted_group):
                    offset = (i - (n - 1) / 2.0) * spacing
                    outgoing_port_offsets[edge] = (side, offset)

        for (dst_id, side), group_edges in side_groups.items():
            if len(group_edges) > 1:
                if side in ("top", "bottom"):
                    sorted_group = sorted(group_edges, key=lambda e: _src_center(e)[0])
                else:
                    sorted_group = sorted(group_edges, key=lambda e: _src_center(e)[1])

                n = len(sorted_group)
                spacing = 15.0 * ctx.s
                for i, edge in enumerate(sorted_group):
                    offset = (i - (n - 1) / 2.0) * spacing
                    incoming_port_offsets[edge] = (side, offset)

        if not hasattr(self, "edge_cache"):
            self.edge_cache = {}

        is_animating = getattr(self, '_animating_curve', False)
        ctx.existing_ort_routes = []

        route_counter = 0
        requests = []
        prepared_edges = []

        # --- FASE 1: Geometrie bepalen en RouteRequests verzamelen ---
        for idx, edge in enumerate(edges):
            if edge.arrow_type == "~~~":
                continue

            is_thick = edge.arrow_type == "==>"
            edge_line_width = ctx.line_width * 4.0 if is_thick else ctx.line_width
            line_tags = ("thick_line",) if is_thick else ()

            src_is_sub = edge.src in ctx.subgraphs
            dst_is_sub = edge.dst in ctx.subgraphs

            pre = pre_edge_info.get(idx)
            if pre is not None:
                (
                    x1, y1, w1, h1, src_type,
                    x2, y2, w2, h2, dst_type,
                    is_loop, is_upward, is_hierarchical,
                    forced_side, forced_end,
                    sx, sy, ex, ey, eff_horiz
                ) = pre
                if eff_horiz == ctx.is_horizontal or (forced_end is not None):
                    start_x, start_y, end_x, end_y = sx, sy, ex, ey
                else:
                    start_x, start_y, end_x, end_y = determine_ort_endpoints(
                        x1, y1, w1, h1, x2, y2, w2, h2,
                        src_type=src_type, dst_type=dst_type, s=ctx.s,
                        is_horizontal=ctx.is_horizontal,
                        is_reversed=ctx.is_reversed,
                        is_free=edge.is_free,
                        forced_start_side=forced_side
                    )
                    if src_is_sub:
                        start_x, start_y = subgraph_port(ctx.subgraph_boxes[edge.src], "out", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)
                    if dst_is_sub:
                        end_x, end_y = subgraph_port(ctx.subgraph_boxes[edge.dst], "in", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)
            else:
                if src_is_sub:
                    box1 = get_subgraph_box(edge.src)
                    if not box1:
                        continue
                    min_x1, min_y1, max_x1, max_y1 = box1
                    w1, h1 = max_x1 - min_x1, max_y1 - min_y1
                    x1, y1 = (min_x1 + max_x1) / 2, (min_y1 + max_y1) / 2
                    src_type = "rect"
                else:
                    if edge.src not in ctx.positions:
                        continue
                    x1, y1 = ctx.positions[edge.src]
                    w1, h1 = ctx.node_dimensions[edge.src]
                    src_type = ctx.nodes.get(edge.src, {}).get("type")

                if dst_is_sub:
                    box2 = get_subgraph_box(edge.dst)
                    if not box2:
                        continue
                    min_x2, min_y2, max_x2, max_y2 = box2
                    w2, h2 = max_x2 - min_x2, max_y2 - min_y2
                    x2, y2 = (min_x2 + max_x2) / 2, (min_y2 + max_y2) / 2
                    dst_type = "rect"
                else:
                    if edge.dst not in ctx.positions:
                        continue
                    x2, y2 = ctx.positions[edge.dst]
                    w2, h2 = ctx.node_dimensions[edge.dst]
                    dst_type = ctx.nodes.get(edge.dst, {}).get("type")

                is_loop = self._is_loop_edge(edge)
                is_upward = self._is_upward_or_reverse_edge(ctx, edge, x1, y1, x2, y2)
                effective_is_free = edge.is_free or is_upward
                is_hierarchical = (not effective_is_free) or edge.is_layout_structural

                forced_side = rhombus_port_overrides.get(edge)
                is_non_hier_to_rhombus = (effective_is_free or edge.is_ort or is_loop) and dst_type == "rhombus"
                forced_end = rhombus_entry_side if is_non_hier_to_rhombus else None

                start_x, start_y, end_x, end_y = determine_ort_endpoints(
                    x1, y1, w1, h1, x2, y2, w2, h2,
                    src_type=src_type, dst_type=dst_type, s=ctx.s,
                    is_horizontal=ctx.is_horizontal,
                    is_reversed=ctx.is_reversed,
                    is_free=edge.is_free,
                    forced_start_side=forced_side
                )
                if src_is_sub:
                    start_x, start_y = subgraph_port(box1, "out", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)
                if dst_is_sub:
                    end_x, end_y = subgraph_port(box2, "in", is_hierarchical, ctx.is_horizontal, ctx.is_reversed)

            from_rhombus = src_type == "rhombus"
            to_rhombus = dst_type == "rhombus"
            is_self_loop = edge.src == edge.dst and not edge.is_free

            if edge in outgoing_port_offsets:
                side, offset = outgoing_port_offsets[edge]
                if side in ("top", "bottom"):
                    start_x += offset
                elif side in ("left", "right"):
                    start_y += offset

            if edge in incoming_port_offsets:
                side, offset = incoming_port_offsets[edge]
                end_x, end_y = self._apply_incoming_port_offset(
                    end_x, end_y, dst_type, w2, h2, side, offset
                )

            geo = _EdgeGeometry(start_x, start_y, end_x, end_y, (x1, y1), (x2, y2), from_rhombus, to_rhombus)

            if edge.color:
                if edge.color.startswith("#") or edge.color.startswith("rgb"):
                    line_color = edge.color
                elif edge.color in self.color_options and edge.color != "Standaard":
                    line_color = self.color_options[edge.color]
                else:
                    line_color = ctx.global_edge_color
            else:
                line_color = ctx.global_edge_color

            if edge.arrow_type == "-.->":
                dash_style = (4, 4)
            else:
                dash_style = ctx.free_dash if (edge.is_free or edge.is_ort) else None
            has_arrow = edge.arrow_type not in ("---", "~~~")

            cache_key = None
            if not is_animating and not is_self_loop and not self.ortho_lines:
                cache_key = (edge.src, edge.dst, start_x, start_y, end_x, end_y, self.free_line_curve, self.ortho_lines, edge.arrow_type)
                if cache_key in self.edge_cache:
                    cached_data = self.edge_cache[cache_key]
                    label_pos_raw = cached_data["label_pos"]
                    label_x, label_y = (label_pos_raw[0], label_pos_raw[1]) if isinstance(label_pos_raw, (tuple, list)) and len(label_pos_raw) >= 2 else (0, 0)

                    if cached_data["type"] == "free":
                        self.canvas.create_line(cached_data["points"], **_line_options(line_color, edge_line_width, dash=dash_style, smooth=True, splinesteps=16))
                    elif cached_data["type"] == "regular":
                        opts = {"arrow": "", "fill": line_color, "width": edge_line_width}
                        if dash_style:
                            opts["dash"] = dash_style
                        if cached_data.get("smooth"):
                            opts["smooth"] = True
                            opts["splinesteps"] = 16
                        self.canvas.create_line(cached_data["points"], **opts)
                        if has_arrow and len(cached_data["points"]) >= 4:
                            self.draw_custom_arrowhead(self.canvas, end_x, end_y, cached_data["arrow_dx"], cached_data["arrow_dy"], line_color, ctx.s)

                    if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                        self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)
                    continue

            if is_self_loop:
                prepared_edges.append(("self_loop", idx, edge, (x1, y1, w1, h1), src_type, line_color, has_arrow))
            elif is_loop:
                route_counter += 1
                channel_offset = (route_counter - 1) * int(15 * ctx.s)
                if ctx.is_horizontal:
                    prepared_edges.append((
                        "routed_tb", idx, edge, (x1, y1, w1, h1, src_type), (x2, y2, w2, h2, dst_type),
                        line_color, dash_style, has_arrow, channel_offset, forced_side, forced_end, edge_line_width
                    ))
                else:
                    src_ports = node_ports(src_type or "rect", x1, y1, w1, h1, ctx.s)
                    dst_ports = node_ports(dst_type or "rect", x2, y2, w2, h2, ctx.s)
                    r_sx, r_sy, r_ex, r_ey = determine_ort_endpoints(
                        x1, y1, w1, h1, x2, y2, w2, h2,
                        src_type=src_type, dst_type=dst_type, s=ctx.s,
                        is_horizontal=ctx.is_horizontal, is_reversed=ctx.is_reversed,
                        is_free=(forced_side is None and forced_end is None),
                        forced_start_side=forced_side
                    )
                    if forced_end:
                        r_ex, r_ey = end_x, end_y
                        req_end_ports = {forced_end: (r_ex, r_ey)}
                    else:
                        req_end_ports = {
                            "left": dst_ports["left"],
                            "right": dst_ports["right"],
                        }
                        if edge in incoming_port_offsets:
                            side, offset = incoming_port_offsets[edge]
                            r_ex, r_ey = self._apply_incoming_port_offset(
                                r_ex, r_ey, dst_type, w2, h2, side, offset
                            )
                            if side in ("left", "right") and req_end_ports:
                                req_end_ports = {
                                    k: (px, py + offset) for k, (px, py) in req_end_ports.items()
                                }

                    req_start_ports = {forced_side: src_ports[forced_side]} if forced_side in ("left", "right") else {
                        "left": src_ports["left"],
                        "right": src_ports["right"],
                    }
                    requests.append(RouteRequest(
                        edge_id=idx,
                        mode="free",
                        start_x=r_sx, start_y=r_sy,
                        end_x=r_ex, end_y=r_ey,
                        is_horizontal=True,
                        channel_offset=channel_offset,
                        start_ports=req_start_ports,
                        end_ports=req_end_ports,
                        forced_end_side=forced_end,
                        preferred_axis=ctx.preferred_axis,
                        is_loop=True,
                    ))
                    prepared_edges.append(("batch_free", idx, edge, line_color, dash_style, has_arrow, edge_line_width, line_tags))
            elif edge.is_ort or (edge.is_free and self.ortho_lines) or (is_upward and self.ortho_lines):
                route_counter += 1
                channel_offset = (route_counter - 1) * int(10 * ctx.s)
                src_ports = node_ports(src_type or "rect", x1, y1, w1, h1, ctx.s)
                if edge in outgoing_port_offsets:
                    o_side, o_offset = outgoing_port_offsets[edge]
                    px, py = src_ports[o_side]
                    src_ports[o_side] = (px + o_offset, py) if o_side in ("top", "bottom") else (px, py + o_offset)

                dst_ports = node_ports(dst_type or "rect", x2, y2, w2, h2, ctx.s)

                shifted_dst_ports = {}
                spacing = 15.0 * ctx.s
                for side_name, (px, py) in dst_ports.items():
                    group = side_groups.get((edge.dst, side_name), [])
                    if edge in group and len(group) > 1:
                        _, offset = incoming_port_offsets[edge]
                        shifted_dst_ports[side_name] = self._apply_incoming_port_offset(
                            px, py, dst_type, w2, h2, side_name, offset
                        )
                    elif group and edge not in group:
                        n_existing = len(group)
                        if side_name in ("top", "bottom"):
                            sign = -1.0 if x1 < x2 else 1.0
                        else:
                            sign = -1.0 if y1 < y2 else 1.0
                        offset = sign * ((n_existing + 1) / 2.0) * spacing
                        shifted_dst_ports[side_name] = self._apply_incoming_port_offset(
                            px, py, dst_type, w2, h2, side_name, offset
                        )
                    else:
                        shifted_dst_ports[side_name] = (px, py)

                if forced_end:
                    r_ex, r_ey = shifted_dst_ports.get(forced_end, (end_x, end_y))
                    req_end_ports = {forced_end: (r_ex, r_ey)}
                else:
                    req_end_ports = shifted_dst_ports
                    nx1, ny1, nx2, ny2 = x2 - w2 / 2.0, y2 - h2 / 2.0, x2 + w2 / 2.0, y2 + h2 / 2.0
                    d_sides = {
                        "left": abs(end_x - nx1),
                        "right": abs(end_x - nx2),
                        "top": abs(end_y - ny1),
                        "bottom": abs(end_y - ny2),
                    }
                    best_side = min(d_sides, key=d_sides.get)
                    r_ex, r_ey = req_end_ports[best_side]

                if forced_side:
                    r_sx, r_sy = start_x, start_y
                    if edge in outgoing_port_offsets:
                        out_side, out_offset = outgoing_port_offsets[edge]
                        if out_side == forced_side:
                            r_sx, r_sy = self._apply_incoming_port_offset(
                                r_sx, r_sy, src_type, w1, h1, out_side, out_offset
                            )
                    req_start_ports = {forced_side: (r_sx, r_sy)}
                else:
                    req_start_ports = dict(src_ports)
                    r_sx, r_sy = start_x, start_y

                requests.append(RouteRequest(
                    edge_id=idx,
                    mode="free",
                    start_x=r_sx, start_y=r_sy,
                    end_x=r_ex, end_y=r_ey,
                    is_horizontal=ctx.is_horizontal,
                    channel_offset=channel_offset,
                    start_ports=req_start_ports,
                    end_ports=req_end_ports,
                    forced_end_side=forced_end,
                    preferred_axis=ctx.preferred_axis,
                    is_loop=False,
                ))
                prepared_edges.append(("batch_free", idx, edge, line_color, dash_style, has_arrow, edge_line_width, line_tags))

            elif edge.is_free or edge.is_layout_structural:
                prepared_edges.append(("free_straight", idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key))
            elif self.ortho_lines:
                side_ports = ("top", "bottom") if ctx.is_horizontal else ("left", "right")
                is_side_split = from_rhombus and forced_side in side_ports
                mode = "rhombus_out" if is_side_split else "regular"
                requests.append(RouteRequest(
                    edge_id=idx,
                    mode=mode,
                    start_x=geo.start_x, start_y=geo.start_y,
                    end_x=geo.end_x, end_y=geo.end_y,
                    is_horizontal=ctx.is_horizontal,
                    is_reversed=ctx.is_reversed,
                    start_center=geo.start_center,
                    end_center=geo.end_center,
                    preferred_axis=ctx.preferred_axis,
                ))
                prepared_edges.append(("batch_ortho", idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key))
            else:
                prepared_edges.append(("non_ortho_regular", idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key))

        # --- FASE 2: Orthogonale routes hergebruiken bij zoomen, anders 1x berekenen op s=1.0 ---
        inv_s = (1.0 / ctx.s) if ctx.s > 0 else 1.0
        layout_sig = (
            self.flow_direction,
            self.ortho_lines,
            round(self.node_width, 2),
            round(self.corner_radius, 2),
            round(getattr(self, "node_scale", 1.0), 3),
            tuple(sorted(
                (nid, round(r[0] * inv_s * 0.5) * 2, round(r[1] * inv_s * 0.5) * 2,
                 round(r[2] * inv_s * 0.5) * 2, round(r[3] * inv_s * 0.5) * 2)
                for nid, r in ctx.node_rects.items()
            )),
            tuple(
                (req.edge_id, req.mode,
                 round(req.start_x * inv_s * 0.5) * 2, round(req.start_y * inv_s * 0.5) * 2,
                 round(req.end_x * inv_s * 0.5) * 2, round(req.end_y * inv_s * 0.5) * 2,
                 req.forced_end_side)
                for req in requests
            ),
        )

        cached_batch = self._route_batch_cache.get(layout_sig)
        if cached_batch is not None:
            routed = {
                eid: res._replace(
                    points=self._scale_flat_points(res.points, ctx.s),
                    label_x=res.label_x * ctx.s,
                    label_y=res.label_y * ctx.s,
                )
                for eid, res in cached_batch["routed"].items()
            }
            ctx.existing_ort_routes = [
                (x1 * ctx.s, y1 * ctx.s, x2 * ctx.s, y2 * ctx.s)
                for (x1, y1, x2, y2) in cached_batch["existing_routes"]
            ]
        else:
            world_rects = {
                nid: (r[0] * inv_s, r[1] * inv_s, r[2] * inv_s, r[3] * inv_s)
                for nid, r in ctx.node_rects.items()
            }
            world_requests = [
                req._replace(
                    start_x=req.start_x * inv_s,
                    start_y=req.start_y * inv_s,
                    end_x=req.end_x * inv_s,
                    end_y=req.end_y * inv_s,
                    channel_offset=req.channel_offset * inv_s,
                    start_ports={k: (px * inv_s, py * inv_s) for k, (px, py) in req.start_ports.items()} if req.start_ports else None,
                    end_ports={k: (px * inv_s, py * inv_s) for k, (px, py) in req.end_ports.items()} if req.end_ports else None,
                    start_center=(req.start_center[0] * inv_s, req.start_center[1] * inv_s) if req.start_center else None,
                    end_center=(req.end_center[0] * inv_s, req.end_center[1] * inv_s) if req.end_center else None,
                )
                for req in requests
            ]
            world_existing = []
            world_routed = route_orthogonal_batch(
                world_requests,
                node_rects=world_rects,
                s=1.0,
                corner_radius=self.corner_radius,
                node_width=self.node_width,
                existing_routes=world_existing,
            )
            if len(self._route_batch_cache) >= 4:
                self._route_batch_cache.pop(next(iter(self._route_batch_cache)))
            self._route_batch_cache[layout_sig] = {
                "routed": world_routed,
                "existing_routes": world_existing,
            }
            routed = {
                eid: res._replace(
                    points=self._scale_flat_points(res.points, ctx.s),
                    label_x=res.label_x * ctx.s,
                    label_y=res.label_y * ctx.s,
                )
                for eid, res in world_routed.items()
            }
            ctx.existing_ort_routes = [
                (x1 * ctx.s, y1 * ctx.s, x2 * ctx.s, y2 * ctx.s)
                for (x1, y1, x2, y2) in world_existing
            ]
            
        # --- POST-PASS ISSUE #4: Spreid ALLE pijlen (uitgaand én inkomend) op dezelfde rand van een node ---
        ports_by_node_side = defaultdict(list)

        def _detect_side(px, py, rect):
            nx1, ny1, nx2, ny2 = rect
            d_sides = {
                "left": abs(px - nx1),
                "right": abs(px - nx2),
                "top": abs(py - ny1),
                "bottom": abs(py - ny2),
            }
            return min(d_sides, key=d_sides.get)

        for item in prepared_edges:
            kind = item[0]
            if kind not in ("batch_free", "batch_ortho", "free_straight", "non_ortho_regular"):
                continue
            eid = item[1]
            edge_obj = item[2]

            if kind in ("batch_free", "batch_ortho"):
                pts = routed[eid].points
                if len(pts) < 4:
                    continue
                sx, sy = pts[0], pts[1]
                ex, ey = pts[-2], pts[-1]
            else:
                geo_obj = item[3]
                sx, sy = geo_obj.start_x, geo_obj.start_y
                ex, ey = geo_obj.end_x, geo_obj.end_y

            if edge_obj.src in ctx.node_rects and edge_obj.src in ctx.positions:
                src_side = _detect_side(sx, sy, ctx.node_rects[edge_obj.src])
                ports_by_node_side[(edge_obj.src, src_side)].append(
                    ("out", eid, kind, item, sx, sy)
                )

            if edge_obj.dst in ctx.node_rects and edge_obj.dst in ctx.positions:
                dst_side = _detect_side(ex, ey, ctx.node_rects[edge_obj.dst])
                ports_by_node_side[(edge_obj.dst, dst_side)].append(
                    ("in", eid, kind, item, ex, ey)
                )

        for (node_id, side), attachments in ports_by_node_side.items():
            has_free_or_ort = any(
                k in ("batch_free", "free_straight") or getattr(itm[2], "is_free", False) or getattr(itm[2], "is_ort", False)
                for _, _, k, itm, _, _ in attachments
            )
            if len(attachments) <= 1 or not has_free_or_ort:
                continue

            node_type = ctx.nodes.get(node_id, {}).get("type", "rect")
            cx, cy = ctx.positions[node_id]
            w, h = ctx.node_dimensions[node_id]
            base_px, base_py = node_ports(node_type, cx, cy, w, h, ctx.s)[side]

            def _attachment_sort_key(entry):
                direction, _, _, itm, _, _ = entry
                e_obj = itm[2]
                other_id = e_obj.dst if direction == "out" else e_obj.src
                if other_id in ctx.positions:
                    ox, oy = ctx.positions[other_id]
                elif other_id in ctx.subgraph_boxes:
                    b = ctx.subgraph_boxes[other_id]
                    ox, oy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
                else:
                    ox, oy = cx, cy
                return (ox if side in ("top", "bottom") else oy, 0 if direction == "in" else 1)

            attachments.sort(key=_attachment_sort_key)
            n = len(attachments)
            spacing = 15.0 * ctx.s

            for i, (direction, eid, kind, itm, old_px, old_py) in enumerate(attachments):
                offset = (i - (n - 1) / 2.0) * spacing
                new_px, new_py = self._apply_incoming_port_offset(
                    base_px, base_py, node_type, w, h, side, offset
                )
                dx = new_px - old_px
                dy = new_py - old_py
                if abs(dx) < 0.5 and abs(dy) < 0.5:
                    continue

                if kind in ("batch_free", "batch_ortho"):
                    pts = list(routed[eid].points)
                    if direction == "out":
                        pts[0] = new_px
                        pts[1] = new_py
                        if len(pts) >= 4:
                            if side in ("top", "bottom"):
                                pts[2] += dx
                            else:
                                pts[3] += dy
                        routed[eid] = routed[eid]._replace(points=pts)
                        if kind == "batch_ortho":
                            itm[3].start_x = new_px
                            itm[3].start_y = new_py
                    else:
                        pts[-2] = new_px
                        pts[-1] = new_py
                        if len(pts) >= 4:
                            if side in ("top", "bottom"):
                                pts[-4] += dx
                            else:
                                pts[-3] += dy
                        routed[eid] = routed[eid]._replace(points=pts)
                        if kind == "batch_ortho":
                            itm[3].end_x = new_px
                            itm[3].end_y = new_py
                else:
                    if direction == "out":
                        itm[3].start_x = new_px
                        itm[3].start_y = new_py
                    else:
                        itm[3].end_x = new_px
                        itm[3].end_y = new_py

        # --- FASE 3: Tekenen op het canvas ---
        for item in prepared_edges:
            kind = item[0]

            if kind == "self_loop":
                _, idx, edge, box, src_type, line_color, has_arrow = item
                label_pos_raw = self._draw_self_loop(ctx, box, src_type, line_color, has_arrow)
                label_x, label_y = (label_pos_raw[0], label_pos_raw[1]) if isinstance(label_pos_raw, (tuple, list)) and len(label_pos_raw) >= 2 else (0, 0)
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)

            elif kind == "routed_tb":
                _, idx, edge, src_t, dst_t, line_color, dash_style, has_arrow, channel_offset, forced_side, forced_end, edge_line_width = item
                label_x, label_y, route_fallback_used = self._draw_routed_edge(
                    ctx, src_t, dst_t, line_color, dash_style, has_arrow, channel_offset,
                    around_top_bottom=True, forced_start_side=forced_side, forced_end_side=forced_end,
                    edge=edge, incoming_port_offsets=incoming_port_offsets, line_width=edge_line_width
                )
                if route_fallback_used:
                    line_color = self.color_options.get("Rood", self.color_options.get("rood", "red"))
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)

            elif kind == "batch_free":
                _, idx, edge, line_color, dash_style, has_arrow, edge_line_width, line_tags = item
                res = routed[idx]
                if res.fallback_used:
                    line_color = self.color_options.get("Rood", self.color_options.get("rood", "red"))
                    dash_style = (6, 4)
                rounded = (self.corner_radius * ctx.s) > 0
                self.canvas.create_line(
                    res.points,
                    **_line_options(line_color, edge_line_width, smooth=rounded, splinesteps=16 if rounded else 0, dash=dash_style),
                    tags=line_tags
                )
                if has_arrow and len(res.points) >= 4:
                    self.draw_custom_arrowhead(self.canvas, res.points[-2], res.points[-1], res.arrow_dx, res.arrow_dy, line_color, ctx.s)
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, res.label_x, res.label_y, line_color)

            elif kind == "batch_ortho":
                _, idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key = item
                res = routed[idx]
                options = {"arrow": "", "fill": line_color, "width": edge_line_width}
                if dash_style:
                    options["dash"] = dash_style
                if res.smooth:
                    options["smooth"] = True
                    options["splinesteps"] = 16
                self.canvas.create_line(res.points, **options)
                if has_arrow:
                    self.draw_custom_arrowhead(self.canvas, geo.end_x, geo.end_y, res.arrow_dx, res.arrow_dy, line_color, ctx.s)
                if cache_key:
                    self.edge_cache[cache_key] = {
                        "type": "regular",
                        "points": res.points,
                        "smooth": res.smooth,
                        "arrow_dx": res.arrow_dx,
                        "arrow_dy": res.arrow_dy,
                        "label_pos": (res.label_x, res.label_y),
                    }
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, res.label_x, res.label_y, line_color)

            elif kind == "free_straight":
                _, idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key = item
                res = self._draw_free_edge_with_cache(ctx, geo, edge.arrow_type, line_color, dash_style, has_arrow, line_width=edge_line_width)
                lbl_pos, pts, cached_info = res if (isinstance(res, tuple) and len(res) == 3) else (*res, None)
                label_x, label_y = (lbl_pos[0], lbl_pos[1]) if isinstance(lbl_pos, (tuple, list)) and len(lbl_pos) >= 2 else (0, 0)
                if self.ortho_lines and isinstance(pts, (tuple, list)) and len(pts) == 4:
                    self._register_orthogonal_route(ctx, pts)
                if cache_key and cached_info:
                    self.edge_cache[cache_key] = {"type": "free", "points": cached_info, "label_pos": (label_x, label_y)}
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)

            elif kind == "non_ortho_regular":
                _, idx, edge, geo, line_color, dash_style, has_arrow, edge_line_width, cache_key = item
                res = self._draw_regular_edge_with_cache(ctx, geo, line_color, has_arrow, dash_style, line_width=edge_line_width)
                if isinstance(res, tuple) and len(res) == 3:
                    lx, ly, cached_info = res
                    label_x, label_y = lx, ly
                else:
                    label_x, label_y = (res[0], res[1]) if isinstance(res, (tuple, list)) and len(res) >= 2 else (0, 0)
                    cached_info = None
                if cache_key and cached_info:
                    self.edge_cache[cache_key] = cached_info
                if edge.label and edge.arrow_type != "~~~" and not edge.is_ort and not is_animating:
                    self._draw_edge_label(ctx, edge.label, label_x, label_y, line_color)
                
    def _register_orthogonal_route(self, ctx, points):
        """
        Registreert alle werkelijk getekende horizontale en verticale
        segmenten in ctx.existing_ort_routes. Diagonale segmenten worden
        bewust overgeslagen. Accepteert een vlakke coordinatenlijst
        (x1, y1, x2, y2, ...) of een lijst met (x, y)-punten.
        """
        if not points:
            return
        if isinstance(points[0], (tuple, list)):
            coords = list(points)
        else:
            coords = list(zip(points[0::2], points[1::2]))
        eps = 1e-6
        for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
            if abs(x1 - x2) < eps and abs(y1 - y2) >= eps:
                ctx.existing_ort_routes.append((x1, y1, x2, y2))
            elif abs(y1 - y2) < eps and abs(x1 - x2) >= eps:
                ctx.existing_ort_routes.append((x1, y1, x2, y2))

    def _draw_rhombus_route(self, ctx, geo, line_color, has_arrow, dash_style, line_width):
        s = ctx.s
        corner_radius = self.corner_radius * s
        bridge_radius = max(int(6 * s), int(8 * s))

        if geo.from_rhombus:
            center_x, center_y = geo.start_center
            raw_points, _ = build_rhombus_outgoing_route(
                geo.start_x, geo.start_y, geo.end_x, geo.end_y,
                center_x, center_y, node_rects=ctx.node_rects,
                existing_routes=ctx.existing_ort_routes, s=s
            )
        elif geo.to_rhombus:
            start_center = geo.start_center
            end_center = geo.end_center
            raw_points, _ = build_rhombus_incoming_route(
                geo.start_x, geo.start_y, geo.end_x, geo.end_y,
                start_center=start_center, end_center=end_center,
                existing_routes=ctx.existing_ort_routes, s=s
            )
        else:
            return 0, 0

        prior_routes = ctx.existing_ort_routes[:max(0, len(ctx.existing_ort_routes) - max(0, len(raw_points) - 1))]
        bridged_flat = _apply_bridges_to_path(
            raw_points, raw_points, prior_routes, bridge_radius, corner_radius,
            node_rects=ctx.node_rects
        )
        bridged_points, _ = rounded_polyline_points(
            list(zip(bridged_flat[0::2], bridged_flat[1::2])), corner_radius
        )
        if not bridged_points:
            bridged_points = bridged_flat

        options = {"arrow": "", "fill": line_color, "width": line_width}
        if dash_style:
            options["dash"] = dash_style
        if corner_radius > 0:
            options["smooth"] = True
            options["splinesteps"] = 16

        self.canvas.create_line(bridged_points, **options)

        if has_arrow and len(raw_points) >= 2:
            p_end = raw_points[-1]
            p_prev = raw_points[-2]
            dx_head = p_end[0] - p_prev[0]
            dy_head = p_end[1] - p_prev[1]
            if dx_head == 0 and dy_head == 0:
                dx_head = 1
            self.draw_custom_arrowhead(self.canvas, p_end[0], p_end[1], dx_head, dy_head, line_color, s)

        lbl_pos = route_label_position(raw_points, preferred_axis=ctx.preferred_axis)
        return lbl_pos[0], lbl_pos[1]

    def _draw_routed_edge(self, ctx, src, dst, line_color, dash_style, has_arrow, channel_offset,
                          around_top_bottom=False, forced_start_side=None, forced_end_side=None,
                          edge=None, incoming_port_offsets=None, line_width=None):
        x1, y1, w1, h1, src_type = src
        x2, y2, w2, h2, dst_type = dst
        s = ctx.s
        src_ports = node_ports(src_type or "rect", x1, y1, w1, h1, s)
        dst_ports = node_ports(dst_type or "rect", x2, y2, w2, h2, s)
        corner_radius = self.corner_radius * s
        
        if not around_top_bottom:
            start_x, start_y, end_x, end_y = determine_ort_endpoints(
                x1, y1, w1, h1, x2, y2, w2, h2, 
                src_type=src_type, dst_type=dst_type, s=s,
                forced_start_side=forced_start_side
            )
            if forced_end_side == "top":
                end_x, end_y = dst_ports["top"]
            if incoming_port_offsets and edge in incoming_port_offsets:
                side, offset = incoming_port_offsets[edge]
                end_x, end_y = self._apply_incoming_port_offset(
                    end_x, end_y, dst_type, w2, h2, side, offset
                )

            points, label_x, label_y, route_fallback_used = calculate_orthogonal_route(
                start_x, start_y, end_x, end_y, ctx.node_rects, True, s,
                channel_offset, ctx.existing_ort_routes, corner_radius=corner_radius,
                node_width=self.node_width,
                start_ports={"left": src_ports["left"], "right": src_ports["right"]},
                end_ports={"left": dst_ports["left"], "right": dst_ports["right"]},
                forced_end_side=forced_end_side,
            )
        else:
            def swap(point):
                return point[1], point[0]

            rects_t = {nid: (r[1], r[0], r[3], r[2]) for nid, r in ctx.node_rects.items()}
            existing_t = [(a[1], a[0], a[3], a[2]) for a in ctx.existing_ort_routes]
            known = len(existing_t)
            sp = {"left": swap(src_ports["top"]), "right": swap(src_ports["bottom"])}
            if forced_end_side == "top":
                dp = {"left": swap(dst_ports["top"])}
                start_t = sp["right"] if y2 >= y1 else sp["left"]
                end_t = dp["left"]
                swapped_forced_end = "left"
            else:
                dp = {"left": swap(dst_ports["top"]), "right": swap(dst_ports["bottom"])}
                if y2 >= y1:
                    start_t, end_t = sp["right"], dp["left"]
                else:
                    start_t, end_t = sp["left"], dp["right"]
                swapped_forced_end = None

            points_t, label_t_x, label_t_y, route_fallback_used = calculate_orthogonal_route(
                start_t[0], start_t[1], end_t[0], end_t[1], rects_t, True, s,
                channel_offset, existing_t, corner_radius=corner_radius,
                node_width=self.node_width, start_ports=sp, end_ports=dp,
                forced_end_side=swapped_forced_end,
            )
            points = []
            for i in range(0, len(points_t), 2):
                points.extend([points_t[i + 1], points_t[i]])
            label_x, label_y = label_t_y, label_t_x
            ctx.existing_ort_routes.extend((a[1], a[0], a[3], a[2]) for a in existing_t[known:])

        if route_fallback_used:
            dash_style = (6, 4)
        rounded = corner_radius > 0
        
        actual_width = line_width if line_width is not None else ctx.line_width
        is_thick = edge and edge.arrow_type == "==>"
        line_tags = ("thick_line",) if is_thick else ()

        self.canvas.create_line(points, **_line_options(
            line_color, actual_width, smooth=True if rounded else False,
            splinesteps=16 if rounded else 0, dash=dash_style), tags=line_tags)
        if has_arrow and len(points) >= 4:
            dx_head = points[-2] - points[-4]
            dy_head = points[-1] - points[-3]
            if dx_head == 0 and dy_head == 0:
                dx_head = 1
            self.draw_custom_arrowhead(self.canvas, points[-2], points[-1], dx_head, dy_head, line_color, s)
        return label_x, label_y, route_fallback_used

    def _draw_self_loop(self, ctx, box, node_type, line_color, has_arrow):
        x, y, w, h = box
        s = ctx.s
        ports = node_ports(node_type or "rect", x, y, w, h, s)
        (right_x, right_y), (top_x, top_y) = ports["right"], ports["top"]
        reach = max(int(30 * s), int(self.corner_radius * s * 1.5) + int(12 * s))
        route = [(right_x, right_y), (right_x + reach, right_y), (right_x + reach, top_y - reach),
                 (top_x, top_y - reach), (top_x, top_y)]
        points, rounded = rounded_polyline_points(route, self.corner_radius * s)
        options = {"arrow": "", "fill": line_color, "width": ctx.line_width}
        if rounded:
            options.update(smooth=True, splinesteps=16)
        self.canvas.create_line(points, **options)
        if has_arrow:
            self.draw_custom_arrowhead(self.canvas, top_x, top_y, 0, 1, line_color, s)
        return route_label_position(route, preferred_axis=ctx.preferred_axis)

    def _draw_free_edge_with_cache(self, ctx, geo, arrow_type, line_color, dash_style, has_arrow, line_width=None):
        width = line_width if line_width is not None else ctx.line_width
        options = _line_options(line_color, width, dash=dash_style)
        start_x, start_y, end_x, end_y = geo.start_x, geo.start_y, geo.end_x, geo.end_y

        if self.free_line_curve > 0 and arrow_type != "~~~":
            mx, my = (start_x + end_x) / 2, (start_y + end_y) / 2
            dx, dy = end_x - start_x, end_y - start_y
            dist = math.hypot(dx, dy)
            if dist > 0:
                nx, ny = -dy / dist, dx / dist
                if end_x < start_x:
                    nx, ny = -nx, -ny
                offset = (self.free_line_curve / 100.0) * min(150 * ctx.s, dist * 0.45)
                cx, cy = mx + nx * offset, my + ny * offset
            else:
                cx, cy = mx, my
            
            curve_options = {**options, "smooth": True, "splinesteps": 16}
            pts = (start_x, start_y, cx, cy, end_x, end_y)
            self.canvas.create_line(pts, **curve_options)
            if has_arrow:
                self.draw_custom_arrowhead(self.canvas, end_x, end_y, end_x - cx, end_y - cy, line_color, ctx.s)
            return route_label_position([(start_x, start_y), (cx, cy), (end_x, end_y)], preferred_axis=ctx.preferred_axis), pts, pts

        pts = (start_x, start_y, end_x, end_y)
        self.canvas.create_line(pts, **options)
        if has_arrow:
            self.draw_custom_arrowhead(self.canvas, end_x, end_y, end_x - start_x, end_y - start_y, line_color, ctx.s)
        return route_label_position([(start_x, start_y), (end_x, end_y)], preferred_axis=ctx.preferred_axis), pts, None

    def _draw_regular_edge_with_cache(self, ctx, geo, line_color, has_arrow, dash_style=None, line_width=None):
        width = line_width if line_width is not None else ctx.line_width

        if self.ortho_lines:
            if geo.to_rhombus or geo.from_rhombus:
                lx, ly = self._draw_rhombus_route(ctx, geo, line_color, has_arrow, dash_style, width)
                return lx, ly, None

        start_x, start_y, end_x, end_y = geo.start_x, geo.start_y, geo.end_x, geo.end_y
        
        if self.ortho_lines:
            corner = orthogonal_corner(start_x, start_y, end_x, end_y,
                                       ctx.is_horizontal, ctx.is_reversed, ctx.s,
                                       existing_routes=ctx.existing_ort_routes)
            line = build_ortho_line(start_x, start_y, end_x, end_y, corner,
                                    ctx.is_horizontal, ctx.is_reversed, self.corner_radius * ctx.s)
            options = {"arrow": "", "fill": line_color, "width": width}
            if dash_style:
                options["dash"] = dash_style
            if line.smooth:
                options["smooth"] = True
            self.canvas.create_line(line.points, **options)
            self._register_orthogonal_route(ctx, line.points)
            if has_arrow:
                self.draw_custom_arrowhead(self.canvas, end_x, end_y, line.arrow_dx, line.arrow_dy, line_color, ctx.s)
            lbl_pos = route_label_position(line.label_route, preferred_axis=ctx.preferred_axis)
            cache_data = {
                "type": "regular",
                "points": line.points,
                "smooth": line.smooth,
                "arrow_dx": line.arrow_dx,
                "arrow_dy": line.arrow_dy,
                "label_pos": lbl_pos
            }
            return lbl_pos[0], lbl_pos[1], cache_data

        options = _line_options(line_color, width, dash=dash_style)
        
        if self.free_line_curve > 0:
            mx, my = (start_x + end_x) / 2, (start_y + end_y) / 2
            dx, dy = end_x - start_x, end_y - start_y
            dist = math.hypot(dx, dy)
            if dist > 0:
                nx, ny = -dy / dist, dx / dist
                if end_x < start_x:
                    nx, ny = -nx, -ny
                offset = (self.free_line_curve / 100.0) * min(150 * ctx.s, dist * 0.45)
                cx, cy = mx + nx * offset, my + ny * offset
            else:
                cx, cy = mx, my
            
            curve_options = {**options, "smooth": True, "splinesteps": 16}
            pts = (start_x, start_y, cx, cy, end_x, end_y)
            self.canvas.create_line(pts, **curve_options)
            if has_arrow:
                self.draw_custom_arrowhead(self.canvas, end_x, end_y, end_x - cx, end_y - cy, line_color, ctx.s)
            lbl_pos = route_label_position([(start_x, start_y), (cx, cy), (end_x, end_y)], preferred_axis=ctx.preferred_axis)
            cache_data = {
                "type": "regular",
                "points": pts,
                "smooth": True,
                "arrow_dx": end_x - cx,
                "arrow_dy": end_y - cy,
                "label_pos": lbl_pos
            }
            return lbl_pos[0], lbl_pos[1], cache_data

        pts = (start_x, start_y, end_x, end_y)
        self.canvas.create_line(pts, **options)
        if has_arrow:
            self.draw_custom_arrowhead(self.canvas, end_x, end_y, end_x - start_x, end_y - start_y, line_color, ctx.s)
        lbl_pos = route_label_position([(start_x, start_y), (end_x, end_y)], preferred_axis=ctx.preferred_axis)
        cache_data = {
            "type": "regular",
            "points": pts,
            "smooth": False,
            "arrow_dx": end_x - start_x,
            "arrow_dy": end_y - start_y,
            "label_pos": lbl_pos
        }
        return lbl_pos[0], lbl_pos[1], cache_data

    def _draw_edge_label(self, ctx, text, label_x, label_y, line_color):
        s = ctx.s
        min_box_w = max(4, int(18 * s))
        approx_char_w = ctx.font_size_edge * 0.65
        text_pixel_width = len(text) * approx_char_w
        dynamic_half_w = int((text_pixel_width / 2) + (8 * s))
        
        box_w = max(min_box_w, dynamic_half_w)
        box_h = max(3, int(10 * s))
        
        self.canvas.create_rectangle(
            label_x - box_w, label_y - box_h, label_x + box_w, label_y + box_h,
            fill=theme.EDGE_LABEL_BG, outline=line_color
        )
        self.canvas.create_text(label_x, label_y, text=text, fill=theme.TEXT_ON_NODE,
                                font=(ctx.font_family, ctx.font_size_edge, "bold"))
                                
    def _subgraph_geometry(self, ctx, sub_id, sub_data):
        valid_rects = [ctx.node_rects[nid] for nid in sub_data.get("nodes", []) if nid in ctx.node_rects]
        if not valid_rects:
            return None
        s = ctx.s
        padding = int(ctx.subgraph_padding * s)
        node_scale = getattr(self, "node_scale", 1.0)
        label = sub_data.get("label", sub_id)
        font_size = max(9, int(11 * s * node_scale))

        base_min_x = min(r[0] for r in valid_rects) - padding
        base_max_x = max(r[2] for r in valid_rects) + padding
        available_width = max(50, (base_max_x - base_min_x) - (padding * 2))

        chars_per_line = max(10, int(available_width / (font_size * 0.6)))
        num_lines = max(1, (len(label) + chars_per_line - 1) // chars_per_line)
        dynamic_header_h = max(int(48 * s), int(num_lines * font_size * 1.4 + 38 * s))

        box = (base_min_x,
               min(r[1] for r in valid_rects) - padding - dynamic_header_h,
               base_max_x,
               max(r[3] for r in valid_rects) + padding)
        return {"box": box, "label": label, "font_size": font_size, "available_width": available_width}

    def _compute_subgraph_boxes(self, ctx):
        boxes = {}
        for sub_id, sub_data in ctx.subgraphs.items():
            geometry = self._subgraph_geometry(ctx, sub_id, sub_data)
            if geometry:
                boxes[sub_id] = geometry["box"]
        return boxes

    def _draw_subgraphs(self, ctx):
        if not ctx.subgraphs:
            return

        s = ctx.s
        padding = int(ctx.subgraph_padding * s)

        theme_classes = getattr(ctx, "theme_classes", {})
        if not theme_classes and hasattr(self, "current_theme_name"):
            theme_classes = theme.AVAILABLE_THEMES.get(self.current_theme_name, theme.AVAILABLE_THEMES["Standaard"])
        
        subgraph_style = theme_classes.get("subgraph", "fill:#151c2c,stroke:#334155,stroke-width:1.5px,color:#38bdf8")
        
        fill_hex = "#151c2c"
        stroke_color = "#334155"
        text_color = "#38bdf8"
        stroke_width_val = 1.5
        
        for part in subgraph_style.split(","):
            part = part.strip()
            if part.startswith("fill:"):
                fill_hex = part.split(":", 1)[1]
            elif part.startswith("stroke:"):
                stroke_color = part.split(":", 1)[1]
            elif part.startswith("color:"):
                text_color = part.split(":", 1)[1]
            elif part.startswith("stroke-width:"):
                sw_str = part.split(":", 1)[1].replace("px", "")
                try:
                    stroke_width_val = float(sw_str)
                except ValueError:
                    pass

        base_color = (21, 28, 44)
        if fill_hex.startswith("#") and len(fill_hex) == 7:
            try:
                base_color = tuple(int(fill_hex[i:i+2], 16) for i in (1, 3, 5))
            except ValueError:
                pass

        alpha_val = 60
        node_scale = getattr(self, "node_scale", 1.0)
        final_stroke_width = max(1, int(stroke_width_val * s * node_scale))
        has_sg_click = hasattr(self, "on_subgraph_clicked")

        for sub_id, sub_data in ctx.subgraphs.items():
            geometry = self._subgraph_geometry(ctx, sub_id, sub_data)
            if geometry is None:
                continue
            label, available_width = geometry["label"], geometry["available_width"]
            font_size = geometry["font_size"]
            min_x, min_y, max_x, max_y = geometry["box"]

            w = max_x - min_x
            h = max_y - min_y

            subgraph_bg_img = get_transparent_overlay(w, h, color=base_color, alpha=alpha_val)
            self.image_cache.append(subgraph_bg_img)

            sg_tag = f"subgraph_{sub_id}"
            self.canvas.create_image(min_x, min_y, anchor="nw", image=subgraph_bg_img, tags=("subgraph_bg", sg_tag))

            self.canvas.create_rectangle(
                min_x, min_y, max_x, max_y,
                outline=stroke_color,
                width=final_stroke_width,
                dash=(6, 4),
                tags=("subgraph_rect", sg_tag)
            )

            self.canvas.create_text(
                min_x + padding, min_y + int(12 * s),
                text=label,
                fill=text_color,
                font=(ctx.font_family, font_size, "bold"),
                anchor="nw",
                width=available_width,
                justify="left",
                tags=("subgraph_text", sg_tag)
            )
            
            if self.show_node_ids:
                self._draw_id_badge(ctx, sub_id, min_x, min_y)

            if has_sg_click:
                self.canvas.tag_bind(
                    sg_tag, "<Button-3>",
                    lambda event, s_id=sub_id: (
                        None if getattr(self, "layout_mode", "ortho") == "sim" else self.on_subgraph_clicked(s_id, event),
                        "break"
                    )
                )
                    
    def _draw_nodes(self, ctx):
        for node_id, (x, y) in ctx.positions.items():
            data = ctx.nodes[node_id]
            fill_col, stroke_col, text_col, node_line_width = self._node_colors(ctx, data)
            w, h = ctx.node_dimensions[node_id]
            x1_b, y1_b = x - (w / 2), y - (h / 2)
            x2_b, y2_b = x + (w / 2), y + (h / 2)

            if data["type"] == "image":
                self._draw_image_node(ctx, node_id, data, x, y, w, h, fill_col, stroke_col, node_line_width)
            else:
                items = draw_node_shape(
                    self.canvas, data["type"], x, y, w, h, ctx.wrapped_texts[node_id],
                    fill_col, stroke_col, text_col, node_line_width,
                    ctx.font_size_nodes, ctx.font_size_bold, ctx.s
                )
                
                node_tag = f"node_{node_id}"
                line_styles = data.get("_line_styles")
                text_item_idx = 0
                
                for item in items:
                    self.canvas.addtag_withtag(node_id, item)
                    self.canvas.addtag_withtag(node_tag, item)
                    self._sim_node_tooltips[item] = data["label"]
                    if self.canvas.type(item) == "text":
                        style = line_styles[text_item_idx] if (line_styles and text_item_idx < len(line_styles)) else "normal"
                        if style == "bold":
                            font_size = ctx.font_size_bold
                            style_str = "bold"
                        elif style == "italic":
                            font_size = ctx.font_size_nodes
                            style_str = "italic"
                        elif style == "bolditalic":
                            font_size = ctx.font_size_bold
                            style_str = "bold italic"
                        else:
                            font_size = ctx.font_size_nodes
                            style_str = "normal"

                        self.canvas.itemconfigure(item, font=(ctx.font_family, font_size, style_str))
                        text_item_idx += 1

                label = data["label"]
                self._bind_node_tag_clicks(
                    node_id,
                    lambda evt, nid=node_id, txt=label: None if getattr(self, "layout_mode", "ortho") == "sim" else self.edit_node_text(nid, txt)
                )

            if self.show_node_ids:
                self._draw_id_badge(ctx, node_id, x1_b, y1_b)
            if self.show_node_vars and data.get("vars"):
                self._draw_node_vars(ctx, data["vars"], x2_b, y2_b)

    def _draw_image_node(self, ctx, node_id, data, x, y, w, h, fill_col, stroke_col, node_line_width):
        s = ctx.s
        x1_b, y1_b = x - (w / 2), y - (h / 2)
        x2_b, y2_b = x + (w / 2), y + (h / 2)
        img_filename = data.get("img_filename", "")
        caption = data.get("caption", "")
        full_img_path = os.path.join(self.vault_path, "assets", img_filename)

        rect_id = self.canvas.create_rectangle(
            x1_b, y1_b, x2_b, y2_b, 
            fill=fill_col, outline=stroke_col, width=node_line_width
        )        
        interactive_items = [rect_id]

        try:
            pil_img = _get_cached_pil_image(full_img_path)
            if pil_img is not None:
                orig_w, orig_h = pil_img.size

                img_box_h = min(w, w * (orig_h / orig_w)) if orig_w > 0 else w
                thumb_h = int(img_box_h - 16 * s) if caption else int(h - 16 * s)

                pil_img.thumbnail((int(w - 16 * s), max(10, thumb_h)))

                active_theme_name = getattr(self, 'current_theme_name', 'Standaard')
                current_theme_dict = theme.AVAILABLE_THEMES.get(active_theme_name, {})
                image_filter = current_theme_dict.get("image_filter")

                if image_filter == "grayscale":
                    pil_img = pil_img.convert("L").convert("RGB")
                elif image_filter == "retro_green":
                    gray_img = pil_img.convert("L")
                    pil_img = ImageOps.colorize(gray_img, black="#000000", white="#33ff33")

                tk_img = ImageTk.PhotoImage(pil_img)
                self.image_cache.append(tk_img)

                img_center_y = (y1_b + (img_box_h / 2)) if caption else y
                img_item_id = self.canvas.create_image(
                    x, img_center_y, image=tk_img, anchor="center", tags=("image_node",)
                )
                interactive_items.append(img_item_id)

                if caption:
                    interactive_items.append(self.canvas.create_text(
                        x, y2_b - int(14 * s), text=caption, fill=theme.IMAGE_CAPTION,
                        font=(ctx.font_family, max(8, int(9 * s)), "italic"),
                        width=int(w - 12 * s), justify="center"
                    ))
            else:
                interactive_items.append(self.canvas.create_text(
                    x, y, text="[Geen afbeelding]", fill=theme.ERROR_RED,
                    font=(ctx.font_family, max(8, int(9 * s)), "bold"), justify="center"
                ))
        except Exception:
            pass
            
        node_tag = f"node_{node_id}"
        tooltip_val = caption or data["label"]
        for item_id in interactive_items:
            self.canvas.addtag_withtag(node_id, item_id)
            self.canvas.addtag_withtag(node_tag, item_id)
            self._sim_node_tooltips[item_id] = tooltip_val

        self._bind_node_tag_clicks(
            node_id,
            lambda e, path=full_img_path: None if getattr(self, "layout_mode", "ortho") == "sim" else self.open_full_image(path)
        )

        btn_w, btn_h = int(24 * s), int(20 * s)
        bx2 = x2_b - int(4 * s)
        by1 = y1_b + int(4 * s)
        bx1 = bx2 - btn_w
        by2 = by1 + btn_h
        edit_tag = f"edit_btn_{node_id}"
        self.canvas.create_rectangle(bx1, by1, bx2, by2, fill=theme.EDGE_LABEL_BG,
                                     outline=theme.ACCENT_BLUE, width=max(1, int(1.5 * s)), tags=(edit_tag,))
        self.canvas.create_text((bx1 + bx2) / 2, (by1 + by2) / 2, text="⚙", fill=theme.ACCENT_BLUE,
                                font=("Arial", max(9, int(11 * s)), "bold"), tags=(edit_tag,))
        label = data["label"]
        self._bind_node_tag_clicks(
            edit_tag,
            lambda evt, nid=node_id, txt=label: None if getattr(self, "layout_mode", "ortho") == "sim" else self.edit_node_text(nid, txt),
            node_id_for_right_click=node_id
        )

    def _draw_id_badge(self, ctx, node_id, x1_b, y1_b):
        s = ctx.s
        badge_font_size = max(8, int(12 * s))
        content_w = len(node_id) * (badge_font_size * 0.7)
        badge_w = max(20 * s, content_w + int(14 * s))
        badge_h = max(16 * s, int(20 * s))

        bx1 = x1_b - int(4 * s)
        by1 = y1_b - int(10 * s)
        bx2 = bx1 + badge_w
        by2 = by1 + badge_h

        self.canvas.create_rectangle(bx1, by1, bx2, by2, fill=theme.NODE_ID_BADGE_BG,
                                     outline=theme.ACCENT_BLUE, width=max(0.5, 1.5 * s))
        self.canvas.create_text((bx1 + bx2) / 2, (by1 + by2) / 2, text=node_id, fill=theme.TEXT_ON_NODE,
                                font=(ctx.font_family, badge_font_size, "bold"))

    def _draw_node_vars(self, ctx, node_vars, x2_b, y2_b):
        s = ctx.s
        var_font_size = max(6, int(8 * s))
        var_y_offset = y2_b + int(4 * s)
        for key, value in node_vars.items():
            display_key = key[3:] if key.startswith("MV_") else key
            var_text = f"{display_key}: {value}"
            box_w = max(24 * s, len(var_text) * (var_font_size * 0.7) + int(10 * s))
            box_h = max(12 * s, int(16 * s))

            vx2 = x2_b
            vx1 = vx2 - box_w
            vy1 = var_y_offset
            vy2 = vy1 + box_h

            self.canvas.create_rectangle(vx1, vy1, vx2, vy2, fill=theme.NODE_VAR_BG,
                                         outline=theme.NODE_VAR_BORDER, width=max(0.5, 1.2 * s))
            self.canvas.create_text(vx2 - int(6 * s), (vy1 + vy2) / 2, text=var_text, fill=theme.NODE_VAR_TEXT,
                                    font=(ctx.font_family, var_font_size, "bold"), anchor="e")
            var_y_offset += int(18 * s)

    def _draw_notes(self, ctx, notes):
        s, center_x = ctx.s, ctx.center_x
        for note_id, ndata in notes.items():
            if ctx.is_horizontal:
                nx = ndata["x"] * s
                ny = center_x + (ndata["y"] * s)
            else:
                nx = center_x + (ndata["x"] * s)
                ny = ndata["y"] * s

            ntext = ndata["text"]
            base_size = int(140 * s)
            wrapped_note = "\n".join(textwrap.wrap(ntext, width=16) or [ntext])
            line_count = wrapped_note.count("\n") + 1

            box_w = base_size
            box_h = max(base_size, line_count * int(22 * s))
            x1, y1 = nx - box_w / 2, ny - box_h / 2
            x2, y2 = nx + box_w / 2, ny + box_h / 2
            cut = int(20 * s)
            points = [x1, y1, x2, y1, x2, y2, x1 + cut, y2, x1, y2 - cut]

            self.canvas.create_polygon(points, fill=theme.NOTE_FILL, outline=theme.NOTE_BORDER,
                                       width=max(1, 2 * s), tags=("note", note_id))
            self.canvas.create_text(nx, ny, text=wrapped_note, fill=theme.NOTE_TEXT,
                                    font=(ctx.font_family, max(9, int(11 * s)), "italic"),
                                    justify="center", tags=("note", note_id))
            self.canvas.tag_bind(note_id, "<ButtonPress-1>", lambda evt, nid=note_id: self.start_drag_note(evt, nid))
            self.canvas.tag_bind(note_id, "<B1-Motion>", self.do_drag_note)
            self.canvas.tag_bind(note_id, "<ButtonRelease-1>", self.end_drag_note)
            self.canvas.tag_bind(note_id, "<Double-Button-1>",
                                 lambda evt, nid=note_id, ntxt=ntext: self.edit_note(nid, ntxt))

    def update_stats_label(self, node_count=None, edge_count=None):
        if node_count is not None:
            self._last_stats_nodes = node_count
        if edge_count is not None:
            self._last_stats_edges = edge_count

        n_nodes = getattr(self, "_last_stats_nodes", 0)
        n_edges = getattr(self, "_last_stats_edges", 0)
        if hasattr(self, "stats_label") and self.stats_label:
            self.stats_label.configure(
                text=t(
                    "stats.summary",
                    default="Nodes: {nodes} | Verbindingen: {edges}",
                    nodes=n_nodes,
                    edges=n_edges,
                )
            )

    def _finish_render(self, ctx, nodes, edges, warnings):
        s = ctx.s
        self._last_render_warnings = warnings
        self._last_render_zoom = s

        if warnings:
            first_line, first_text = warnings[0]
            snippet = first_text if len(first_text) <= 40 else first_text[:37] + "..."
            self.status_label.configure(
                text=t(
                    "status.render_warning",
                    default="Zoom: {zoom}% | {count} regel(s) niet herkend, o.a. regel {line}: {snippet}",
                    zoom=int(s * 100),
                    count=len(warnings),
                    line=first_line,
                    snippet=snippet,
                ),
                text_color=theme.STATUS_WARNING,
            )
        else:
            self.status_label.configure(
                text=t(
                    "status.render_ok",
                    default="Zoom: {zoom}% | Gerenderd via gecachete router!",
                    zoom=int(s * 100),
                ),
                text_color=theme.STATUS_OK,
            )

        self.update_stats_label(len(nodes), len(edges))

        bbox = self.canvas.bbox("all")
        if bbox:
            bx1, by1, bx2, by2 = bbox
            padx = max((bx2 - bx1) * 0.15, 120)
            pady = max((by2 - by1) * 0.15, 120)
            self.canvas.configure(scrollregion=(bx1 - padx, by1 - pady, bx2 + padx, by2 + pady))
        else:
            self.canvas.configure(scrollregion=(-1000, -1000, 1000, 1000))

    def _node_colors(self, ctx, data):
        node_type = data["type"]
        colors = theme.NODE_COLORS.get(node_type, theme.NODE_COLORS["rect"])
        fill_col, stroke_col = colors["fill"], colors["stroke"]
        text_col = theme.TEXT_ON_NODE
        base_stroke_width = 2.0
        
        node_class = data.get("class")
        if self.use_classdef and node_class and node_class in ctx.class_defs:
            class_def = ctx.class_defs[node_class]
            fill_col = class_def.get("fill", fill_col)
            stroke_col = class_def.get("stroke", stroke_col)
            text_col = class_def.get("color", text_col)
            
            sw_str = class_def.get("stroke-width")
            if sw_str:
                match = _RE_CLASS_STROKE_WIDTH.search(sw_str)
                if match:
                    base_stroke_width = float(match.group(1))
                    
        node_scale = getattr(self, "node_scale", 1.0)
        node_line_width = max(0.5, base_stroke_width * ctx.s * node_scale)
        
        return fill_col, stroke_col, text_col, node_line_width

    def _on_node_right_click(self, node_id):
        if getattr(self, "layout_mode", "ortho") != "sim":
            self.prompt_add_node(target_node_id=node_id)
        return "break"

    def _bind_node_tag_clicks(self, tag_name, on_left, node_id_for_right_click=None):
        target_nid = node_id_for_right_click or tag_name
        self.canvas.tag_bind(tag_name, "<Button-1>", on_left)
        for button in ("<Button-3>", "<Button-2>"):
            self.canvas.tag_bind(
                tag_name, button,
                lambda evt=None, nid=target_nid: self._on_node_right_click(nid)
            )

    def _bind_clicks(self, item_ids, node_id, on_left):
        for item_id in item_ids:
            self.canvas.tag_bind(item_id, "<Button-1>", on_left)
            for button in ("<Button-3>", "<Button-2>"):
                self.canvas.tag_bind(
                    item_id, button,
                    lambda evt=None, nid=node_id: self._on_node_right_click(nid)
                )


class _EdgeGeometry:
    __slots__ = ("start_x", "start_y", "end_x", "end_y", "start_center", "end_center",
                 "from_rhombus", "to_rhombus")

    def __init__(self, start_x, start_y, end_x, end_y, start_center, end_center, from_rhombus, to_rhombus):
        self.start_x, self.start_y, self.end_x, self.end_y = start_x, start_y, end_x, end_y
        self.start_center, self.end_center = start_center, end_center
        self.from_rhombus, self.to_rhombus = from_rhombus, to_rhombus
