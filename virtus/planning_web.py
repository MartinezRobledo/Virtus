"""Formularios y estado del ciclo personal."""
from html import escape
from uuid import uuid4

from . import habits


def controls(day, token, action, goal_id=None):
    goal = f'<input type="hidden" name="goal_id" value="{escape(goal_id)}">' if goal_id else ""
    return (
        f'<input type="hidden" name="csrf" value="{token}">'
        f'<input type="hidden" name="day" value="{day}">'
        f'<input type="hidden" name="action" value="{action}">{goal}'
    )


def field(label, name, *, kind="text", value="", limit=None, hint="", required=True, extra=""):
    required_attr = " required" if required else ""
    maxlength = f' maxlength="{limit}"' if limit else ""
    placeholder = f' placeholder="{escape(hint)}"' if hint else ""
    return (f'<label>{escape(label)}<input name="{name}" type="{kind}" value="{escape(str(value))}"'
            f'{maxlength}{placeholder}{required_attr} {extra}></label>')


def render_goal(goal, day, token, priority_id):
    title, unit = escape(goal["title"]), escape(goal["unit"])
    due = f' · Fecha deseada {goal["due"]}' if goal["due"] else ""
    evidence = goal["latest_evidence"]
    result = goal["reached"]
    projection = goal["estimate"]
    if result:
        explanation = f'Alcanzado el {result["day"]}. {result["value"]:g} {unit}. {escape(result["note"])}'
    else:
        when = f'Fecha estimada {projection}. ' if projection else ""
        explanation = when + escape(goal["estimate_reason"])
    latest = f'<p>Última medición del {evidence["day"]}. {escape(evidence["note"])}</p>' if evidence and not result else ""
    priority = '<span class="version">Prioridad actual</span>' if goal["id"] == priority_id else ""
    archived = goal["archived"]
    action = "restore" if archived else "archive"
    label = "Reactivar" if archived else "Archivar"
    review = goal["review"]
    recent = (f'<p>Última revisión del {review["day"]}. {habits.REVIEWS[review["outcome"]]}. '
              f'{escape(review["note"])}</p>') if review else ""
    actions = ""
    if not archived:
        outcomes = "".join(f'<option value="{key}">{value}</option>' for key, value in habits.REVIEWS.items())
        actions = f"""
          <details><summary>Cambiar prioridad o fecha deseada</summary><form method="post" action="/planning">
          {controls(day, token, "priority", goal["id"])}
          {field("Importancia de 1 a 5", "importance", kind="number", value=goal["importance"], extra='min="1" max="5"')}
          {field("Fecha deseada (opcional)", "due", kind="date", value=goal["due"] or "", required=False)}
          <button class="button" type="submit">Guardar prioridad</button>
          </form></details>
          <details><summary>Registrar medición del día</summary><form method="post" action="/planning">
          {controls(day, token, "evidence", goal["id"])}
          {field(f"Valor medido ({goal['unit']})", "value", kind="number", extra='step="any"')}
          {field("Evidencia de la medición", "evidence", limit=500, hint="Cómo lo comprobaste")}
          <button class="button" type="submit">Guardar evidencia</button>
          </form></details>
          <details><summary>Revisar el hábito del día</summary><form method="post" action="/planning">
          {controls(day, token, "review", goal["id"])}
          <label>Resultado<select name="outcome">{outcomes}</select></label>
          {field("Qué ayudó o qué dificultó el hábito", "review", limit=400)}
          <button class="button" type="submit">Guardar revisión</button>
          </form></details>"""
    return f"""
      <article class="goal">
        <h3>{title} {priority}</h3>
        <p>{escape(goal["reason"])}</p>
        <p>Importancia {goal["importance"]}/5{due} · {'Archivado' if archived else 'Activo'}</p>
        <p><strong>{goal["current"]:g} / {goal["target"]:g} {unit}</strong> · Inicio {goal["baseline"]:g} {unit}</p>
        <p>Criterio de logro · {escape(goal["criterion"])}</p><p>{explanation}</p>{latest}{recent}
        {actions}
        <form method="post" action="/planning">{controls(day, token, action, goal["id"])}
          <button class="text-button" type="submit">{label}</button>
        </form>
      </article>"""


def new_goal(day, token):
    definition = "".join((
        field("Objetivo", "title", limit=100),
        field("Por qué te importa", "reason", limit=240),
        field("Importancia de 1 a 5", "importance", kind="number", value=3, extra='min="1" max="5"'),
        field("Fecha deseada (opcional)", "due", kind="date", required=False, extra=f'min="{day}"'),
        field("Unidad de medida", "unit", limit=32, hint="páginas, minutos, sesiones"),
        field("Valor inicial", "baseline", kind="number", extra='step="any"'),
        field("Valor objetivo", "target", kind="number", extra='step="any"'),
        field("Cómo vas a comprobar el logro", "criterion", limit=240),
        field("Rutina que servirá de señal", "cue", limit=90, hint="Después de preparar el café"),
        field("Lugar", "place", limit=90, hint="En la mesa del comedor"),
        field("Acción mínima", "habit_action", limit=100, hint="Abrir el libro y leer una página"),
        field("Qué vas a dejar preparado o qué distracción vas a retirar", "setup", limit=220),
        field("Qué lo hará agradable o satisfactorio", "reward", limit=120),
    ))
    return f"""
      <details><summary>Agregar objetivo</summary>
        <form method="post" action="/planning">{controls(day, token, "goal", str(uuid4()))}
          {definition}<button class="button primary" type="submit">Guardar objetivo</button>
        </form>
      </details>"""


def render_planning(data, token, plan, message="", error=False):
    day = data["day"]
    today = data["today"] or {}
    inferred = data["energy"]
    periods = "".join(
        f'<div><dt>{entry["period"]}</dt><dd>{entry["level"] or "Sin estimación"}'
        f'<small>{entry["observed_days"]} días con actividad suficiente</small></dd></div>'
        for entry in inferred["periods"]
    )
    explanation = ("Confianza baja. Señal indirecta de actividad." if inferred["confidence"] == "baja"
                   else "Todavía faltan registros comparables en dos franjas.")
    sources = ", ".join(inferred["sources"])
    source_line = f"<p>Fuentes observadas · {sources}</p>" if sources else ""
    routines = ", ".join(f'{escape(item["routine"])} ({item["days"]} días)' for item in data["routines"])
    signals = ", ".join(f'{escape(item["app"])} ({item["days"]} días)' for item in data["signals"])
    stats = (
        (f"<p><strong>Rutinas repetidas</strong> {routines}</p>" if routines else "")
        + (f"<p><strong>Aplicaciones observadas en varios días</strong> {signals}</p>" if signals else "")
        + (f'<p><strong>Entorno más reciente</strong> {escape(data["recent_checkins"][0]["environment"])}</p>'
           if data["recent_checkins"] else "")
    )
    goals = "".join(render_goal(goal, day, token, data["priority_id"]) for goal in data["goals"])
    status = f'<p class="notice {"error" if error else ""}" role="status">{escape(message)}</p>' if message else ""
    proposal = ""
    if data["ready_to_plan"] and data["priority_id"]:
        button = "Refinar plan de esta fecha" if plan else "Generar plan para esta fecha"
        version = plan["version"] if plan else 0
        proposal = f"""
          <form method="post" action="/planning">{controls(day, token, "plan")}
          <input type="hidden" name="version" value="{version}">
          <button class="button primary" type="submit">{button}</button>
          </form>"""
    return f"""
      <section id="planificacion" class="card planning">
          <div class="card-header"><h2>Estado de Virtus</h2><span class="version">{data["phase"]}</span></div>
          {status}
          <p>Observación inicial · {min(data["observation_days"], data["required_days"])} de {data["required_days"]} días observados.</p>
          <h3>Energía estimada</h3>
          <p>{explanation}</p>
          <dl class="energy-periods">{periods}</dl>
          {source_line}
          {stats}
          <details><summary>Registrar rutina y entorno</summary>
            <form method="post" action="/planning">{controls(day, token, "checkin")}
              {field("Rutina que observaste", "routine", value=today.get("routine", ""), limit=240)}
              {field("Entorno físico", "environment", value=today.get("environment", ""), limit=360,
                      hint="Lugar, objetos visibles y distracciones")}
              <button class="button" type="submit">Guardar observación</button>
            </form>
          </details>
          <h3>Objetivos y prioridades</h3>
          <p>Virtus ordena los objetivos pendientes por importancia y luego por la fecha deseada más cercana.</p>
          {goals}{new_goal(day, token)}{proposal}
      </section>"""
