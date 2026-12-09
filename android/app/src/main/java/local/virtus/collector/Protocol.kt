package local.virtus.collector

import android.content.Context
import android.content.ContentValues
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URI
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import java.time.ZoneId
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory

private const val INGEST_PATH = "/v1/monitoring/batches"
private const val PREFS = "collector"

internal fun hash(value: String): String =
    MessageDigest.getInstance("SHA-256").digest(value.toByteArray())
        .joinToString("") { "%02x".format(it) }

internal fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

internal data class Settings(
    val address: String,
    val token: String,
    val zone: ZoneId,
    val origin: String,
    val certificate: String,
    val usage: Boolean,
    val health: Boolean,
    val enabled: Boolean,
) {
    init {
        val uri = URI(address)
        require(uri.host != null && uri.rawUserInfo == null && uri.rawQuery == null &&
                uri.rawFragment == null && uri.rawPath.isEmpty()) { "Ingresá solo la dirección y el puerto." }
        val loopback = uri.host == "127.0.0.1" || uri.host == "localhost"
        require(uri.scheme == "https" || (uri.scheme == "http" && loopback)) {
            "Ingresá una dirección HTTPS, o HTTP con 127.0.0.1 por USB."
        }
        require(token.matches(Regex("[A-Za-z0-9_-]{43}"))) { "El token de Virtus tiene 43 caracteres." }
        require(origin.isEmpty() || origin.matches(Regex("[a-zA-Z0-9_.]{1,200}"))) {
            "El origen debe ser un identificador de paquete Android."
        }
    }

    val connectionId = hash("$address\n$token")
    val endpoint = URI(address + INGEST_PATH).toURL()

    fun write(context: Context) {
        check(prefs(context).edit()
            .putString("address", address).putString("token", token).putString("zone", zone.id)
            .putString("origin", origin).putString("certificate", certificate)
            .putBoolean("usage", usage).putBoolean("health", health).putBoolean("enabled", enabled)
            .commit()) { "No se pudo guardar la conexión." }
    }

    companion object {
        fun read(context: Context): Settings? {
            val p = prefs(context)
            return runCatching {
                Settings(p.getString("address", "").orEmpty(), p.getString("token", "").orEmpty(),
                    ZoneId.of(p.getString("zone", ZoneId.systemDefault().id)),
                    p.getString("origin", "").orEmpty(), p.getString("certificate", "").orEmpty(),
                    p.getBoolean("usage", true), p.getBoolean("health", true), p.getBoolean("enabled", false))
            }.getOrNull()
        }
    }
}

internal enum class OutboundKind(val code: Int) { SAMPLE(0), REPORT(1), NOTE(2), ROUTE(3) }

internal data class Outbound(val id: String, val kind: OutboundKind, val data: String)

internal class Outbox(context: Context) : SQLiteOpenHelper(context, "monitoring.sqlite3", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE outbox(
            connection TEXT NOT NULL, id TEXT NOT NULL, report INTEGER NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (connection, id)
        )""")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun save(connection: String, batch: List<Outbound>) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            for (entry in batch) {
                val row = db.insertWithOnConflict("outbox", null, ContentValues().apply {
                    put("connection", connection)
                    put("id", entry.id)
                    put("report", entry.kind.code)
                    put("payload", entry.data)
                }, SQLiteDatabase.CONFLICT_REPLACE)
                check(row != -1L) { "No se pudo guardar el registro en el teléfono." }
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun next(connection: String): List<Outbound> = readableDatabase.rawQuery(
        "SELECT id, report, payload FROM outbox WHERE connection = ? ORDER BY report DESC, rowid LIMIT 200",
        arrayOf(connection),
    ).use { cursor ->
        buildList {
            while (cursor.moveToNext()) {
                val kind = OutboundKind.entries.first { it.code == cursor.getInt(1) }
                if (isNotEmpty() && first().kind == OutboundKind.ROUTE && kind != OutboundKind.ROUTE) break
                // The old column keeps 0 and 1 for samples and reports.
                add(Outbound(cursor.getString(0), kind, cursor.getString(2)))
                if (first().kind == OutboundKind.ROUTE && size == 3) break
                if (first().kind == OutboundKind.NOTE && size == 25) break
            }
        }
    }

    fun acknowledge(connection: String, batch: List<Outbound>) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            for (entry in batch) {
                db.delete("outbox", "connection = ? AND id = ? AND payload = ?",
                    arrayOf(connection, entry.id, entry.data))
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }
}

internal fun sample(
    feed: String, key: String, start: Long, end: Long, subject: String, observed: Long, amount: Number? = null,
): Outbound {
    val payload = JSONObject().put("feed", feed).put("key", key)
        .put("start_ms", start).put("end_ms", end).put("observed_ms", observed)
        .put("subject", subject.take(253)).put("amount", amount ?: JSONObject.NULL)
    return Outbound("$feed:$key", OutboundKind.SAMPLE, payload.toString())
}

internal fun report(feed: String, state: String, observed: Long): Outbound {
    val payload = JSONObject().put("feed", feed).put("state", state).put("observed_ms", observed)
    return Outbound("report:$feed", OutboundKind.REPORT, payload.toString())
}

internal fun voiceNote(id: String, day: String, body: String): Outbound =
    Outbound("note:$id", OutboundKind.NOTE, JSONObject().put("id", id)
        .put("day", day).put("body", body).toString())

internal fun transmit(settings: Settings, batch: List<Outbound>) {
    val samples = JSONArray()
    val reports = JSONArray()
    val notes = JSONArray()
    val routes = JSONArray()
    for (entry in batch) {
        val column = when (entry.kind) {
            OutboundKind.SAMPLE -> samples
            OutboundKind.REPORT -> reports
            OutboundKind.NOTE -> notes
            OutboundKind.ROUTE -> routes
        }
        column.put(JSONObject(entry.data))
    }
    val payload = JSONObject().put("samples", samples).put("reports", reports)
    if (notes.length() > 0) payload.put("notes", notes)
    if (routes.length() > 0) payload.put("routes", routes)
    val body = payload.toString().toByteArray()
    val connection = settings.endpoint.openConnection(Proxy.NO_PROXY) as HttpURLConnection
    try {
        if (connection is HttpsURLConnection && settings.certificate.isNotEmpty()) {
            val certificate = CertificateFactory.getInstance("X.509")
                .generateCertificate(settings.certificate.byteInputStream())
            val store = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
                load(null)
                setCertificateEntry("virtus", certificate)
            }
            val trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            trust.init(store)
            connection.sslSocketFactory = SSLContext.getInstance("TLS").apply {
                init(null, trust.trustManagers, null)
            }.socketFactory
        }
        connection.instanceFollowRedirects = false
        connection.connectTimeout = 6000
        connection.readTimeout = 6000
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Content-Type", "application/json")
        connection.setRequestProperty("Authorization", "Bearer ${settings.token}")
        connection.setFixedLengthStreamingMode(body.size)
        connection.outputStream.use { it.write(body) }
        val status = connection.responseCode
        if (status != 200) throw IOException("El servidor respondió HTTP $status.")
        val result = connection.inputStream.bufferedReader().use { JSONObject(it.readText()) }
        if (result.optInt("samples", -1) != samples.length() || result.optInt("reports", -1) != reports.length() ||
            (notes.length() > 0 && result.optInt("notes", -1) != notes.length()) ||
            (routes.length() > 0 && result.optInt("routes", -1) != routes.length())) {
            throw IOException("El servidor no confirmó el lote completo.")
        }
    } finally {
        connection.disconnect()
    }
}
