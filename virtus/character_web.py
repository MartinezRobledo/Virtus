"""El personaje como resumen del estado y el recorrido de Virtus."""
from datetime import date
from html import escape
from urllib.parse import quote, urlencode

from . import character, checkpoints
from .journey_web import shell

FORM_NAMES = {"caterpillar": "Oruga", "cocoon": "Capullo", **character.SHAPES}
STAT_ICONS = {"skill": "◇", "state": "◒", "interest": "✧"}


def form_name(avatar):
    return avatar.get("name") or FORM_NAMES[avatar["shape"]]


def portrait_image(avatar, *, css=""):
    shape = avatar["shape"]
    query = {"snapshot": avatar["snapshot_id"]} if shape == "custom" else {"form": shape, "palette": avatar["palette"]}
    url = "/personaje/sprite.png?" + urlencode(query)
    return (f'<img class="pixel-portrait {css}" src="{escape(url)}" width="104" height="88" '
            f'alt="{escape(form_name(avatar))} en pixel art">')


def spotlight(data, planning):
    avatar = data["avatar"]
    title = escape(data["portrait"]["title"]) if data["portrait"] else FORM_NAMES[avatar["shape"]]
    return f"""<a class="character-spotlight" href="/personaje">
      {portrait_image(avatar)}
      <div><span>Tu personaje · Nivel {data["level"]}</span><strong>{title}</strong>
        <p>{planning["phase"]} · {len(data["stats"])} estadísticas descubiertas</p></div>
      <span class="character-arrow" aria-hidden="true">↗</span></a>"""


def describe_value(value, unit):
    integer, fraction = f"{value:,.2f}".split(".")
    fraction = fraction.rstrip("0")
    number = integer.replace(",", ".") + (f",{fraction}" if fraction else "")
    return number + ("" if unit == "/100" else " ") + unit


def chart(stat):
    series = stat["trajectory"]
    if len(series) < 2:
        return ""
    minimum = min(item["value"] for item in series)
    maximum = max(item["value"] for item in series)
    first = date.fromisoformat(series[0]["day"])
    span = (date.fromisoformat(series[-1]["day"]) - first).days
    points = [(6 + ((date.fromisoformat(item["day"]) - first).days * 148 / span),
               30 - ((item["value"] - minimum) / (maximum - minimum or 1) * 22))
              for item in series]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    markers = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5"/>' for x, y in points)
    label = " · ".join(f'{item["day"]}: {describe_value(item["value"], stat["reading"]["unit"])}' for item in series)
    return f'''<svg class="stat-chart" viewBox="0 0 160 36" role="img" aria-label="{escape(label)}">
      <polyline points="{line}" fill="none" stroke="currentColor" stroke-width="1.6"/>{markers}</svg>'''


def stat_card(stat):
    reading = stat["reading"]
    kind = character.STAT_KINDS[stat["kind"]]
    comparison = stat["comparison"]
    if reading:
        value = describe_value(reading["value"], reading["unit"])
        label = "Último dato disponible" if stat["state"] == "dato anterior" else "Dato"
        when = f'{label} del {reading["day"]}'
        gauge = (f'<progress value="{reading["value"]}" max="100" aria-label="{escape(stat["name"])}"></progress>'
                 if reading["unit"] == "/100" else "")
    elif stat["state"] == "interpretada":
        value = stat["assessment"]
        when = f'Interpretación del agente · {max(item["day"] for item in stat["evidence"])}'
        gauge = ""
    else:
        value = stat["state"].capitalize()
        when = "Evidencia cualitativa" if stat["evidence"] else "Falta confirmar la evidencia"
        gauge = ""
    trend = ""
    if comparison:
        change = comparison["delta"]
        baseline = describe_value(comparison["value"], reading["unit"])
        if change:
            trend = f' · {"+" if change > 0 else "−"}{abs(change):g} desde {baseline}'
        else:
            trend = f' · Se mantiene en {baseline}'
    sources = evidence_list(stat["evidence"])
    return f"""<article class="rpg-stat">
      <div class="rpg-stat-header"><span aria-hidden="true">{STAT_ICONS[stat["kind"]]}</span><p>{kind}</p></div>
      <h3>{escape(stat["name"])}</h3><strong class="rpg-stat-value">{escape(value)}</strong>{gauge}
      <p class="rpg-meta">{escape(when + trend)}</p>{chart(stat)}<p>{escape(stat["summary"])}</p>{sources}</article>"""


def evidence_list(items):
    labels = {"checkpoint": "Checkpoint validado", "measurement": "Medición", "goal": "Objetivo declarado",
              "context": "Nota de contexto", "dialogue": "Respuesta en la bandeja"}
    rows = []
    for item in items:
        title = escape(item["title"])
        if item.get("goal_id"):
            ref = quote(item["goal_id"], safe="")
            title = f'<a href="/trayecto?goal={ref}">{title}</a>'
        # La referencia de una nota basta para mostrar su procedencia sin copiarla a la ficha.
        detail = item.get("detail") if item["kind"] not in {"context", "dialogue"} else None
        value = (f' · {describe_value(item["value"], item["unit"])}'
                 if item.get("value") is not None else "")
        rows.append(f'<li>{title}<small>{labels[item["kind"]]} · {item["day"]}{escape(value)}'
                    f'{f" · {escape(detail)}" if detail else ""}</small></li>')
    if not rows:
        return ""
    return f'<details><summary>Ver evidencia</summary><ul>{"".join(rows)}</ul></details>'


def stats_section(stats):
    if stats:
        return f'<div class="rpg-stat-grid">{"".join(stat_card(stat) for stat in stats)}</div>'
    return """<div class="rpg-unknown"><span aria-hidden="true">?</span><div><h3>Estadísticas por descubrir</h3>
      <p>Van a tomar forma con tus objetivos, lo que practicás y la evidencia de cómo te está yendo.</p></div></div>"""


def state_section(planning, pending_questions):
    coverage = planning["coverage"][-7:]
    observed = sum(bool(day["feeds"]) for day in coverage)
    priority = next((goal for goal in planning["goals"] if goal["id"] == planning["priority_id"]), None)
    focus = (f'<strong>{escape(priority["title"])}</strong>' if priority else '<strong>Sin objetivo prioritario</strong>')
    if priority:
        next_step = priority.get("checkpoints", {}).get("next")
        if next_step:
            link = quote(priority["id"], safe="")
            focus += f'<small><a href="/trayecto?goal={link}">{escape(next_step["title"])} · {next_step["due"]}</a></small>'
    estimate = planning["energy"]
    preferred = estimate["preferred_period"]
    recovery = estimate["recovery"]
    signals = (f'{len(recovery)} señales de recuperación hoy' if recovery else "Recuperación por descubrir")
    if estimate["recovery_caution"]:
        signals = "Dos o más señales se apartaron de tu referencia"
    day_cells = []
    for item in coverage:
        classes = "has-evidence" if item["feeds"] else ""
        title = "Con mediciones" if item["feeds"] else "Sin mediciones"
        day_cells.append(f'<span class="{classes}" title="{item["day"]} · {title}" aria-label="{item["day"]} · {title}">'
                         f'{item["day"][-2:]}</span>')
    questions = "Ver bandeja" if not pending_questions else f"Ver bandeja · {pending_questions} sin responder"
    return f"""<section class="rpg-panel rpg-state" aria-labelledby="life-title">
      <h2 id="life-title">Tu momento actual</h2>
      <dl><div><dt>Fase de Virtus</dt><dd><strong>{planning["phase"]}</strong>
        <small>{escape(planning["observation_message"])}</small></dd></div>
        <div><dt>Objetivo prioritario</dt><dd>{focus}</dd></div>
        <div><dt>Ritmo y recuperación</dt><dd><strong>{signals}</strong>
          <small>{f"Franja con más actividad observada · {preferred}" if preferred else "Franja habitual por descubrir"}</small></dd></div>
        <div><dt>Últimos siete días</dt><dd><strong>{observed} de {len(coverage)} con mediciones</strong></dd></div></dl>
      <div class="rpg-week" aria-label="Cobertura de los últimos siete días">{"".join(day_cells)}</div>
      <div class="rpg-links"><a href="/#planificacion">Ver estado y objetivos</a><a href="/bandeja">{questions}</a></div>
      </section>"""


def timeline(data):
    cards = []
    for avatar in [*data["evolution"], {"shape": "caterpillar", "palette": "forest",
                    "title": "Oruga", "day": "", "reason": "El punto de partida de todos los personajes."}]:
        stamp = avatar["day"]
        when = f' · {stamp}' if stamp else ""
        cards.append(f"""<li>{portrait_image(avatar, css="timeline-thumb")}
          <div><strong>{escape(avatar["title"])}</strong><span>{escape(form_name(avatar))}{when}</span>
          <p>{escape(avatar["reason"])}</p></div></li>""")
    return f"""<section class="rpg-panel rpg-timeline"><h2>Evolución del personaje</h2><ol>{"".join(cards)}</ol></section>"""


def analysis_controls(token, analysis):
    stages = {"pending": "Esperando al agente", "running": "Analizando", "completed": "Análisis completado",
              "failed": "El análisis no se completó"}
    latest = (f'<p role="status"><strong>{stages[analysis["state"]]}</strong> · {escape(analysis["requested_at"][:10])}</p>'
              if analysis else "")
    summary = f'<p>{escape(analysis["summary"])}</p>' if analysis and analysis["summary"] else ""
    active = bool(analysis and analysis["state"] in {"pending", "running"})
    button = '<a class="button" href="/personaje#analisis">Ver estado</a>' if active else f"""
      <form action="/analisis" method="post">
        <input type="hidden" name="csrf" value="{escape(token)}">
        <button class="button primary" type="submit">Analizar ahora</button>
      </form>"""
    return f"""<section class="rpg-panel rpg-analysis" id="analisis">
      <div><h2>Revisión de Virtus</h2><p>Pedí una revisión de tus datos, objetivos y personaje.
        El análisis empieza cuando un agente toma la solicitud.</p>{latest}{summary}</div>{button}</section>"""


def page(data, planning, pending_questions, token, analysis):
    avatar = data["avatar"]
    form = escape(form_name(avatar))
    profile = data["portrait"]
    title = escape(profile["title"]) if profile else form
    summary = (escape(profile["summary"]) if profile else
               "La oruga es el punto de partida. El agente puede imaginar cualquier forma en pixel art a partir de lo que aprenda de vos.")
    legacy = data["profile"] if not profile else None
    earlier = (f'<p class="rpg-meta">Retrato anterior · {escape(legacy["title"])}</p>' if legacy else "")
    reviewed = f'<p class="rpg-meta">Ficha revisada el {profile["day"]}</p>' if profile else ""
    reason = f'<figcaption>{escape(avatar["reason"])}</figcaption>' if avatar.get("reason") else ""
    evidence = "".join(
        f'<li><a href="/trayecto?goal={quote(point["goal_id"], safe="")}">{escape(point["title"])}</a>'
        f'<small>{checkpoints.KINDS[point["kind"]]} · {point["validated_day"]}</small></li>'
        for point in data["verified"][:5]
    ) or "<li>Los checkpoints validados van a aparecer acá.</li>"
    return shell("Personaje", "/personaje", f"""
      <section class="rpg-hero">
        <figure class="rpg-art">{portrait_image(avatar)}{reason}</figure>
        <div class="rpg-identity"><p class="rpg-kicker">Tu personaje · Nivel {data["level"]}</p>
          <h1>{title}</h1><p class="rpg-form">{form if title != form else "Forma inicial" if avatar["shape"] == "caterpillar" else "Forma actual"}</p>
          <p class="rpg-description">{summary}</p>{earlier}{reviewed}
          <div class="rpg-xp"><progress value="{data["xp_in_level"]}" max="{data["xp_per_level"]}"
             aria-label="Experiencia hacia el próximo nivel"></progress>
          <p>{data["xp"]} XP en total · {data["xp_in_level"]}/{data["xp_per_level"]} hacia el próximo nivel</p></div>
        </div>
      </section>
      {analysis_controls(token, analysis)}
      <div class="rpg-dossier">
        <section class="rpg-panel rpg-attributes"><h2>Tus estadísticas</h2>{stats_section(data["stats"])}</section>
        {state_section(planning, pending_questions)}
        {timeline(data)}
        <section class="rpg-panel rpg-achievements"><h2>Hitos que te hicieron crecer</h2>
          <p>Cada checkpoint validado aporta {data["xp_per_checkpoint"]} XP.</p>
          <ul>{evidence}</ul><a class="button" href="/trayecto">Ver checkpoints</a></section>
      </div>""")
