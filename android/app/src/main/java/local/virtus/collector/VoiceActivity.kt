package local.virtus.collector

import android.app.Activity
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.speech.RecognizerIntent
import android.text.InputFilter
import android.widget.Button
import android.widget.EditText
import android.widget.RemoteViews
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.util.UUID

class VoiceWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val intent = Intent(context, VoiceActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val open = PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)
        val widget = RemoteViews(context.packageName, R.layout.voice_widget)
        widget.setOnClickPendingIntent(R.id.dictate_note, open)
        manager.updateAppWidget(ids, widget)
    }
}

class VoiceActivity : ComponentActivity() {
    private lateinit var draft: EditText
    private lateinit var status: TextView
    private lateinit var noteId: String
    private var saved = false
    private val speech = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val transcript = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
        if (result.resultCode == Activity.RESULT_OK && !transcript.isNullOrBlank()) {
            draft.setText(transcript)
            status.text = "Revisá el texto antes de guardarlo."
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val settings = Settings.read(this)
        noteId = savedInstanceState?.getString("noteId") ?: UUID.randomUUID().toString()
        saved = savedInstanceState?.getBoolean("saved") ?: false
        val content = panel()
        content.addView(text("Nota de contexto", 26))
        content.addView(text("Podés revisar o editar la transcripción antes de enviarla.", 16))
        draft = EditText(this).apply {
            hint = "Por ejemplo: a la tarde me cuesta concentrarme en el comedor"
            minLines = 3
            filters = arrayOf(InputFilter.LengthFilter(2000))
            setText(savedInstanceState?.getString("draft").orEmpty())
            isEnabled = !saved
        }
        content.addView(draft)
        status = text(if (saved) "Nota guardada en el teléfono." else "", 15)
        val dictate = Button(this).apply {
            text = "Dictar"
            isEnabled = !saved
            setOnClickListener { startSpeech() }
        }
        content.addView(dictate)
        content.addView(Button(this).apply {
            text = "Guardar nota"
            isEnabled = !saved
            setOnClickListener {
                val body = draft.text.toString().trim()
                if (body.isEmpty()) {
                    status.text = "Ingresá el texto de la nota."
                    return@setOnClickListener
                }
                val active = Settings.read(this@VoiceActivity)
                if (active == null || !active.enabled) {
                    status.text = "Abrí el recolector y activá su conexión antes de guardar la nota."
                    return@setOnClickListener
                }
                isEnabled = false
                draft.isEnabled = false
                dictate.isEnabled = false
                lifecycleScope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            val note = voiceNote(noteId, LocalDate.now(active.zone).toString(), body)
                            Outbox(applicationContext).use { it.save(active.connectionId, listOf(note)) }
                        }
                        saved = true
                        status.text = "Nota guardada en el teléfono. Se enviará con la próxima sincronización."
                        synchronizeVoiceSoon(applicationContext)
                    } catch (cancel: CancellationException) {
                        throw cancel
                    } catch (_: Exception) {
                        status.text = "Revisá el almacenamiento y volvé a intentar."
                        isEnabled = true
                        draft.isEnabled = true
                        dictate.isEnabled = true
                    }
                }
            }
        })
        content.addView(status)
        setContentView(ScrollView(this).apply { addView(content) })
        if (savedInstanceState == null && settings?.enabled == true) startSpeech()
        if (settings?.enabled != true && !saved) {
            status.text = "Abrí el recolector y activá su conexión para enviar notas."
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("noteId", noteId)
        outState.putString("draft", draft.text.toString())
        outState.putBoolean("saved", saved)
    }

    private fun startSpeech() {
        val request = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        try {
            speech.launch(request)
        } catch (_: ActivityNotFoundException) {
            status.text = "El teléfono no ofrece dictado. Podés escribir la nota."
        }
    }
}
