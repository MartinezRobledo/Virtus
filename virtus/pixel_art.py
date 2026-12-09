"""Sprites originales de Virtus, pintados en una cuadrícula y servidos como PNG."""
from functools import lru_cache
from math import sin
import re
import struct
import zlib

WIDTH, HEIGHT = 104, 88
OUTLINE = "#172039"
PALETTES = {
    "forest": ("#285547", "#408969", "#7abc71", "#d2e378", "#ffdb8f"),
    "amber": ("#713846", "#be5a46", "#e98753", "#ffd17f", "#fff0a0"),
    "aqua": ("#254b75", "#3978a5", "#62c6b8", "#a9ebe0", "#f3e096"),
    "violet": ("#49396d", "#805fa5", "#c68bc5", "#f0c7ed", "#f1dead"),
}
WINGS = {
    "athlete": [(6, 14), (22, 17), (36, 25), (48, 37), (49, 44),
                (40, 48), (30, 67), (27, 57), (15, 62), (20, 49), (13, 47), (23, 40)],
    "scholar": [(8, 21), (16, 10), (30, 11), (42, 22), (48, 40), (44, 51),
                (39, 53), (36, 63), (24, 67), (14, 59), (14, 51), (22, 41)],
    "creator": [(7, 32), (12, 27), (10, 18), (21, 18), (25, 11), (35, 15),
                (44, 24), (49, 41), (42, 58), (30, 66), (19, 64), (12, 54),
                (15, 49), (10, 43)],
    "explorer": [(7, 29), (11, 20), (29, 18), (41, 28), (49, 42), (43, 55),
                 (39, 63), (29, 65), (23, 60), (18, 61), (22, 51), (14, 45), (9, 41)],
    "hybrid": [(8, 22), (22, 11), (30, 15), (40, 15), (48, 34), (47, 47),
               (38, 52), (35, 64), (25, 67), (19, 59), (13, 59), (12, 49), (20, 41)],
}


class Grid:
    def __init__(self):
        self.rows = [["#1a2642"] * WIDTH for _ in range(HEIGHT)]

    def point(self, x, y, color):
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            self.rows[y][x] = color

    def ellipse(self, x, y, rx, ry, color):
        for row in range(y - ry, y + ry + 1):
            for col in range(x - rx, x + rx + 1):
                if ((col - x) / rx) ** 2 + ((row - y) / ry) ** 2 <= 1:
                    self.point(col, row, color)

    def polygon(self, vertices, color):
        edges = list(zip(vertices, vertices[1:] + vertices[:1]))
        low = max(0, min(y for _, y in vertices))
        high = min(HEIGHT, max(y for _, y in vertices) + 1)
        for row in range(low, high):
            intersections = []
            for (x1, y1), (x2, y2) in edges:
                if min(y1, y2) <= row + .5 < max(y1, y2):
                    intersections.append(x1 + (row + .5 - y1) * (x2 - x1) / (y2 - y1))
            intersections.sort()
            for a, b in zip(intersections[::2], intersections[1::2]):
                for col in range(round(a), round(b)):
                    self.point(col, row, color)

    def line(self, a, b, color, width=1):
        x1, y1 = a
        x2, y2 = b
        length = max(abs(x2 - x1), abs(y2 - y1), 1)
        for step in range(length + 1):
            x = round(x1 + (x2 - x1) * step / length)
            y = round(y1 + (y2 - y1) * step / length)
            for col in range(x, x + width):
                for row in range(y, y + width):
                    self.point(col, row, color)

    def star(self, x, y, color):
        self.line((x - 2, y), (x + 2, y), color)
        self.line((x, y - 2), (x, y + 2), color)
        self.point(x, y, "#fff1c5")

    def png(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        colors = {color: bytes.fromhex(color[1:]) for row in self.rows for color in set(row)}
        raw = b"".join(b"\0" + b"".join(colors[color] for color in row) for row in self.rows)
        header = struct.pack(">2I5B", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def meadow(grid, palette):
    for row in range(HEIGHT):
        color = "#1c2947" if row < 24 else "#253454" if row < 49 else "#313c5b" if row < 66 else "#314250"
        grid.rows[row][:] = [color] * WIDTH
    grid.ellipse(79, 20, 9, 9, "#746875")
    grid.ellipse(81, 18, 7, 7, "#b29e94")
    grid.ellipse(84, 15, 6, 6, "#1c2947")
    for x, y in [(8, 14), (14, 34), (22, 5), (31, 20), (38, 10), (49, 27), (55, 8), (60, 18),
                 (69, 5), (91, 6), (98, 19), (90, 43), (75, 35), (65, 45), (12, 48), (37, 38)]:
        grid.point(x, y, "#8998a4")
    for x, y in [(17, 18), (41, 15), (65, 29), (95, 32)]:
        grid.star(x, y, "#d1c395")
    grid.polygon([(0, 67), (0, 57), (12, 51), (22, 53), (34, 60), (45, 63), (56, 58),
                  (74, 52), (87, 54), (104, 61), (104, 75), (0, 75)], "#344f5a")
    grid.polygon([(0, 70), (15, 63), (24, 65), (39, 72), (65, 72), (79, 63), (98, 58), (104, 60),
                  (104, 88), (0, 88)], "#203b41")
    for x in range(0, WIDTH, 3):
        y = 85 - round(5 * sin(x * .16))
        grid.line((x, y), (x + 1, HEIGHT - 1), "#325349")
        if x % 9 == 0:
            grid.point(x + 1, y - 1, palette[1])


def caterpillar(grid):
    leaf = [(14, 70), (22, 63), (36, 61), (54, 64), (77, 65), (92, 60),
            (88, 72), (78, 78), (60, 81), (39, 80), (26, 77)]
    grid.polygon(leaf, OUTLINE)
    grid.polygon([(20, 70), (36, 65), (56, 68), (76, 69), (87, 64), (82, 73),
                  (76, 76), (54, 78), (38, 76)], "#4b8568")
    grid.line((22, 71), (78, 72), "#85be73", 2)
    for x, y, radius in [(33, 58, 7), (43, 58, 8), (54, 56, 9), (65, 50, 12)]:
        grid.ellipse(x, y, radius + 2, radius + 2, OUTLINE)
        grid.ellipse(x, y - 1, radius, radius, "#459669")
        grid.ellipse(x - 1, y - 3, radius - 2, radius - 3, "#8bc575")
        grid.line((x - 3, y - radius + 3), (x + 2, y - radius + 3), "#d6e487", 2)
    for x, end in [(60, (55, 30)), (67, (72, 28))]:
        grid.line((x, 39), end, OUTLINE, 2)
        grid.ellipse(*end, 2, 2, "#ffdc8d")
    for x in (63, 71):
        grid.ellipse(x, 50, 2, 3, OUTLINE)
        grid.point(x + 1, 49, "#fff3c0")
    grid.line((67, 54), (69, 54), "#263649")
    grid.point(59, 54, "#ffba8d")
    grid.point(74, 54, "#ffba8d")
    grid.star(81, 45, "#ede499")


def cocoon(grid, palette):
    dark, base, light, glow, top = palette
    grid.line((14, 11), (81, 19), "#644f5a", 4)
    grid.line((53, 18), (52, 26), "#d4ae76", 2)
    outline = [(49, 25), (56, 25), (63, 33), (68, 49), (62, 61), (54, 72),
               (47, 65), (39, 56), (37, 44), (41, 31)]
    grid.polygon(outline, OUTLINE)
    grid.polygon([(49, 28), (55, 28), (60, 35), (65, 49), (57, 65), (54, 68),
                  (47, 62), (41, 54), (40, 44), (44, 33)], dark)
    grid.polygon([(47, 31), (55, 30), (61, 43), (62, 51), (52, 60), (45, 54), (42, 45)], base)
    for x, y in [(44, 35), (42, 43), (43, 51), (48, 59)]:
        grid.line((x, y + 4), (x + 12, y), light, 2)
    grid.line((50, 32), (53, 42), glow, 2)
    grid.star(74, 43, top)
    grid.star(29, 52, light)


def butterfly(grid, shape, palette):
    dark, base, light, glow, top = palette
    wing = WINGS[shape]
    for mirror in (False, True):
        if mirror and shape == "hybrid":
            dark, base, light, glow, top = PALETTES["aqua"] if palette != PALETTES["aqua"] else PALETTES["violet"]
        flip = lambda pair: (WIDTH - 1 - pair[0], pair[1]) if mirror else pair
        for ratio, color in ((1.0, OUTLINE), (.93, dark), (.81, base), (.65, light)):
            vertices = [(round(49 + (x - 49) * ratio), round(41 + (y - 41) * ratio)) for x, y in wing]
            grid.polygon([flip(point) for point in vertices], color)
        grid.line(flip((14, 25)), flip((47, 42)), glow, 2)
        grid.line(flip((22, 56)), flip((46, 44)), dark, 2)
        grid.ellipse(*flip((31, 29)), 5, 5, dark)
        grid.ellipse(*flip((31, 28)), 3, 3, glow)
        grid.star(*flip((22, 21)), top)
        grid.ellipse(*flip((32, 53)), 3, 3, top)
        grid.point(*flip((26, 50)), glow)
        if shape == "athlete":
            grid.line(flip((10, 57)), flip((21, 54)), glow)
            grid.line(flip((12, 62)), flip((21, 60)), light)
        if shape == "explorer":
            grid.line(flip((23, 39)), flip((38, 31)), dark)
            grid.line(flip((29, 45)), flip((38, 57)), glow)
    grid.ellipse(52, 45, 5, 16, OUTLINE)
    grid.ellipse(52, 44, 3, 14, glow)
    grid.ellipse(52, 30, 6, 6, OUTLINE)
    grid.ellipse(52, 29, 4, 4, top)
    grid.line((50, 27), (42, 19), OUTLINE, 2)
    grid.line((54, 27), (61, 19), OUTLINE, 2)
    grid.point(42, 19, glow)
    grid.point(61, 19, glow)
    grid.point(50, 29, OUTLINE)
    grid.point(54, 29, OUTLINE)


@lru_cache(maxsize=30)
def render(shape="caterpillar", palette="forest"):
    if shape not in {"caterpillar", "cocoon", *WINGS} or palette not in PALETTES:
        raise ValueError("Sprite inexistente.")
    palette = PALETTES["forest" if shape == "caterpillar" else palette]
    grid = Grid()
    meadow(grid, palette)
    if shape == "caterpillar":
        caterpillar(grid)
    elif shape == "cocoon":
        cocoon(grid, palette)
    else:
        butterfly(grid, shape, palette)
    return grid.png()


def validate_sprite(spec):
    if not isinstance(spec, dict):
        raise ValueError("La forma libre necesita un dibujo en píxeles.")
    colors, rows = spec.get("colors"), spec.get("rows")
    if not isinstance(colors, list) or not 1 <= len(colors) <= 16 or any(
        not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in colors
    ):
        raise ValueError("Usá de uno a dieciséis colores en formato #RRGGBB.")
    if not isinstance(rows, list) or not 8 <= len(rows) <= 48 or not isinstance(rows[0], str):
        raise ValueError("El dibujo necesita de 8 a 48 filas.")
    width = len(rows[0])
    symbols = "0123456789abcdef"[:len(colors)] + "."
    if not 8 <= width <= 48 or any(
        not isinstance(row, str) or len(row) != width or any(cell not in symbols for cell in row)
        for row in rows
    ) or all(set(row) <= {"."} for row in rows):
        raise ValueError("Usá filas iguales de 8 a 48 píxeles, índices hexadecimales y punto para transparencia.")
    return {"colors": [color.lower() for color in colors], "rows": rows}


@lru_cache(maxsize=30)
def render_custom(colors, rows, palette):
    grid = Grid()
    meadow(grid, PALETTES[palette])
    width, height = len(rows[0]), len(rows)
    scale = min(80 // width, 65 // height)
    left, top = (WIDTH - width * scale) // 2, (80 - height * scale) // 2
    for y, row in enumerate(rows):
        for x, symbol in enumerate(row):
            if symbol == ".":
                continue
            color = colors[int(symbol, 16)]
            for dy in range(scale):
                for dx in range(scale):
                    grid.point(left + x * scale + dx, top + y * scale + dy, color)
    return grid.png()
