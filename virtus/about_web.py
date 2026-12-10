"""Introducción visual a los métodos que usa Virtus."""


def page():
    return """<!doctype html>
<html lang="es-AR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Acerca de · Virtus</title><link rel="stylesheet" href="/style.css"></head>
<body><header class="bar"><div class="shell bar-inner">
<a class="brand" href="/"><span class="logo" aria-hidden="true">V</span> Virtus</a>
<nav aria-label="Secciones"><a href="/">Panel</a><a href="/entorno">Entorno 3D</a><a href="/dispositivos">Dispositivos</a><a href="/acerca-de" aria-current="page">Acerca de</a></nav>
</div></header>
<main class="shell about">
  <div class="about-intro">
    <h1>Acerca de Virtus</h1>
    <p>Virtus aprende cómo es tu día, te ayuda a diseñar una rutina que puedas sostener y ajusta el esfuerzo a medida que ve qué funciona.</p>
    <nav aria-label="En esta página"><a href="#habitos">Hábitos Atómicos</a><a href="#kaizen">Kaizen</a><a href="#ejemplo">Un ejemplo completo</a></nav>
  </div>
  <section class="card method" id="habitos">
    <h2>Hábitos Atómicos</h2>
    <p>James Clear propone diseñar un sistema de acciones repetibles. Una acción pequeña y bien ubicada en tu día te permite practicar la identidad que querés construir.</p>
    <div class="law-grid">
      <article><h3>Hacelo obvio</h3><p>Después del café, abrí el libro. El café funciona como señal y la rutina que ya existe le da lugar a la nueva acción.</p></article>
      <article><h3>Hacelo atractivo</h3><p>Elegí un lugar donde te den ganas de sentarte. En el plano 3D, Virtus puede reconocer un sillón o un rincón que sirva para preparar la lectura.</p></article>
      <article><h3>Hacelo fácil</h3><p>Dejá el libro a mano y empezá por una página. La primera prueba sirve para que sentarte a leer sea fácil de repetir.</p></article>
      <article><h3>Hacelo satisfactorio</h3><p>Marcá la página al terminar y disfrutá un cierre breve. Ese final visible ayuda a reconocer el avance.</p></article>
    </div>
    <p>Virtus propone una señal, un lugar, una preparación y una acción inicial. Usa las rutinas observadas y el entorno que dibujaste como punto de partida.</p>
    <p class="about-source"><a href="https://jamesclear.com/atomic-habits">James Clear · Atomic Habits</a></p>
  </section>
  <section class="card method method-kaizen" id="kaizen">
    <h2>Kaizen</h2>
    <p>La mejora continua funciona como un ciclo. Elegís qué probar, lo aplicás, mirás qué pasó y usás esa evidencia para decidir el próximo ajuste.</p>
    <ol class="pdca">
      <li><strong>Planificar</strong><span>Probá leer dos minutos después del café.</span></li>
      <li><strong>Hacer</strong><span>Repetí la prueba en días comparables.</span></li>
      <li><strong>Verificar</strong><span>Revisá si pudiste sostenerla y si te acercó al objetivo.</span></li>
      <li><strong>Actuar</strong><span>Ajustá el plan o mantené lo que funcionó.</span></li>
    </ol>
    <p>En Virtus, los primeros planes permiten cambiar de horario, lugar o duración de forma marcada. Cuando la rutina se estabiliza, se hacen incrementos chicos. Si el avance se detiene, Virtus vuelve a revisar el plan.</p>
    <p class="about-source"><a href="https://www.lean.org/lexicon-terms/pdca/">Lean Enterprise Institute · Ciclo PDCA</a></p>
  </section>
  <section class="card method" id="ejemplo">
    <h2>De empezar a sostener</h2>
    <p>Imaginá que querés volver a leer con frecuencia. La primera vez empezás a la noche. Como ese horario se cae seguido, probás después del almuerzo y dejás el libro junto al sillón.</p>
    <figure class="about-chart">
      <svg viewBox="0 0 620 190" role="img" aria-labelledby="trial-title trial-desc">
        <title id="trial-title">Evolución ilustrativa de un plan en seis semanas</title>
        <desc id="trial-desc">Dos minutos en la primera semana. Un minuto en la segunda y la tercera tras ajustar el horario. Dos minutos en la cuarta y quinta. Tres minutos en la sexta.</desc>
        <path d="M45 18V150H596 M45 108H596 M45 67H596 M45 26H596" fill="none" stroke="#d8ded2"/>
        <path d="M58 67H155V108H345V67H533V26H585" fill="none" stroke="#315745" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
        <g fill="#45483f" font-family="system-ui" font-size="13">
          <text x="8" y="113">1 min</text><text x="8" y="72">2 min</text><text x="8" y="31">3 min</text>
          <text x="55" y="174">Sem. 1</text><text x="150" y="174">Sem. 2</text><text x="245" y="174">Sem. 3</text>
          <text x="340" y="174">Sem. 4</text><text x="435" y="174">Sem. 5</text><text x="530" y="174">Sem. 6</text>
        </g>
      </svg>
      <figcaption>Ejemplo ilustrativo. Minutos propuestos por sesión, según cómo resulta cada prueba.</figcaption>
    </figure>
    <div class="trial-notes">
      <details open><summary>Ajuste inicial</summary><p>Virtus busca una configuración repetible. Cambiar de la noche al almuerzo puede importar más que agregar minutos.</p></details>
      <details><summary>Mejora gradual</summary><p>Cuando la rutina se repite durante la semana, Virtus conserva la señal y aumenta de a poco la duración.</p></details>
      <details><summary>Qué pasa si el progreso se frena</summary><p>Un hábito fácil puede sostenerse y aun así quedarse corto. Si el resultado se estanca, Virtus vuelve a probar una configuración con un esfuerzo que tenga sentido para el objetivo.</p></details>
    </div>
  </section>
</main></body></html>"""
