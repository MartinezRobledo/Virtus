"""Interfaz local con HTML renderizado en el servidor."""
import argparse
import hmac
import json
import secrets
from datetime import date, datetime, timedelta
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

from . import (about_web, analysis_queue, character, character_web, checkpoints, companion, devices_web, habits, journey_web, monitoring,
               pixel_art, planning_web, route_web, space_web, spaces, store)

CSS = Path(__file__).with_name("style.css")
SPACE_JS = Path(__file__).with_name("space-editor.js")
DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def date_label(day):
    return f"{DAYS[day.weekday()]} {day.day} de {MONTHS[day.month - 1]}"


def render_plan(plan, last_day):
    if plan is None:
        last_plan = ""
        if last_day:
            label = date.fromisoformat(last_day).strftime("%d/%m/%Y")
            last_plan = f'<a href="/?day={last_day}#plan">Ver último plan · {label}</a>'
        return f"""
            <div class="empty">
                <span class="empty-mark" aria-hidden="true">◎</span>
                <h3>Aún no hay un plan publicado</h3>
                <p>Podés generarlo desde Estado de Virtus, una vez completado el diagnóstico inicial.</p>
                {last_plan}
            </div>
        """
    rows = []
    for item in plan["items"]:
        hour = escape(item["time"] or "Flexible")
        details = []
        if item["minutes"] is not None:
            details.append(f'{item["minutes"]} min')
        if item["goal"]:
            details.append(escape(item["goal"]))
        metadata = f'<small>{" · ".join(details)}</small>' if details else ""
        status = item["status"]
        habit = item.get("habit")
        design = ""
        if habit:
            labels = {"cue": "Después de", "place": "Lugar", "setup": "Preparación",
                      "reward": "Recompensa", "stage": "Etapa del plan", "energy_period": "Franja sugerida según actividad"}
            design = "<dl class='habit-design'>" + "".join(
                f'<div><dt>{label}</dt><dd>{escape(habit[key])}</dd></div>'
                for key, label in labels.items() if habit.get(key)
            ) + "</dl>"
        rows.append(f"""
            <li class="plan-item">
                <span class="hour">{hour}</span>
                <div class="description"><strong>{escape(item["title"])}</strong>{metadata}{design}</div>
                <span class="status {status}">{store.STATUSES[status]}</span>
            </li>
        """)
    return f'<p class="focus">{escape(plan["focus"])}</p><ol class="plan-list">{"".join(rows)}</ol>'


def render_history(records):
    if not records:
        return '<p class="history-empty">Todavía no hay registros para esta fecha.</p>'
    rows = []
    for entry in records:
        if entry["kind"] == "context":
            kind = "Contexto procesado" if entry["processed_at"] else "Contexto pendiente"
            if entry["source"] == "voice":
                kind += " · Voz"
        else:
            kind = "Actividad · Agente" if entry["source"] == "agent" else "Actividad · Manual"
        stamp = datetime.fromisoformat(entry["created_at"]).astimezone(store.ZONE).strftime("%d/%m · %H:%M")
        rows.append(f"""
            <li class="history-item">
                <div><span class="record-kind">{kind}</span><p>{escape(entry["body"])}</p></div>
                <span class="record-time">{stamp}</span>
            </li>
        """)
    return '<ul class="history-list">' + "".join(rows) + "</ul>"


def measurement_label(row):
    amount = row["amount"]
    if row["unit"] == "steps":
        return f"{int(amount):,} pasos".replace(",", ".")
    if row["unit"] == "bpm":
        return f"{amount:.0f} lpm" if row["feed"] == "health_resting_heart" else f"{amount:.0f} lpm promedio"
    if row["unit"] == "ms":
        return f"{amount:.1f} ms (RMSSD)"
    hours, remainder = divmod(int(amount), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} h {minutes:02} min"
    return f"{minutes} min" if minutes else f"{seconds} s"


def render_monitoring(day, current):
    readings = monitoring.day_summary(day)
    sources = monitoring.source_status()
    statuses = {}
    devices = {}
    for source in sources:
        key = source["feed"]
        devices[source["device"]] = source["name"]
        desktop = key in monitoring.DESKTOP_FEEDS
        max_age = 30 if desktop else 120
        measurement_age = 36 * 60 if key.startswith("health_") else max_age
        checked = source["received_ms"]
        measured = source["last_data_ms"]
        stamp = lambda value: (datetime.fromtimestamp(value / 1000, store.ZONE).strftime("%d/%m · %H:%M")
                               if value else "sin registro")
        waited = lambda value: (current.timestamp() - value / 1000) / 60 if value else float("inf")
        label = monitoring.STATES.get(source["state"], "Sin informe del conector")
        if checked and waited(checked) > max_age and source["state"] in {"ready", "empty"}:
            label = "Sin sincronización reciente"
        elif source["state"] == "ready" and waited(measured) > measurement_age:
            label = "Sin mediciones recientes"
        statuses.setdefault(key, []).append(
            f'<li>{escape(source["name"])} · {label} '
            f'<small>Última sincronización · {stamp(checked)}<br>'
            f'Última medición registrada · {stamp(measured)}</small></li>'
        )
    measurements = {}
    for row in readings:
        subject = {"afk": "Inactividad observada", "not-afk": "Actividad observada"}.get(
            row["subject"], row["subject"])
        device = devices.get(row["device"], row["device"])
        measurements.setdefault(row["feed"], []).append(
            f'<li><span>{escape(subject)}<small>{escape(device)}</small></span>'
            f'<strong>{measurement_label(row)}</strong></li>'
        )
    groups = []
    for feed, (title, _) in monitoring.FEEDS.items():
        values = measurements.get(feed, [])
        states = statuses.get(feed, ["<li>Sin conexión registrada</li>"])
        data = (f'<ul class="measurements">{"".join(values)}</ul>' if values
                else '<p class="history-empty">Sin mediciones para esta fecha.</p>')
        groups.append(f'<details class="monitor-source" {"open" if values else ""}>'
                      f'<summary>{title}</summary><ul class="source-status">{"".join(states)}</ul>'
                      f'{data}</details>')
    return "".join(groups)


def dashboard(day, token, *, notice="", error="", body="", kind="activity", entry_id=None,
              planning_message="", planning_error=False):
    current = store.now()
    today = current.date()
    day_string = day.isoformat()
    plan = store.get_plan(day_string)
    planning = habits.situation(day_string)
    last_day = store.last_plan_day(day_string) if plan is None else None
    records = store.entries(day_string, day_string)
    pending = store.pending_count()
    reviews = {goal["id"]: goal["review"] for goal in planning["goals"]
               if goal["review"] and goal["review"]["day"] == day_string}
    items = []
    if plan:
        for item in plan["items"]:
            review = reviews.get((item.get("habit") or {}).get("goal_id"))
            status = {"done": "observed", "missed": "skipped"}.get(review["outcome"]) if review else None
            items.append({**item, "status": status} if status else item)
        plan = {**plan, "items": items}
    observed = sum(item["status"] == "observed" for item in items)
    inferred = sum(item["status"] == "inferred" for item in items)
    timed = [item for item in items if item["time"] and item["status"] == "unknown"]
    hour = current.strftime("%H:%M")
    next_item = next((item for item in timed if day > today or (day == today and item["time"] >= hour)), None)
    upcoming = "" if next_item is None else (
        f'<p class="upcoming">Próxima actividad <strong>{escape(next_item["time"])} · '
        f'{escape(next_item["title"])}</strong></p>'
    )
    plan_version = ('<span class="version">Sin publicar</span>' if plan is None
                    else f'<span class="version">Versión {plan["version"]}</span>')
    notice_html = (
        f'<p class="notice {"error" if error else ""}" role="{"alert" if error else "status"}">'
        f'{escape(error or notice)}</p>' if error or notice else ""
    )
    previous = f'<a href="/?day={day - timedelta(days=1)}" aria-label="Día anterior">←</a>' if day > date(1900, 1, 1) else ""
    following = f'<a href="/?day={day + timedelta(days=1)}" aria-label="Día siguiente">→</a>' if day != date(9998, 12, 31) else ""
    label = "Hoy" if day == today else day.strftime("%d/%m/%Y")
    history = render_history(records)
    return f"""<!doctype html>
<html lang="es">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#f4f3ee">
    <title>Virtus · Mi día</title>
    <link rel="stylesheet" href="/style.css">
</head>
<body>
<header class="bar">
    <div class="shell bar-inner">
        <a class="brand" href="/" aria-label="Virtus, volver a hoy"><span class="logo" aria-hidden="true">V</span>Virtus</a>
        <nav aria-label="Secciones">
            <a href="/personaje">Personaje</a>            <a href="#planificacion">Estado y objetivos</a><a href="/entorno">Entorno 3D</a><a href="#plan">Plan</a><a href="#monitoreo">Monitoreo</a><a href="#historial">Historial</a><a href="/dispositivos">Dispositivos</a><a href="/acerca-de">Acerca de</a>
        </nav>
        <a class="button bar-action" href="#registro">＋ Registrar</a>
    </div>
</header>
<main class="shell">
    <section class="hero" aria-labelledby="titulo">
        <div>
            <p class="date">{date_label(day)}</p>
            <h1 id="titulo">Mi día</h1>
            {upcoming}
        </div>
        <div class="date-controls" aria-label="Cambiar día">
            {previous}<a href="/" aria-label="Volver a hoy">{label}</a>{following}
        </div>
    </section>
    {character_web.spotlight(character.overview(), planning)}
    <div class="layout">
        <div class="column">
            {planning_web.render_planning(planning, token, plan, planning_message, planning_error)}
            <section id="plan" class="card">
                <div class="card-header"><h2>Plan diario</h2>{plan_version}</div>
                {render_plan(plan, last_day)}
            </section>
            <section id="monitoreo" class="card">
                <div class="card-header"><h2>Monitoreo</h2></div>
                {render_monitoring(day_string, current)}
            </section>
            {route_web.render(day_string, planning["recurring_arrivals"])}
            <section id="historial" class="card">
                <div class="card-header"><h2>Historial</h2></div>
                {history}
            </section>
        </div>
        <div class="column">
            <section class="card">
                <h2>Tu trayecto</h2>
                <div class="journey-actions">
                    <a class="button" href="/trayecto">Checkpoints</a>
                    <a class="button" href="/bandeja">Bandeja</a>
                    <a class="button" href="/personaje">Personaje</a>
                </div>
            </section>
            <section id="progreso" class="card progress">
                <h2>Progreso del día</h2>
                <p class="total">{observed + inferred}<small> / {len(items)}</small></p>
                <p class="total-label">Actividades realizadas</p>
                <dl class="stats">
                    <div><dt><span class="dot observed"></span> Observadas</dt><dd>{observed}</dd></div>
                    <div><dt><span class="dot inferred"></span> Inferidas</dt><dd>{inferred}</dd></div>
                    <div><dt><span class="dot unknown"></span> Sin evidencia</dt><dd>{sum(item["status"] == "unknown" for item in items)}</dd></div>
                    <div><dt><span class="dot skipped"></span> Omitidas</dt><dd>{sum(item["status"] == "skipped" for item in items)}</dd></div>
                </dl>
            </section>
            <section id="registro" class="card">
                <div class="card-header"><h2>Registrar</h2></div>
                {notice_html}
                <form method="post" action="/entries#registro">
                    <input type="hidden" name="csrf" value="{token}">
                    <input type="hidden" name="day" value="{day_string}">
                    <input type="hidden" name="entry_id" value="{escape(entry_id or str(uuid4()))}">
                    <label for="kind">Tipo de registro</label>
                    <select id="kind" name="kind">
                        <option value="activity" {"selected" if kind == "activity" else ""}>Actividad</option>
                        <option value="context" {"selected" if kind == "context" else ""}>Nota de contexto</option>
                    </select>
                    <label for="body">Descripción</label>
                    <textarea id="body" name="body" placeholder="¿Qué hiciste o qué cambió?" required maxlength="2000" rows="3">{escape(body)}</textarea>
                    <button class="button primary" type="submit">Guardar registro <span aria-hidden="true">↗</span></button>
                </form>
                <p class="pending">Notas pendientes de procesar <strong>{pending}</strong></p>
            </section>
        </div>
    </div>
</main>
<footer class="shell footer"><span><span class="dot observed"></span> Datos en este equipo</span><span>Virtus</span></footer>
</body>
</html>"""


class LocalServer(ThreadingHTTPServer):
    csrf = secrets.token_urlsafe(32)

    def verify_request(self, request, client_address):
        request.settimeout(10)
        return super().verify_request(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server_version = "Virtus"

    def send_content(self, content, mime="text/html; charset=utf-8", status=200, location=None):
        data = content.encode("utf-8") if isinstance(content, str) else content
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        js_policy = "; script-src 'self'" if urlsplit(self.path).path == "/entorno" else ""
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
                         + js_policy)
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        port = self.server.server_port
        if self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return True
        self.send_content("Dirección local inválida.", "text/plain; charset=utf-8", 400)
        return False

    def do_GET(self):
        if not self.valid_host():
            return
        url = urlsplit(self.path)
        if url.path == "/style.css":
            self.send_content(CSS.read_bytes(), "text/css; charset=utf-8")
        elif url.path == "/space-editor.js":
            self.send_content(SPACE_JS.read_bytes(), "text/javascript; charset=utf-8")
        elif url.path == "/trayecto":
            query = parse_qs(url.query)
            self.send_content(journey_web.journey(self.server.csrf, query.get("goal", [None])[0],
                                                  saved=query.get("saved") == ["1"]))
        elif url.path == "/bandeja":
            self.send_content(journey_web.inbox(self.server.csrf, saved=parse_qs(url.query).get("saved") == ["1"]))
        elif url.path == "/personaje":
            profile = character.overview()
            planning = habits.situation(store.now().date().isoformat())
            pending = sum(item["kind"] == "question" and not item["reply"] for item in companion.threads())
            self.send_content(character_web.page(profile, planning, pending, self.server.csrf, analysis_queue.latest()))
        elif url.path == "/personaje/sprite.png":
            query = parse_qs(url.query)
            try:
                snapshot_id = query.get("snapshot", [None])[0]
                sprite = (character.sprite_for(snapshot_id) if snapshot_id else
                          pixel_art.render(query.get("form", ["caterpillar"])[0], query.get("palette", ["forest"])[0]))
            except ValueError:
                self.send_content("Sprite inexistente.", "text/plain; charset=utf-8", 404)
            else:
                self.send_content(sprite, "image/png")
        elif url.path == "/acerca-de":
            self.send_content(about_web.page())
        elif url.path == "/dispositivos":
            self.send_content(devices_web.page(self.server.csrf))
        elif url.path == "/entorno":
            self.send_content(space_web.page(self.server.csrf, saved=parse_qs(url.query).get("saved") == ["1"]))
        elif url.path == "/entorno.json":
            self.send_content(json.dumps(spaces.spatial_context(), ensure_ascii=False, indent=2),
                              "application/json; charset=utf-8")
        elif url.path == "/":
            query = parse_qs(url.query)
            try:
                day = date.fromisoformat(store.day_key(query.get("day", [store.now().date().isoformat()])[0]))
            except ValueError:
                self.send_content("Fecha inválida.", "text/plain; charset=utf-8", 400)
                return
            notice = "Registro guardado." if query.get("saved") == ["1"] else ""
            planning_message = "Cambio guardado." if query.get("planning") == ["1"] else ""
            self.send_content(dashboard(day, self.server.csrf, notice=notice, planning_message=planning_message))
        else:
            self.send_content("Página inexistente.", "text/plain; charset=utf-8", 404)

    def do_POST(self):
        if not self.valid_host():
            return
        if self.path not in {"/entries", "/planning", "/entorno", "/trayecto", "/bandeja", "/analisis",
                             "/dispositivos", "/dispositivos/revocar"}:
            self.send_content("Página inexistente.", "text/plain; charset=utf-8", 404)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = 256 * 1024 if self.path in {"/entorno", "/trayecto", "/bandeja"} else 32768
            if not 1 <= size <= limit or self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError
            form = {key: values[0] for key, values in parse_qs(
                self.rfile.read(size).decode("ascii"), keep_blank_values=True, max_num_fields=24,
            ).items()}
        except (ValueError, UnicodeError):
            self.send_content("Formulario inválido.", "text/plain; charset=utf-8", 400)
            return
        if not hmac.compare_digest(form.get("csrf", "").encode(), self.server.csrf.encode()):
            self.send_content("Volvé a cargar Virtus antes de guardar.", "text/plain; charset=utf-8", 403)
            return
        if self.path == "/analisis":
            analysis_queue.request()
            self.send_content("", status=303, location="/personaje#analisis")
            return
        if self.path == "/dispositivos":
            try:
                issued = monitoring.pair(form.get("name", ""))
            except ValueError as error:
                self.send_content(devices_web.page(self.server.csrf, error=str(error)), status=422)
                return
            self.send_content(devices_web.page(self.server.csrf,
                                               issued={"id": issued[0], "token": issued[1]}))
            return
        if self.path == "/dispositivos/revocar":
            if not monitoring.revoke(form.get("device", "")):
                self.send_content(devices_web.page(self.server.csrf, error="No se encontró un dispositivo activo."), status=404)
                return
            self.send_content("", status=303, location="/dispositivos")
            return
        if self.path in {"/trayecto", "/bandeja"}:
            self.save_journey(form)
            return
        if self.path == "/entorno":
            self.save_space(form)
            return

        try:
            day = date.fromisoformat(store.day_key(form["day"]))
        except (KeyError, ValueError):
            self.send_content("Fecha inválida.", "text/plain; charset=utf-8", 400)
            return
        if self.path == "/planning":
            self.save_planning(day, form)
            return
        entry_id, kind, body = (form.get(key, "") for key in ("entry_id", "kind", "body"))
        try:
            store.save_entry(entry_id, kind, body, day.isoformat(), "manual")
        except ValueError as error:
            self.send_content(dashboard(day, self.server.csrf, error=str(error), body=body,
                                        kind=kind, entry_id=entry_id), status=422)
            return
        self.send_content("", status=303, location=f"/?day={day}&saved=1#registro")

    def save_journey(self, form):
        is_checkpoint = self.path == "/trayecto"
        goal_id = form.get("goal_id")
        try:
            if is_checkpoint:
                checkpoints.submit(form["event_id"], form["checkpoint_id"], form.get("body", ""),
                                   form.get("report") or None)
            else:
                companion.message(form["event_id"], form.get("body", ""), kind="reply", author="user",
                                  reply_to=form["reply_to"])
        except (ValueError, KeyError) as error:
            message = str(error) if isinstance(error, ValueError) else "Completá los datos del formulario."
            page = (journey_web.journey(self.server.csrf, goal_id, error=message, draft=form) if is_checkpoint else
                    journey_web.inbox(self.server.csrf, error=message, draft=form))
            self.send_content(page, status=422)
            return
        goal = f"&goal={quote(goal_id, safe='')}" if is_checkpoint and goal_id else ""
        self.send_content("", status=303, location=f"{self.path}?saved=1{goal}")

    def save_planning(self, day, form):
        action = form.get("action")
        saves = {"goal": habits.save_goal, "review": habits.save_review}
        try:
            if action in saves:
                saves[action](day.isoformat(), form)
            elif action in {"archive", "restore"}:
                habits.set_archived(form["goal_id"], action == "archive")
            elif action == "plan":
                habits.propose_plan(day.isoformat(), int(form["version"]))
            else:
                raise ValueError("Operación de planificación desconocida.")
        except (ValueError, KeyError) as error:
            message = str(error) if isinstance(error, ValueError) else "Completá los datos del formulario."
            self.send_content(dashboard(day, self.server.csrf, planning_message=message,
                                        planning_error=True), status=422)
        else:
            anchor = "plan" if action == "plan" else "planificacion"
            self.send_content("", status=303, location=f"/?day={day}&planning=1#{anchor}")

    def save_space(self, form):
        try:
            spaces.save(json.loads(form["layout"]), int(form["version"]))
        except spaces.VersionConflict as error:
            self.send_content(space_web.page(self.server.csrf, error=str(error)), status=409)
        except (ValueError, KeyError, RecursionError) as error:
            message = ("No se pudo interpretar el plano." if isinstance(error, (KeyError, RecursionError, json.JSONDecodeError))
                       else str(error))
            self.send_content(space_web.page(self.server.csrf, error=message, restore_draft=True), status=422)
        else:
            self.send_content("", status=303, location="/entorno?saved=1")


def main():
    parser = argparse.ArgumentParser(description="Iniciar Virtus en este equipo.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    store.initialize()
    with LocalServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Virtus disponible en http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
