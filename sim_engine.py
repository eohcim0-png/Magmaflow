# ==============================================================================
# MAGMAFLOW - SIMULATION ENGINE (Force-Directed Graph Layout)
# ==============================================================================
import math
import random


class SimulationEngine:
    def __init__(self, nodes, edges, width=1200, height=800, global_edge_color="#38bdf8", color_options=None, subgraphs=None):
        self.nodes = list(nodes.keys())
        self.raw_edges = edges
        self.subgraphs = subgraphs or {}

        # Alleen directe node-naar-node verbindingen oefenen kracht uit in de simulatie;
        # subgraph-verbindingen blijven vrij en beïnvloeden de layout niet.
        self.edges = [
            (e.src, e.dst)
            for e in edges
            if e.src in nodes and e.dst in nodes
            and e.src not in self.subgraphs and e.dst not in self.subgraphs
        ]
        self.width = width
        self.height = height
        self.global_edge_color = global_edge_color
        self.color_options = color_options or {}
        
        self.positions = {}
        self._initialize_positions()
        
        # Fysica en animatie parameters
        self.k = math.sqrt((self.width * self.height) / max(1, len(self.nodes)))
        self.temperature = self.width / 10.0
        self.is_running = True

        # --- TWEAKABLE VARIABLES (Pas hier de krachten aan) ---
        self.repulsion_strength = 0.04  # Lager = minder hard afstoten (standaard was 1.0)
        self.attraction_strength = 1.0  # Hoger = verbonden blokken trekken sterker naar elkaar
        self.cooling_rate = 0.92        # Hoe snel het systeem afkoelt en stopt (lager = sneller rust)

    @staticmethod
    def _clip_to_box(cx, cy, target_x, target_y, box):
        """Berekent het snijpunt van de lijn (cx, cy) -> (target_x, target_y) met de rand van box."""
        dx = target_x - cx
        dy = target_y - cy
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return cx, cy
        hw = max(1.0, (box[2] - box[0]) / 2.0)
        hh = max(1.0, (box[3] - box[1]) / 2.0)
        tx = hw / abs(dx) if abs(dx) > 1e-6 else float("inf")
        ty = hh / abs(dy) if abs(dy) > 1e-6 else float("inf")
        t = min(tx, ty)
        return cx + dx * t, cy + dy * t

    def _initialize_positions(self):
        cx, cy = self.width / 2, self.height / 2
        for i, nid in enumerate(self.nodes):
            angle = i * (2 * math.pi / max(1, len(self.nodes)))
            r = min(self.width, self.height) * 0.25 + random.uniform(-30, 30)
            self.positions[nid] = [cx + r * math.cos(angle), cy + r * math.sin(angle)]

    def step(self):
        """Voert één fysica-tick uit. Geeft False terug als het systeem is afgekoeld."""
        if self.temperature < 0.1:
            self.is_running = False
            return False

        disp = {nid: [0.0, 0.0] for nid in self.nodes}

        # 1. Repulsie tussen alle nodes (Coulomb) met sterkte-factor
        for i in range(len(self.nodes)):
            for j in range(i + 1, len(self.nodes)):
                id1, id2 = self.nodes[i], self.nodes[j]
                p1, p2 = self.positions[id1], self.positions[id2]
                dx = p1[0] - p2[0]
                dy = p1[1] - p2[1]
                dist = math.hypot(dx, dy)
                if dist < 1e-3:
                    dx, dy = 0.1, 0.1
                    dist = math.hypot(dx, dy)
                
                repulse = ((self.k * self.k) / dist) * self.repulsion_strength
                rx = (dx / dist) * repulse
                ry = (dy / dist) * repulse
                disp[id1][0] += rx
                disp[id1][1] += ry
                disp[id2][0] -= rx
                disp[id2][1] -= ry

        # 2. Aantrekking via directe node-edges (Hooke's wet / veren)
        for src, dst in self.edges:
            if src not in self.positions or dst not in self.positions:
                continue
            p1, p2 = self.positions[src], self.positions[dst]
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            dist = math.hypot(dx, dy)
            if dist < 1e-3:
                continue

            attract = ((dist * dist) / self.k) * self.attraction_strength
            ax = (dx / dist) * attract
            ay = (dy / dist) * attract
            disp[src][0] += ax
            disp[src][1] += ay
            disp[dst][0] -= ax
            disp[dst][1] -= ay

        # 3. Posities bijwerken en afkoelen
        for nid in self.nodes:
            dx, dy = disp[nid]
            dist = math.hypot(dx, dy)
            if dist < 1e-3:
                continue
            capped = min(dist, self.temperature)
            self.positions[nid][0] += (dx / dist) * capped
            self.positions[nid][1] += (dy / dist) * capped

        # Dynamisch vergroten van de engine-afmetingen als nodes naar buiten bewegen
        max_x = max((p[0] for p in self.positions.values()), default=self.width)
        max_y = max((p[1] for p in self.positions.values()), default=self.height)
        min_x = min((p[0] for p in self.positions.values()), default=0)
        min_y = min((p[1] for p in self.positions.values()), default=0)

        if max_x > self.width - 150 or max_y > self.height - 150:
            self.width = max(self.width, max_x + 300)
            self.height = max(self.height, max_y + 300)
            self.k = math.sqrt((self.width * self.height) / max(1, len(self.nodes)))

        if min_x < 150 or min_y < 150:
            shift_x = max(0, 150 - min_x)
            shift_y = max(0, 150 - min_y)
            if shift_x > 0 or shift_y > 0:
                for nid in self.nodes:
                    self.positions[nid][0] += shift_x
                    self.positions[nid][1] += shift_y
                self.width += shift_x
                self.height += shift_y

        self.temperature *= self.cooling_rate
        return True

    def _resolve_route_endpoint(self, endpoint_id, scale, subgraph_boxes):
        if endpoint_id in self.positions:
            px, py = self.positions[endpoint_id]
            return (px * scale, py * scale), None

        if subgraph_boxes and endpoint_id in subgraph_boxes:
            box = subgraph_boxes[endpoint_id]
            return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0), box

        if endpoint_id in self.subgraphs:
            members = [
                nid for nid in self.subgraphs[endpoint_id].get("nodes", ())
                if nid in self.positions
            ]
            if members:
                pad = 60.0 * scale
                xs = [self.positions[nid][0] * scale for nid in members]
                ys = [self.positions[nid][1] * scale for nid in members]
                box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
                return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0), box

        return None, None

    def get_sim_routes(self, scale=1.0, subgraph_boxes=None):
        """Berekent direct de lijncoördinaten en de juiste kleur voor alle verbindingen."""
        routes = []
        for edge in self.raw_edges:
            p1, box1 = self._resolve_route_endpoint(edge.src, scale, subgraph_boxes)
            p2, box2 = self._resolve_route_endpoint(edge.dst, scale, subgraph_boxes)
            if p1 is None or p2 is None:
                continue

            start_x, start_y = p1
            end_x, end_y = p2

            if box1 is not None:
                start_x, start_y = self._clip_to_box(start_x, start_y, end_x, end_y, box1)
            if box2 is not None:
                end_x, end_y = self._clip_to_box(end_x, end_y, start_x, start_y, box2)
            
            # Bepaal lijnkleur op basis van individuele edge-kleur of thema/globaal
            if edge.arrow_type == "~~~":
                line_color = ""
            elif edge.color:
                if edge.color.startswith("#") or edge.color.startswith("rgb"):
                    line_color = edge.color
                elif self.color_options and edge.color in self.color_options and edge.color != "Standaard":
                    line_color = self.color_options[edge.color]
                else:
                    line_color = self.global_edge_color
            else:
                line_color = self.global_edge_color
            
            routes.append({
                "edge": edge,
                "points": (start_x, start_y, end_x, end_y),
                "label_pos": ((start_x + end_x) / 2, (start_y + end_y) / 2),
                "color": line_color
            })
        return routes