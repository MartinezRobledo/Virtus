"""Vistas locales de checkpoints, bandeja y personaje."""
from html import escape
from urllib.parse import quote
from uuid import uuid4

from . import checkpoints, companion, store


def shell(title, current, body):
    sections = [("/", "Panel"), ("/trayecto", "Checkpoints"), ("/bandeja", "Bandeja"),
                ("/personaje", "Personaje"), ("/acerca-de", "Acerca de")]
    links = []
    for path, label in sections:
        active = ' aria-current="page"' if current == path else ""
        links.append(f'<a href="{path}"{active}>{label}</a>')
    nav = "".join(links)
    return f"""<!doctype html><html lang="es-AR">
    <head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
      <title>{title} · Virtus</title><link rel="stylesheet" href="/style.css"></head>
    <body><header class="bar"><div class="shell bar-inner">
      <a class="brand" href="/"><span class="logo" aria-hidden="true">V</span> Virtus</a>
      <nav aria-label="Secciones">{nav}</nav></div></header>
    <main class="shell journey">{body}</main></body></html>"""


def notice(saved, error):
    if error:
        return f'<p class="notice error" role="alert">{escape(error)}</p>'
    if saved:
        return '<p class="notice" role="status">Respuesta guardada.</p>'
    return ""


def fields(token, **values):
    return "".join(f'<input type="hidden" name="{key}" value="{escape(value)}">'
                   for key, value in {"csrf": token, "event_id": str(uuid4()), **values}.items())


def render_checkpoint(point, token, draft=None):
    kind, status, spec = point["kind"], point["status"], point["spec"]
    badge = checkpoints.LABELS[status]
    if status == "verified":
        badge = {"learning": "Evaluación aprobada", "physical": "Validado con mediciones",
                 "money": "Alcanzado según tu informe", "subjective": "Reflexión coherente"}[kind]
    terminal = ' · Final' if point["final"] else ""
    parts = [f"""<article class="card checkpoint">
        <div class="card-header"><span class="record-kind">{checkpoints.KINDS[kind]}{terminal}</span>
        <span class="version">{badge}</span></div>
        <h3>{escape(point["title"])}</h3>
        <p class="journey-meta">{escape(point["goal_title"])} · Abre el {point["opens"]} · Previsto para el {point["due"]}</p>
        <p class="preserve-lines">{escape(point["prompt"])}</p>"""]
    if kind == "learning":
        criteria = "".join(f'<li>{escape(item)}</li>' for item in spec["criteria"])
        parts.append(f'<details><summary>Criterios de corrección</summary><ul>{criteria}</ul>'
                     f'<p>Nota mínima {spec["pass_score"]}/100.</p></details>')
    if kind == "physical":
        label, unit = checkpoints.METRICS[spec["feed"]]
        direction = "al menos" if spec["direction"] == "at_least" else "como máximo"
        subject = f' · {escape(spec["subject"])}' if spec["subject"] else ""
        parts.append(f'<p>{label}{subject} · {direction} {spec["target"]:g} {unit} durante {spec["days"]} días consecutivos.</p>')
        evidence = "".join(f'<li>{row["day"]} · {row["value"]:g} {unit}</li>' for row in point["evidence"])
        if evidence:
            parts.append(f'<details><summary>Mediciones usadas</summary><ul>{evidence}</ul></details>')
    attempt = point["attempt"]
    if attempt:
        response = escape(attempt["body"])
        if attempt["report"]:
            parts.append(f'<p><strong>Tu informe</strong> · {checkpoints.REPORTS[attempt["report"]]}</p>')
        if status == "in_review":
            parts.append("<p>Tu respuesta está guardada. La revisión aparecerá cuando el agente vuelva a conectarse.</p>")
        if response:
            parts.append(f'<details><summary>Ver tu última respuesta</summary><p class="preserve-lines">{response}</p></details>')
        if attempt["feedback"]:
            score = f' · {attempt["score"]}/100' if attempt["score"] is not None else ""
            parts.append(f'<div class="agent-note"><strong>Devolución del agente{score}</strong>'
                         f'<p class="preserve-lines">{escape(attempt["feedback"])}</p></div>')
    can_submit = (kind != "physical" and not point["archived"] and status not in {"scheduled", "in_review"}
                  and (status != "verified" or kind == "money"))
    if can_submit:
        draft = draft or {}
        options = ""
        if kind == "money" or (kind == "subjective" and point["final"]):
            chosen = draft.get("report") or (attempt and attempt["report"]) or "progress"
            choices = "".join(f'<option value="{key}"{" selected" if chosen == key else ""}>{label}</option>'
                              for key, label in checkpoints.REPORTS.items())
            options = f'<label>¿Cómo viene este hito?<select name="report">{choices}</select></label>'
        label = {"learning": "Resolución", "money": "Contexto opcional", "subjective": "Tu reflexión"}[kind]
        required = "" if kind == "money" else "required"
        form = f"""<form method="post" action="/trayecto">
          {fields(token, checkpoint_id=point["id"], goal_id=point["goal_id"])}{options}
          <label>{label}<textarea name="body" rows="5" maxlength="8000" {required}>{escape(draft.get("body", ""))}</textarea></label>
          <button class="button primary" type="submit">Guardar respuesta</button></form>"""
        parts.append(f'<details><summary>Actualizar mi informe</summary>{form}</details>' if status == "verified" else form)
    return "".join(parts) + "</article>"


def journey(token, goal_id=None, saved=False, error="", draft=None):
    day = store.now().date().isoformat()
    points = checkpoints.list_checkpoints(day, goal_id)
    cards = "".join(render_checkpoint(point, token, draft if draft and draft.get("checkpoint_id") == point["id"] else None)
                    for point in points)
    back = '<a class="button" href="/trayecto">Ver todos los objetivos</a>' if goal_id else ""
    if not cards:
        cards = '<p class="card">Cuando el agente publique un checkpoint, vas a poder seguirlo desde acá.</p>'
    return shell("Checkpoints", "/trayecto", f"""
        <div class="journey-intro"><h1>Checkpoints</h1>
          <p>Probá lo que aprendiste, revisá tus mediciones o contá cómo venís con un objetivo.</p>{back}
        </div>{notice(saved,error)}<div class="journey-stack">{cards}</div>""")


def inbox(token, saved=False, error="", draft=None):
    cards = []
    for item in companion.threads():
        kind = "Pregunta del agente" if item["kind"] == "question" else "Comentario del agente"
        goal = f' · {escape(item["goal_title"])}' if item["goal_title"] else ""
        reply = item["reply"]
        context = (f'<blockquote>{escape(item["in_reply_to"])}</blockquote>' if item.get("in_reply_to") else "")
        if reply:
            state = "Respuesta atendida por el agente" if reply["handled_at"] else "Respuesta guardada"
            action = f'<p class="journey-meta">{state}</p><p class="preserve-lines">{escape(reply["body"])}</p>'
        else:
            pending = draft.get("reply_to") == item["id"] if draft else False
            text = escape(draft.get("body", "")) if pending else ""
            action = f"""<form method="post" action="/bandeja">{fields(token, reply_to=item["id"])}
                <label>Tu respuesta<textarea name="body" rows="3" maxlength="5000" required>{text}</textarea></label>
                <button class="button primary" type="submit">Responder</button></form>"""
        cards.append(f"""<article class="card checkpoint"><p class="record-kind">{kind}{goal} · {item["created_at"][:10]}</p>
          {context}<p class="preserve-lines">{escape(item["body"])}</p>{action}</article>""")
    content = "".join(cards) or '<p class="card">Por acá van a aparecer las preguntas y comentarios que deje el agente.</p>'
    return shell("Bandeja", "/bandeja", f"""
      <div class="journey-intro"><h1>Bandeja</h1><p>Respondé cuando te quede cómodo. El agente retoma el hilo al conectarse.</p></div>
      {notice(saved,error)}<div class="journey-stack">{content}</div>""")


def character():
    data = companion.character()
    profile = data["profile"]
    title = escape(profile["title"]) if profile else "Tu personaje"
    description = (escape(profile["summary"]) if profile else
                   "Tu personaje se construye a medida que completás hitos de tus objetivos reales.")
    stat_cards = []
    for stat in data["stats"]:
        progress = stat["xp"] % data["xp_per_level"]
        count = stat["verified"]
        validated = "1 hito validado" if count == 1 else f"{count} hitos validados"
        stat_cards.append(f"""<article class="card character-stat">
          <div class="card-header"><h3>{stat["name"]}</h3><span class="version">Nivel {stat["level"]}</span></div>
          <progress value="{progress}" max="{data["xp_per_level"]}" aria-label="Experiencia de {stat["name"]}"></progress>
          <p>{stat["xp"]} XP · {validated}</p></article>""")
    evidence = "".join(
        f'''<li><a href="/trayecto?goal={quote(point["goal_id"], safe="")}">{escape(point["title"])}</a>
            <span>{checkpoints.KINDS[point["kind"]]} · {point["validated_day"]}</span></li>'''
        for point in data["verified"]
    ) or "<li>Los primeros hitos validados van a aparecer acá.</li>"
    return shell("Personaje", "/personaje", f"""
      <section class="character-hero"><p class="character-rank">Nivel {data["level"]}</p><h1>{title}</h1><p>{description}</p>
        <progress value="{data["xp_in_level"]}" max="{data["xp_per_level"]}" aria-label="Experiencia hacia el próximo nivel"></progress>
        <p>{data["xp"]} XP en total · {data["xp_in_level"]}/{data["xp_per_level"]} para el próximo nivel</p></section>
      <section class="character-stats" aria-label="Estadísticas del personaje">{"".join(stat_cards)}</section>
      <section class="card checkpoint character-evidence"><h2>De dónde viene tu experiencia</h2>
        <p>Cada checkpoint validado suma {data["xp_per_checkpoint"]} XP a su estadística. Los reintentos mantienen el mismo hito.</p>
        <ul>{evidence}</ul><a class="button" href="/trayecto">Ver checkpoints</a></section>""")
