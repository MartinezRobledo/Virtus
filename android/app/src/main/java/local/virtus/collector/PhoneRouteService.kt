package local.virtus.collector

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.IBinder
import android.os.Looper
import android.util.AtomicFile
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

internal const val RECORD_ROUTE = "local.virtus.collector.RECORD_ROUTE"
internal const val FINISH_ROUTE = "local.virtus.collector.FINISH_ROUTE"

class PhoneRouteService : Service(), LocationListener {
    private lateinit var manager: LocationManager
    private lateinit var draftFile: AtomicFile
    private var draft: JSONObject? = null
    private var recording = false

    override fun onCreate() {
        super.onCreate()
        manager = getSystemService(LocationManager::class.java)
        draftFile = AtomicFile(File(filesDir, "active-route.json"))
    }

    override fun onBind(intent: Intent?): IBinder? = null

    @SuppressLint("MissingPermission")
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val destination = Settings.read(this)?.takeIf { it.enabled }
        if (destination == null || checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            message("Para grabar un recorrido activá la conexión y permití la ubicación precisa.")
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent?.action == FINISH_ROUTE) {
            startForeground(19, notification())
            finishRoute(destination)
            return START_NOT_STICKY
        }
        if (intent?.action != RECORD_ROUTE || recording) return START_NOT_STICKY
        startForeground(19, notification())
        if (!manager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            message("Activá el GPS del Motorola para iniciar el recorrido.")
            stopSelf()
            return START_NOT_STICKY
        }
        val saved = readDraft()
        if (saved != null && saved.optString("connection") != destination.connectionId) {
            message("El recorrido pendiente corresponde a otra conexión de Virtus.")
            stopSelf()
            return START_NOT_STICKY
        }
        draft = saved ?: JSONObject().put("connection", destination.connectionId)
            .put("key", UUID.randomUUID().toString()).put("points", JSONArray())
        try {
            persist(draft!!)
            manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 5_000L, 5f, this, Looper.getMainLooper())
            recording = true
            message("Virtus está grabando el recorrido.")
        } catch (_: Exception) {
            message("No se pudo iniciar la grabación GPS.")
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onLocationChanged(location: Location) {
        val current = draft ?: return
        if (!location.hasAccuracy() || location.accuracy > 50f) return
        val points = current.getJSONArray("points")
        val now = System.currentTimeMillis()
        val started = current.optLong("start_ms", now)
        if (now - started >= 24 * 60 * 60_000L || points.length() >= 8000) {
            Settings.read(this)?.takeIf { it.enabled }?.let(::finishRoute) ?: stopSelf()
            return
        }
        current.put("start_ms", started).put("end_ms", now.coerceAtLeast(started + 1))
        points.put(JSONArray().put(location.latitude).put(location.longitude))
        try {
            persist(current)
        } catch (_: Exception) {
            message("Se detuvo la grabación porque no se pudo guardar el punto GPS.")
            stopSelf()
        }
    }

    override fun onProviderEnabled(provider: String) = Unit

    override fun onProviderDisabled(provider: String) {
        message("El GPS se desactivó. Podés continuar o terminar el recorrido desde Virtus.")
        stopSelf()
    }

    @Deprecated("Compatibilidad con Android anterior a la versión 10")
    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit

    private fun finishRoute(settings: Settings) {
        manager.removeUpdates(this)
        val current = draft ?: readDraft()
        if (current == null || current.getJSONArray("points").length() < 2) {
            message("Todavía no hay suficientes puntos GPS para compartir.")
            stopSelf()
            return
        }
        if (current.getString("connection") != settings.connectionId) {
            message("El recorrido pendiente corresponde a otra conexión de Virtus.")
            stopSelf()
            return
        }
        val points = current.getJSONArray("points")
        val coordinates = JSONArray()
        val count = minOf(points.length(), 800)
        for (index in 0 until count) {
            coordinates.put(points.getJSONArray((index.toLong() * (points.length() - 1) / (count - 1)).toInt()))
        }
        val key = current.getString("key")
        val start = current.getLong("start_ms")
        val end = current.getLong("end_ms")
        val payload = JSONObject().put("key", key).put("title", "Recorrido con el Motorola")
            .put("start_ms", start).put("end_ms", end)
            .put("observed_ms", System.currentTimeMillis().coerceAtLeast(end)).put("points", coordinates)
        try {
            Outbox(this).use { it.save(settings.connectionId, listOf(Outbound("route:$key", OutboundKind.ROUTE, payload.toString()))) }
            draftFile.delete()
            synchronizeSoon(this)
            message("Recorrido guardado. Virtus lo enviará en la próxima sincronización.")
        } catch (_: Exception) {
            message("El recorrido sigue en el teléfono. Volvé a intentar el envío.")
        } finally {
            stopSelf()
        }
    }

    private fun readDraft(): JSONObject? {
        if (!draftFile.baseFile.exists()) return null
        return JSONObject(String(draftFile.readFully(), Charsets.UTF_8))
    }

    private fun persist(value: JSONObject) {
        val stream = draftFile.startWrite()
        try {
            stream.write(value.toString().toByteArray())
            draftFile.finishWrite(stream)
        } catch (error: Exception) {
            draftFile.failWrite(stream)
            throw error
        }
    }

    private fun notification(): Notification {
        val channel = "route_recording"
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(channel, "Recorridos de Virtus", NotificationManager.IMPORTANCE_LOW),
        )
        val finish = PendingIntent.getService(
            this, 1, Intent(this, PhoneRouteService::class.java).setAction(FINISH_ROUTE), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(this, channel).setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle("Virtus · Recorrido GPS").setContentText("Grabando un recorrido en el Motorola")
            .addAction(Notification.Action.Builder(null, "Terminar y compartir", finish).build())
            .setOngoing(true).build()
    }

    private fun message(value: String) = Toast.makeText(this, value, Toast.LENGTH_LONG).show()

    override fun onDestroy() {
        manager.removeUpdates(this)
        super.onDestroy()
    }
}
