package local.virtus.collector

import android.app.AlertDialog
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.contracts.ExerciseRouteRequestContract
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ExerciseRoute
import androidx.health.connect.client.records.ExerciseRouteResult
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.temporal.ChronoUnit

internal class RouteImport(
    private val activity: ComponentActivity,
    state: Bundle?,
    private val report: (String) -> Unit,
) {
    private var pending = state?.getBundle("pendingRoute")
    private val requestRoute = activity.registerForActivityResult(ExerciseRouteRequestContract()) { route ->
        val details = pending
        pending = null
        if (route != null && details != null) queue(details, route)
        else report("No se compartió el recorrido.")
    }

    fun saveState(state: Bundle) {
        state.putBundle("pendingRoute", pending)
    }

    fun choose() {
        activity.lifecycleScope.launch {
            if (HealthConnectClient.getSdkStatus(activity) != HealthConnectClient.SDK_AVAILABLE) {
                report("Health Connect no está disponible.")
                return@launch
            }
            val client = HealthConnectClient.getOrCreate(activity)
            try {
                val permission = HealthPermission.getReadPermission(ExerciseSessionRecord::class)
                if (permission !in client.permissionController.getGrantedPermissions()) {
                    report("Primero autorizá la lectura de entrenamientos.")
                    return@launch
                }
                val now = Instant.now()
                val sessions = client.readRecords(ReadRecordsRequest(
                    ExerciseSessionRecord::class, TimeRangeFilter.between(now.minus(30, ChronoUnit.DAYS), now),
                    ascendingOrder = false, pageSize = 50,
                )).records.filter { it.exerciseRouteResult !is ExerciseRouteResult.NoData }
                if (sessions.isEmpty()) {
                    report("Todavía no hay entrenamientos con recorrido en Health Connect.")
                    return@launch
                }
                val zone = Settings.read(activity)?.zone ?: java.time.ZoneId.systemDefault()
                val titles = sessions.map {
                    val time = it.startTime.atZone(zone).toLocalDateTime().withSecond(0).withNano(0)
                    "${time.toString().replace('T', ' ')} · ${it.title.orEmpty().ifBlank { "Entrenamiento" }}"
                }.toTypedArray()
                AlertDialog.Builder(activity).setTitle("Recorridos de los últimos 30 días")
                    .setItems(titles) { _, index -> share(sessions[index]) }
                    .setNegativeButton("Cancelar", null).show()
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                report("No se pudieron leer los recorridos de Health Connect.")
            }
        }
    }

    private fun share(session: ExerciseSessionRecord) {
        val details = Bundle().apply {
            putString("id", session.metadata.id)
            putLong("start", session.startTime.toEpochMilli())
            putLong("end", session.endTime.toEpochMilli())
            putString("title", session.title.orEmpty().ifBlank { "Entrenamiento" }.take(120))
        }
        when (val route = session.exerciseRouteResult) {
            is ExerciseRouteResult.Data -> queue(details, route.exerciseRoute)
            is ExerciseRouteResult.ConsentRequired -> {
                pending = details
                requestRoute.launch(session.metadata.id)
            }
            else -> report("El entrenamiento no tiene recorrido.")
        }
    }

    private fun queue(details: Bundle, route: ExerciseRoute) {
        activity.lifecycleScope.launch {
            val settings = Settings.read(activity)?.takeIf { it.enabled }
            if (settings == null) {
                report("Guardá primero una conexión activa a Virtus.")
                return@launch
            }
            val points = route.route.sortedBy { it.time }
            if (points.size < 2) {
                report("El recorrido tiene menos de dos puntos.")
                return@launch
            }
            val count = minOf(points.size, 800)
            val coordinates = JSONArray()
            for (index in 0 until count) {
                val point = points[(index.toLong() * (points.size - 1) / (count - 1)).toInt()]
                coordinates.put(JSONArray().put(point.latitude).put(point.longitude))
            }
            val key = hash(details.getString("id").orEmpty())
            val payload = JSONObject().put("key", key)
                .put("title", details.getString("title"))
                .put("start_ms", details.getLong("start")).put("end_ms", details.getLong("end"))
                .put("observed_ms", Instant.now().toEpochMilli()).put("points", coordinates)
            try {
                withContext(Dispatchers.IO) {
                    Outbox(activity).use { box ->
                        box.save(settings.connectionId, listOf(Outbound("route:$key", OutboundKind.ROUTE, payload.toString())))
                    }
                }
                if (synchronize(activity, foreground = true)) report("Recorrido compartido con Virtus.")
                else report("Recorrido guardado para el próximo envío.")
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                report("No se pudo registrar el recorrido.")
            }
        }
    }
}
