# ==============================================================================
# MAGMAFLOW - ORTHOGONAL ROUTING MODULE (%% ort)
# ==============================================================================
from collections import defaultdict
import math
from typing import NamedTuple

_EQ_TOL = 1e-6
_POINT_TOL = 0.01


def _eq(a, b):
    return abs(a - b) < _EQ_TOL


class _NodeSpatialIndex:
    __slots__ = ("node_rects", "items", "buckets", "cell_size", "second_row_top")

    def __init__(self, node_rects, cell_size=120.0):
        self.node_rects = node_rects or {}
        self.cell_size = cell_size
        self.items = []
        self.buckets = defaultdict(list)
        inv = 1.0 / cell_size
        for nid, rect in self.node_rects.items():
            nx1, ny1, nx2, ny2 = rect
            entry = (nid, nx1, ny1, nx2, ny2)
            self.items.append(entry)
            bx1 = int(math.floor(nx1 * inv))
            bx2 = int(math.floor(nx2 * inv))
            by1 = int(math.floor(ny1 * inv))
            by2 = int(math.floor(ny2 * inv))
            for bx in range(bx1, bx2 + 1):
                for by in range(by1, by2 + 1):
                    self.buckets[(bx, by)].append(entry)
        self.second_row_top = self._compute_second_row_top()

    def _compute_second_row_top(self):
        if not self.items:
            return None
        heights = [max(1.0, float(r[4] - r[2])) for r in self.items]
        heights.sort()
        row_tolerance = max(10.0, heights[len(heights) // 2] * 0.55)
        nodes = sorted(((float((r[2] + r[4]) / 2.0), float(r[2])) for r in self.items), key=lambda item: item[0])
        rows = []
        for center_y, top_y in nodes:
            if not rows or abs(center_y - rows[-1][0]) > row_tolerance:
                rows.append([center_y, [top_y], 1])
            else:
                row = rows[-1]
                row[0] = (row[0] * row[2] + center_y) / (row[2] + 1)
                row[1].append(top_y)
                row[2] += 1

        if len(rows) >= 2:
            return min(rows[1][1])
        return min(r[2] for r in self.items)

    def query_rect(self, lx1, ly1, lx2, ly2, margin):
        if not self.items:
            return ()
        inv = 1.0 / self.cell_size
        bx1 = int(math.floor((lx1 - margin) * inv))
        bx2 = int(math.floor((lx2 + margin) * inv))
        by1 = int(math.floor((ly1 - margin) * inv))
        by2 = int(math.floor((ly2 + margin) * inv))
        if bx1 == bx2 and by1 == by2:
            return self.buckets.get((bx1, by1), ())
        if (bx2 - bx1 + 1) * (by2 - by1 + 1) <= 16:
            seen = set()
            result = []
            buckets = self.buckets
            for bx in range(bx1, bx2 + 1):
                for by in range(by1, by2 + 1):
                    for entry in buckets.get((bx, by), ()):
                        nid = entry[0]
                        if nid not in seen:
                            seen.add(nid)
                            result.append(entry)
            return result
        return self.items

    def overlaps_any(self, lx1, ly1, lx2, ly2, padding=0.0):
        left, right = lx1 - padding, lx2 + padding
        top, bottom = ly1 - padding, ly2 + padding
        for _, rx1, ry1, rx2, ry2 in self.query_rect(left, top, right, bottom, 0.0):
            if left < rx2 and right > rx1 and top < ry2 and bottom > ry1:
                return True
        return False


class _RouteSpatialIndex:
    __slots__ = ("routes", "indexed_count", "horiz_buckets", "vert_buckets", "cell_size")

    def __init__(self, routes, cell_size=64.0):
        self.routes = routes
        self.indexed_count = 0
        self.horiz_buckets = defaultdict(list)
        self.vert_buckets = defaultdict(list)
        self.cell_size = cell_size
        if routes:
            self.sync()

    def sync(self):
        routes = self.routes
        n = len(routes)
        if n < self.indexed_count:
            self.horiz_buckets.clear()
            self.vert_buckets.clear()
            self.indexed_count = 0
        if self.indexed_count == n:
            return
        inv = 1.0 / self.cell_size
        hb = self.horiz_buckets
        vb = self.vert_buckets
        for i in range(self.indexed_count, n):
            ex1, ey1, ex2, ey2 = routes[i]
            if abs(ey1 - ey2) < _EQ_TOL:
                elx1, elx2 = (ex1, ex2) if ex1 <= ex2 else (ex2, ex1)
                hb[int(math.floor(ey1 * inv))].append((i, ey1, elx1, elx2, ex1, ey1, ex2, ey2))
            elif abs(ex1 - ex2) < _EQ_TOL:
                ely1, ely2 = (ey1, ey2) if ey1 <= ey2 else (ey2, ey1)
                vb[int(math.floor(ex1 * inv))].append((i, ex1, ely1, ely2, ex1, ey1, ex2, ey2))
        self.indexed_count = n

    def has_parallel_overlap(self, is_horizontal, coord, span_a, span_b, gap):
        self.sync()
        low, high = (span_a, span_b) if span_a <= span_b else (span_b, span_a)
        if high - low <= _POINT_TOL:
            return False
        inv = 1.0 / self.cell_size
        b_min = int(math.floor((coord - gap) * inv))
        b_max = int(math.floor((coord + gap) * inv))
        if is_horizontal:
            hb = self.horiz_buckets
            for b in range(b_min, b_max + 1):
                for _, ey1, elx1, elx2, *_ in hb.get(b, ()):
                    if abs(coord - ey1) < gap and not (high < elx1 - 1.0 or low > elx2 + 1.0):
                        return True
        else:
            vb = self.vert_buckets
            for b in range(b_min, b_max + 1):
                for _, ex1, ely1, ely2, *_ in vb.get(b, ()):
                    if abs(coord - ex1) < gap and not (high < ely1 - 1.0 or low > ely2 + 1.0):
                        return True
        return False

    def has_parallel_conflict(self, is_horizontal, coord, low, high, gap,
                              is_start, is_end, start_anchor, end_anchor,
                              max_start_share, max_end_share):
        self.sync()
        inv = 1.0 / self.cell_size
        b_min = int(math.floor((coord - gap) * inv))
        b_max = int(math.floor((coord + gap) * inv))
        if is_horizontal:
            hb = self.horiz_buckets
            for b in range(b_min, b_max + 1):
                for _, ey1, elx1, elx2, *_ in hb.get(b, ()):
                    if abs(coord - ey1) < gap and not (high < elx1 - 1.0 or low > elx2 + 1.0):
                        overlap_len = min(high, elx2) - max(low, elx1)
                        if overlap_len < 0.0:
                            overlap_len = 0.0
                        if is_start and abs(ey1 - start_anchor) < 1.0 and overlap_len <= max_start_share:
                            continue
                        if is_end and abs(ey1 - end_anchor) < 1.0 and overlap_len <= max_end_share:
                            continue
                        return True
        else:
            vb = self.vert_buckets
            for b in range(b_min, b_max + 1):
                for _, ex1, ely1, ely2, *_ in vb.get(b, ()):
                    if abs(coord - ex1) < gap and not (high < ely1 - 1.0 or low > ely2 + 1.0):
                        overlap_len = min(high, ely2) - max(low, ely1)
                        if overlap_len < 0.0:
                            overlap_len = 0.0
                        if is_start and abs(ex1 - start_anchor) < 1.0 and overlap_len <= max_start_share:
                            continue
                        if is_end and abs(ex1 - end_anchor) < 1.0 and overlap_len <= max_end_share:
                            continue
                        return True
        return False

    def count_crossings(self, is_horiz, x1, y1, lx1, ly1, lx2, ly2):
        self.sync()
        inv = 1.0 / self.cell_size
        crossings = 0
        if is_horiz:
            b_min = int(math.floor(lx1 * inv))
            b_max = int(math.floor(lx2 * inv))
            vb = self.vert_buckets
            for b in range(b_min, b_max + 1):
                for _, ex1, ely1, ely2, *_ in vb.get(b, ()):
                    if lx1 < ex1 < lx2 and ely1 < y1 < ely2:
                        crossings += 1
        else:
            b_min = int(math.floor(ly1 * inv))
            b_max = int(math.floor(ly2 * inv))
            hb = self.horiz_buckets
            for b in range(b_min, b_max + 1):
                for _, ey1, elx1, elx2, *_ in hb.get(b, ()):
                    if elx1 < x1 < elx2 and ly1 < ey1 < ly2:
                        crossings += 1
        return crossings

    def find_crossings(self, is_horiz, x1, y1, x2, y2, end_margin, max_route_idx=None):
        self.sync()
        inv = 1.0 / self.cell_size
        hits = []
        if is_horiz:
            lo_x, hi_x = (x1, x2) if x1 <= x2 else (x2, x1)
            q_lo, q_hi = lo_x + end_margin, hi_x - end_margin
            if q_lo > q_hi:
                return hits
            b_min = int(math.floor(q_lo * inv))
            b_max = int(math.floor(q_hi * inv))
            vb = self.vert_buckets
            for b in range(b_min, b_max + 1):
                for idx, ex1, ely1, ely2, rx1, ry1, rx2, ry2 in vb.get(b, ()):
                    if max_route_idx is not None and idx >= max_route_idx:
                        continue
                    if abs(x1 - rx1) < 0.1 and abs(y1 - ry1) < 0.1 and abs(x2 - rx2) < 0.1 and abs(y2 - ry2) < 0.1:
                        continue
                    if q_lo <= ex1 <= q_hi and ely1 + end_margin <= y1 <= ely2 - end_margin:
                        hits.append((ex1, y1))
        else:
            lo_y, hi_y = (y1, y2) if y1 <= y2 else (y2, y1)
            q_lo, q_hi = lo_y + end_margin, hi_y - end_margin
            if q_lo > q_hi:
                return hits
            b_min = int(math.floor(q_lo * inv))
            b_max = int(math.floor(q_hi * inv))
            hb = self.horiz_buckets
            for b in range(b_min, b_max + 1):
                for idx, ey1, elx1, elx2, rx1, ry1, rx2, ry2 in hb.get(b, ()):
                    if max_route_idx is not None and idx >= max_route_idx:
                        continue
                    if abs(x1 - rx1) < 0.1 and abs(y1 - ry1) < 0.1 and abs(x2 - rx2) < 0.1 and abs(y2 - ry2) < 0.1:
                        continue
                    if q_lo <= ey1 <= q_hi and elx1 + end_margin <= x1 <= elx2 - end_margin:
                        hits.append((x1, ey1))
        return hits


def _clean_route(points):
    clean = []
    for x, y in points:
        point = (float(x), float(y))
        if not clean or abs(point[0] - clean[-1][0]) > _POINT_TOL or abs(point[1] - clean[-1][1]) > _POINT_TOL:
            clean.append(point)
    return clean


def _flatten(points):
    flat = []
    for x, y in points:
        flat.extend([x, y])
    return flat


def rounded_polyline_points(points, corner_radius=0):
    simplified = []
    for point in _clean_route(points):
        simplified.append(point)
        while len(simplified) >= 3:
            a, b, c = simplified[-3], simplified[-2], simplified[-1]
            ab = (b[0] - a[0], b[1] - a[1])
            bc = (c[0] - b[0], c[1] - b[1])
            cross = ab[0] * bc[1] - ab[1] * bc[0]
            dot = ab[0] * bc[0] + ab[1] * bc[1]
            if abs(cross) < _POINT_TOL and dot >= 0:
                simplified.pop(-2)
            else:
                break

    if corner_radius <= 0 or len(simplified) < 3:
        return _flatten(simplified), False

    rounded = [simplified[0]]
    has_corner = False
    for index in range(1, len(simplified) - 1):
        previous_point, corner, next_point = simplified[index - 1], simplified[index], simplified[index + 1]
        dx_in, dy_in = corner[0] - previous_point[0], corner[1] - previous_point[1]
        dx_out, dy_out = next_point[0] - corner[0], next_point[1] - corner[1]
        len_in, len_out = math.hypot(dx_in, dy_in), math.hypot(dx_out, dy_out)
        cross = dx_in * dy_out - dy_in * dx_out

        if len_in <= 0 or len_out <= 0 or abs(cross) < _POINT_TOL:
            rounded.append(corner)
            continue

        radius = min(float(corner_radius), len_in / 3.0, len_out / 3.0)
        if radius <= 2:
            rounded.append(corner)
            continue

        entry = (corner[0] - (dx_in / len_in) * radius, corner[1] - (dy_in / len_in) * radius)
        exit_point = (corner[0] + (dx_out / len_out) * radius, corner[1] + (dy_out / len_out) * radius)
        rounded.extend([entry, corner, exit_point])
        has_corner = True

    rounded.append(simplified[-1])
    return _flatten(rounded), has_corner


def route_label_position(points, preferred_axis=None):
    if not points:
        return 0.0, 0.0

    first = points[0]
    if isinstance(first, (tuple, list)) and len(first) >= 2:
        route = _clean_route(points)
    else:
        coords = list(points)
        route = _clean_route(list(zip(coords[0::2], coords[1::2])))

    if not route:
        return 0.0, 0.0
    if len(route) == 1:
        return route[0]

    segments = []
    for a, b in zip(route, route[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length <= _POINT_TOL:
            continue
        if abs(dx) <= _POINT_TOL:
            axis = "vertical"
        elif abs(dy) <= _POINT_TOL:
            axis = "horizontal"
        else:
            axis = "diagonal"
        segments.append((axis, length, ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)))

    if not segments:
        return route[0]

    matching = [item for item in segments if item[0] == preferred_axis] if preferred_axis else []
    return max(matching or segments, key=lambda item: item[1])[2]


def _rhombus_port_unit(point_x, point_y, center_x, center_y):
    dx = float(point_x) - float(center_x)
    dy = float(point_y) - float(center_y)
    if abs(dx) >= abs(dy):
        return (1.0 if dx >= 0 else -1.0), 0.0
    return 0.0, (1.0 if dy >= 0 else -1.0)


def _has_parallel_overlap(existing_routes, is_horizontal, coord, span_a, span_b, gap, route_index=None):
    if not existing_routes:
        return False
    if route_index is None:
        route_index = _RouteSpatialIndex(existing_routes)
    return route_index.has_parallel_overlap(is_horizontal, coord, span_a, span_b, gap)


def _find_free_channel_coord(base_coord, min_bound, max_bound, span_a, span_b,
                             is_horizontal, existing_routes, s=1.0, route_index=None,
                             sign_order=(1, -1), sign_first=False):
    if not existing_routes:
        return base_coord
    gap = max(int(10 * s), 8)
    low_limit = min(min_bound, max_bound)
    high_limit = max(min_bound, max_bound)
    if route_index is None:
        route_index = _RouteSpatialIndex(existing_routes)

    if not route_index.has_parallel_overlap(is_horizontal, base_coord, span_a, span_b, gap):
        return base_coord

    pairs = (
        ((sign, step) for sign in sign_order for step in range(1, 25))
        if sign_first
        else ((sign, step) for step in range(1, 25) for sign in sign_order)
    )
    for sign, step in pairs:
        candidate = base_coord + sign * step * gap
        if low_limit <= candidate <= high_limit:
            if not route_index.has_parallel_overlap(is_horizontal, candidate, span_a, span_b, gap):
                return candidate
    return base_coord


def _record_route_segments(route, existing_routes):
    if existing_routes is None or not route:
        return
    for i in range(len(route) - 1):
        (x1, y1), (x2, y2) = route[i], route[i + 1]
        if abs(x2 - x1) > _POINT_TOL or abs(y2 - y1) > _POINT_TOL:
            existing_routes.append((float(x1), float(y1), float(x2), float(y2)))


def _finish_route(points, existing_routes=None):
    route = _clean_route(points)
    _record_route_segments(route, existing_routes)
    return route, (route[-2] if len(route) >= 2 else route[0])


def build_rhombus_incoming_route(start_x, start_y, end_x, end_y, start_center=None, end_center=None,
                                 start_unit=None, existing_routes=None, s=1.0, route_index=None):
    start = (float(start_x), float(start_y))
    end = (float(end_x), float(end_y))

    if end_center is not None:
        end_ux, end_uy = _rhombus_port_unit(end[0], end[1], end_center[0], end_center[1])
    else:
        end_ux, end_uy = 0.0, -1.0

    if start_center is not None:
        start_ux, _ = _rhombus_port_unit(start[0], start[1], start_center[0], start_center[1])
    elif start_unit is not None:
        start_ux = start_unit[0]
    else:
        elbow = (end[0], start[1]) if abs(end_uy) > 0.5 else (start[0], end[1])
        return _finish_route([start, elbow, end] if elbow else [start, end], existing_routes)

    start_is_horizontal = abs(start_ux) > 0.5
    end_is_horizontal = abs(end_ux) > 0.5
    pad = max(12.0 * s, 10.0)
    top_stub = max(18.0 * s, 14.0)

    if end_uy < -0.5:
        approach_y = end[1] - top_stub
        if start_is_horizontal:
            if start[1] <= approach_y:
                return _finish_route([start, (end[0], start[1]), end], existing_routes)
            exit_dir = 1.0 if start_ux >= 0 else -1.0
            stub_x = start[0] + exit_dir * top_stub
            approach_y = _find_free_channel_coord(
                approach_y, approach_y - 60.0 * s, approach_y, stub_x, end[0], True,
                existing_routes, s, route_index=route_index
            )
            return _finish_route(
                [start, (stub_x, start[1]), (stub_x, approach_y), (end[0], approach_y), end],
                existing_routes,
            )

        if abs(start[0] - end[0]) < _POINT_TOL and start[1] < end[1]:
            return _finish_route([start, end], existing_routes)

        if start[1] <= approach_y:
            base_y = (start[1] + end[1]) / 2.0
            lo_y = start[1] + pad
            hi_y = end[1] - pad
            mid_y = (
                _find_free_channel_coord(base_y, lo_y, hi_y, start[0], end[0], True, existing_routes, s, route_index=route_index)
                if hi_y > lo_y else base_y
            )
            return _finish_route([start, (start[0], mid_y), (end[0], mid_y), end], existing_routes)

        start_uy = 0.0
        if start_center is not None:
            _, start_uy = _rhombus_port_unit(start[0], start[1], start_center[0], start_center[1])
        elif start_unit is not None:
            start_uy = start_unit[1]
        exit_y = start[1] + (top_stub if start_uy >= 0 else -top_stub)
        mid_x = (start[0] + end[0]) / 2.0
        if abs(end[0] - start[0]) < top_stub * 2.0:
            side_sign = -1.0 if start[0] <= end[0] else 1.0
            mid_x = end[0] + side_sign * max(top_stub * 2.0, 28.0 * s)
        approach_y = _find_free_channel_coord(
            approach_y, approach_y - 60.0 * s, approach_y, mid_x, end[0], True,
            existing_routes, s, route_index=route_index
        )
        return _finish_route(
            [start, (start[0], exit_y), (mid_x, exit_y), (mid_x, approach_y), (end[0], approach_y), end],
            existing_routes,
        )

    if start_is_horizontal != end_is_horizontal:
        elbow = (end[0], start[1]) if start_is_horizontal else (start[0], end[1])
        return _finish_route([start, elbow, end], existing_routes)

    if start_is_horizontal and abs(start[1] - end[1]) < _POINT_TOL:
        return _finish_route([start, end], existing_routes)
    if not start_is_horizontal and abs(start[0] - end[0]) < _POINT_TOL:
        return _finish_route([start, end], existing_routes)
    if start_is_horizontal:
        base_x = (start[0] + end[0]) / 2.0
        lo_x = min(start[0], end[0]) + pad
        hi_x = max(start[0], end[0]) - pad
        mid_x = _find_free_channel_coord(base_x, lo_x, hi_x, start[1], end[1], False, existing_routes, s, route_index=route_index) if hi_x > lo_x else base_x
        return _finish_route([start, (mid_x, start[1]), (mid_x, end[1]), end], existing_routes)

    base_y = (start[1] + end[1]) / 2.0
    lo_y = min(start[1], end[1]) + pad
    hi_y = max(start[1], end[1]) - pad
    mid_y = _find_free_channel_coord(base_y, lo_y, hi_y, start[0], end[0], True, existing_routes, s, route_index=route_index) if hi_y > lo_y else base_y
    return _finish_route([start, (start[0], mid_y), (end[0], mid_y), end], existing_routes)


def _is_path_free_simple(points, node_rects, start, end, node_index=None):
    if not node_rects:
        return True

    if node_index is None:
        node_index = _NodeSpatialIndex(node_rects)

    src_nid = None
    dst_nid = None
    for nid, nx1, ny1, nx2, ny2 in node_index.query_rect(start[0], start[1], start[0], start[1], 5.0):
        if nx1 - 5 <= start[0] <= nx2 + 5 and ny1 - 5 <= start[1] <= ny2 + 5:
            src_nid = nid
            break
    for nid, nx1, ny1, nx2, ny2 in node_index.query_rect(end[0], end[1], end[0], end[1], 5.0):
        if nx1 - 5 <= end[0] <= nx2 + 5 and ny1 - 5 <= end[1] <= ny2 + 5:
            dst_nid = nid
            break

    margin = 2.0
    for i in range(len(points) - 1):
        x1, y1 = points[i]
        x2, y2 = points[i + 1]
        lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
        ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)

        for nid, nx1, ny1, nx2, ny2 in node_index.query_rect(lx1, ly1, lx2, ly2, margin):
            if nid == src_nid or nid == dst_nid:
                continue
            if not (lx2 < nx1 - margin or lx1 > nx2 + margin or ly2 < ny1 - margin or ly1 > ny2 + margin):
                return False
    return True


def build_rhombus_outgoing_route(start_x, start_y, end_x, end_y, center_x, center_y,
                                 end_unit=None, node_rects=None, existing_routes=None, s=1.0,
                                 node_index=None, route_index=None):
    start = (float(start_x), float(start_y))
    end = (float(end_x), float(end_y))
    ux, _ = _rhombus_port_unit(start[0], start[1], center_x, center_y)
    start_is_horizontal = abs(ux) > 0.5

    if end_unit is not None:
        end_is_horizontal = abs(end_unit[0]) > 0.5
    else:
        end_is_horizontal = not start_is_horizontal

    if node_rects and node_index is None:
        node_index = _NodeSpatialIndex(node_rects)
    if existing_routes and route_index is None:
        route_index = _RouteSpatialIndex(existing_routes)

    min_stub = 15.0 * s
    gap = max(int(10 * s), 8)
    pad = max(14.0 * s, 12.0)

    def _select_candidate(candidates, check_horiz):
        for path in candidates:
            nodes_ok = (not node_rects) or _is_path_free_simple(path, node_rects, start, end, node_index=node_index)
            if not nodes_ok:
                continue
            if existing_routes:
                has_overlap = False
                for p1, p2 in zip(path, path[1:]):
                    if check_horiz:
                        is_seg = abs(p1[1] - p2[1]) < _POINT_TOL and abs(p1[0] - p2[0]) > _POINT_TOL
                        if is_seg and route_index.has_parallel_overlap(True, p1[1], p1[0], p2[0], gap):
                            has_overlap = True
                            break
                    else:
                        is_seg = abs(p1[0] - p2[0]) < _POINT_TOL and abs(p1[1] - p2[1]) > _POINT_TOL
                        if is_seg and route_index.has_parallel_overlap(False, p1[0], p1[1], p2[1], gap):
                            has_overlap = True
                            break
                if has_overlap:
                    continue
            return _finish_route(path, existing_routes)

        if node_rects:
            for path in candidates:
                if _is_path_free_simple(path, node_rects, start, end, node_index=node_index):
                    return _finish_route(path, existing_routes)

        return _finish_route(candidates[0], existing_routes)

    if start_is_horizontal and not end_is_horizontal:
        # TD / BT zij-splitsing: vertrek links/rechts, aankomst boven/onder
        out_dir = 1.0 if start[0] >= center_x else -1.0
        stub_pt = (start[0] + out_dir * min_stub, start[1])
        dx_exit = (end[0] - start[0]) * out_dir

        base_y = (start[1] + end[1]) / 2.0
        lo_y = min(start[1], end[1]) + pad
        hi_y = max(start[1], end[1]) - pad
        mid_y = _find_free_channel_coord(base_y, lo_y, hi_y, stub_pt[0], end[0], True, existing_routes, s, route_index=route_index) if hi_y > lo_y else base_y

        cand_safe = [start, stub_pt, (stub_pt[0], mid_y), (end[0], mid_y), end]
        candidates = [[start, (end[0], start[1]), end], cand_safe] if dx_exit >= min_stub else [cand_safe]
        return _select_candidate(candidates, check_horiz=True)

    elif not start_is_horizontal and end_is_horizontal:
        # LR / RL zij-splitsing: vertrek boven/onder, aankomst links/rechts
        out_dir = 1.0 if start[1] >= center_y else -1.0
        stub_pt = (start[0], start[1] + out_dir * min_stub)
        dy_exit = (end[1] - start[1]) * out_dir

        base_x = (start[0] + end[0]) / 2.0
        lo_x = min(start[0], end[0]) + pad
        hi_x = max(start[0], end[0]) - pad
        mid_x = _find_free_channel_coord(base_x, lo_x, hi_x, stub_pt[1], end[1], False, existing_routes, s, route_index=route_index) if hi_x > lo_x else base_x

        cand_safe = [start, stub_pt, (mid_x, stub_pt[1]), (mid_x, end[1]), end]
        candidates = [[start, (start[0], end[1]), end], cand_safe] if dy_exit >= min_stub else [cand_safe]
        return _select_candidate(candidates, check_horiz=False)

    elif not start_is_horizontal and not end_is_horizontal:
        # TD / BT middelste tak (3+ uitgangen): vertrek onder/boven, aankomst boven/onder
        out_dir = 1.0 if start[1] >= center_y else -1.0
        stub_pt = (start[0], start[1] + out_dir * min_stub)
        base_y = start[1] + (min_stub if end[1] > start[1] else -min_stub)
        lo_y = min(start[1], end[1]) + pad
        hi_y = max(start[1], end[1]) - pad
        stub_y = _find_free_channel_coord(base_y, lo_y, hi_y, start[0], end[0], True, existing_routes, s, route_index=route_index) if hi_y > lo_y else base_y

        cand_direct = [start, (start[0], stub_y), (end[0], stub_y), end]
        base_mid = (start[1] + end[1]) / 2.0
        mid_y = _find_free_channel_coord(base_mid, lo_y, hi_y, stub_pt[0], end[0], True, existing_routes, s, route_index=route_index) if hi_y > lo_y else base_mid
        cand_safe = [start, stub_pt, (stub_pt[0], mid_y), (end[0], mid_y), end]
        return _select_candidate([cand_direct, cand_safe], check_horiz=True)

    else:
        # LR / RL middelste tak (3+ uitgangen): vertrek rechts/links, aankomst links/rechts
        out_dir = 1.0 if start[0] >= center_x else -1.0
        stub_pt = (start[0] + out_dir * min_stub, start[1])
        base_x = start[0] + (min_stub if end[0] > start[0] else -min_stub)
        lo_x = min(start[0], end[0]) + pad
        hi_x = max(start[0], end[0]) - pad
        stub_x = _find_free_channel_coord(base_x, lo_x, hi_x, start[1], end[1], False, existing_routes, s, route_index=route_index) if hi_x > lo_x else base_x

        cand_direct = [start, (stub_x, start[1]), (stub_x, end[1]), end]
        base_mid = (start[0] + end[0]) / 2.0
        mid_x = _find_free_channel_coord(base_mid, lo_x, hi_x, stub_pt[1], end[1], False, existing_routes, s, route_index=route_index) if hi_x > lo_x else base_mid
        cand_safe = [start, stub_pt, (mid_x, stub_pt[1]), (mid_x, end[1]), end]
        return _select_candidate([cand_direct, cand_safe], check_horiz=False)


def determine_edge_endpoints(x1, y1, w1, h1, x2, y2, w2, h2,
                             is_horizontal=True, is_reversed=False,
                             is_from_rhombus=False, is_to_rhombus=False,
                             src_type="rect", dst_type="rect", s=1.0,
                             forced_start_side=None):
    src_ports = node_ports(src_type or "rect", x1, y1, w1, h1, s)
    dst_ports = node_ports(dst_type or "rect", x2, y2, w2, h2, s)

    if forced_start_side and forced_start_side in src_ports:
        start_side = forced_start_side
    elif is_horizontal:
        start_side = "left" if is_reversed else "right"
    else:
        start_side = "top" if is_reversed else "bottom"

    if is_horizontal:
        end_side = "right" if is_reversed else "left"
    else:
        end_side = "bottom" if is_reversed else "top"

    return (*src_ports[start_side], *dst_ports[end_side])


def node_ports(node_type, x, y, w, h, s=1.0):
    """Geeft {'top','bottom','left','right': (x, y)}: het midden van elke rand van het getekende blok."""
    x1, y1, x2, y2 = x - w / 2, y - h / 2, x + w / 2, y + h / 2
    ports = {"top": (x, y1), "bottom": (x, y2), "left": (x1, y), "right": (x2, y)}
    return ports


def determine_ort_endpoints(x1, y1, w1, h1, x2, y2, w2, h2, src_type="rect", dst_type="rect", s=1.0,
                            is_horizontal=True, is_reversed=False, is_free=False, forced_start_side=None):
    src_ports = node_ports(src_type or "rect", x1, y1, w1, h1, s)
    dst_ports = node_ports(dst_type or "rect", x2, y2, w2, h2, s)

    if is_free:
        dx = x2 - x1
        dy = y2 - y1
        if dst_type == "rhombus":
            src_side = ("right" if dx >= 0 else "left") if abs(dx) >= abs(dy) else ("bottom" if dy >= 0 else "top")
            entry_side = ("right" if is_reversed else "left") if is_horizontal else ("bottom" if is_reversed else "top")
            return (*src_ports[forced_start_side or src_side], *dst_ports[entry_side])
        if abs(dx) >= abs(dy):
            return (*src_ports["right" if dx >= 0 else "left"], *dst_ports["left" if dx >= 0 else "right"])
        return (*src_ports["bottom" if dy >= 0 else "top"], *dst_ports["top" if dy >= 0 else "bottom"])

    return determine_edge_endpoints(
        x1, y1, w1, h1, x2, y2, w2, h2,
        is_horizontal=is_horizontal,
        is_reversed=is_reversed,
        is_from_rhombus=(src_type == "rhombus"),
        is_to_rhombus=(dst_type == "rhombus"),
        src_type=src_type,
        dst_type=dst_type,
        s=s,
        forced_start_side=forced_start_side
    )


def flow_unit(is_horizontal, is_reversed):
    sign = -1.0 if is_reversed else 1.0
    return (sign, 0.0) if is_horizontal else (0.0, sign)


def orthogonal_corner(start_x, start_y, end_x, end_y, is_horizontal, is_reversed, s,
                      existing_routes=None, route_index=None):
    pad = max(12.0 * s, 10.0)
    # Verschuif parallelle kanalen bij voorkeur richting de bron zodat bredere
    # uitwaaierende takken om de binnenste takken heen lopen zonder ze te kruisen.
    preferred_signs = (1, -1) if is_reversed else (-1, 1)
    if is_horizontal:
        if not is_reversed:
            corner = end_x - int(35 * s)
            if corner < start_x:
                corner = (start_x + end_x) / 2
        else:
            corner = end_x + int(35 * s)
            if corner > start_x:
                corner = (start_x + end_x) / 2
        lo_x = min(start_x, end_x) + pad
        hi_x = max(start_x, end_x) - pad
        if existing_routes is not None and hi_x > lo_x:
            corner = _find_free_channel_coord(
                corner, lo_x, hi_x, start_y, end_y, False, existing_routes, s,
                route_index=route_index, sign_order=preferred_signs, sign_first=True
            )
            _record_route_segments([(start_x, start_y), (corner, start_y), (corner, end_y), (end_x, end_y)], existing_routes)
    else:
        if not is_reversed:
            corner = end_y - int(30 * s)
            if corner < start_y:
                corner = (start_y + end_y) / 2
        else:
            corner = end_y + int(30 * s)
            if corner > start_y:
                corner = (start_y + end_y) / 2
        lo_y = min(start_y, end_y) + pad
        hi_y = max(start_y, end_y) - pad
        if existing_routes is not None and hi_y > lo_y:
            corner = _find_free_channel_coord(
                corner, lo_y, hi_y, start_x, end_x, True, existing_routes, s,
                route_index=route_index, sign_order=preferred_signs, sign_first=True
            )
            _record_route_segments([(start_x, start_y), (start_x, corner), (end_x, corner), (end_x, end_y)], existing_routes)
    return corner


def _dedupe_flat(points):
    result = list(points[:2])
    for i in range(2, len(points), 2):
        if abs(points[i] - result[-2]) > _POINT_TOL or abs(points[i + 1] - result[-1]) > _POINT_TOL:
            result.extend(points[i:i + 2])
    return result


class OrthoLine(NamedTuple):
    points: list
    smooth: bool
    label_route: list
    arrow_dx: float
    arrow_dy: float


def build_ortho_line(start_x, start_y, end_x, end_y, corner, is_horizontal, is_reversed, radius):
    sign = -1 if is_reversed else 1
    if is_horizontal:
        label_route = [(start_x, start_y), (corner, start_y), (corner, end_y), (end_x, end_y)]
        if radius > 0:
            r = min(radius, abs(end_y - start_y) / 3, abs(end_x - start_x) / 3,
                    abs(corner - start_x), abs(end_x - corner))
            dy_val = 1 if end_y > start_y else -1
            points = [
                start_x, start_y,
                corner - sign * r, start_y,
                corner, start_y,
                corner, start_y + dy_val * r,
                corner, end_y - dy_val * r,
                corner, end_y,
                corner + sign * r, end_y,
                end_x, end_y,
            ]
            smooth = True
        else:
            points = [start_x, start_y, corner, start_y, corner, end_y, end_x, end_y]
            smooth = False
        points = _dedupe_flat(points)
        last_start_x = points[-4] if len(points) >= 4 else corner
        return OrthoLine(points, smooth, label_route, end_x - last_start_x, 0)

    label_route = [(start_x, start_y), (start_x, corner), (end_x, corner), (end_x, end_y)]
    if radius > 0:
        r = min(radius, abs(end_x - start_x) / 2, abs(end_y - start_y) / 3,
                abs(corner - start_y), abs(end_y - corner))
        dx_val = 1 if end_x > start_x else -1
        points = [
            start_x, start_y,
            start_x, corner - sign * r,
            start_x, corner,
            start_x + dx_val * r, corner,
            end_x - dx_val * r, corner,
            end_x, corner,
            end_x, corner + sign * r,
            end_x, end_y,
        ]
        smooth = True
    else:
        points = [start_x, start_y, start_x, corner, end_x, corner, end_x, end_y]
        smooth = False
    points = _dedupe_flat(points)
    last_start_y = points[-3] if len(points) >= 4 else corner
    return OrthoLine(points, smooth, label_route, 0, end_y - last_start_y)


def subgraph_port(box, role, is_hierarchical, is_horizontal, is_reversed):
    min_x, min_y, max_x, max_y = box
    mid_x, mid_y = (min_x + max_x) / 2, (min_y + max_y) / 2
    if is_hierarchical:
        if not is_horizontal:
            leaves_at_bottom = not is_reversed
            if role == "out":
                return mid_x, (max_y if leaves_at_bottom else min_y)
            return mid_x, (min_y if leaves_at_bottom else max_y)
        leaves_at_right = not is_reversed
        if role == "out":
            return (max_x if leaves_at_right else min_x), mid_y
        return (min_x if leaves_at_right else max_x), mid_y
    if not is_horizontal:
        return (max_x, mid_y) if role == "out" else (min_x, mid_y)
    return (mid_x, max_y) if role == "out" else (mid_x, min_y)


class _RouteContext:
    def __init__(self, start, end, node_rects, existing_routes, s, channel_offset,
                 corner_radius, node_width, start_ports=None, end_ports=None,
                 forced_end_side=None, is_loop=False, node_index=None, route_index=None):
        self.start_ports, self.end_ports = start_ports, end_ports
        self.forced_end_side = forced_end_side
        self.is_loop = bool(is_loop)
        self.start_x, self.start_y = start
        self.end_x, self.end_y = end
        self.node_rects = node_rects
        self.existing_routes = existing_routes
        self.node_index = node_index if node_index is not None else _NodeSpatialIndex(node_rects)
        self.route_index = route_index if route_index is not None else _RouteSpatialIndex(existing_routes)
        self.s = s
        self.channel_offset = channel_offset
        self.node_width = node_width
        self.corner_radius = max(0.0, float(corner_radius))

        radius = self.corner_radius
        self.corner_clearance = int(math.ceil((2.0 * radius) + (8 * s)))
        self.parallel_gap = max(int(8 * s), 6)
        self.min_gap = max(int(10 * s), int(abs(self.end_x - self.start_x) * 0.01), self.corner_clearance)
        self.margin = max(4, int(8 * s))
        self.offset_step = max(int(15 * s), int(math.ceil(radius * 1.0) + (5 * s)))

        self.bridge_radius = max(int(6 * s), int(8 * s))
        self.y_shift_unit = max(int(12 * s), int(math.ceil(radius + 5 * s)))

        self._locate_end_nodes()
        if self.node_index.items:
            self.graph_min_x = min(r[1] for r in self.node_index.items)
            self.graph_max_x = max(r[3] for r in self.node_index.items)
        else:
            self.graph_min_x = min(self.start_x, self.end_x)
            self.graph_max_x = max(self.start_x, self.end_x)
        self.second_row_top = (
            self.node_index.second_row_top
            if self.node_index.second_row_top is not None
            else min(self.start_y, self.end_y)
        )

        self.start_port_side = None
        if self.start_ports:
            best_port_dist = float("inf")
            for side_name, (px, py) in self.start_ports.items():
                if side_name in ("left", "right") and abs(self.start_x - px) <= 3.0 * s:
                    dist = abs(self.start_y - py)
                    if dist < best_port_dist:
                        best_port_dist = dist
                        self.start_port_side = side_name
                elif side_name in ("top", "bottom") and abs(self.start_y - py) <= 3.0 * s:
                    dist = abs(self.start_x - px)
                    if dist < best_port_dist:
                        best_port_dist = dist
                        self.start_port_side = side_name

        if self.start_port_side is None:
            if self.start_rect:
                rx1, ry1, rx2, ry2 = self.start_rect
                d_left = abs(self.start_x - rx1)
                d_right = abs(self.start_x - rx2)
                d_top = abs(self.start_y - ry1)
                d_bottom = abs(self.start_y - ry2)
                min_d = min(d_left, d_right, d_top, d_bottom)
                if min_d == d_left:
                    self.start_port_side = "left"
                elif min_d == d_right:
                    self.start_port_side = "right"
                elif min_d == d_top:
                    self.start_port_side = "top"
                else:
                    self.start_port_side = "bottom"
            else:
                self.start_port_side = "bottom"

        self.end_port_side = None
        if self.end_ports:
            best_end_dist = float("inf")
            for side_name, (px, py) in self.end_ports.items():
                if side_name in ("left", "right") and abs(self.end_x - px) <= 3.0 * s:
                    dist = abs(self.end_y - py)
                    if dist < best_end_dist:
                        best_end_dist = dist
                        self.end_port_side = side_name
                elif side_name in ("top", "bottom") and abs(self.end_y - py) <= 3.0 * s:
                    dist = abs(self.end_x - px)
                    if dist < best_end_dist:
                        best_end_dist = dist
                        self.end_port_side = side_name

        if self.end_port_side is None:
            if self.forced_end_side:
                self.end_port_side = self.forced_end_side
            elif self.end_rect:
                rx1, ry1, rx2, ry2 = self.end_rect
                d_left = abs(self.end_x - rx1)
                d_right = abs(self.end_x - rx2)
                d_top = abs(self.end_y - ry1)
                d_bottom = abs(self.end_y - ry2)
                min_d = min(d_left, d_right, d_top, d_bottom)
                if min_d == d_left:
                    self.end_port_side = "left"
                elif min_d == d_right:
                    self.end_port_side = "right"
                elif min_d == d_top:
                    self.end_port_side = "top"
                else:
                    self.end_port_side = "bottom"
            else:
                self.end_port_side = "left"

        self.max_stub = 0.25 * float(node_width) * s

        if self.start_port_side in ("top", "bottom") and self.start_rect:
            half_w = max(abs(self.start_x - self.start_rect[0]), abs(self.start_rect[2] - self.start_x))
            self.max_stub = max(self.max_stub, half_w + self.margin + int(10 * s))

        channel_pad = abs(int(self.channel_offset))
        calculated_exit = max(int(10 * s), int(math.ceil(1.5 * radius))) + channel_pad
        calculated_entrance = max(int(10 * s), int(math.ceil(1.5 * radius)), int((self.end_width * 0.15) + self.min_gap)) + channel_pad

        self.exit_offset = min(calculated_exit, self.max_stub) if channel_pad == 0 else calculated_exit
        self.entrance_offset = min(calculated_entrance, self.max_stub) if channel_pad == 0 else calculated_entrance
        self.dx_dir = -1 if self.end_x < self.start_x else 1
        self.top_anchor_y = min(self.end_y, self.end_rect[1]) if self.end_rect else self.end_y
        self.min_top_stub = max(int(24 * s), int(math.ceil(1.5 * radius)) + int(14 * s))

    def _locate_end_nodes(self):
        tol = 3.0
        self.start_node_id = self.end_node_id = None
        self.start_rect = self.end_rect = None
        for nid, nx1, ny1, nx2, ny2 in self.node_index.query_rect(self.start_x, self.start_y, self.start_x, self.start_y, tol):
            if nx1 - tol <= self.start_x <= nx2 + tol and ny1 - tol <= self.start_y <= ny2 + tol:
                self.start_node_id, self.start_rect = nid, (nx1, ny1, nx2, ny2)
                break
        for nid, nx1, ny1, nx2, ny2 in self.node_index.query_rect(self.end_x, self.end_y, self.end_x, self.end_y, tol):
            if nx1 - tol <= self.end_x <= nx2 + tol and ny1 - tol <= self.end_y <= ny2 + tol:
                self.end_node_id, self.end_rect = nid, (nx1, ny1, nx2, ny2)
                break

        def nearest(x, y):
            best_r = None
            best_d = float("inf")
            for _, nx1, ny1, nx2, ny2 in self.node_index.items:
                d = abs(((nx1 + nx2) / 2.0) - x) + abs(((ny1 + ny2) / 2.0) - y)
                if d < best_d:
                    best_d = d
                    best_r = (nx1, ny1, nx2, ny2)
            return best_r

        if not self.start_rect and self.node_index.items:
            self.start_rect = nearest(self.start_x, self.start_y)
        if not self.end_rect and self.node_index.items:
            self.end_rect = nearest(self.end_x, self.end_y)

        self.start_center_x = (self.start_rect[0] + self.start_rect[2]) / 2 if self.start_rect else self.start_x
        self.end_center_x = (self.end_rect[0] + self.end_rect[2]) / 2 if self.end_rect else self.end_x
        self.end_width = (self.end_rect[2] - self.end_rect[0]) if self.end_rect else self.node_width

    def _exits_away_from_source(self, x1, y1, x2, y2):
        if self.start_port_side == "right":
            return x2 >= x1 - _POINT_TOL
        if self.start_port_side == "left":
            return x2 <= x1 + _POINT_TOL
        if self.start_port_side == "bottom":
            return y2 >= y1 - _POINT_TOL
        if self.start_port_side == "top":
            return y2 <= y1 + _POINT_TOL
        return True

    def _node_hits(self, x1, y1, x2, y2, is_start, is_end):
        lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
        ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)
        hits = 0
        if is_start and not self._exits_away_from_source(x1, y1, x2, y2):
            hits += 1
        margin = self.margin
        start_id = self.start_node_id
        end_id = self.end_node_id
        for nid, nx1, ny1, nx2, ny2 in self.node_index.query_rect(lx1, ly1, lx2, ly2, margin):
            if is_start and nid == start_id:
                continue
            if is_end and nid == end_id:
                continue
            if not (lx2 < nx1 - margin or lx1 > nx2 + margin or ly2 < ny1 - margin or ly1 > ny2 + margin):
                hits += 1
        return hits

    def is_segment_free(self, x1, y1, x2, y2, is_start=False, is_end=False):
        if _eq(x1, x2) and _eq(y1, y2):
            return True
        if self._node_hits(x1, y1, x2, y2, is_start, is_end):
            return False
        if not self.existing_routes:
            return True
        horizontal = _eq(y1, y2)
        if not horizontal and not _eq(x1, x2):
            return True
        gap = self.parallel_gap
        max_start_share = max(self.exit_offset, int(12 * self.s)) + 2
        max_end_share = max(self.entrance_offset, self.min_top_stub, int(12 * self.s)) + 2
        if horizontal:
            lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
            return not self.route_index.has_parallel_conflict(
                True, y1, lx1, lx2, gap, is_start, is_end,
                self.start_y, self.end_y, max_start_share, max_end_share
            )
        ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)
        return not self.route_index.has_parallel_conflict(
            False, x1, ly1, ly2, gap, is_start, is_end,
            self.start_x, self.end_x, max_start_share, max_end_share
        )

    def count_collisions(self, points):
        collisions = 0
        last = len(points) - 2
        for i in range(len(points) - 1):
            (x1, y1), (x2, y2) = points[i], points[i + 1]
            if _eq(x1, x2) and _eq(y1, y2):
                continue
            collisions += self._node_hits(x1, y1, x2, y2, i == 0, i == last)
        return collisions

    def count_line_crossings(self, points):
        if not self.existing_routes:
            return 0
        crossings = 0
        ri = self.route_index
        for i in range(len(points) - 1):
            (x1, y1), (x2, y2) = points[i], points[i + 1]
            is_horiz = _eq(y1, y2)
            lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
            ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)
            crossings += ri.count_crossings(is_horiz, x1, y1, lx1, ly1, lx2, ly2)
        return crossings

    @staticmethod
    def is_self_intersecting(points):
        n_pts = len(points)
        if n_pts < 4:
            return False
        if n_pts == 4:
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
            if abs(y0 - y1) < _EQ_TOL and abs(y2 - y3) < _EQ_TOL and abs(y0 - y2) < _EQ_TOL:
                return not (max(x0, x1) < min(x2, x3) or min(x0, x1) > max(x2, x3))
            if abs(x0 - x1) < _EQ_TOL and abs(x2 - x3) < _EQ_TOL and abs(x0 - x2) < _EQ_TOL:
                return not (max(y0, y1) < min(y2, y3) or min(y0, y1) > max(y2, y3))
            return False
        segments = []
        for i in range(n_pts - 1):
            (x1, y1), (x2, y2) = points[i], points[i + 1]
            lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
            ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)
            segments.append((lx1, ly1, lx2, ly2, abs(y1 - y2) < _EQ_TOL))
        n_seg = len(segments)
        for i in range(n_seg):
            s1 = segments[i]
            for j in range(i + 2, n_seg):
                s2 = segments[j]
                if s1[4] and s2[4] and abs(s1[1] - s2[1]) < _EQ_TOL:
                    if not (s1[2] < s2[0] or s1[0] > s2[2]):
                        return True
                elif not s1[4] and not s2[4] and abs(s1[0] - s2[0]) < _EQ_TOL:
                    if not (s1[3] < s2[1] or s1[1] > s2[3]):
                        return True
        return False

    def check_path_free(self, points):
        if self.is_self_intersecting(points):
            return False
        last = len(points) - 2
        for i in range(len(points) - 1):
            (x1, y1), (x2, y2) = points[i], points[i + 1]
            if not _eq(x1, x2) and not _eq(y1, y2):
                return False
            if not self.is_segment_free(x1, y1, x2, y2, i == 0, i == last):
                return False
        return True

    def path_cost(self, points):
        if len(points) < 2:
            return 0
        bends = 0
        prev_is_horiz = _eq(points[1][1], points[0][1])
        for i in range(1, len(points) - 1):
            curr_is_horiz = _eq(points[i + 1][1], points[i][1])
            if curr_is_horiz != prev_is_horiz:
                bends += 1
                prev_is_horiz = curr_is_horiz
        length = sum(abs(points[i + 1][0] - points[i][0]) + abs(points[i + 1][1] - points[i][1])
                     for i in range(len(points) - 1))
        return (self.count_collisions(points) * 1_000_000) + (bends * 1_000)             + (self.count_line_crossings(points) * 250) + length

    def cheapest(self, candidates):
        return min(candidates, key=self.path_cost)


def _loop_route(ctx):
    s, radius = ctx.s, ctx.corner_radius
    min_offset = ctx.node_width * 0.05 * s
    max_offset = ctx.node_width * 0.5 * s
    desired = max((ctx.node_width * 0.2 * s) + abs(int(ctx.channel_offset)), (3.0 * radius) + (12 * s))
    limit = max(max_offset, (3.0 * radius) + (12 * s))
    loop_offset = max(min_offset, min(desired, limit))

    sr, er = ctx.start_rect, ctx.end_rect
    default_sp = {
        "left": (sr[0] if sr else ctx.start_x, ctx.start_y),
        "right": (sr[2] if sr else ctx.start_x, ctx.start_y),
    }
    default_ep = {
        "left": (er[0] if er else ctx.end_x, ctx.end_y),
        "right": (er[2] if er else ctx.end_x, ctx.end_y),
    }
    sp = {**default_sp, **(ctx.start_ports or {})}
    ep = {**default_ep, **(ctx.end_ports or {})}

    allowed_sides = [("right", 1), ("left", -1)]
    if ctx.start_ports and set(ctx.start_ports.keys()).issubset({"left", "right"}):
        allowed_sides = [(side, sign) for side, sign in allowed_sides if side in ctx.start_ports]

    def _clear_vertical_channel(base_x, sign, y_a, y_b):
        safe_x = base_x
        if ctx.existing_routes:
            gap = max(int(ctx.parallel_gap), 8)
            for step in range(25):
                cand_x = base_x + sign * step * gap
                if not ctx.route_index.has_parallel_overlap(False, cand_x, y_a, y_b, gap):
                    safe_x = cand_x
                    break
        return safe_x

    if ctx.forced_end_side == "top":
        top_y = ctx.top_anchor_y - ctx.min_top_stub
        candidates = []
        for clear_between in (False, True):
            for side, sign in allowed_sides:
                sx, sy = sp[side]
                safe_x = sx + sign * int(loop_offset)
                if er:
                    safe_x = max(safe_x, er[2] + int(loop_offset)) if sign > 0 else min(safe_x, er[0] - int(loop_offset))
                if clear_between:
                    low, high = min(sy, top_y) - ctx.margin, max(sy, top_y) + ctx.margin
                    for nid, nx1, ny1, nx2, ny2 in ctx.node_index.items:
                        if nid in (ctx.start_node_id, ctx.end_node_id) or ny2 < low or ny1 > high:
                            continue
                        safe_x = max(safe_x, nx2 + ctx.margin + 4) if sign > 0 else min(safe_x, nx1 - ctx.margin - 4)
                safe_x = _clear_vertical_channel(safe_x, sign, sy, top_y)
                path = _clean_route([(sx, sy), (safe_x, sy), (safe_x, top_y), (ctx.end_x, top_y), (ctx.end_x, ctx.end_y)])
                if ctx.check_path_free(path) and path not in candidates:
                    candidates.append(path)
        if not candidates:
            return None
        return min(candidates, key=lambda p: ctx.path_cost(p) * (0.95 if p[1][0] < ctx.start_x else 1.0))

    def around(side, sign, clear_between):
        (sx, sy), (ex, ey) = sp[side], ep[side]
        safe_x = sx + sign * int(loop_offset)
        safe_x = max(safe_x, ex + int(loop_offset)) if sign > 0 else min(safe_x, ex - int(loop_offset))
        if clear_between:
            low, high = min(sy, ey) - ctx.margin, max(sy, ey) + ctx.margin
            for nid, nx1, ny1, nx2, ny2 in ctx.node_index.items:
                if nid in (ctx.start_node_id, ctx.end_node_id) or ny2 < low or ny1 > high:
                    continue
                safe_x = max(safe_x, nx2 + ctx.margin + 4) if sign > 0 else min(safe_x, nx1 - ctx.margin - 4)
        safe_x = _clear_vertical_channel(safe_x, sign, sy, ey)
        return _clean_route([(sx, sy), (safe_x, sy), (safe_x, ey), (ex, ey)])

    candidates = []
    for clear_between in (False, True):
        for side, sign in allowed_sides:
            path = around(side, sign, clear_between)
            if ctx.check_path_free(path) and path not in candidates:
                candidates.append(path)
    if not candidates:
        return None

    def loop_cost(path):
        cost = ctx.path_cost(path)
        goes_right = path[1][0] > ctx.start_x
        goes_left = path[1][0] < ctx.start_x
        if ctx.start_center_x > ctx.end_center_x + 5.0:
            return cost * 0.95 if goes_right else cost
        return cost * 0.95 if goes_left else cost

    return min(candidates, key=loop_cost)


def _top_corridor_y(ctx, min_gap_factor):
    return ctx.second_row_top


def _flow_candidates_horizontal(ctx):
    s, radius = ctx.s, ctx.corner_radius
    start = (ctx.start_x, ctx.start_y)
    end_y, target_x = ctx.end_y, ctx.end_x
    candidates = []
    seen = set()

    def _try_add(path):
        key = tuple(path)
        if key not in seen:
            seen.add(key)
            if ctx.check_path_free(path):
                candidates.append(path)

    if ctx.start_port_side == "right":
        exit_sign = 1
    elif ctx.start_port_side == "left":
        exit_sign = -1
    else:
        exit_sign = ctx.dx_dir

    if ctx.end_port_side == "right":
        enter_sign = 1
    elif ctx.end_port_side == "left":
        enter_sign = -1
    else:
        enter_sign = -ctx.dx_dir

    if (ctx.forced_end_side != "top" and _eq(ctx.start_y, end_y)
            and ((exit_sign > 0 and target_x > ctx.start_x and enter_sign < 0)
                 or (exit_sign < 0 and target_x < ctx.start_x and enter_sign > 0))):
        _try_add([start, (target_x, end_y)])

    options = [(ctx.exit_offset, ctx.entrance_offset)] + [
        (max(int(6 * s), int(ctx.exit_offset * factor)), max(int(6 * s), int(ctx.entrance_offset * factor)))
        for factor in (0.7, 0.5, 0.35)]

    found_steps = 0
    for step in range(20):
        step_options = options if step == 0 else (options[0],)
        for exit_offset, entrance in step_options:
            actual_exit = min(exit_offset, ctx.max_stub) if step == 0 else (exit_offset + step * ctx.min_gap)
            out_x = ctx.start_x + exit_sign * actual_exit
            base_shift = abs(int(ctx.channel_offset)) + (step * ctx.offset_step)

            if ctx.forced_end_side == "top" or ctx.end_port_side == "top":
                if end_y <= ctx.start_y:
                    top_entrance = max(int(10 * s), ctx.min_top_stub - step * int(4 * s))
                else:
                    top_entrance = min(entrance, ctx.min_top_stub) if step == 0 else (max(entrance, ctx.min_top_stub) + (step - 1) * ctx.min_gap)
                in_y = ctx.top_anchor_y - top_entrance
                if ctx.start_y <= in_y and ((exit_sign > 0 and target_x > out_x) or (exit_sign < 0 and target_x < out_x)):
                    _try_add(_clean_route([start, (target_x, ctx.start_y), (target_x, end_y)]))

                _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, in_y), (target_x, in_y), (target_x, end_y)]))

                if end_y > ctx.start_y + ctx.min_gap * 2:
                    anchor_y = ctx.start_rect[3] if ctx.start_rect else ctx.start_y
                    mid_y = anchor_y + max(int(12 * s), int(radius)) + base_shift
                    if mid_y < in_y:
                        _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, mid_y), (target_x, mid_y), (target_x, end_y)]))

                route_y = min(ctx.start_y, in_y, ctx.second_row_top) - max(int(35 * s), int(radius * 1.5)) - base_shift
                _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, route_y), (target_x, route_y), (target_x, end_y)]))
                if len(candidates) >= 4:
                    break
                continue

            in_x = ctx.end_x + enter_sign * (entrance + step * ctx.min_gap)

            if (exit_sign > 0 and in_x >= out_x) or (exit_sign < 0 and in_x <= out_x):
                _try_add(_clean_route([start, (in_x, ctx.start_y), (in_x, end_y), (target_x, end_y)]))

            _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, end_y), (in_x, end_y), (target_x, end_y)]))

            if abs(end_y - ctx.start_y) > ctx.min_gap * 2:
                y_dir = 1 if end_y > ctx.start_y else -1
                anchor_y = ctx.start_y
                if ctx.start_rect:
                    anchor_y = ctx.start_rect[3] if y_dir > 0 else ctx.start_rect[1]
                mid_y = anchor_y + y_dir * (max(int(12 * s), int(radius)) + base_shift)
                if (y_dir > 0 and mid_y < end_y - ctx.min_gap) or (y_dir < 0 and mid_y > end_y + ctx.min_gap):
                    _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, mid_y), (in_x, mid_y), (in_x, end_y), (target_x, end_y)]))

            forced_corridor_y = _top_corridor_y(ctx, 2.5)
            raw_y = min(ctx.start_y, end_y) - max(int(35 * s), int(radius * 1.5)) - base_shift
            if raw_y > forced_corridor_y:
                raw_y = forced_corridor_y - base_shift
            min_allowed_y = min(ctx.start_y, end_y) - max(int(80 * s), int(radius * 3.5))
            max_allowed_y = max(ctx.start_y, end_y) + max(int(80 * s), int(radius * 3.5))
            route_y = max(ctx.second_row_top, min(max_allowed_y, max(min_allowed_y, raw_y)))

            _try_add(_clean_route([start, (out_x, ctx.start_y), (out_x, route_y), (in_x, route_y), (in_x, end_y), (target_x, end_y)]))

            if len(candidates) >= 4:
                break

        if candidates:
            found_steps += 1
            if found_steps >= 2 or len(candidates) >= 4:
                break
    return candidates


def _flow_candidates_vertical(ctx):
    s, radius = ctx.s, ctx.corner_radius
    start = (ctx.start_x, ctx.start_y)
    end_y, target_x = ctx.end_y, ctx.end_x
    candidates = []
    seen = set()

    def _try_add(path):
        key = tuple(path)
        if key not in seen:
            seen.add(key)
            if ctx.check_path_free(path):
                candidates.append(path)

    if not ctx.is_loop and end_y < ctx.start_y:
        if _eq(ctx.start_x, target_x) and ctx.start_port_side == "top" and ctx.end_port_side == "bottom":
            _try_add(_clean_route([start, (target_x, end_y)]))

        if ctx.start_port_side in ("top", "bottom") and ctx.end_port_side in ("left", "right"):
            _try_add(_clean_route([start, (ctx.start_x, end_y), (target_x, end_y)]))

        if ctx.start_port_side in ("left", "right") and ctx.end_port_side == "bottom":
            _try_add(_clean_route([start, (target_x, ctx.start_y), (target_x, end_y)]))

        mid_base_y = (ctx.start_y + end_y) / 2.0
        for step in range(8):
            for sign in (0, 1, -1):
                if step == 0 and sign != 0:
                    continue
                if step > 0 and sign == 0:
                    continue
                mid_y = mid_base_y + sign * step * ctx.y_shift_unit
                if end_y + ctx.margin <= mid_y <= ctx.start_y - ctx.margin:
                    if ctx.start_port_side == "top" and ctx.end_port_side == "bottom":
                        _try_add(_clean_route([start, (ctx.start_x, mid_y), (target_x, mid_y), (target_x, end_y)]))
                    elif ctx.start_port_side in ("left", "right") and ctx.end_port_side in ("left", "right"):
                        mid_x = (ctx.start_x + target_x) / 2.0 + sign * step * ctx.offset_step
                        _try_add(_clean_route([start, (mid_x, ctx.start_y), (mid_x, end_y), (target_x, end_y)]))
            if len(candidates) >= 3:
                break

    found_steps = 1 if candidates else 0
    for step in range(20):
        actual_exit = min(ctx.exit_offset, ctx.max_stub) if step == 0 else (ctx.exit_offset + step * ctx.min_gap)

        if ctx.start_port_side == "left":
            stub_pt = (ctx.start_x - actual_exit, ctx.start_y)
            trunk_x = stub_pt[0]
        elif ctx.start_port_side == "right":
            stub_pt = (ctx.start_x + actual_exit, ctx.start_y)
            trunk_x = stub_pt[0]
        elif ctx.start_port_side == "top":
            stub_pt = (ctx.start_x, ctx.start_y - actual_exit)
            trunk_x = ctx.start_x
        else:
            stub_pt = (ctx.start_x, ctx.start_y + actual_exit)
            trunk_x = ctx.start_x

        in_x = ctx.end_x - ctx.dx_dir * ctx.entrance_offset
        if ctx.start_port_side not in ("left", "right"):
            side_x = ctx.start_x + ctx.dx_dir * actual_exit
            if (ctx.dx_dir > 0 and side_x >= in_x) or (ctx.dx_dir < 0 and side_x <= in_x):
                side_x = in_x = (ctx.start_x + ctx.end_x) / 2
            trunk_x = side_x

        if ctx.forced_end_side == "top" or ctx.end_port_side == "top":
            top_entrance = max(int(12 * s), ctx.min_top_stub) + step * ctx.min_gap
            in_y = ctx.top_anchor_y - top_entrance
            if stub_pt[1] <= in_y:
                if ctx.start_port_side in ("left", "right"):
                    _try_add(_clean_route([start, stub_pt, (stub_pt[0], in_y), (target_x, in_y), (target_x, end_y)]))
                else:
                    _try_add(_clean_route([start, stub_pt, (target_x, stub_pt[1]), (target_x, end_y)]))
                    _try_add(_clean_route([start, stub_pt, (stub_pt[0], in_y), (target_x, in_y), (target_x, end_y)]))
            else:
                if ctx.start_port_side in ("left", "right"):
                    _try_add(_clean_route([start, stub_pt, (stub_pt[0], in_y), (target_x, in_y), (target_x, end_y)]))
                else:
                    _try_add(_clean_route([start, stub_pt, (trunk_x, stub_pt[1]), (trunk_x, in_y), (target_x, in_y), (target_x, end_y)]))
            if step < 12:
                outer_pad = ctx.margin + ctx.min_gap + step * ctx.parallel_gap
                for outer_x in (ctx.graph_min_x - outer_pad, ctx.graph_max_x + outer_pad):
                    _try_add(_clean_route([start, stub_pt, (outer_x, stub_pt[1]), (outer_x, in_y), (target_x, in_y), (target_x, end_y)]))
            if candidates:
                found_steps += 1
                if found_steps >= 2 or len(candidates) >= 4:
                    break
            continue

        base_shift = abs(int(ctx.channel_offset)) + (step * ctx.offset_step)
        if end_y < ctx.start_y:
            forced_corridor_y = _top_corridor_y(ctx, 2.5)
            raw_y = min(ctx.start_y, end_y) - max(int(35 * s), ctx.corner_clearance) - base_shift
            if raw_y > forced_corridor_y:
                raw_y = forced_corridor_y
            raw_y = max(ctx.second_row_top, raw_y)

            if ctx.start_port_side in ("left", "right"):
                candidate = _clean_route([start, stub_pt, (trunk_x, raw_y), (in_x, raw_y), (in_x, end_y), (target_x, end_y)])
            else:
                candidate = _clean_route([start, stub_pt, (trunk_x, stub_pt[1]), (trunk_x, raw_y), (in_x, raw_y), (in_x, end_y), (target_x, end_y)])
            _try_add(candidate)
        else:
            if ctx.start_port_side in ("left", "right"):
                direct = _clean_route([start, stub_pt, (trunk_x, end_y), (in_x, end_y), (target_x, end_y)])
            else:
                direct = _clean_route([start, stub_pt, (trunk_x, stub_pt[1]), (trunk_x, end_y), (in_x, end_y), (target_x, end_y)])
            _try_add(direct)

            if not candidates:
                for y_step in range(1, 4):
                    local_shift = abs(int(ctx.channel_offset)) + (y_step * ctx.y_shift_unit)
                    for detour_y in (ctx.start_y - local_shift, max(ctx.start_y, end_y) + local_shift):
                        if ctx.start_port_side in ("left", "right"):
                            detour = _clean_route([start, stub_pt, (trunk_x, detour_y), (in_x, detour_y), (in_x, end_y), (target_x, end_y)])
                        else:
                            detour = _clean_route([start, stub_pt, (trunk_x, stub_pt[1]), (trunk_x, detour_y), (in_x, detour_y), (in_x, end_y), (target_x, end_y)])
                        _try_add(detour)

        if candidates:
            found_steps += 1
            if found_steps >= 2 or len(candidates) >= 4:
                break
    return candidates


def _fallback_route(ctx):
    start = (ctx.start_x, ctx.start_y)
    end = (ctx.end_x, ctx.end_y)
    all_candidates = []
    free_candidates = []
    seen = set()
    channel_pad = abs(int(ctx.channel_offset))
    base_x = min(ctx.exit_offset + ctx.min_gap, ctx.max_stub) + channel_pad
    base_y = max(ctx.y_shift_unit, ctx.corner_clearance, int(25 * ctx.s)) + channel_pad
    entrance_pad = min(max(ctx.entrance_offset, int(8 * ctx.s)), ctx.max_stub) + channel_pad
    in_y = ctx.top_anchor_y - max(ctx.min_top_stub, min(max(ctx.entrance_offset, int(8 * ctx.s)), ctx.max_stub))

    if ctx.start_port_side == "right":
        exit_signs = (1,)
        exit_prefix = []
        exit_y = ctx.start_y
    elif ctx.start_port_side == "left":
        exit_signs = (-1,)
        exit_prefix = []
        exit_y = ctx.start_y
    elif ctx.start_port_side == "top":
        exit_signs = (ctx.dx_dir, -ctx.dx_dir)
        exit_y = ctx.start_y - min(base_y, ctx.max_stub)
        exit_prefix = [(ctx.start_x, exit_y)]
    else:
        exit_signs = (ctx.dx_dir, -ctx.dx_dir)
        exit_y = ctx.start_y + min(base_y, ctx.max_stub)
        exit_prefix = [(ctx.start_x, exit_y)]

    for exit_sign in exit_signs:
        if ctx.end_port_side == "right":
            enter_sign = 1
        elif ctx.end_port_side == "left":
            enter_sign = -1
        else:
            enter_sign = -exit_sign

        x_in = ctx.end_x + enter_sign * entrance_pad
        for step in range(1, 20):
            x_out = ctx.start_x + exit_sign * (base_x + (step - 1) * ctx.min_gap)
            if step <= 4:
                outer_pad = ctx.margin + ctx.min_gap + (step - 1) * ctx.parallel_gap
                outer_x = (ctx.graph_max_x + outer_pad) if exit_sign > 0 else (ctx.graph_min_x - outer_pad)
                x_out = max(x_out, outer_x) if exit_sign > 0 else min(x_out, outer_x)
            for y_sign in (-1, 1):
                if ctx.forced_end_side == "top" or ctx.end_port_side == "top":
                    if y_sign < 0:
                        mid_y = min(exit_y, in_y) - step * base_y
                        path = _clean_route([start] + exit_prefix + [(x_out, exit_y), (x_out, mid_y),
                                             (ctx.end_x, mid_y), end])
                    else:
                        mid_y = max(exit_y, ctx.end_y) + step * base_y
                        path = _clean_route([start] + exit_prefix + [(x_out, exit_y), (x_out, mid_y),
                                             (x_in, mid_y), (x_in, in_y), (ctx.end_x, in_y), end])
                else:
                    proposed_y = (min(exit_y, ctx.end_y) - step * base_y if y_sign < 0
                                  else max(exit_y, ctx.end_y) + step * base_y)
                    mid_y = max(ctx.second_row_top, proposed_y)
                    path = _clean_route([start] + exit_prefix + [(x_out, exit_y), (x_out, mid_y),
                                         (x_in, mid_y), (x_in, ctx.end_y), end])
                if len(path) >= 2:
                    key = tuple(path)
                    if key not in seen:
                        seen.add(key)
                        all_candidates.append(path)
                        if ctx.check_path_free(path):
                            free_candidates.append(path)
            if free_candidates:
                return ctx.cheapest(free_candidates)

    return ctx.cheapest(all_candidates) if all_candidates else None


def _apply_bridges_to_path(rounded_points, raw_best_path, existing_routes, bridge_radius,
                           corner_radius=0, node_rects=None, node_index=None, route_index=None,
                           max_route_idx=None):
    if not rounded_points or len(rounded_points) < 2:
        return rounded_points

    path_tuples = [(float(x), float(y)) for x, y in raw_best_path]
    if not existing_routes or (max_route_idx is not None and max_route_idx <= 0):
        return _flatten(path_tuples)

    r = max(0.0, float(bridge_radius))
    node_rects = node_rects or {}
    if node_rects and node_index is None:
        node_index = _NodeSpatialIndex(node_rects)
    if route_index is None:
        route_index = _RouteSpatialIndex(existing_routes)

    end_margin = max(4.0, corner_radius * 0.5, 1.5 * r)

    all_crossings = []
    for i in range(len(path_tuples) - 1):
        x1, y1 = path_tuples[i]
        x2, y2 = path_tuples[i + 1]

        is_horiz = abs(y1 - y2) < _POINT_TOL
        is_vert = abs(x1 - x2) < _POINT_TOL
        if not is_horiz and not is_vert:
            continue

        if is_horiz:
            for ix, iy in route_index.find_crossings(True, x1, y1, x2, y2, end_margin, max_route_idx=max_route_idx):
                if node_index is None or not node_index.overlaps_any(ix - 1.5 * r, iy - r, ix + 1.5 * r, iy + r, padding=2.0):
                    all_crossings.append((i, 'h', ix, iy))
        else:
            for ix, iy in route_index.find_crossings(False, x1, y1, x2, y2, end_margin, max_route_idx=max_route_idx):
                if node_index is None or not node_index.overlaps_any(ix, iy - 1.5 * r, ix + r, iy + 1.5 * r, padding=2.0):
                    all_crossings.append((i, 'v', ix, iy))

    if not all_crossings:
        return _flatten(path_tuples)

    segment_crossings = defaultdict(list)
    for segment_index, c_type, ix, iy in all_crossings:
        segment_crossings[segment_index].append(ix if c_type == 'h' else iy)

    bridged = []
    for i in range(len(path_tuples) - 1):
        x1, y1 = path_tuples[i]
        x2, y2 = path_tuples[i + 1]
        bridged.append((x1, y1))

        coords = segment_crossings.get(i)
        if not coords:
            continue

        is_horiz = abs(y1 - y2) < _POINT_TOL
        seg_coords = sorted(set(coords), reverse=(x1 > x2 if is_horiz else y1 > y2))

        if is_horiz:
            step_dir = 1 if x2 > x1 else -1
            for ix in seg_coords:
                bridged.append((ix - step_dir * (1.5 * r), y1))
                bridged.append((ix - step_dir * 0.7 * r, y1 - r))
                bridged.append((ix + step_dir * 0.7 * r, y1 - r))
                bridged.append((ix + step_dir * (1.5 * r), y1))
        else:
            step_dir = 1 if y2 > y1 else -1
            for iy in seg_coords:
                bridged.append((x1, iy - step_dir * (1.5 * r)))
                bridged.append((x1 + r, iy - step_dir * 0.7 * r))
                bridged.append((x1 + r, iy + step_dir * 0.7 * r))
                bridged.append((x1, iy + step_dir * (1.5 * r)))

    if path_tuples:
        bridged.append(path_tuples[-1])
    return _flatten(_clean_route(bridged))


def _port_direction_penalty(ctx):
    dx = ctx.end_center_x - ctx.start_center_x
    threshold = ctx.node_width * 0.5 * ctx.s
    if abs(dx) <= threshold:
        return 0
    penalty = 0
    end_side = getattr(ctx, "end_port_side", None)
    if end_side is None and ctx.end_rect:
        rx1, _, rx2, _ = ctx.end_rect
        end_side = "left" if abs(ctx.end_x - rx1) <= abs(ctx.end_x - rx2) else "right"
    if dx > threshold:
        if ctx.start_port_side == "left":
            penalty += 2500
        if end_side == "right":
            penalty += 2500
    else:
        if ctx.start_port_side == "right":
            penalty += 2500
        if end_side == "left":
            penalty += 2500
    return penalty


def _calculate_orthogonal_route_raw(start_x, start_y, end_x, end_y, node_rects, is_horizontal, s,
                                    channel_offset, existing_routes=None, corner_radius=0, node_width=200,
                                    start_ports=None, end_ports=None, forced_end_side=None, is_loop=False,
                                    node_index=None, route_index=None):
    if existing_routes is None:
        existing_routes = []
    if node_index is None:
        node_index = _NodeSpatialIndex(node_rects)
    if route_index is None:
        route_index = _RouteSpatialIndex(existing_routes)

    if is_loop:
        ctx = _RouteContext((start_x, start_y), (end_x, end_y), node_rects, existing_routes, s,
                            channel_offset, corner_radius, node_width, start_ports, end_ports,
                            forced_end_side=forced_end_side, is_loop=True,
                            node_index=node_index, route_index=route_index)
        loop_path = _loop_route(ctx)
        best_path = loop_path if loop_path is not None else _fallback_route(ctx)
        if best_path is None:
            raise RuntimeError("MagmaFlow kon geen orthogonale looproute genereren.")
        fallback_used = not ctx.check_path_free(best_path)

        bridged_flat = _apply_bridges_to_path(
            best_path, best_path, existing_routes, ctx.bridge_radius, ctx.corner_radius,
            node_rects=node_rects, node_index=node_index, route_index=route_index
        )
        points, _ = rounded_polyline_points(
            list(zip(bridged_flat[0::2], bridged_flat[1::2])), ctx.corner_radius
        )
        if not points:
            points = bridged_flat

        if len(best_path) >= 3:
            mid = len(best_path) // 2
            label_x = (best_path[mid - 1][0] + best_path[mid][0]) / 2
            label_y = (best_path[mid - 1][1] + best_path[mid][1]) / 2
        else:
            label_x = (best_path[0][0] + best_path[-1][0]) / 2
            label_y = (best_path[0][1] + best_path[-1][1]) / 2

        for i in range(len(best_path) - 1):
            (x1, y1), (x2, y2) = best_path[i], best_path[i + 1]
            existing_routes.append((x1, y1, x2, y2))

        return points, best_path, label_x, label_y, fallback_used

    s_candidates = list(start_ports.values()) if start_ports else [(start_x, start_y)]
    if not any(abs(px - start_x) < _POINT_TOL and abs(py - start_y) < _POINT_TOL for px, py in s_candidates):
        s_candidates.insert(0, (start_x, start_y))

    if forced_end_side and end_ports and forced_end_side in end_ports:
        e_candidates = [end_ports[forced_end_side]]
    else:
        e_candidates = list(end_ports.values()) if end_ports else [(end_x, end_y)]
        if not any(abs(px - end_x) < _POINT_TOL and abs(py - end_y) < _POINT_TOL for px, py in e_candidates):
            e_candidates.insert(0, (end_x, end_y))

    port_pairs = [(sp, ep) for sp in s_candidates for ep in e_candidates]
    port_pairs.sort(key=lambda pair: math.hypot(pair[1][0] - pair[0][0], pair[1][1] - pair[0][1]))

    best_free = None
    best_any = None
    fallback_ctxs = []

    for pair_idx, ((sx, sy), (ex, ey)) in enumerate(port_pairs):
        manhattan_lb = abs(ex - sx) + abs(ey - sy)
        if best_free is not None and manhattan_lb >= best_free[0]:
            continue

        ctx = _RouteContext((sx, sy), (ex, ey), node_rects, existing_routes, s,
                            channel_offset, corner_radius, node_width, start_ports, end_ports,
                            forced_end_side=forced_end_side, is_loop=False,
                            node_index=node_index, route_index=route_index)

        dir_penalty = _port_direction_penalty(ctx)
        if best_free is not None and manhattan_lb + dir_penalty >= best_free[0]:
            continue

        free_cands = (_flow_candidates_horizontal(ctx) if is_horizontal
                      else _flow_candidates_vertical(ctx))

        if free_cands:
            cand_path = ctx.cheapest(free_cands)
            cost = ctx.path_cost(cand_path) + dir_penalty
            if best_free is None or cost < best_free[0]:
                best_free = (cost, cand_path, ctx, True)
        elif best_free is None:
            fallback_ctxs.append((manhattan_lb + dir_penalty, pair_idx, dir_penalty, ctx))

    if best_free is None and fallback_ctxs:
        fallback_ctxs.sort(key=lambda item: (item[0], item[1]))
        for _, _, dir_penalty, ctx in fallback_ctxs[:2]:
            fb = _fallback_route(ctx)
            if fb is not None:
                cost = ctx.path_cost(fb) + dir_penalty
                if ctx.check_path_free(fb):
                    best_free = (cost, fb, ctx, True)
                    break
                if best_any is None or cost < best_any[0]:
                    best_any = (cost, fb, ctx, False)

    chosen = best_free or best_any
    if chosen is None:
        raise RuntimeError("MagmaFlow kon geen orthogonale routekandidaat genereren.")

    _, best_path, ctx, is_free_path = chosen
    fallback_used = not is_free_path

    bridged_flat = _apply_bridges_to_path(
        best_path, best_path, existing_routes, ctx.bridge_radius, ctx.corner_radius,
        node_rects=node_rects, node_index=node_index, route_index=route_index
    )
    points, _ = rounded_polyline_points(
        list(zip(bridged_flat[0::2], bridged_flat[1::2])), ctx.corner_radius
    )
    if not points:
        points = bridged_flat

    if len(best_path) >= 3:
        mid = len(best_path) // 2
        label_x = (best_path[mid - 1][0] + best_path[mid][0]) / 2
        label_y = (best_path[mid - 1][1] + best_path[mid][1]) / 2
    else:
        label_x = (best_path[0][0] + best_path[-1][0]) / 2
        label_y = (best_path[0][1] + best_path[-1][1]) / 2

    for i in range(len(best_path) - 1):
        (x1, y1), (x2, y2) = best_path[i], best_path[i + 1]
        existing_routes.append((x1, y1, x2, y2))

    return points, best_path, label_x, label_y, fallback_used


def calculate_orthogonal_route(start_x, start_y, end_x, end_y, node_rects, is_horizontal, s,
                               channel_offset, existing_routes=None, corner_radius=0, node_width=200,
                               start_ports=None, end_ports=None, forced_end_side=None, is_loop=False,
                               node_index=None, route_index=None):
    points, _, label_x, label_y, fallback_used = _calculate_orthogonal_route_raw(
        start_x, start_y, end_x, end_y, node_rects, is_horizontal, s,
        channel_offset, existing_routes=existing_routes, corner_radius=corner_radius,
        node_width=node_width, start_ports=start_ports, end_ports=end_ports,
        forced_end_side=forced_end_side, is_loop=is_loop,
        node_index=node_index, route_index=route_index
    )
    return points, label_x, label_y, fallback_used


class RouteRequest(NamedTuple):
    edge_id: object
    mode: str  # "free", "rhombus_out", "rhombus_in", of "regular"
    start_x: float
    start_y: float
    end_x: float
    end_y: float
    is_horizontal: bool = True
    is_reversed: bool = False
    channel_offset: float = 0.0
    start_ports: dict = None
    end_ports: dict = None
    forced_end_side: str = None
    start_center: tuple = None
    end_center: tuple = None
    start_unit: tuple = None
    end_unit: tuple = None
    preferred_axis: str = None
    is_loop: bool = False


def _base_route_priority(req):
    if req.is_loop:
        return 50
    if req.mode in ("rhombus_out", "rhombus_in"):
        return 40
    if req.mode == "free":
        return 30
    return 10


def _fanout_order_key(req):
    """
    Bepaalt de volgorde voor uitgaande takken uit hetzelfde startpunt:
    - Voor vrije lijnen (%%*) en loops: langere routes eerst zodat ze buitenkanalen
      claimen voordat kortere lijnen de tussenruimte blokkeren.
    - Voor reguliere en ruit-takken: binnenste/kortere zijwaartse uitwaaiering eerst,
      zodat bredere takken er aan de buitenkant omheen lopen zonder kruisingen.
    """
    dx = req.end_x - req.start_x
    dy = req.end_y - req.start_y
    if req.mode == "free" or req.is_loop:
        return (-(abs(dx) + abs(dy)), abs(dx))
    if not req.is_horizontal:
        # TD / BT: kleinere horizontale afstand (binnenste tak) eerst
        return (abs(dx), abs(dy), dx)
    # LR / RL: kleinere verticale afstand (binnenste tak) eerst
    return (abs(dy), abs(dx), dy)


def _count_raw_crossings(raw_points, route_index):
    if not raw_points or len(raw_points) < 2:
        return 0
    crossings = 0
    for (x1, y1), (x2, y2) in zip(raw_points, raw_points[1:]):
        is_horiz = abs(y1 - y2) < _POINT_TOL
        is_vert = abs(x1 - x2) < _POINT_TOL
        if not is_horiz and not is_vert:
            continue
        lx1, lx2 = (x1, x2) if x1 <= x2 else (x2, x1)
        ly1, ly2 = (y1, y2) if y1 <= y2 else (y2, y1)
        crossings += route_index.count_crossings(is_horiz, x1, y1, lx1, ly1, lx2, ly2)
    return crossings


def _raw_path_length(raw_points):
    if not raw_points or len(raw_points) < 2:
        return 0.0
    return sum(
        abs(p2[0] - p1[0]) + abs(p2[1] - p1[1])
        for p1, p2 in zip(raw_points, raw_points[1:])
    )


class RouteResult(NamedTuple):
    points: list
    smooth: bool
    label_x: float
    label_y: float
    arrow_dx: float
    arrow_dy: float
    fallback_used: bool


def _first_vertical_segment_raw(raw_points):
    for (x1, y1), (x2, y2) in zip(raw_points, raw_points[1:]):
        if abs(x1 - x2) < _POINT_TOL and abs(y2 - y1) > _POINT_TOL:
            return x1, min(y1, y2), max(y1, y2)
    return None


def route_orthogonal_batch(requests, node_rects=None, s=1.0, corner_radius=0,
                           node_width=200, existing_routes=None, max_retries=3):
    if not requests:
        return {}

    node_rects = node_rects or {}
    node_index = _NodeSpatialIndex(node_rects)
    base_routes = list(existing_routes) if existing_routes else []
    boost = {req.edge_id: 0.0 for req in requests}
    bridge_radius = max(int(6 * s), int(8 * s))

    # Groepeer uitgaande takken per bronanker zodat bij meerdere lijnen uit één blok
    # de goedkoopste fan-out volgorde (binnenste tak eerst) wordt aangehouden.
    source_groups = defaultdict(list)
    for req in requests:
        src_key = (round(req.start_x, 1), round(req.start_y, 1), req.mode, req.is_horizontal)
        source_groups[src_key].append(req)

    fanout_rank = {}
    for group in source_groups.values():
        group_sorted = sorted(group, key=_fanout_order_key)
        for rank, req in enumerate(group_sorted):
            fanout_rank[req.edge_id] = rank

    best_solution = None  # (score_tuple, results, current_routes)
    current_routes = list(base_routes)
    route_index = _RouteSpatialIndex(current_routes)
    results = {}
    raw_paths = {}
    raw_rhombus_out = {}
    prev_ordered = []
    step_routes_len = [len(current_routes)]

    for attempt in range(max_retries):
        is_last_attempt = (attempt == max_retries - 1)
        ordered = sorted(
            requests,
            key=lambda r: (
                -boost[r.edge_id],
                -_base_route_priority(r),
                fanout_rank.get(r.edge_id, 0),
                _fanout_order_key(r),
            ),
        )

        # Hergebruik het ongewijzigde voorvoegsel vóór het eerdere faalpunt
        reuse_count = 0
        if attempt > 0 and prev_ordered:
            max_prefix = min(len(prev_ordered), len(ordered), len(step_routes_len) - 1)
            while reuse_count < max_prefix and prev_ordered[reuse_count].edge_id == ordered[reuse_count].edge_id:
                reuse_count += 1

        if reuse_count > 0:
            del current_routes[step_routes_len[reuse_count]:]
            keep_ids = {ordered[i].edge_id for i in range(reuse_count)}
            results = {eid: val for eid, val in results.items() if eid in keep_ids}
            raw_paths = {eid: val for eid, val in raw_paths.items() if eid in keep_ids}
            raw_rhombus_out = {eid: val for eid, val in raw_rhombus_out.items() if eid in keep_ids}
            step_routes_len = step_routes_len[:reuse_count + 1]
        else:
            current_routes = list(base_routes)
            route_index = _RouteSpatialIndex(current_routes)
            results = {}
            raw_paths = {}
            raw_rhombus_out = {}
            step_routes_len = [len(current_routes)]

        failed_id = None

        for idx in range(reuse_count, len(ordered)):
            req = ordered[idx]
            routes_len_before = len(current_routes)
            try:
                if req.mode == "free":
                    pts, raw_best, lx, ly, fallback_used = _calculate_orthogonal_route_raw(
                        req.start_x, req.start_y, req.end_x, req.end_y,
                        node_rects, req.is_horizontal, s, req.channel_offset,
                        existing_routes=current_routes, corner_radius=corner_radius,
                        node_width=node_width, start_ports=req.start_ports,
                        end_ports=req.end_ports, forced_end_side=req.forced_end_side,
                        is_loop=req.is_loop, node_index=node_index, route_index=route_index,
                    )
                    if fallback_used and not is_last_attempt and boost[req.edge_id] == 0.0:
                        del current_routes[routes_len_before:]
                        failed_id = req.edge_id
                        break
                    dx = (pts[-2] - pts[-4]) if len(pts) >= 4 else (req.end_x - req.start_x)
                    dy = (pts[-1] - pts[-3]) if len(pts) >= 4 else (req.end_y - req.start_y)
                    raw_paths[req.edge_id] = raw_best
                    results[req.edge_id] = RouteResult(pts, corner_radius > 0, lx, ly, dx, dy, fallback_used)

                elif req.mode in ("rhombus_out", "rhombus_in"):
                    prior_count = len(current_routes)
                    if req.mode == "rhombus_out":
                        cx, cy = req.start_center
                        raw_points, _ = build_rhombus_outgoing_route(
                            req.start_x, req.start_y, req.end_x, req.end_y, cx, cy,
                            end_unit=req.end_unit, node_rects=node_rects,
                            existing_routes=current_routes, s=s,
                            node_index=node_index, route_index=route_index,
                        )
                        raw_rhombus_out[req.edge_id] = (req.start_center, raw_points)
                    else:
                        raw_points, _ = build_rhombus_incoming_route(
                            req.start_x, req.start_y, req.end_x, req.end_y,
                            start_center=req.start_center, end_center=req.end_center,
                            start_unit=req.start_unit, existing_routes=current_routes, s=s,
                            route_index=route_index,
                        )

                    blocked = bool(node_rects) and not _is_path_free_simple(
                        raw_points, node_rects, (req.start_x, req.start_y), (req.end_x, req.end_y),
                        node_index=node_index,
                    )
                    raw_paths[req.edge_id] = _clean_route(raw_points)

                    bridged_flat = _apply_bridges_to_path(
                        raw_points, raw_points, current_routes,
                        bridge_radius, corner_radius, node_rects=node_rects,
                        node_index=node_index, route_index=route_index, max_route_idx=prior_count,
                    )
                    pts, _ = rounded_polyline_points(
                        list(zip(bridged_flat[0::2], bridged_flat[1::2])), corner_radius
                    )
                    if not pts:
                        pts = bridged_flat

                    lx, ly = route_label_position(raw_points, preferred_axis=req.preferred_axis)
                    dx = (raw_points[-1][0] - raw_points[-2][0]) if len(raw_points) >= 2 else 1.0
                    dy = (raw_points[-1][1] - raw_points[-2][1]) if len(raw_points) >= 2 else 0.0
                    if dx == 0 and dy == 0:
                        dx = 1.0
                    results[req.edge_id] = RouteResult(pts, corner_radius > 0, lx, ly, dx, dy, blocked)

                else:  # "regular"
                    prior_count = len(current_routes)
                    corner = orthogonal_corner(
                        req.start_x, req.start_y, req.end_x, req.end_y,
                        req.is_horizontal, req.is_reversed, s,
                        existing_routes=current_routes, route_index=route_index,
                    )
                    line = build_ortho_line(
                        req.start_x, req.start_y, req.end_x, req.end_y,
                        corner, req.is_horizontal, req.is_reversed, corner_radius,
                    )
                    if len(current_routes) == prior_count:
                        _record_route_segments(line.label_route, current_routes)

                    raw_clean = _clean_route(line.label_route)
                    raw_paths[req.edge_id] = raw_clean
                    bridged_flat = _apply_bridges_to_path(
                        raw_clean, raw_clean, current_routes,
                        bridge_radius, corner_radius, node_rects=node_rects,
                        node_index=node_index, route_index=route_index, max_route_idx=prior_count,
                    )
                    pts, has_corner = rounded_polyline_points(
                        list(zip(bridged_flat[0::2], bridged_flat[1::2])), corner_radius
                    )
                    if not pts:
                        pts = bridged_flat

                    lx, ly = route_label_position(raw_clean, preferred_axis=req.preferred_axis)
                    if len(raw_clean) >= 2:
                        dx = raw_clean[-1][0] - raw_clean[-2][0]
                        dy = raw_clean[-1][1] - raw_clean[-2][1]
                    else:
                        dx, dy = line.arrow_dx, line.arrow_dy
                    if dx == 0 and dy == 0:
                        dx, dy = line.arrow_dx, line.arrow_dy

                    results[req.edge_id] = RouteResult(
                        pts, has_corner, lx, ly, dx, dy, False
                    )

            except RuntimeError:
                if is_last_attempt:
                    raise
                del current_routes[routes_len_before:]
                failed_id = req.edge_id
                break

            step_routes_len.append(len(current_routes))

        if failed_id is not None:
            boost[failed_id] += 100.0 + (attempt * 10.0)
            prev_ordered = ordered
            continue

        if raw_rhombus_out:
            by_rhombus = defaultdict(list)
            for edge_id, (center, r_pts) in raw_rhombus_out.items():
                if center is not None and edge_id in results:
                    seg = _first_vertical_segment_raw(r_pts)
                    if seg is not None:
                        vx, seg_top, seg_bot = seg
                        by_rhombus[tuple(center)].append((edge_id, vx, seg_top, seg_bot))

            for branches in by_rhombus.values():
                common_top = max(b[2] for b in branches)
                common_bot = min(b[3] for b in branches)
                if common_top <= common_bot:
                    shared_y = (common_top + common_bot) / 2.0
                else:
                    shared_y = sum((b[2] + b[3]) / 2.0 for b in branches) / len(branches)
                for edge_id, vx, _, _ in branches:
                    results[edge_id] = results[edge_id]._replace(label_x=vx, label_y=shared_y)

        fallback_count = sum(1 for res in results.values() if res.fallback_used)

        # Zodra alle routes zonder fallback zijn geplaatst, direct afronden zonder extra rondes
        if fallback_count == 0:
            best_solution = ((0, 0, 0.0), results, current_routes)
            break

        # Alleen bij resterende fallbacks kruisingen en lengte wegen over de pogingen heen
        route_index.sync()
        edge_crossings = {
            edge_id: _count_raw_crossings(r_pts, route_index)
            for edge_id, r_pts in raw_paths.items()
        }
        total_crossings = sum(edge_crossings.values()) // 2
        total_length = sum(_raw_path_length(r_pts) for r_pts in raw_paths.values())
        score = (fallback_count, total_crossings, total_length)

        if best_solution is None or score < best_solution[0]:
            best_solution = (score, dict(results), list(current_routes))

        if not is_last_attempt:
            candidates_to_boost = [
                (idx, req.edge_id) for idx, req in enumerate(ordered)
                if results[req.edge_id].fallback_used and boost[req.edge_id] == 0.0
            ]
            if candidates_to_boost:
                worst_idx, worst_eid = max(
                    candidates_to_boost,
                    key=lambda item: edge_crossings.get(item[1], 0),
                )
                boost[worst_eid] += 100.0 + (attempt * 10.0)
                prev_ordered = ordered
                step_routes_len = step_routes_len[:worst_idx + 1]
                continue
        break

    if best_solution is not None:
        _, best_results, best_routes = best_solution
        if existing_routes is not None:
            existing_routes[:] = best_routes
        return best_results

    return {}
