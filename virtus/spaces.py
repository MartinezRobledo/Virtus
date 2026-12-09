"""Modelo espacial versionado. Toda geometría se expresa en centímetros."""
import json
from contextlib import closing
from itertools import combinations
from math import cos, dist, radians, sin

from . import store

ROOMS = {
    "bedroom": "Dormitorio", "office": "Estudio", "living": "Sala", "kitchen": "Cocina",
    "bathroom": "Baño", "hall": "Pasillo", "other": "Otro espacio",
}
OBJECTS = {
    "desk": ("Escritorio", [120, 60, 75], "work_surface"),
    "corner_desk": ("Escritorio en L · retorno izquierdo", [160, 140, 75], "work_surface"),
    "corner_desk_right": ("Escritorio en L · retorno derecho", [160, 140, 75], "work_surface"),
    "chair": ("Silla", [48, 48, 88], "seating"),
    "bed": ("Cama", [145, 200, 55], "sleep"),
    "sofa": ("Sillón", [180, 80, 80], "seating"),
    "armchair": ("Poltrona individual", [85, 90, 90], "seating"),
    "table": ("Mesa", [120, 75, 75], "work_surface"),
    "shelf": ("Estante", [90, 36, 175], "storage"),
    "wall_shelf": ("Repisa de pared", [90, 30, 8], "storage"),
    "computer": ("Computadora", [45, 28, 38], "screen"),
    "server": ("Servidor", [22, 45, 45], "computing"),
    "router": ("Router", [23, 15, 19], "networking"),
    "power_outlet": ("Tomacorriente", [12, 3, 8], "power_outlet"),
    "classical_guitar": ("Guitarra criolla", [38, 12, 100], "music"),
    "electric_guitar": ("Guitarra eléctrica", [34, 6, 98], "music"),
    "music_keyboard": ("Teclado musical", [95, 33, 10], "music"),
    "pedestal_fan": ("Ventilador de pie", [45, 43, 130], "ventilation"),
    "television": ("Televisor", [110, 18, 65], "screen"),
    "book": ("Libro", [20, 26, 5], "reading"),
    "fitness": ("Equipo de ejercicio", [90, 90, 40], "exercise"),
    "door": ("Puerta", [80, 10, 205], "access"),
    "window": ("Ventana", [100, 10, 100], "daylight"),
    "picture_window": ("Ventanal", [240, 12, 200], "daylight"),
    "balanced_flue_heater": ("Estufa de tiro balanceado", [56, 17, 65], "heating"),
    "lamp": ("Lámpara", [30, 30, 140], "lighting"),
    "plant": ("Planta", [40, 40, 75], "plant"),
    "other": ("Otro objeto", [60, 60, 60], "other"),
}

RECTANGLE = [[0, 0], [1, 0], [1, 1], [0, 1]]
RETURN_DEPTH = .4
LEFT_RETURN = [[0, 0], [1, 0], [1, RETURN_DEPTH], [RETURN_DEPTH, RETURN_DEPTH], [RETURN_DEPTH, 1], [0, 1]]
FOOTPRINTS = {
    "corner_desk": LEFT_RETURN,
    "corner_desk_right": [[1 - x, y] for x, y in reversed(LEFT_RETURN)],
}
WALL_OBJECTS = {"window": 90, "picture_window": 25, "balanced_flue_heater": 20,
                "wall_shelf": 120, "power_outlet": 30}
INSET_WALL_OBJECTS = {"window", "picture_window"}
TABLETOP_OBJECTS = {"computer", "book", "plant", "router", "server", "music_keyboard"}
SUPPORT_SURFACES = {"desk", "corner_desk", "corner_desk_right", "table", "wall_shelf"}


class VersionConflict(ValueError):
    pass


def catalog():
    return {"rooms": ROOMS, "objects": {
        key: {"label": label, "size": size, "role": role,
              "footprint": FOOTPRINTS.get(key, RECTANGLE), "base_height": WALL_OBJECTS.get(key, 0),
              "mount": "wall" if key in WALL_OBJECTS else None,
              "wall_inset": key in INSET_WALL_OBJECTS,
              "return_width_ratio": RETURN_DEPTH if key in FOOTPRINTS else None,
              "supports_objects": key in SUPPORT_SURFACES,
              "can_rest_on_surface": key in TABLETOP_OBJECTS}
        for key, (label, size, role) in OBJECTS.items()
    }}


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Se esperaba una medida entera entre {low} y {high}.")
    return value


def vector(value, bounds):
    if not isinstance(value, list) or len(value) != len(bounds):
        raise ValueError("Coordenadas o dimensiones inválidas.")
    return [integer(n, *limit) for n, limit in zip(value, bounds)]


def outline_area(vertices):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in edges(vertices))) / 2


def edges(vertices):
    return zip(vertices, vertices[1:] + vertices[:1])


def crosses(a, b, c, d):
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def includes(p, q, r):
        return all(min(left, right) <= point <= max(left, right) for left, right, point in zip(p, q, r))

    turns = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
    return (turns[0] * turns[1] < 0 and turns[2] * turns[3] < 0
            or turns[0] == 0 and includes(a, b, c) or turns[1] == 0 and includes(a, b, d)
            or turns[2] == 0 and includes(c, d, a) or turns[3] == 0 and includes(c, d, b))


def validated_outline(values):
    if not isinstance(values, list) or not 3 <= len(values) <= 30:
        raise ValueError("Dibujá un contorno de 3 a 30 vértices por ambiente.")
    outline = [vector(point, [(-3000, 3000)] * 2) for point in values]
    if len({tuple(point) for point in outline}) != len(outline) or outline_area(outline) < 2500:
        raise ValueError("El contorno necesita vértices distintos y al menos 0,25 m².")
    for (left, (a, b)), (right, (c, d)) in combinations(enumerate(edges(outline)), 2):
        if right - left not in (1, len(outline) - 1) and crosses(a, b, c, d):
            raise ValueError("Las paredes del mismo ambiente no pueden cruzarse.")
    return outline


def normalize(data):
    if not isinstance(data, dict) or data.get("format_version") != 1 or data.get("unit") != "cm":
        raise ValueError("Formato espacial inválido.")
    output = {"format_version": 1, "unit": "cm", "rooms": [], "objects": []}
    ids = set()
    for section, choices, limit in (("rooms", ROOMS, 24), ("objects", OBJECTS, 160)):
        records = data.get(section)
        if not isinstance(records, list) or len(records) > limit:
            raise ValueError("Se superó el límite de ambientes u objetos.")
        for item in records:
            if not isinstance(item, dict):
                raise ValueError("Elemento espacial inválido.")
            item_id, category, label = item.get("id"), item.get("type"), item.get("label")
            if (not isinstance(item_id, str) or not 1 <= len(item_id) <= 64 or not item_id.isascii()
                    or not all(c.isalnum() or c in "_-" for c in item_id) or item_id in ids
                    or not isinstance(category, str) or category not in choices or not isinstance(label, str)):
                raise ValueError("El elemento necesita un identificador único, un tipo y un nombre.")
            ids.add(item_id)
            common = {"id": item_id, "type": category, "label": store.clean(label, 80)}
            if section == "rooms":
                common.update(outline=validated_outline(item.get("outline")), height=integer(item.get("height"), 100, 1000))
            else:
                common.update(position=vector(item.get("position"), [(-3000, 3000)] * 2 + [(0, 1000)]),
                              size=vector(item.get("size"), [(1, 1000)] * 3),
                              rotation=integer(item.get("rotation"), 0, 359))
                if item.get("support_id") is not None:
                    common["support_id"] = item["support_id"]
            output[section].append(common)
    objects = {item["id"]: item for item in output["objects"]}
    for item in objects.values():
        if "support_id" not in item:
            continue
        support_id = item["support_id"]
        support = objects.get(support_id) if isinstance(support_id, str) else None
        if (item["type"] not in TABLETOP_OBJECTS or support is None
                or support["type"] not in SUPPORT_SURFACES
                or item["position"][2] != support["position"][2] + support["size"][2]
                or not contains(footprint(support), *item["position"][:2])):
            raise ValueError("El objeto debe quedar sobre la superficie elegida.")
    return output


def latest(con=None):
    if con is None:
        with closing(store.connect()) as reader:
            return latest(reader)
    row = con.execute("SELECT * FROM spatial_layouts ORDER BY version DESC LIMIT 1").fetchone()
    if row is None:
        return {"version": 0, "saved_at": None, "format_version": 1, "unit": "cm", "rooms": [], "objects": []}
    return {"version": row["version"], "saved_at": row["saved_at"], **json.loads(row["payload"])}


def save(data, version):
    normalized = normalize(data)
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        current = latest(con)
        if version != current["version"]:
            raise VersionConflict("El plano cambió. Volvé a abrirlo antes de guardar otra versión.")
        if all(current[key] == value for key, value in normalized.items()):
            return current
        stamp = store.now().isoformat(timespec="seconds")
        version += 1
        con.execute("INSERT INTO spatial_layouts VALUES (?, ?, ?)",
                    (version, json.dumps(normalized, ensure_ascii=False), stamp))
    return {"version": version, "saved_at": stamp, **normalized}


def contains(vertices, x, y):
    inside = False
    for (x1, y1), (x2, y2) in edges(vertices):
        if ((x2 - x1) * (y - y1) == (y2 - y1) * (x - x1)
                and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)):
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def footprint(item):
    x, y, _ = item["position"]
    width, depth, _ = item["size"]
    angle = radians(item["rotation"])
    outline = FOOTPRINTS.get(item["type"], RECTANGLE)
    vertices = []
    for a, b in outline:
        u, v = (a - .5) * width, (b - .5) * depth
        vertices.append([round(x + u * cos(angle) - v * sin(angle), 2),
                         round(y + u * sin(angle) + v * cos(angle), 2)])
    return vertices


def spatial_context():
    layout = latest()
    rooms = [{**room, "floor_area_m2": outline_area(room["outline"]) / 10000}
             for room in layout["rooms"]]
    objects = []
    for item in layout["objects"]:
        x, y, _ = item["position"]
        matches = [room["id"] for room in sorted(rooms, key=lambda room: room["floor_area_m2"])
                   if contains(room["outline"], x, y)]
        objects.append({**item, "role": OBJECTS[item["type"]][2], "room_ids": matches,
                        "footprint": footprint(item), "mount": "wall" if item["type"] in WALL_OBJECTS else None})
    nearby = []
    for a, b in combinations(objects, 2):
        if set(a["room_ids"]).intersection(b["room_ids"]):
            center_a = a["position"][:2] + [a["position"][2] + a["size"][2] / 2]
            center_b = b["position"][:2] + [b["position"][2] + b["size"][2] / 2]
            distance = round(dist(center_a, center_b))
            if distance <= 200:
                nearby.append({"objects": [a["id"], b["id"]], "center_distance_cm": distance})
    return {**layout, "axes": {"x": "horizontal del plano", "y": "profundidad del plano", "z": "altura desde el piso"},
            "rooms": rooms, "objects": objects, "nearby": nearby,
            "room_connections": [{"door_id": item["id"], "room_ids": item["room_ids"]}
                                 for item in objects if item["type"] == "door" and len(item["room_ids"]) >= 2]}
