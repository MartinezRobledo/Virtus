"""Presentación del diagnóstico, objetivos y revisión del hábito."""
from html import escape
from datetime import date
from uuid import uuid4
from urllib.parse import quote

from . import habits, monitoring


def controls(day, token, action, goal_id=None):
    goal = f'<input type="hidden" name="goal_id" value="{escape(goal_id)}">' if goal_id else ""
    return (
        f'<input type="hidden" name="csrf" value="{token}">'
        f'<input type="hidden" name="day" value="{day}">'
        f'<input type="hidden" name="action" value="{action}">{goal}'
    )


def render_goal(goal, day, token):
    priority = f'<span class="version">Orden {goal["priority"]}</span>' if goal.get("priority") else ""
    reason = f'<p>{escape(goal["priority_reason"])}</p>' if priority else ""
    progress = goal.get("checkpoints")
    link = (f'<a class="button" href="/trayecto?goal={quote(goal["id"], safe="")}">'
            f'Checkpoints · {progress["verified"]}/{progress["total"]} validados</a>') if progress else ""
    numbers = ""
    if goal["unit"]:
        parts = []
        for key, label in (("baseline", "Inicio"), ("current", "Último registro"), ("target", "Meta")):
            value = goal[key]
            if value is not None:
                parts.append(f"{label} {value:g} {goal['unit']}")
        numbers = f"<p>{' · '.join(escape(part) for part in parts)}</p>"
    due = f'<p>Fecha expresada en el objetivo · {goal["due"]}</p>' if goal["due"] else ""
    basis = goal["estimate_basis"]
    date_info = (f'<p>Alcanzado el {goal["reached"]}, según los datos registrados.</p>' if goal["reached"]
                 else (f'<p>Fecha estimada · {goal["estimate"]}, si se mantiene el ritmo de {basis["days"]} días '
                       f'con evidencia hasta el {basis["latest_day"]}.</p>'
                       if goal["estimate"] else '<p>Fecha estimada · pendiente de una tendencia medible.</p>'))
    inferred = "<p>Meta inicial estimada a partir de la actividad observada.</p>" if goal["automatic_target"] else ""
    readings = "".join(f'<li>{entry["day"]} · {entry["value"]:g} {escape(goal["unit"])}</li>'
                       for entry in goal["evidence"])
    if readings:
        readings = f"<details><summary>Ver mediciones del conector</summary><ul>{readings}</ul></details>"
    outcome = goal["review"]
    recent = (f'<p>Revisión del hábito · {habits.REVIEWS[outcome["outcome"]]}. {escape(outcome["note"])}</p>'
              if outcome else "")
    archive_action = "restore" if goal["archived"] else "archive"
    archive_label = "Reactivar" if goal["archived"] else "Archivar"
    review = ""
    if not goal["archived"]:
        options = "".join(f'<option value="{key}">{value}</option>' for key, value in habits.REVIEWS.items())
        review = f"""
          <details><summary>Revisar el experimento del día</summary><form method="post" action="/planning">
          {controls(day, token, "review", goal["id"])}
          <label>Resultado<select name="outcome">{options}</select></label>
          <label>Qué ayudó o dificultó la acción
            <input name="review" maxlength="400" required>
          </label>
          <button class="button" type="submit">Guardar revisión</button>
          </form></details>"""
    return f"""
      <article class="goal">
        <h3>{escape(goal["title"])} {priority}</h3>
        <p><strong>{"Archivado" if goal["archived"] else goal["status"]}</strong></p>
        {reason}{numbers}{due}{inferred}<p>{escape(goal["criterion"])}</p>{date_info}{readings}{recent}{link}{review}
        <form method="post" action="/planning">{controls(day, token, archive_action, goal["id"])}
          <button class="text-button" type="submit">{archive_label}</button>
        </form>
      </article>"""


def render_planning(data, token, plan, message="", error=False):
    day = data["day"]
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
    signals = []
    for item in inferred["recovery"]:
        comparison = (f'valor habitual {item["usual"]:g} {item["unit"]} en {item["days"]} días'
                      if item["usual"] is not None else "registrando valores para tu referencia personal")
        signals.append(f'<li>{item["label"]} · {item["value"]:g} {item["unit"]} · {comparison}'
                       f'<small>{escape(item["source"])}</small></li>')
    recovery = ("<details open><summary>Descanso y recuperación de esta fecha</summary>"
                f'<ul>{"".join(signals)}</ul></details>') if signals else ""
    if inferred["recovery_caution"]:
        recovery += "<p>Dos o más señales se apartaron de tu referencia. La estimación de hoy es más conservadora.</p>"
    routines = "".join(
        f'<li><strong>{escape(item["label"])}</strong> · {item["period"]} · {item["days"]} días '
        f'<small>{monitoring.FEEDS[item["feed"]][0]}</small></li>'
        for item in data["routines"]
    )
    routine_summary = f"<ul>{routines}</ul>" if routines else "<p>Los patrones aparecen al repetirse en varios días.</p>"
    goals = "".join(render_goal(goal, day, token) for goal in data["goals"])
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
    environment = data["space"]
    days = data["coverage"]
    headings = "".join(f'<th scope="col">{date.fromisoformat(item["day"]):%d/%m}</th>' for item in days)
    coverage_rows = []
    for feed, (label, _) in monitoring.FEEDS.items():
        cells = "".join('<td class="has-data" aria-label="Con mediciones">●</td>' if feed in item["feeds"]
                        else '<td aria-label="Sin mediciones">–</td>' for item in days)
        coverage_rows.append(f'<tr><th scope="row">{label}</th>{cells}</tr>')
    return f"""
      <section id="planificacion" class="card planning">
          <div class="card-header"><h2>Estado de Virtus</h2><span class="version">{data["phase"]}</span></div>
          {status}
          <p>{escape(data["observation_message"])}</p>
          <p>Actividad registrada · {data["observation_days"]} de {data["required_days"]} días mínimos.</p>
          <details><summary>Cobertura de los últimos {len(days)} días</summary>
            <p>● Con mediciones · – Sin registros disponibles</p>
            <div class="coverage" tabindex="0" aria-label="Cobertura por fecha y fuente">
              <table><thead><tr><th scope="col">Fuente</th>{headings}</tr></thead>
                <tbody>{"".join(coverage_rows)}</tbody></table>
            </div>
            <p><a href="#monitoreo">Ver estado actual de los conectores</a></p>
          </details>
          <h3>Energía estimada</h3>
          <p>{explanation}</p>
          <dl class="energy-periods">{periods}</dl>
          {source_line}
          {recovery}
          <details><summary>Rutinas observadas por los conectores</summary>{routine_summary}</details>
          <p><a class="button" href="/entorno">Editar entorno 3D</a> · {environment["rooms"]} ambientes y {environment["objects"]} objetos</p>
          <h3>Objetivos y prioridades</h3>
          <p>Virtus ordena primero por fecha expresada, luego por disponibilidad de un indicador y antigüedad del objetivo.</p>
          <form method="post" action="/planning">{controls(day, token, "goal", str(uuid4()))}
            <label>¿Qué querés lograr?
              <input name="title" placeholder="Por ejemplo, caminar 8000 pasos diarios" maxlength="240" required>
            </label>
            <button class="button" type="submit">Agregar objetivo</button>
          </form>
          <p>Los primeros planes prueban distintas configuraciones. El esfuerzo empieza a subir de forma gradual cuando la rutina se sostiene.</p>
          {goals}{proposal}
      </section>"""
