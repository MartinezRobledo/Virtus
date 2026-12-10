"""Administración local de dispositivos que envían datos a Virtus."""
from html import escape
from datetime import datetime

from . import monitoring
from .journey_web import shell


def page(token, *, error="", issued=None):
    devices = monitoring.devices()
    rows = []
    for device in devices:
        active = bool(device["active"])
        internal = device["id"] == monitoring.COLLECTOR_ID
        last_seen = device.get("last_seen_ms") or 0
        observed = datetime.fromtimestamp(last_seen / 1000).astimezone().strftime("%d/%m · %H:%M") if last_seen else ""
        status = (f"Fuente local · {observed}" if internal and observed else
                  "Fuente local" if internal else
                  f"Datos recibidos · {observed}" if active and observed else
                  "Esperando el primer envío" if active else "Acceso revocado")
        action = (f'''<form action="/dispositivos/revocar" method="post">
          <input type="hidden" name="csrf" value="{escape(token)}">
          <input type="hidden" name="device" value="{escape(device["id"])}">
          <button class="button" type="submit">Revocar acceso</button></form>''' if active and not internal else "")
        rows.append(f'<li><div><strong>{escape(device["name"])}</strong><small>{escape(device["id"])} · {status}</small></div>{action}</li>')
    state = "".join(rows) or '<li><p>Aún no hay dispositivos registrados.</p></li>'
    issued_token = (f'''<section class="notice" role="status"><strong>Copiá este token al recolector ahora.</strong>
      <p><code>{escape(issued["token"])}</code></p><small>Virtus no volverá a mostrarlo.</small></section>'''
                   if issued else "")
    error_html = f'<p class="notice error" role="alert">{escape(error)}</p>' if error else ""
    body = f'''<h1>Dispositivos</h1>
      <p>Registrá los equipos que van a enviar actividad a Virtus.</p>
      {error_html}{issued_token}
      <section class="card"><h2>Conectar un equipo</h2>
        <form action="/dispositivos" method="post" class="device-pair-form">
          <input type="hidden" name="csrf" value="{escape(token)}">
          <label for="device-name">Nombre del equipo</label>
          <input id="device-name" name="name" maxlength="60" required placeholder="PC Windows del trabajo">
          <button class="button primary" type="submit">Generar token</button>
        </form>
      </section>
      <section class="card"><h2>Equipos registrados</h2><ul class="device-list">{state}</ul></section>
      <section class="card"><h2>Windows con ActivityWatch</h2>
        <p>Instalá ActivityWatch en Windows y dejalo abierto mientras trabajás. Después configurá el recolector de Virtus con el token de este equipo.</p>
        <p>Virtus conserva aplicaciones, inactividad y dominios del navegador. No guarda títulos de ventanas ni direcciones completas.</p>
      </section>'''
    return shell("Dispositivos", "/dispositivos", body)
