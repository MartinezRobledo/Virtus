package local.virtus.collector

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.os.Process
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeartRateVariabilityRmssdRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.CancellationException
import java.time.Instant
import java.time.LocalDate

internal val healthTypes = mapOf(
    "health_steps" to StepsRecord::class,
    "health_sleep" to SleepSessionRecord::class,
    "health_exercise" to ExerciseSessionRecord::class,
    "health_heart" to HeartRateRecord::class,
    "health_resting_heart" to RestingHeartRateRecord::class,
    "health_hrv" to HeartRateVariabilityRmssdRecord::class,
)
internal const val backgroundPermission = HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND

internal fun hasUsagePermission(context: Context): Boolean {
    val ops = context.getSystemService(AppOpsManager::class.java)
    @Suppress("DEPRECATION")
    return ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName) ==
        AppOpsManager.MODE_ALLOWED
}

internal fun backgroundAvailable(client: HealthConnectClient): Boolean =
    client.features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND) ==
        HealthConnectFeatures.FEATURE_STATUS_AVAILABLE

internal fun usage(context: Context, settings: Settings, now: Instant): List<Outbound> {
    val feed = "android_apps"
    val observed = now.toEpochMilli()
    if (!settings.usage) return listOf(report(feed, "paused", observed))
    if (!hasUsagePermission(context)) return listOf(report(feed, "permission", observed))
    val since = now.atZone(settings.zone).toLocalDate().minusDays(2).atStartOfDay(settings.zone)
    val beginning = since.toInstant().toEpochMilli()
    val scanFrom = since.minusDays(1).toInstant().toEpochMilli()
    val service = context.getSystemService(UsageStatsManager::class.java)
    val events = service.queryEvents(scanFrom, observed)
        ?: return listOf(report(feed, "unavailable", observed))
    val rows = mutableListOf<Outbound>()
    val open = mutableMapOf<String, Pair<Long, MutableSet<String>>>()
    val event = UsageEvents.Event()

    fun close(pkg: String, end: Long) {
        val originalStart = open.remove(pkg)?.first ?: return
        if (end > beginning && originalStart < end) {
            rows += sample(feed, hash("$pkg:$originalStart"), originalStart, end, pkg, observed)
        }
    }

    while (events.hasNextEvent() && events.getNextEvent(event)) {
        val pkg = event.packageName
        val activity = event.className.orEmpty()
        when (event.eventType) {
            UsageEvents.Event.ACTIVITY_RESUMED -> if (!pkg.isNullOrBlank()) {
                open.getOrPut(pkg) { event.timeStamp to mutableSetOf() }.second.add(activity)
            }
            UsageEvents.Event.ACTIVITY_PAUSED, UsageEvents.Event.ACTIVITY_STOPPED ->
                if (!pkg.isNullOrBlank()) {
                    val active = open[pkg]?.second
                    if (active != null && active.remove(activity) && active.isEmpty()) close(pkg, event.timeStamp)
                }
            UsageEvents.Event.DEVICE_SHUTDOWN, UsageEvents.Event.DEVICE_STARTUP,
            UsageEvents.Event.SCREEN_NON_INTERACTIVE, UsageEvents.Event.KEYGUARD_SHOWN ->
                open.keys.toList().forEach { close(it, event.timeStamp) }
        }
    }
    open.keys.toList().forEach { close(it, observed) }
    return rows + report(feed, if (rows.isEmpty()) "empty" else "ready", observed)
}

internal suspend fun health(
    context: Context, settings: Settings, now: Instant, foreground: Boolean,
): List<Outbound> {
    val observed = now.toEpochMilli()
    fun all(state: String) = healthTypes.keys.map { report(it, state, observed) }
    if (!settings.health) return all("paused")
    if (HealthConnectClient.getSdkStatus(context) != HealthConnectClient.SDK_AVAILABLE) return all("unavailable")
    val client = HealthConnectClient.getOrCreate(context)
    val granted = client.permissionController.getGrantedPermissions()
    if (!foreground && (!backgroundAvailable(client) || backgroundPermission !in granted)) {
        return all("permission")
    }

    val origins = settings.origin.takeIf(String::isNotEmpty)
        ?.let { setOf(DataOrigin(it)) }.orEmpty()
    val today = now.atZone(settings.zone).toLocalDate()
    val first = today.minusDays(6)
    val range = TimeRangeFilter.between(first.atStartOfDay(settings.zone).toInstant(), now)
    return buildList {
        for ((feed, recordType) in healthTypes) {
            if (HealthPermission.getReadPermission(recordType) !in granted) {
                add(report(feed, "permission", observed))
                continue
            }
            try {
                val rows = when (feed) {
                    "health_steps", "health_heart" -> aggregate(client, settings, first, today, now, feed, origins)
                    "health_resting_heart" -> records<RestingHeartRateRecord>(client, range, origins).mapNotNull {
                        vital(feed, it.metadata.id, it.metadata.dataOrigin.packageName, it.time, now, it.beatsPerMinute)
                    }
                    "health_hrv" -> records<HeartRateVariabilityRmssdRecord>(client, range, origins).mapNotNull {
                        vital(feed, it.metadata.id, it.metadata.dataOrigin.packageName,
                            it.time, now, it.heartRateVariabilityMillis)
                    }
                    "health_sleep" -> records<SleepSessionRecord>(client, range, origins).mapNotNull {
                        interval(feed, it.metadata.id, it.metadata.dataOrigin.packageName,
                            it.startTime, it.endTime, now)
                    }
                    else -> records<ExerciseSessionRecord>(client, range, origins).mapNotNull {
                        val kind = when (it.exerciseType) {
                            ExerciseSessionRecord.EXERCISE_TYPE_WALKING -> "Caminata"
                            ExerciseSessionRecord.EXERCISE_TYPE_RUNNING -> "Carrera"
                            ExerciseSessionRecord.EXERCISE_TYPE_BIKING -> "Ciclismo"
                            else -> "Entrenamiento"
                        }
                        interval(feed, it.metadata.id, "$kind · ${it.metadata.dataOrigin.packageName}",
                            it.startTime, it.endTime, now)
                    }
                }
                addAll(rows)
                add(report(feed, if (rows.isEmpty()) "empty" else "ready", observed))
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: SecurityException) {
                add(report(feed, "permission", observed))
            } catch (_: Exception) {
                add(report(feed, "unavailable", observed))
            }
        }
    }
}

private suspend fun aggregate(
    client: HealthConnectClient, settings: Settings, first: LocalDate, today: LocalDate,
    now: Instant, feed: String, origins: Set<DataOrigin>,
): List<Outbound> {
    val metric = if (feed == "health_steps") StepsRecord.COUNT_TOTAL else HeartRateRecord.BPM_AVG
    return buildList {
        var day = first
        while (day <= today) {
            val start = day.atStartOfDay(settings.zone).toInstant()
            val end = minOf(day.plusDays(1).atStartOfDay(settings.zone).toInstant(), now)
            if (end > start) {
                val result = client.aggregate(AggregateRequest(setOf(metric),
                    TimeRangeFilter.between(start, end), origins))
                val value = result[metric]
                if (value != null) {
                    val subject = settings.origin.ifEmpty { "Health Connect combinado" }
                    add(sample(feed, hash("$day:${settings.zone.id}"), start.toEpochMilli(),
                        end.toEpochMilli(), subject, now.toEpochMilli(), value))
                }
            }
            day = day.plusDays(1)
        }
    }
}

private suspend inline fun <reified T : Record> records(
    client: HealthConnectClient, range: TimeRangeFilter, origins: Set<DataOrigin>,
): List<T> = buildList {
    var page: String? = null
    do {
        val response = client.readRecords(ReadRecordsRequest(T::class, range, dataOriginFilter = origins,
            pageSize = 500, pageToken = page))
        addAll(response.records)
        val next = response.pageToken?.takeUnless(String::isEmpty)
        check(next == null || next != page) { "Paginación inválida." }
        page = next
    } while (page != null)
}

private fun interval(
    feed: String, id: String, subject: String, start: Instant, end: Instant, now: Instant,
): Outbound? {
    val boundedEnd = minOf(end, now)
    if (boundedEnd.toEpochMilli() <= start.toEpochMilli() || boundedEnd.epochSecond - start.epochSecond > 7 * 86400)
        return null
    return sample(feed, hash(id), start.toEpochMilli(), boundedEnd.toEpochMilli(), subject, now.toEpochMilli())
}

private fun vital(
    feed: String, id: String, origin: String, time: Instant, now: Instant, amount: Number,
): Outbound? {
    val start = time.toEpochMilli()
    val observed = now.toEpochMilli()
    if (start >= observed) return null
    return sample(feed, hash(id), start, start + 1, origin, observed, amount)
}
