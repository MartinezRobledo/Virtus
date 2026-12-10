# Virtus

Virtus es una app personal que combina Hábitos Atómicos con el ciclo Kaizen. Conserva las notas, las observaciones, los objetivos, la evidencia y las versiones del plan en SQLite. La interfaz y el servidor MCP usan la misma base de datos.

## Diagnóstico, planificación y revisión

1. **Conocimiento inicial** dura al menos un mes calendario desde el primer registro de actividad de los conectores. Para habilitar la planificación, Virtus requiere también tres días distintos con al menos diez minutos observados por día. En el panel aparecen la fecha en que se cumple el mes y el avance de la cobertura. Virtus busca actividades repetidas en los últimos 31 días y muestra su origen y la cantidad de días. La energía se estima con confianza baja a partir de la actividad observada en los últimos 14 días. Las franjas con poca cobertura quedan sin estimación.
2. **Objetivos** recibe una sola frase. Virtus intenta identificar un indicador verificable, el valor inicial, la meta, el criterio de cumplimiento y una fecha estimada. Tiene interpretaciones para pasos, duración del sueño, tiempo de ejercicio y uso de una app identificada. Si la frase no incluye una cantidad, la meta inicial ajusta un 10 % sobre la mediana de al menos tres días registrados. Las fechas explícitas próximas tienen prioridad, seguidas de objetivos medibles y de mayor antigüedad. Las metas sin indicador o datos suficientes muestran ese estado.
3. **Planificación inicial** propone una acción corta, una señal recurrente si hay evidencia y una preparación del entorno si el plano contiene un objeto pertinente. En **Seguimiento y refinamiento**, la revisión opcional del experimento ajusta el tamaño de la acción. Los conectores aportan la evidencia para comprobar objetivos. [Hábitos Atómicos](https://jamesclear.com/habit-guide) · [Ciclo Kaizen](https://www.lean.org/lexicon-terms/pdca/)
4. Virtus comprueba metas con registros de días cerrados. Un día sin registro interrumpe la secuencia requerida de mediciones. La proyección aparece si los datos observados permiten extrapolar una fecha y se recalcula a medida que llegan más mediciones.

## Entorno físico

En **Entorno 3D**, elegí un tipo y usá **Agregar ambiente** para empezar con un rectángulo en un área libre. Con **Dibujar contorno** podés marcar sus esquinas en el plano general. Para ubicar un ambiente respecto de otro, elegí **Todo el plano**, seleccioná el ambiente y arrastrá su control ✥. Se mueven el contorno y sus muebles. Los elementos compartidos con otro ambiente, como una puerta sobre un límite común, se quedan en su posición. **Guardar plano** conserva todos los ambientes juntos en cada revisión.

Colocá muebles, puertas, ventanas y otros objetos del catálogo. Seleccioná un objeto y arrastrá los controles sobre el plano para ajustar el ancho, la profundidad, la altura o el giro. Si seleccionás un ambiente, podés arrastrar sus vértices. **Propiedades** permite ingresar medidas exactas. En la vista 3D, el control ↕ cambia la altura de la base desde el piso. También podés usar las flechas arriba y abajo sobre ese control.

Colocá o arrastrá un objeto compatible, como una computadora o un router, sobre una mesa, un escritorio o una repisa para apoyarlo. También podés seleccionarlo y usar **Apoyar sobre…** para elegir el punto de apoyo. Virtus ajusta la altura y mueve el objeto junto con el mueble. En el JSON, `support_id` identifica el mueble que lo sostiene.

**Exportar JSON** y la herramienta MCP `get_spatial_context` devuelven el plano guardado. `format_version` identifica el esquema y `version` la revisión guardada. Cada ambiente lleva un ID estable, un tipo, un perímetro ordenado `[x, y]` y altura de paredes. Cada objeto lleva su ID, un tipo de catálogo, un rol, la posición `[x, y, z]` del centro de la caja que lo delimita a la altura de su base, dimensiones `[ancho, profundidad, altura]` y giro de X hacia Y en grados. Los ejes y medidas se expresan en centímetros. `footprint` representa el contorno en coordenadas globales del plano, incluido el hueco del escritorio en L. `mount` distingue elementos de pared como ventanas, ventanales y estufas de tiro balanceado. Virtus agrega el área de cada recinto, pertenencia por centro de la base, conexiones por puertas situadas en contornos compartidos y distancias entre centros de objetos cercanos dentro de un mismo recinto. El plano describe la disposición registrada. La actividad observada proviene de los conectores.

## Abrir la app

Con Python 3.11 o posterior, ejecutá desde la raíz del proyecto:

```bash
python3 -m virtus.web
```

Abrí [Virtus](http://127.0.0.1:8765). Podés elegir una fecha, registrar actividad o contexto y revisar el plan, el historial y el progreso. La primera apertura muestra un registro vacío. El plan aparece cuando se genera en el panel o lo publica un cliente MCP.

La base se guarda en `data/virtus.sqlite3`. Si querés usar otra ubicación, definí `VIRTUS_DB` con una ruta absoluta tanto para la interfaz como para MCP. La zona horaria predeterminada es Buenos Aires y se puede cambiar con `VIRTUS_TZ` antes de empezar a registrar datos.

### Ejecutar con Docker Compose en Linux

```bash
docker compose up -d --build
docker compose ps
```

Si tu instalación de Docker Engine ofrece el constructor clásico y todavía no incluye Buildx, ejecutá la compilación con `DOCKER_BUILDKIT=0 docker compose up -d --build`.

El panel escucha en `127.0.0.1:8765` y el receptor móvil en `127.0.0.1:8767`. Ambos usan la red del host para conservar su escucha en localhost. Si ya tenés Virtus corriendo localmente, podés usar otros puertos y un proyecto de prueba independiente:

```bash
VIRTUS_WEB_PORT=18765 VIRTUS_GATEWAY_PORT=18767 docker compose -p virtus-prueba up -d --build
```

La base SQLite se comparte en el volumen `virtus-data` del proyecto Compose y persiste después de `docker compose down`. El volumen empieza vacío y es independiente de `data/virtus.sqlite3`. Para vincular un celular al despliegue, generá el token dentro del contenedor del receptor:

```bash
docker compose exec gateway python -m virtus.gateway pair "Motorola Edge"
```

Cuando se despliegue en Debian, Tailscale Serve puede terminar HTTPS y reenviar las solicitudes al receptor local. El panel se puede consultar por un túnel SSH. [Configuración de Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve)

## Conectar un cliente MCP local

En un entorno virtual de Python con pip:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Configurá el cliente para lanzar el servidor por **stdio** con el ejecutable absoluto `.venv/bin/python`, los argumentos `-m virtus.mcp_server` y la raíz del proyecto como directorio de trabajo. Si el cliente no permite indicar el directorio de trabajo, añadí la ruta absoluta del proyecto como `PYTHONPATH` en el entorno del servidor.

| Herramienta | Operación |
| --- | --- |
| `get_agent_instructions` | Fecha local, zona horaria y pautas de planificación. |
| `get_activity_history` | Actividades y notas en un rango de fechas inclusivo. |
| `get_pending_context` | Notas pendientes de un rango de fechas. |
| `get_planning_context` | Fase, energía, rutinas, resumen del plano, objetivos ordenados, estimaciones y evidencias. |
| `get_spatial_context` | Geometría versionada, tipos de objetos, pertenencia, conexiones y proximidad. |
| `save_activity` | Guarda una actividad. Usá el mismo `event_id` al reintentar el mismo registro. |
| `mark_context_processed` | Marca una nota como procesada. |
| `get_daily_plan` | Lee el plan vigente de una fecha o, si se indica, una versión anterior. |
| `publish_daily_plan` | Publica una versión completa tras la fase de conocimiento. Indicá `expected_version: 0` para el primer plan o la versión devuelta por la lectura para revisarlo. |

Para probar el flujo, registrá una nota desde Virtus y pedile al cliente que consulte las notas de hoy y publique un plan con una actividad breve. Recargá la página para ver el plan. Cada actividad admite hora local, duración, objetivo asociado y estado de cumplimiento. Usá `unknown` cuando falte evidencia de cumplimiento.

## Verificar la integración

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Las pruebas usan bases temporales. Verifican que un cliente MCP publique y revise un plan, que el importador reanude la lectura ante una falla de ActivityWatch y que el receptor HTTPS valide el token y deduplique reintentos. ActivityWatch se simula con un servidor HTTP local. Para la prueba HTTPS se requiere OpenSSL.

## Alcance de esta versión

El monitoreo automático alimenta el diagnóstico. Las notas y revisiones aportan contexto para el plan. El panel permite generar y refinar un plan básico a partir de las observaciones y revisiones. El servidor MCP funciona con clientes locales compatibles con stdio. La ejecución programada con ChatGPT queda pendiente.

## Flujo de Git

El desarrollo se integra en `develop`. Abrí ramas `feature/*` desde `develop` y revisalas antes de integrarlas. Las ramas `release/*` salen de `develop` y pasan a `main` y `develop` al publicar una versión. Las correcciones urgentes salen de `main` como `hotfix/*` y se integran en ambas ramas.

## Monitoreo automático

El panel **Monitoreo** muestra las mediciones del día elegido y la última sincronización por fuente. Distingue las respuestas vacías, los permisos pendientes y la inactividad observada. El resumen se calcula en SQLite y también está disponible para un cliente MCP con `get_monitoring_summary` y `get_monitoring_samples`.

### Computadora y navegador

1. Iniciá [ActivityWatch](https://docs.activitywatch.net/en/latest/getting-started.html) en el equipo que querés medir. En GNOME con Wayland, ActivityWatch documenta que el registro de aplicaciones requiere la extensión *Focused Window D-Bus*. La captura de inactividad depende del watcher correspondiente. [Compatibilidad con Wayland](https://docs.activitywatch.net/en/latest/faq.html)
2. Arrancá el importador desde la raíz de Virtus. Puede ejecutarse con la interfaz cerrada.

```bash
python3 -m virtus.desktop
```

La primera consulta importa hasta siete días disponibles. Luego continúa desde el último punto guardado y vuelve a consultar los eventos recientes que ActivityWatch todavía puede estar actualizando. Si usás el watcher web de ActivityWatch, agregá `--browser` para guardar únicamente dominios HTTP(S) en Virtus. Los títulos de ventanas y las rutas, consultas y fragmentos de URL se descartan. El watcher web puede conservar más información en su propia base. Si activaste el token de API de ActivityWatch, pasalo como `VIRTUS_ACTIVITYWATCH_KEY` al importador.

En la instalación local de Virtus, **ActivityWatch Web Watcher** envía los datos de la pestaña activa a `127.0.0.1:5600`. El receptor `python3 -m virtus.browser` valida el origen de la extensión oficial, descarta las pestañas privadas y reenvía únicamente el dominio al servidor de ActivityWatch con autenticación en el puerto 5612. El servicio de usuario `virtus-navegador.service` lo inicia junto al importador. Instalá la extensión en el perfil de Chrome que usás para navegar y revisá **Navegador · Dominios** en el panel. [Extensión oficial de ActivityWatch para Chrome](https://chromewebstore.google.com/detail/activitywatch-web-watcher/nglaklhklhcoonedhgnpgddginnjdadi)

Para llevar esas mediciones al despliegue Compose, desde la computadora que ejecuta ActivityWatch abrí un túnel SSH inverso con `ssh -NT -o ExitOnForwardFailure=yes -R 127.0.0.1:15612:127.0.0.1:5612 usuario@servidor`. En el servidor guardá `VIRTUS_ACTIVITYWATCH_KEY` en `data/activitywatch.env` con permisos `0600` si ActivityWatch requiere autenticación. Ejecutá `docker compose up -d --build desktop` para iniciar el importador del servidor. El panel y ese importador comparten el volumen SQLite del despliegue. El importador reintenta la lectura si el túnel se corta.

### Motorola Edge y Huawei Band 11

El recolector Android lee intervalos de uso de aplicaciones y, desde **Health Connect**, pasos agregados, sesiones de sueño, entrenamientos y frecuencia cardíaca promedio. Puede filtrar los datos de salud por el paquete de origen para aislar los que provienen de la pulsera. El teléfono guarda los lotes pendientes en su propia base SQLite y los reenvía cuando recupera la conexión. WorkManager solicita una ejecución cada 30 minutos y Android decide el momento efectivo. La lectura de salud en segundo plano requiere que Health Connect ofrezca esa función y que el permiso esté concedido. En equipos sin esa función, **Guardar y sincronizar** permite leer salud en primer plano. [Lectura en segundo plano en Health Connect](https://developer.android.com/health-and-fitness/health-connect/read-data)

Para la pulsera, probá primero **Huawei Health → Health Connect**. En Huawei Health, abrí **Yo → Gestión de privacidad → Compartir datos y autorización** y buscá **Health Connect** o **Conexión Salud**. Si está disponible, otorgá los permisos de escritura que te interesen y confirmá en **Health Connect → Datos y acceso** que las nuevas mediciones figuren con **Huawei Health** como origen. Huawei documenta la conexión directa para actividad y sueño. La disponibilidad y las categorías habilitadas se comprueban en el teléfono. [Conexión directa según Huawei](https://privacy-dre.dbankcdn.com/agreement/scope/huawei/health/privacy-statement/hkgroup_b0_20260910_0/default/privacy-statement-en-us.htm) · [Cómo verificar las mediciones en Android](https://support.google.com/android/answer/12201872)

La alternativa gratuita es vincular la pulsera directamente con Gadgetbridge y exportar desde ahí a Health Connect:

- **Gadgetbridge → Health Connect.** La Band 11 figura como experimental. Si ya está vinculada con Huawei Health, revisá la guía de emparejamiento antes de cambiar la vinculación o restablecer la pulsera. En Gadgetbridge, abrí **Settings → External Integrations → Health Connect**, activá la exportación, seleccioná la pulsera y habilitá *Sync after device sync*. [Band 11 en Gadgetbridge](https://gadgetbridge.org/gadgets/wearables/huawei-honor/#huawei-band-11) · [Emparejamiento Huawei](https://gadgetbridge.org/basics/pairing/huawei-honor-pairing/) · [Exportación a Health Connect](https://gadgetbridge.org/basics/integrations/health-connect/)

Dejá el origen en blanco para importar los agregados combinados de Health Connect. La pantalla de detalle de cada métrica en Health Connect identifica la aplicación que escribió esos datos. Virtus registra el intervalo de las sesiones de sueño y el promedio diario de pulso, sin guardar rutas GPS.

### Conectar el recolector a Virtus

La pantalla **Dispositivos** (`/dispositivos`) registra equipos y muestra su último envío. Al crear un dispositivo, Virtus enseña el token una sola vez. La ruta `POST /v1/monitoring/desktop-batches` recibe actividad de ActivityWatch con ese token y acepta solo fuentes de computadora y navegador.

En Windows, instalá ActivityWatch, Tailscale y Python 3. Ingresá a la misma red privada de Tailscale que Debian. Descargá la carpeta `windows/` del proyecto y ejecutá `Start-VirtusCollector.ps1 -Install` en PowerShell. El asistente pide el token una vez, lo guarda protegido para tu cuenta de Windows y configura el envío al iniciar sesión. El recolector consulta ActivityWatch en localhost cada cinco minutos, guarda solo el nombre de la aplicación, los intervalos de actividad y los dominios web, y envía lotes al receptor HTTPS.

El token solo se muestra al crear el equipo. Si se pierde, revocá ese acceso y generá otro dispositivo. No guardes el token en Git ni lo pegues en el historial de PowerShell.

Creá un token para el teléfono, copiá el valor al recolector Android y mantenelo privado.

```bash
python3 -m virtus.gateway pair "Motorola Edge"
```

**Red local.** Usá HTTPS para sincronizar automáticamente mientras el teléfono esté en tu red. Seleccioná la IPv4 local del equipo que corre Virtus y usá la misma dirección en el certificado y en el recolector. Este ejemplo usa OpenSSL y un certificado local. Copiá al teléfono solo `virtus.crt` e importalo desde la app.

```bash
read -r -p 'IPv4 local del equipo Virtus: ' VIRTUS_LOCAL_IP
mkdir -p data/tls
(umask 077 && openssl req -x509 -newkey rsa:2048 -noenc -days 365 \
  -subj "/CN=$VIRTUS_LOCAL_IP" -addext "subjectAltName=IP:$VIRTUS_LOCAL_IP" \
  -keyout data/tls/virtus.key -out data/tls/virtus.crt)
python3 -m virtus.gateway serve --bind "$VIRTUS_LOCAL_IP" \
  --cert data/tls/virtus.crt --key data/tls/virtus.key
```

Usá `https://IP-LOCAL:8767` en el teléfono. Si cambia la IP, actualizá el certificado y la dirección. El equipo receptor debe estar encendido o el teléfono acumulará lotes para el próximo envío.

**Prueba por USB.** Con depuración USB habilitada y un celular autorizado en ADB:

```bash
adb reverse tcp:8767 tcp:8767
python3 -m virtus.gateway serve
```

Usá `http://127.0.0.1:8767` durante la prueba. La sincronización por este método depende de que el túnel USB siga abierto.

En la app **Virtus · Recolector**, pegá el token y concedé acceso de uso y los permisos de Health Connect que quieras habilitar. Tocá **Guardar y sincronizar**, después recargá el panel **Monitoreo** en Virtus. Podés pausar la recolección desde el teléfono y revocar su autorización en el equipo con `python3 -m virtus.gateway revoke ID`. `python3 -m virtus.gateway devices` lista los identificadores sin mostrar tokens.

### Widget para notas de voz

Actualizá primero el receptor y después el APK. En la pantalla de inicio de Android, mantené pulsado un espacio libre, abrí **Widgets** y agregá **Virtus · Nota de voz**. Tocá **Dictar nota**, revisá la transcripción y guardala. El recolector guarda el texto en su cola local y reintenta el envío. La nota aparece como contexto pendiente en Virtus. La transcripción usa el servicio de reconocimiento que ofrece Android y solicita el modo sin conexión cuando está disponible. Virtus envía el texto confirmado. [Reconocimiento de voz en Android](https://developer.android.com/reference/android/speech/RecognizerIntent)

### Compilar el recolector

Abrí `android/` en Android Studio o ejecutá `gradle -p android :app:assembleDebug` con JDK 17, Gradle 8.13 y Android SDK 36. El APK se genera en `android/app/build/outputs/apk/debug/app-debug.apk`. [Requisitos de compilación de Android](https://developer.android.com/build/releases/agp-8-13-0-release-notes)

### Contrato de sincronización

El recolector envía `POST /v1/monitoring/batches` con `Content-Type: application/json` y `Authorization: Bearer <token>`. El JSON lleva `samples` y `reports`. Cada muestra incluye `feed`, `key`, `start_ms`, `end_ms`, `observed_ms` y `subject`. Solo pasos y pulso incluyen una medición en `amount`. Cada estado lleva `feed`, `state` y `observed_ms`.

Un lote puede incluir `notes` con hasta 25 notas de voz transcritas. Cada nota lleva `id` (UUID canónico), `day` (fecha local AAAA-MM-DD) y `body` (hasta 2000 caracteres). El recolector conserva el mismo identificador al reintentar. La respuesta agrega el número de `notes` confirmadas si el cliente incluyó ese campo. Todo el lote se guarda en la misma transacción. Un reintento idéntico tiene éxito y un identificador reutilizado con otro contenido se rechaza con 400.

El receptor confirma cantidades en una respuesta 200 después de guardar la transacción. Los registros se identifican por dispositivo, fuente y clave de origen. Una observación anterior no reemplaza una más reciente. El receptor usa 401 para tokens inválidos y 400 para lotes inválidos.

La programación del agente de IA para generar o revisar planes es independiente de estos recolectores. El monitoreo sigue funcionando sin ese agente.

El receptor acepta además `health_resting_heart` (latidos por minuto) y `health_hrv` (RMSSD en milisegundos) en los mismos arreglos `samples` y `reports`. Las muestras puntuales usan un intervalo de un milisegundo y preservan el origen de Health Connect. Para compartir un recorrido, el recolector puede adjuntar `routes` a un lote autenticado. Cada recorrido lleva `key`, `start_ms`, `end_ms`, `observed_ms`, `title` y `points` (pares de latitud y longitud ordenados). El receptor acepta hasta tres recorridos por lote y hasta 800 puntos por recorrido. Confirma la cantidad en el campo `routes` cuando se recibe dicho arreglo y usa la clave por dispositivo para deduplicar reintentos.

Actualizá el receptor antes de instalar el recolector 0.4. En el Motorola podés iniciar y terminar una grabación GPS desde Virtus Recolector o elegir un entrenamiento para compartir su recorrido desde Health Connect. El panel dibuja los recorridos localmente y muestra zonas de llegada repetidas a partir de recorridos ya compartidos.

## Checkpoints, bandeja y personaje

El agente recibe instrucciones al inicializar MCP. Usá `get_agent_instructions` para el detalle, `get_planning_context` para el estado de los objetivos y `get_agent_work_queue` para las respuestas y evaluaciones pendientes. La bandeja guarda el intercambio entre sesiones. El servidor MCP entrega y registra datos, y el cliente conectado aporta el modelo y decide cuándo procesar la cola.

El agente publica los hitos con `publish_checkpoint`. Los de aprendizaje incluyen un ejercicio y criterios de corrección. Los físicos usan mediciones y se actualizan automáticamente. Los financieros registran el informe del usuario. Para los subjetivos, `review_checkpoint` registra una decisión de coherencia y la devolución. Un checkpoint final requiere validar el trayecto previo. Cada hito validado suma 25 XP a la estadística correspondiente y se sube de nivel cada 100 XP. El agente puede actualizar el título y la descripción del personaje con `publish_character_profile` y referencias a los hitos validados.

En el despliegue Compose, el cliente puede lanzar MCP con `docker compose exec -T web python -m virtus.mcp_server` desde el directorio del despliegue. Ese proceso usa el mismo volumen SQLite que el panel.

### Ficha RPG

El personaje empieza como una oruga con estadísticas por descubrir. El agente consulta `get_character_evidence` y publica atributos personales con `publish_character_snapshot`. Cada atributo tiene una clave estable, un tipo (habilidad, estado actual o interés) y referencias a los datos en los que se apoya. Para mostrar un número, la ficha toma el valor real de la medición o evaluación referenciada. Las formas especializadas requieren evidencia de al menos dos fechas distintas. Se conservan las versiones para mostrar la evolución de la forma y comparar las lecturas publicadas con la misma clave.

La oruga puede evolucionar directamente a una forma original elegida por el agente. En `publish_character_snapshot`, las formas nuevas usan `shape: "custom"`, un nombre y una cuadrícula de 8 a 48 píxeles por eje. En la cuadrícula, el punto es transparente y los índices `0` a `f` seleccionan el color de la paleta suministrada.

**Analizar ahora** pone una solicitud en la cola de Virtus. Un agente conectado puede verla con `get_agent_work_queue`, reservarla con `claim_requested_analysis` y publicar el resultado con `finish_requested_analysis`. El botón guarda la solicitud hasta que un cliente MCP la tome.

En Debian, `virtus-codex.service` ejecuta `virtus/codex_worker.py` como el usuario que inició sesión en Codex. `codex login --device-auth` habilita esa sesión con la cuenta de ChatGPT del usuario. El servicio toma los pedidos del panel y abre una ejecución independiente de Codex por revisión. Usa MCP para consultar el contexto y guardar el resultado visible en **Personaje**.

El worker recibe la ruta al binario Codex, al comando MCP autorizado y al directorio de trabajo mediante `--codex`, `--mcp-helper` y `--directory`. En producción, el comando MCP es un ejecutable de root con una regla de sudo limitada a ese comando sin argumentos. Solo inicia el módulo `virtus.mcp_server` dentro del contenedor web con el usuario de Virtus. `systemctl is-active virtus-codex` comprueba el servicio y `codex login status` comprueba la sesión del usuario que lo ejecuta.
