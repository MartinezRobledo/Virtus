package local.virtus.collector

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.time.Instant
import java.util.concurrent.TimeUnit

private const val PERIODIC = "virtus-monitoring"
private const val VOICE_SYNC = "virtus-voice-sync"
private val lock = Mutex()

internal fun schedule(context: Context, enabled: Boolean) {
    val manager = WorkManager.getInstance(context)
    if (enabled) {
        val work = PeriodicWorkRequestBuilder<SyncWorker>(30, TimeUnit.MINUTES)
            .setInitialDelay(30, TimeUnit.MINUTES).build()
        manager.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, work)
    } else {
        manager.cancelUniqueWork(PERIODIC)
        manager.cancelUniqueWork(VOICE_SYNC)
    }
}

internal fun synchronizeVoiceSoon(context: Context) {
    WorkManager.getInstance(context).enqueueUniqueWork(
        VOICE_SYNC, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<SyncWorker>().build(),
    )
}

internal suspend fun synchronize(context: Context, foreground: Boolean): Boolean =
    withContext(Dispatchers.IO) {
        lock.withLock {
            val settings = Settings.read(context) ?: return@withLock true
            if (!settings.enabled) return@withLock true
            val now = Instant.now()
            fun failed(feed: String) = report(feed, "unavailable", now.toEpochMilli())
            val appRows = try {
                usage(context, settings, now)
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                listOf(failed("android_apps"))
            }
            val healthRows = try {
                health(context, settings, now, foreground)
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                healthTypes.keys.map(::failed)
            }
            Outbox(context).use { box ->
                box.save(settings.connectionId, appRows + healthRows)
                try {
                    repeat(25) {
                        val active = Settings.read(context)
                        if (active?.enabled != true || active != settings) return@withLock true
                        val batch = box.next(settings.connectionId)
                        if (batch.isEmpty()) {
                            prefs(context).edit().putString("status", "Último envío: ${Instant.now().atZone(settings.zone).toLocalDateTime().withNano(0)}").apply()
                            return@withLock true
                        }
                        transmit(settings, batch)
                        box.acknowledge(settings.connectionId, batch)
                    }
                    prefs(context).edit().putString("status", "Envío parcial. Se continuará en el próximo intento.").apply()
                } catch (cancel: CancellationException) {
                    throw cancel
                } catch (error: Exception) {
                    val reason = error.message?.takeIf { it.startsWith("El servidor respondió HTTP") }
                        ?.let { " $it" }.orEmpty()
                    prefs(context).edit().putString("status", "Pendiente de enviar.$reason Los registros siguen en el teléfono.").apply()
                }
                false
            }
        }
    }

class SyncWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = try {
        if (synchronize(applicationContext, foreground = false)) Result.success() else Result.retry()
    } catch (cancel: CancellationException) {
        throw cancel
    } catch (_: Exception) {
        Result.retry()
    }
}
