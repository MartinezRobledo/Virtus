"""Recorridos en el panel, con un trazado local sin servicios de mapas."""
from datetime import datetime
from html import escape
from math import cos, radians

from . import routes, store


def sketch(points):
    lat0, lon0 = points[0]
    projected = [(((lon - lon0 + 180) % 360 - 180) * cos(radians(lat0)), lat - lat0)
                 for lat, lon in points]
    xs, ys = zip(*projected)
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    scale = min(360 / max(width, 1e-9), 136 / max(height, 1e-9))
    x_center, y_center = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    drawing = [(192 + (x - x_center) * scale, 80 - (y - y_center) * scale) for x, y in projected]
    positions = " ".join(f"{x:.1f},{y:.1f}" for x, y in drawing)
    start, end = drawing[0], drawing[-1]
    return f'''<svg class="route-sketch" viewBox="0 0 384 160" role="img" aria-label="Trazado del recorrido">
      <polyline points="{positions}" fill="none" stroke="#315745" stroke-width="2.5" stroke-linecap="round"
        stroke-linejoin="round"/>
      <circle cx="{start[0]:.1f}" cy="{start[1]:.1f}" r="4" fill="#315745"><title>Inicio</title></circle>
      <circle cx="{end[0]:.1f}" cy="{end[1]:.1f}" r="4" fill="#a34e35"><title>Fin</title></circle>
      </svg>'''


def render(day, arrivals):
    cards = []
    for route in routes.for_day(day):
        start = datetime.fromtimestamp(route["start_ms"] / 1000, store.ZONE)
        end = datetime.fromtimestamp(route["end_ms"] / 1000, store.ZONE)
        cards.append(f'''<details class="route-card"><summary>{escape(route["title"])}
            · {start:%H:%M} a {end:%H:%M} · {route["distance_km"]:g} km aprox.</summary>
            {sketch(route["points"])}<p>● Inicio · punto rojo al terminar</p>
            </details>''')
    places = "".join(f'<li>{place["latitude"]:.3f}, {place["longitude"]:.3f} · {place["days"]} días '
                     f'· {", ".join(place["periods"])}</li>'
                     for place in arrivals)
    context = (f'<details><summary>Llegadas repetidas en los últimos 30 días</summary>'
               f'<p>Zonas aproximadas donde terminaste recorridos en días distintos.</p><ul>{places}</ul></details>'
               if places else "")
    return ('''<section id="recorridos" class="card"><div class="card-header"><h2>Recorridos</h2></div>'''
            + ("".join(cards) or '<p class="history-empty">Sin recorridos compartidos para esta fecha.</p>')
            + context + "</section>")
