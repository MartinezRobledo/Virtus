"""Página del editor geométrico."""
import json
from html import escape

from . import spaces


def page(token, error="", saved=False, restore_draft=False):
    layout = spaces.latest()
    version = layout["version"]
    problem = (f'<p class="notice error" role="alert">{escape(error)}</p>' if error else "")
    confirmed = '<p class="notice" role="status">Plano guardado.</p>' if saved else ""
    objects = "".join(f'<option value="{key}">{entry[0]}</option>' for key, entry in spaces.OBJECTS.items())
    rooms = "".join(f'<option value="{key}">{label}</option>' for key, label in spaces.ROOMS.items())
    fields = "".join(f'<label>{label}<input id="{name}" type="number" step="{step}" min="{low}" max="{high}"></label>'
                     for name, label, step, low, high in (
                         ("x", "X (cm)", 1, -3000, 3000), ("y", "Y (cm)", 1, -3000, 3000),
                         ("z", "Altura base (cm)", 1, 0, 1000), ("width", "Ancho (cm)", 1, 1, 1000),
                         ("depth", "Profundidad (cm)", 1, 1, 1000), ("height", "Altura (cm)", 1, 1, 1000),
                         ("rotation", "Giro (°)", 1, 0, 359),
                     ))
    return f"""<!doctype html>
<html lang="es">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Entorno 3D · Virtus</title><link rel="stylesheet" href="/style.css">
<script defer src="/space-editor.js"></script></head>
<body><header class="bar"><div class="shell bar-inner"><a class="brand" href="/">Virtus</a>
<a class="button" href="/#planificacion">Volver a la planificación</a></div></header>
<main class="shell spatial-page">
<header class="spatial-title"><h1>Entorno 3D</h1>
<p>Dibujá ambientes y ubicá objetos a escala. Cada cuadrícula pequeña representa 25 cm.</p></header>
{problem}{confirmed}
<form id="space-form" method="post" action="/entorno" data-restore-draft="{int(restore_draft)}">
  <input type="hidden" name="csrf" value="{token}">
  <input type="hidden" name="version" value="{escape(str(version))}">
  <textarea id="spatial-data" name="layout" hidden>{escape(json.dumps(layout, ensure_ascii=False))}</textarea>
  <textarea id="spatial-catalog" hidden>{escape(json.dumps(spaces.catalog(), ensure_ascii=False))}</textarea>
  <div class="spatial-toolbar spatial-rooms">
    <label>Ver ambiente <select id="room-view"><option value="">Todo el plano</option></select></label>
    <label>Tipo de ambiente nuevo <select id="new-room-type">{rooms}</select></label>
    <button class="button" id="default-room" type="button">Agregar ambiente</button>
    <button class="button" id="draw-room" type="button">Dibujar contorno</button>
  </div>
  <div class="spatial-toolbar">
    <label>Objeto <select id="palette">{objects}</select></label>
    <button class="button" id="add-object" type="button">Colocar objeto</button>
    <button class="button primary" id="save-layout" type="submit">Guardar plano</button>
    <a class="button" href="/entorno.json" download="virtus-entorno.json">Exportar JSON</a>
  </div>
  <div class="spatial-toolbar" id="drawing-tools" hidden>
    <button class="button" id="undo-point" type="button">Quitar último vértice</button>
    <button class="button" id="finish-room" type="button">Cerrar contorno</button>
    <button class="button" id="cancel-drawing" type="button">Cancelar dibujo</button>
  </div>
  <p id="space-status" aria-live="polite">Elegí una herramienta o seleccioná un objeto en el plano.</p>
  <div class="spatial-grid">
    <section class="card spatial-canvas"><div class="card-header"><h2>Plano</h2><button class="button" id="expand-plan" type="button">Ampliar área de dibujo</button></div>
      <div class="spatial-stage">
        <canvas id="floor-view" width="700" height="490" aria-label="Plano editable para trazar paredes y mover objetos"></canvas>
        <div id="plan-handles"></div>
      </div>
      <div id="plan-actions" class="spatial-toolbar" hidden>
        <button class="button" id="pick-support" type="button">Apoyar sobre…</button>
        <button class="button" id="put-on-floor" type="button">Poner en el piso</button>
        <output id="plan-measures"></output>
      </div>
    </section>
    <section class="card spatial-canvas"><div class="card-header"><h2>Vista 3D</h2>
      <div><button class="button" id="rotate-left" type="button" aria-label="Girar la vista a la izquierda">↶</button>
      <button class="button" id="rotate-right" type="button" aria-label="Girar la vista a la derecha">↷</button></div>
    </div>
      <div class="spatial-stage">
        <canvas id="perspective-view" width="700" height="490" aria-label="Representación tridimensional giratoria del plano"></canvas>
        <button id="raise-object" class="spatial-handle" type="button" aria-label="Subir o bajar objeto"
                title="Arrastrá hacia arriba o abajo para mover el objeto" hidden>↕</button>
      </div>
      <output id="scene-elevation" hidden></output>
    </section>
  </div>
  <section class="card spatial-inspector">
    <h2>Propiedades</h2>
    <label>Elemento <select id="selection"><option value="">Elegí un ambiente u objeto</option></select></label>
    <div id="element-fields" hidden>
      <label>Nombre <input id="element-label" maxlength="80"></label>
      <div id="room-fields" class="spatial-fields" hidden>
        <label>Tipo de ambiente <select id="room-type">{rooms}</select></label>
        <label>Altura de paredes (cm) <input id="room-height" type="number" min="100" max="1000"></label>
        <div id="room-vertices" class="spatial-vertices"></div>
      </div>
      <div id="object-fields" class="spatial-fields" hidden>{fields}</div>
      <button class="button" id="delete-item" type="button">Quitar del plano</button>
    </div>
  </section>
</form></main></body></html>"""
