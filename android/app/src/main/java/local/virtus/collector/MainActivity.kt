package local.virtus.collector

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.provider.Settings.ACTION_USAGE_ACCESS_SETTINGS
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.permission.HealthPermission
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import java.security.cert.CertificateFactory
import java.time.ZoneId

class MainActivity : ComponentActivity() {
    private lateinit var status: TextView
    private var certificate = ""
    private lateinit var routeImport: RouteImport
    private val healthPermissions = registerForActivityResult(
        PermissionController.createRequestPermissionResultContract(),
    ) { updateStatus() }
    private val gpsPermissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        if (result[Manifest.permission.ACCESS_FINE_LOCATION] == true) sendRouteAction(RECORD_ROUTE)
        else status.text = "El GPS del recorrido necesita ubicación precisa."
    }
    private val openCertificate = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) readCertificate(uri)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        routeImport = RouteImport(this, savedInstanceState) { message -> status.text = message }
        val saved = Settings.read(this)
        certificate = saved?.certificate.orEmpty()
        val page = panel()
        page.addView(text("Virtus", 34))
        page.addView(text("Recolector Android", 20))
        val address = page.field("Dirección del receptor", saved?.address ?: "http://127.0.0.1:8767")
        val token = page.field("Token del dispositivo", saved?.token.orEmpty(),
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val zone = page.field("Zona horaria de Virtus", saved?.zone?.id ?: ZoneId.systemDefault().id)
        val origin = page.field("Origen de Health Connect (opcional)", saved?.origin.orEmpty())
        val usage = CheckBox(this).apply { text = "Uso de aplicaciones"; isChecked = saved?.usage ?: true }
        val health = CheckBox(this).apply { text = "Pasos, sueño, entrenamientos, pulso y HRV"; isChecked = saved?.health ?: true }
        page.addView(usage)
        page.addView(health)
        page.button("Abrir acceso de uso de Android") { startActivity(Intent(ACTION_USAGE_ACCESS_SETTINGS)) }
        page.button("Dar permisos de Health Connect") { requestHealth() }
        page.button("Compartir un recorrido de Health Connect") { routeImport.choose() }
        page.button("Iniciar recorrido con GPS del Motorola") {
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                sendRouteAction(RECORD_ROUTE)
            } else {
                gpsPermissions.launch(arrayOf(Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION))
            }
        }
        page.button("Terminar y compartir recorrido GPS") { sendRouteAction(FINISH_ROUTE) }
        page.button("Importar certificado de la red local") { openCertificate.launch(arrayOf("*/*")) }
        page.button("Usar certificados del sistema") { certificate = ""; status.text = "Guardá la conexión para aplicar el cambio." }
        page.button("Guardar y sincronizar") {
            runCatching {
                Settings(address.text.toString().trim().trimEnd('/'), token.text.toString().trim(),
                    ZoneId.of(zone.text.toString().trim()), origin.text.toString().trim(),
                    certificate, usage.isChecked, health.isChecked, enabled = true).write(this)
            }.onSuccess {
                status.text = "Recolectando datos…"
                schedule(applicationContext, true)
                lifecycleScope.launch {
                    try {
                        synchronize(applicationContext, foreground = true)
                        updateStatus()
                    } catch (cancel: kotlinx.coroutines.CancellationException) {
                        throw cancel
                    } catch (_: Exception) {
                        status.text = "No se completó el envío. Virtus volverá a intentarlo."
                    }
                }
            }.onFailure { status.text = it.localizedMessage ?: "Revisá la conexión." }
        }
        page.button("Pausar recolección y envío") {
            prefs(this).edit().putBoolean("enabled", false).apply()
            schedule(this, false)
            stopService(Intent(this, PhoneRouteService::class.java))
            updateStatus()
        }
        status = text("", 15)
        page.addView(status)
        page.button("Dictar una nota") { startActivity(Intent(this, VoiceActivity::class.java)) }
        page.button("Privacidad") { startActivity(Intent(this, PrivacyActivity::class.java)) }
        setContentView(ScrollView(this).apply { addView(page) })
        updateStatus()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        if (::routeImport.isInitialized) routeImport.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    override fun onResume() {
        super.onResume()
        if (::status.isInitialized) updateStatus()
    }

    private fun sendRouteAction(action: String) {
        if (Settings.read(this)?.enabled != true) {
            status.text = "Guardá primero una conexión activa a Virtus."
            return
        }
        runCatching { startForegroundService(Intent(this, PhoneRouteService::class.java).setAction(action)) }
            .onFailure { status.text = "Android no pudo iniciar el servicio de recorrido." }
    }

    private fun requestHealth() {
        if (HealthConnectClient.getSdkStatus(this) != HealthConnectClient.SDK_AVAILABLE) {
            status.text = "Health Connect no está disponible. Revisá su instalación y versión."
            return
        }
        val client = HealthConnectClient.getOrCreate(this)
        val permissions = healthTypes.values.map { HealthPermission.getReadPermission(it) }.toMutableSet()
        if (backgroundAvailable(client)) permissions.add(backgroundPermission)
        healthPermissions.launch(permissions)
    }

    private fun readCertificate(uri: Uri) {
        runCatching {
            val data = contentResolver.openInputStream(uri)?.use { input ->
                val output = java.io.ByteArrayOutputStream()
                val chunk = ByteArray(4096)
                while (true) {
                    val count = input.read(chunk)
                    if (count == -1) break
                    output.write(chunk, 0, count)
                    require(output.size() <= 65_536) { "El certificado supera el límite." }
                }
                output.toByteArray()
            } ?: error("No se pudo abrir el certificado.")
            val cert = CertificateFactory.getInstance("X.509").generateCertificate(data.inputStream())
            val base64 = android.util.Base64.encodeToString(cert.encoded, android.util.Base64.NO_WRAP)
            certificate = "-----BEGIN CERTIFICATE-----\n$base64\n-----END CERTIFICATE-----"
        }.onSuccess { status.text = "Certificado importado. Guardá la conexión para aplicarlo." }
            .onFailure { status.text = "No se pudo importar el certificado X.509." }
    }

    private fun updateStatus() {
        val enabled = Settings.read(this)?.enabled == true
        val last = prefs(this).getString("status", "Todavía sin confirmación del servidor.")
        val usage = if (hasUsagePermission(this)) "Acceso de uso concedido." else "Acceso de uso pendiente."
        status.text = "${if (enabled) "Recolección activada" else "Recolección en pausa"}\n$usage\n$last"
    }

    private fun LinearLayout.field(label: String, value: String, input: Int = InputType.TYPE_CLASS_TEXT): EditText {
        val identifier = android.view.View.generateViewId()
        addView(text(label, 15).apply { labelFor = identifier })
        return EditText(this@MainActivity).apply {
            id = identifier
            setSingleLine()
            inputType = input
            setText(value)
            this@field.addView(this, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        }
    }

    private fun LinearLayout.button(label: String, action: () -> Unit) {
        addView(Button(this@MainActivity).apply { text = label; setOnClickListener { action() } })
    }
}

class PrivacyActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val page = panel()
        page.addView(text("Permisos y datos", 26))
        page.addView(text(
            "Virtus lee el uso de apps y las categorías de Health Connect que habilites. Guarda una cola local " +
                "y envía los registros solo a la dirección que configuraste. Podés pausar el recolector " +
                "desde Virtus y retirar los permisos desde Ajustes de Android. Los datos ya recibidos quedan en tu servidor.",
            18,
        ))
        page.addView(text(
            "El GPS del teléfono se usa durante los recorridos que iniciás. También podés elegir un recorrido de " +
                "Health Connect para compartirlo. Virtus guarda sus coordenadas en tu servidor al terminar el envío.",
            18,
        ))
        setContentView(ScrollView(this).apply { addView(page) })
    }
}

internal fun ComponentActivity.panel() = LinearLayout(this).apply {
    orientation = LinearLayout.VERTICAL
    val padding = (20 * resources.displayMetrics.density).toInt()
    val safeTop = resources.getIdentifier("status_bar_height", "dimen", "android")
    val inset = if (safeTop == 0) 0 else resources.getDimensionPixelSize(safeTop)
    setPadding(padding, padding + inset, padding, padding)
    setBackgroundColor(Color.rgb(247, 248, 243))
    setFitsSystemWindows(true)
}

internal fun ComponentActivity.text(value: String, size: Int) = TextView(this).apply {
    text = value
    textSize = size.toFloat()
    setTextColor(Color.rgb(36, 68, 53))
    setPadding(0, 8, 0, 4)
}
