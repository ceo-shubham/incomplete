package `in`.zenstro.voicestudio

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.net.Uri
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.text.Editable
import android.text.TextWatcher
import android.view.ActionMode
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.SeekBar
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.DividerItemDecoration
import androidx.recyclerview.widget.LinearLayoutManager
import `in`.zenstro.voicestudio.databinding.ActivityMainBinding
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity(), TextToSpeech.OnInitListener {

    private lateinit var binding: ActivityMainBinding
    private lateinit var lineAdapter: ScriptLineAdapter
    private lateinit var historyAdapter: HistoryAdapter

    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var mediaPlayer: MediaPlayer? = null
    private var speechRecognizer: SpeechRecognizer? = null
    private var isListening = false

    private val ioExecutor = Executors.newSingleThreadExecutor()
    private val prefs by lazy { getSharedPreferences("zenstro_mobile_prefs", MODE_PRIVATE) }

    private var speechSpeed = 0.85f
    private var speechPitch = 1.0f
    private var selectedLang = "Auto"
    private var useRemoteOmni = false
    private var remoteUrl = ""

    private val playbackQueue = mutableListOf<ScriptLine>()
    private var queueIndex = -1
    private var isQueueRunning = false

    private var sttInsertStart = 0
    private var sttInsertEnd = 0
    private var currentHighlight = ""
    private val historyItems = mutableListOf<HistoryClip>()
    private val pendingWavSaves = mutableMapOf<String, Pair<String, File>>()

    private val languageOptions = listOf(
        "Auto",
        "English (India)",
        "Hindi (India)",
        "English (US)",
        "English (UK)"
    )

    private val openDocLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) loadTextFromUri(uri)
    }

    private val requestMicPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) startSpeechToText()
        else toast("Microphone permission is needed for Voice → Text.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        loadPreferences()
        loadHistory()

        tts = TextToSpeech(this, this)
        setupLists()
        setupEditorAndSelectionPopup()
        setupControls()
        setupSettings()

        if (binding.scriptInput.text.isNullOrBlank()) {
            loadSampleScript()
        } else {
            syncLinesFromEditor()
        }
        updateEngineBadge()
        updateSpeedLabels()
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            ttsReady = true
            applyTtsSettings()
            tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {}
                override fun onDone(utteranceId: String?) {
                    runOnUiThread {
                        val saved = utteranceId?.let { pendingWavSaves.remove(it) }
                        if (saved != null) {
                            recordHistory("Saved WAV", saved.first, saved.second.absolutePath)
                            toast("Saved WAV to History!")
                            return@runOnUiThread
                        }
                        if (isQueueRunning) {
                            playNextInQueue()
                        } else {
                            lineAdapter.setActiveLine(null)
                        }
                    }
                }
                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) {
                    runOnUiThread {
                        if (utteranceId != null && pendingWavSaves.remove(utteranceId) != null) {
                            toast("WAV export failed.")
                            return@runOnUiThread
                        }
                        isQueueRunning = false
                        lineAdapter.setActiveLine(null)
                    }
                }
            })
        } else {
            toast("Could not initialize mobile TTS engine.")
        }
    }

    private fun setupLists() {
        lineAdapter = ScriptLineAdapter(
            onPlaySingle = { line ->
                speakQueue(listOf(line), "Line ${line.index}")
            },
            onSpeakHighlight = { phrase ->
                speakSinglePhrase(phrase, "Selected Text")
            },
            onSelectionCountChanged = { count ->
                binding.playSelectedLinesBtn.text = if (count > 0) "▶ Play Selected ($count)" else "▶ Play Selected"
                binding.playSelectedLinesBtn.isEnabled = count > 0
            }
        )
        binding.linesRecycler.layoutManager = LinearLayoutManager(this)
        binding.linesRecycler.adapter = lineAdapter
        binding.linesRecycler.addItemDecoration(DividerItemDecoration(this, DividerItemDecoration.VERTICAL))

        historyAdapter = HistoryAdapter(
            onReplay = { clip ->
                switchTab("studio")
                if (clip.wavPath != null && File(clip.wavPath).exists()) {
                    playLocalAudioFile(File(clip.wavPath))
                } else {
                    speakSinglePhrase(clip.text, clip.label)
                }
            },
            onLoadToStudio = { clip ->
                binding.scriptInput.setText(clip.text)
                syncLinesFromEditor()
                switchTab("studio")
                toast("Loaded from History")
            }
        )
        binding.historyRecycler.layoutManager = LinearLayoutManager(this)
        binding.historyRecycler.adapter = historyAdapter
        historyAdapter.submitList(historyItems.toList())
    }

    private fun setupEditorAndSelectionPopup() {
        binding.scriptInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                syncLinesFromEditor()
            }
        })

        binding.scriptInput.onSelectionChangeCallback = { start, end ->
            val txt = binding.scriptInput.text?.toString() ?: ""
            if (end > start && end <= txt.length) {
                val sub = txt.substring(start, end).trim()
                if (sub.isNotEmpty()) {
                    currentHighlight = sub
                    binding.selectionPopupLabel.text = "Selected (${sub.length} chars): ${sub.take(36)}"
                    binding.selectionPopupBar.visibility = View.VISIBLE
                } else {
                    hideSelectionBar()
                }
            } else {
                hideSelectionBar()
            }
        }

        binding.scriptInput.customSelectionActionModeCallback = object : ActionMode.Callback {
            private val SPEAK_MENU_ID = 9002
            override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                menu.add(0, SPEAK_MENU_ID, 0, "▶ Speak Text")
                return true
            }
            override fun onPrepareActionMode(mode: ActionMode, menu: Menu): Boolean = false
            override fun onActionItemClicked(mode: ActionMode, item: MenuItem): Boolean {
                if (item.itemId == SPEAK_MENU_ID) {
                    val s = binding.scriptInput.selectionStart.coerceAtLeast(0)
                    val e = binding.scriptInput.selectionEnd.coerceAtLeast(0)
                    val txt = binding.scriptInput.text?.toString() ?: ""
                    if (e > s && e <= txt.length) {
                        val sub = txt.substring(s, e).trim()
                        if (sub.isNotEmpty()) speakSinglePhrase(sub, "Selected Text")
                    }
                    mode.finish()
                    return true
                }
                return false
            }
            override fun onDestroyActionMode(mode: ActionMode) {}
        }

        binding.speakSelectionBtn.setOnClickListener {
            if (currentHighlight.isNotEmpty()) {
                speakSinglePhrase(currentHighlight, "Selected Text")
            }
        }
    }

    private fun hideSelectionBar() {
        currentHighlight = ""
        binding.selectionPopupBar.visibility = View.GONE
    }

    private fun setupControls() {
        binding.navStudioBtn.setOnClickListener { switchTab("studio") }
        binding.navHistoryBtn.setOnClickListener { switchTab("history") }
        binding.navSettingsBtn.setOnClickListener { switchTab("settings") }
        binding.backToStudioBtn.setOnClickListener { switchTab("studio") }

        binding.uploadFileBtn.setOnClickListener {
            openDocLauncher.launch(arrayOf("text/*", "application/json"))
        }

        binding.sampleBtn.setOnClickListener { loadSampleScript() }
        binding.clearBtn.setOnClickListener {
            stopAllPlayback()
            binding.scriptInput.setText("")
            syncLinesFromEditor()
            hideSelectionBar()
        }

        binding.liveMicBtn.setOnClickListener {
            if (isListening) {
                stopSpeechToText()
            } else {
                if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                    == PackageManager.PERMISSION_GRANTED
                ) {
                    startSpeechToText()
                } else {
                    requestMicPerm.launch(Manifest.permission.RECORD_AUDIO)
                }
            }
        }

        binding.playSelectedLinesBtn.setOnClickListener {
            val selected = lineAdapter.getSelectedLines()
            if (selected.isNotEmpty()) speakQueue(selected, "Selected Lines")
        }

        binding.playFullBtn.setOnClickListener {
            val all = lineAdapter.getAllLines()
            if (all.isNotEmpty()) speakQueue(all, "Full Script")
            else toast("Write or paste some text first.")
        }

        binding.stopBtn.setOnClickListener { stopAllPlayback() }

        binding.speed075Btn.setOnClickListener { setSpeed(0.75f) }
        binding.speed085Btn.setOnClickListener { setSpeed(0.85f) }

        binding.saveWavBtn.setOnClickListener { saveFullScriptWav() }

        binding.clearHistoryBtn.setOnClickListener {
            historyItems.clear()
            saveHistory()
            historyAdapter.submitList(emptyList())
            toast("History cleared")
        }
    }

    private fun setupSettings() {
        binding.speedSeekBar.progress = ((speechSpeed - 0.50f) / 0.05f).toInt().coerceIn(0, 18)
        binding.speedSeekBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser) setSpeed(0.50f + progress * 0.05f)
            }
            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {}
        })

        binding.pitchSeekBar.progress = ((speechPitch - 0.70f) / 0.05f).toInt().coerceIn(0, 12)
        binding.pitchSeekBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser) {
                    speechPitch = 0.70f + progress * 0.05f
                    applyTtsSettings()
                    savePreferences()
                    updateSpeedLabels()
                }
            }
            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {}
        })

        val langAdapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, languageOptions)
        langAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        binding.languageSpinner.adapter = langAdapter
        val idx = languageOptions.indexOf(selectedLang).coerceAtLeast(0)
        binding.languageSpinner.setSelection(idx)
        binding.languageSpinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                selectedLang = languageOptions[pos]
                applyTtsSettings()
                savePreferences()
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.remoteOmniSwitch.isChecked = useRemoteOmni
        binding.remoteUrlInput.setText(remoteUrl)
        binding.remoteOmniSwitch.setOnCheckedChangeListener { _, checked ->
            useRemoteOmni = checked
            remoteUrl = binding.remoteUrlInput.text.toString().trim()
            savePreferences()
            updateEngineBadge()
        }
        binding.remoteUrlInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                remoteUrl = s?.toString()?.trim() ?: ""
                savePreferences()
            }
        })
    }

    private fun switchTab(tab: String) {
        binding.studioView.visibility = if (tab == "studio") View.VISIBLE else View.GONE
        binding.historyView.visibility = if (tab == "history") View.VISIBLE else View.GONE
        binding.settingsView.visibility = if (tab == "settings") View.VISIBLE else View.GONE

        val primary = ContextCompat.getColor(this, R.color.zenstro_primary)
        val secondary = ContextCompat.getColor(this, R.color.zenstro_secondary)
        binding.navStudioBtn.setTextColor(if (tab == "studio") primary else secondary)
        binding.navHistoryBtn.setTextColor(if (tab == "history") primary else secondary)
    }

    private fun setSpeed(value: Float) {
        speechSpeed = value.coerceIn(0.50f, 1.40f)
        binding.speedSeekBar.progress = ((speechSpeed - 0.50f) / 0.05f).toInt().coerceIn(0, 18)
        applyTtsSettings()
        savePreferences()
        updateSpeedLabels()
        updateEngineBadge()
    }

    private fun updateSpeedLabels() {
        val sp = String.format(Locale.US, "%.2fx", speechSpeed)
        val pt = String.format(Locale.US, "%.2fx", speechPitch)
        binding.quickSpeedLabel.text = "Speed: $sp"
        binding.settingsSpeedLabel.text = "Speaking Speed: $sp"
        binding.settingsPitchLabel.text = "Voice Pitch: $pt"
    }

    private fun updateEngineBadge() {
        val sp = String.format(Locale.US, "%.2fx", speechSpeed)
        binding.engineBadgeText.text = if (useRemoteOmni && remoteUrl.isNotBlank()) {
            "Laptop OmniVoice GPU · $sp"
        } else {
            "Mobile Processor TTS · $sp"
        }
    }

    private fun applyTtsSettings() {
        val engine = tts ?: return
        engine.setSpeechRate(speechSpeed)
        engine.setPitch(speechPitch)
        val loc = when (selectedLang) {
            "Hindi (India)" -> Locale("hi", "IN")
            "English (India)" -> Locale("en", "IN")
            "English (US)" -> Locale.US
            "English (UK)" -> Locale.UK
            else -> Locale("en", "IN")
        }
        engine.language = loc
    }

    private fun syncLinesFromEditor() {
        val raw = binding.scriptInput.text?.toString() ?: ""
        val lines = raw.lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .mapIndexed { idx, txt -> ScriptLine(index = idx + 1, text = txt) }
        lineAdapter.submitLines(lines)
    }

    private fun loadSampleScript() {
        val sample = listOf(
            "Welcome to Zenstro Voice Studio on mobile.",
            "Type or paste any script here and select words to hear them immediately.",
            "नमस्ते! आप किसी भी लाइन को चुनकर तुरंत लाइव आवाज़ में सुन सकते हैं।"
        ).joinToString("\n")
        binding.scriptInput.setText(sample)
        syncLinesFromEditor()
    }

    private fun loadTextFromUri(uri: Uri) {
        try {
            val content = contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() } ?: ""
            if (content.isBlank()) {
                toast("Selected file is empty.")
                return
            }
            binding.scriptInput.setText(content.trim())
            syncLinesFromEditor()
            toast("File loaded")
        } catch (e: Exception) {
            toast("Could not read file: ${e.message}")
        }
    }

    private fun speakSinglePhrase(phrase: String, label: String) {
        speakQueue(listOf(ScriptLine(index = -1, text = phrase)), label)
    }

    private fun speakQueue(lines: List<ScriptLine>, label: String) {
        stopAllPlayback()
        if (lines.isEmpty()) return
        playbackQueue.clear()
        playbackQueue.addAll(lines)
        queueIndex = -1
        isQueueRunning = true
        playNextInQueue(label)
    }

    private fun playNextInQueue(labelOverride: String? = null) {
        queueIndex += 1
        if (queueIndex >= playbackQueue.size) {
            isQueueRunning = false
            lineAdapter.setActiveLine(null)
            return
        }
        val item = playbackQueue[queueIndex]
        lineAdapter.setActiveLine(if (item.index > 0) item.index else null)

        val label = labelOverride ?: if (item.index > 0) "Line ${item.index}" else "Selected Text"
        recordHistory(label, item.text, null)

        if (useRemoteOmni && remoteUrl.isNotBlank()) {
            speakViaRemoteOmniVoice(item.text)
        } else {
            speakViaMobileProcessor(item.text)
        }
    }

    private fun speakViaMobileProcessor(text: String) {
        if (!ttsReady) {
            toast("Mobile TTS engine is still warming up.")
            isQueueRunning = false
            return
        }
        applyTtsSettings()
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "zenstro_${System.currentTimeMillis()}")
    }

    private fun speakViaRemoteOmniVoice(text: String) {
        val base = remoteUrl.trimEnd('/')
        ioExecutor.execute {
            try {
                val conn = (URL("$base/api/synthesize/line").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 4000
                    readTimeout = 30000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json")
                }
                val payload = JSONObject().apply {
                    put("text", text)
                    put("speed", speechSpeed.toDouble())
                    put("language", if (selectedLang == "Hindi (India)") "Hindi" else if (selectedLang.startsWith("English")) "English" else "Auto")
                }
                conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }

                if (conn.responseCode != 200) {
                    throw RuntimeException("HTTP ${conn.responseCode}")
                }
                val bytes = conn.inputStream.use { it.readBytes() }
                val tmp = File(cacheDir, "omni_live_${System.currentTimeMillis()}.wav")
                tmp.writeBytes(bytes)

                runOnUiThread {
                    playLocalAudioFile(tmp) {
                        if (isQueueRunning) playNextInQueue() else lineAdapter.setActiveLine(null)
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    toast("Laptop OmniVoice unreachable; switching to Mobile Processor TTS.")
                    speakViaMobileProcessor(text)
                }
            }
        }
    }

    private fun playLocalAudioFile(file: File, onDone: (() -> Unit)? = null) {
        mediaPlayer?.release()
        mediaPlayer = MediaPlayer().apply {
            setDataSource(file.absolutePath)
            setOnCompletionListener {
                onDone?.invoke()
            }
            prepare()
            start()
        }
    }

    private fun saveFullScriptWav() {
        val fullText = binding.scriptInput.text?.toString()?.trim() ?: ""
        if (fullText.isEmpty()) {
            toast("Write or paste text before saving WAV.")
            return
        }
        if (!ttsReady) {
            toast("Mobile TTS engine not ready yet.")
            return
        }
        val exportsDir = File(filesDir, "exports").apply { mkdirs() }
        val outFile = File(exportsDir, "zenstro_${System.currentTimeMillis()}.wav")
        val uttId = "save_${UUID.randomUUID()}"
        pendingWavSaves[uttId] = Pair(fullText, outFile)
        applyTtsSettings()
        tts?.synthesizeToFile(fullText, Bundle(), outFile, uttId)
    }

    private fun stopAllPlayback() {
        isQueueRunning = false
        playbackQueue.clear()
        tts?.stop()
        try {
            mediaPlayer?.stop()
            mediaPlayer?.release()
        } catch (_: Exception) {}
        mediaPlayer = null
        lineAdapter.setActiveLine(null)
    }

    private fun startSpeechToText() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            toast("Speech recognition service unavailable on this device.")
            return
        }
        val currentText = binding.scriptInput.text?.toString() ?: ""
        if (currentText.isNotEmpty() && !currentText.endsWith("\n")) {
            binding.scriptInput.append("\n")
        }
        sttInsertStart = binding.scriptInput.text?.length ?: 0
        sttInsertEnd = sttInsertStart

        speechRecognizer?.destroy()
        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    isListening = true
                    binding.liveMicBtn.text = "■ Stop Mic"
                    binding.sttLiveStatus.visibility = View.VISIBLE
                    binding.sttLiveStatus.text = "Listening live... speak now"
                }
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onError(error: Int) {
                    stopSpeechToText()
                }
                override fun onPartialResults(partialResults: Bundle?) {
                    val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = matches?.firstOrNull()?.trim() ?: return
                    replaceSttSpan(text, false)
                }
                override fun onResults(results: Bundle?) {
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = matches?.firstOrNull()?.trim() ?: ""
                    if (text.isNotEmpty()) replaceSttSpan(text, true)
                    stopSpeechToText()
                }
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            val langTag = when (selectedLang) {
                "Hindi (India)" -> "hi-IN"
                "English (India)" -> "en-IN"
                "English (US)" -> "en-US"
                else -> "en-IN"
            }
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, langTag)
        }
        speechRecognizer?.startListening(intent)
    }

    private fun replaceSttSpan(text: String, isFinal: Boolean) {
        val editable = binding.scriptInput.text ?: return
        val s = sttInsertStart.coerceIn(0, editable.length)
        val e = sttInsertEnd.coerceIn(s, editable.length)
        val rep = if (isFinal) "$text\n" else text
        editable.replace(s, e, rep)
        sttInsertEnd = (s + rep.length).coerceAtMost(editable.length)
        if (isFinal) sttInsertStart = sttInsertEnd
    }

    private fun stopSpeechToText() {
        isListening = false
        try {
            speechRecognizer?.stopListening()
            speechRecognizer?.destroy()
        } catch (_: Exception) {}
        speechRecognizer = null
        binding.liveMicBtn.text = "🎙 Voice → Text"
        binding.sttLiveStatus.visibility = View.GONE
    }

    private fun recordHistory(label: String, text: String, wavPath: String?) {
        val ts = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
        val sp = String.format(Locale.US, "%.2fx", speechSpeed)
        val entry = HistoryClip(
            id = "h_${System.currentTimeMillis()}",
            label = label,
            text = text,
            meta = "$label · $ts · $sp · $selectedLang",
            wavPath = wavPath
        )
        historyItems.add(0, entry)
        if (historyItems.size > 40) historyItems.removeAt(historyItems.lastIndex)
        saveHistory()
        historyAdapter.submitList(historyItems.toList())
    }

    private fun saveHistory() {
        val arr = JSONArray()
        for (item in historyItems) {
            arr.put(JSONObject().apply {
                put("id", item.id)
                put("label", item.label)
                put("text", item.text)
                put("meta", item.meta)
                if (item.wavPath != null) put("wavPath", item.wavPath)
            })
        }
        prefs.edit().putString("clip_history", arr.toString()).apply()
    }

    private fun loadHistory() {
        historyItems.clear()
        val raw = prefs.getString("clip_history", null) ?: return
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                historyItems.add(
                    HistoryClip(
                        id = o.getString("id"),
                        label = o.getString("label"),
                        text = o.getString("text"),
                        meta = o.getString("meta"),
                        wavPath = if (o.has("wavPath")) o.getString("wavPath") else null
                    )
                )
            }
        } catch (_: Exception) {}
    }

    private fun savePreferences() {
        prefs.edit()
            .putFloat("speed", speechSpeed)
            .putFloat("pitch", speechPitch)
            .putString("lang", selectedLang)
            .putBoolean("remoteOmni", useRemoteOmni)
            .putString("remoteUrl", remoteUrl)
            .apply()
    }

    private fun loadPreferences() {
        speechSpeed = prefs.getFloat("speed", 0.85f)
        speechPitch = prefs.getFloat("pitch", 1.0f)
        selectedLang = prefs.getString("lang", "Auto") ?: "Auto"
        useRemoteOmni = prefs.getBoolean("remoteOmni", false)
        remoteUrl = prefs.getString("remoteUrl", "") ?: ""
    }

    private fun toast(msg: String) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
    }

    override fun onDestroy() {
        stopAllPlayback()
        stopSpeechToText()
        tts?.shutdown()
        ioExecutor.shutdownNow()
        super.onDestroy()
    }
}
