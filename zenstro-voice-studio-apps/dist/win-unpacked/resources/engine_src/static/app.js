(() => {
  "use strict";

  const SAMPLE_SCRIPT = [
    "Welcome to Zenstro Voice Studio, running locally on your NVIDIA GPU.",
    "You can upload any script, select a few specific lines, or highlight just one phrase to hear it live.",
    "नमस्ते! आप अपनी स्क्रिप्ट की किसी भी लाइन को चुनकर तुरंत लाइव आवाज़ में सुन सकते हैं।",
    "When everything sounds right, convert the entire script into a clean WAV or MP3 file in one click.",
  ].join("\n");

  const PRESETS = {
    default: { gender: "Auto", age: "Auto", pitch: "Auto", style: "Default", accent: "Auto" },
    studio_male: { gender: "Male", age: "Young Adult", pitch: "Moderate Pitch", style: "Default", accent: "American Accent" },
    warm_female: { gender: "Female", age: "Young Adult", pitch: "Moderate Pitch", style: "Default", accent: "British Accent" },
    indian_male: { gender: "Male", age: "Young Adult", pitch: "Moderate Pitch", style: "Default", accent: "Indian Accent" },
    indian_female: { gender: "Female", age: "Young Adult", pitch: "Moderate Pitch", style: "Default", accent: "Indian Accent" },
  };

  const state = {
    viewMode: "split", // "split" | "editor" | "lines"
    voiceMode: "design", // "design" | "clone"
    filename: "sample-script.txt",
    lines: [],
    selectedIndices: new Set(),
    lastCheckedIndex: null,
    editingIndex: null,
    highlightedText: "",
    editorSyncTimer: null,

    queue: [], // Array<{ label: string, text: string, lineIndex: number | null }>
    queuePos: -1,
    runId: 0,
    isPlaying: false,
    isPaused: false,
    activeAudioUrl: null,
    activeClipMeta: null,
    activeFetchCtrl: null,
    prefetchFetchCtrl: null,

    clipCache: new Map(), // key -> { blob, url, duration, latency, rtf, cacheHit }
    activeJobId: null,
    jobPollTimer: null,
    healthTimer: null,
    lastSelectionPoint: null,
    stt: {
      recording: false,
      stream: null,
      audioCtx: null,
      source: null,
      processor: null,
      preBuffer: [],
      speechChunks: [],
      inSpeech: false,
      silenceMs: 0,
      speechMs: 0,
      pendingUploads: 0,
      snapshotInFlight: false,
      msSinceSnapshot: 0,
      generation: 0,
      insertStart: 0,
      insertEnd: 0,
      queueChain: Promise.resolve(),
    },
  };

  const audioPlayer = new Audio();
  audioPlayer.preload = "auto";

  // DOM helpers
  const $ = (id) => document.getElementById(id);
  const el = {
    navStudioBtn: $("navStudioBtn"),
    navHistoryBtn: $("navHistoryBtn"),
    historyCountBadge: $("historyCountBadge"),
    navSettingsBtn: $("navSettingsBtn"),
    studioView: $("studioView"),
    historyView: $("historyView"),
    settingsView: $("settingsView"),
    backToStudioBtn: $("backToStudioBtn"),
    historyBackBtn: $("historyBackBtn"),
    openHistoryQuickBtn: $("openHistoryQuickBtn"),
    clearClipHistoryBtn: $("clearClipHistoryBtn"),
    clipHistoryList: $("clipHistoryList"),
    clipHistoryCount: $("clipHistoryCount"),
    testVoiceBtn: $("testVoiceBtn"),
    openVoiceSettingsBtn: $("openVoiceSettingsBtn"),
    sttOpenSettingsBtn: $("sttOpenSettingsBtn"),
    quickSpeedRange: $("quickSpeedRange"),
    quickSpeedVal: $("quickSpeedVal"),
    activeVoiceSummary: $("activeVoiceSummary"),

    gpuBadge: $("gpuBadge"),
    gpuStatusText: $("gpuStatusText"),
    vramChip: $("vramChip"),
    fileUploadInput: $("fileUploadInput"),
    audioToTextInput: $("audioToTextInput"),
    toggleSttBtn: $("toggleSttBtn"),
    sttDrawer: $("sttDrawer"),
    sttMicBtn: $("sttMicBtn"),
    sttFlushBtn: $("sttFlushBtn"),
    sttStatusText: $("sttStatusText"),
    sttMeterFill: $("sttMeterFill"),
    sttLangSelect: $("sttLangSelect"),
    sttAutoSpeakToggle: $("sttAutoSpeakToggle"),
    uploadDropZone: $("uploadDropZone"),
    loadSampleBtn: $("loadSampleBtn"),
    clearScriptBtn: $("clearScriptBtn"),
    splitSentencesToggle: $("splitSentencesToggle"),
    docMeta: $("docMeta"),
    viewSplitBtn: $("viewSplitBtn"),
    viewLinesBtn: $("viewLinesBtn"),
    viewEditorBtn: $("viewEditorBtn"),
    quickDictateBtn: $("quickDictateBtn"),
    liveDictatePill: $("liveDictatePill"),
    playSelectedBtn: $("playSelectedBtn"),
    playAllBtn: $("playAllBtn"),
    pauseResumeBtn: $("pauseResumeBtn"),
    stopBtn: $("stopBtn"),
    selectAllBtn: $("selectAllBtn"),
    clearSelBtn: $("clearSelBtn"),
    rangeStart: $("rangeStart"),
    rangeEnd: $("rangeEnd"),
    applyRangeBtn: $("applyRangeBtn"),
    selectionCallout: $("selectionCallout"),
    selectionSnippet: $("selectionSnippet"),
    playHighlightBtn: $("playHighlightBtn"),
    clearHighlightBtn: $("clearHighlightBtn"),
    linesContainer: $("linesContainer"),
    editorWrap: $("editorWrap"),
    rawTextArea: $("rawTextArea"),
    cacheStatusHint: $("cacheStatusHint"),

    prefetchState: $("prefetchState"),
    nowPlayingLabel: $("nowPlayingLabel"),
    synthStatsLabel: $("synthStatsLabel"),
    nowPlayingText: $("nowPlayingText"),
    audioScrubber: $("audioScrubber"),
    timeCurrent: $("timeCurrent"),
    timeTotal: $("timeTotal"),
    prevQueueBtn: $("prevQueueBtn"),
    transportToggleBtn: $("transportToggleBtn"),
    nextQueueBtn: $("nextQueueBtn"),
    downloadCurrentClipBtn: $("downloadCurrentClipBtn"),

    modeDesignBtn: $("modeDesignBtn"),
    modeCloneBtn: $("modeCloneBtn"),
    designSection: $("designSection"),
    cloneSection: $("cloneSection"),
    languageSelect: $("languageSelect"),
    genderSelect: $("genderSelect"),
    ageSelect: $("ageSelect"),
    pitchSelect: $("pitchSelect"),
    styleSelect: $("styleSelect"),
    accentSelect: $("accentSelect"),
    instructPreview: $("instructPreview"),

    savedVoiceSelect: $("savedVoiceSelect"),
    deleteVoiceBtn: $("deleteVoiceBtn"),
    cloneNameInput: $("cloneNameInput"),
    cloneFileInput: $("cloneFileInput"),
    cloneRefTextInput: $("cloneRefTextInput"),
    autoTranscribeToggle: $("autoTranscribeToggle"),
    uploadCloneBtn: $("uploadCloneBtn"),

    speedRange: $("speedRange"),
    speedVal: $("speedVal"),
    stepsSelect: $("stepsSelect"),
    cfgInput: $("cfgInput"),
    normalizeToggle: $("normalizeToggle"),
    denoiseToggle: $("denoiseToggle"),

    exportTitleInput: $("exportTitleInput"),
    exportFormatSelect: $("exportFormatSelect"),
    gapSelect: $("gapSelect"),
    convertFullBtn: $("convertFullBtn"),
    convertSelectedBtn: $("convertSelectedBtn"),
    jobProgressBox: $("jobProgressBox"),
    jobProgressText: $("jobProgressText"),
    jobProgressFill: $("jobProgressFill"),
    jobCurrentLine: $("jobCurrentLine"),
    cancelJobBtn: $("cancelJobBtn"),
    exportsList: $("exportsList"),
    selectionPopover: $("selectionPopover"),
    popoverMeta: $("popoverMeta"),
    popoverSpeakBtn: $("popoverSpeakBtn"),
    popoverAddLineBtn: $("popoverAddLineBtn"),
    popoverCloseBtn: $("popoverCloseBtn"),
    toast: $("toast"),
  };

  let toastTimer = null;
  function showToast(message, isError = false) {
    el.toast.textContent = message;
    el.toast.classList.toggle("is-error", isError);
    el.toast.classList.add("is-visible");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.toast.classList.remove("is-visible");
    }, isError ? 5000 : 3200);
  }

  function formatSec(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "00:00";
    const s = Math.floor(sec);
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  function getVoiceConfig() {
    return {
      mode: state.voiceMode,
      language: el.languageSelect.value || "Auto",
      gender: el.genderSelect.value || "Auto",
      age: el.ageSelect.value || "Auto",
      pitch: el.pitchSelect.value || "Auto",
      style: el.styleSelect.value || "Default",
      accent: el.accentSelect.value || "Auto",
      voice_id: el.savedVoiceSelect.value || null,
      ref_text: null,
      speed: parseFloat(el.speedRange.value || "0.85"),
      num_step: parseInt(el.stepsSelect.value || "16", 10),
      guidance_scale: parseFloat(el.cfgInput.value || "2.0"),
      denoise: Boolean(el.denoiseToggle.checked),
      normalize_text: Boolean(el.normalizeToggle.checked),
    };
  }

  function clipSignature(text, cfg) {
    return JSON.stringify([
      text.trim(),
      cfg.mode,
      cfg.language,
      cfg.mode === "design" ? [cfg.gender, cfg.age, cfg.pitch, cfg.style, cfg.accent] : cfg.voice_id,
      cfg.speed,
      cfg.num_step,
      cfg.guidance_scale,
      cfg.denoise,
      cfg.normalize_text,
    ]);
  }

  function updateInstructPreview() {
    const cfg = getVoiceConfig();
    const parts = [];
    for (const val of [cfg.gender, cfg.age, cfg.pitch]) {
      if (val && val !== "Auto") parts.push(val.toLowerCase());
    }
    if (cfg.style && cfg.style !== "Default" && cfg.style !== "Auto") {
      parts.push(cfg.style.toLowerCase());
    }
    if (cfg.accent && cfg.accent !== "Auto") parts.push(cfg.accent.toLowerCase());
    el.instructPreview.textContent = parts.length
      ? `instruct: "${parts.join(", ")}"`
      : "instruct: auto (model default)";
    updateActiveVoiceSummary();
  }

  function updateActiveVoiceSummary() {
    const cfg = getVoiceConfig();
    let voiceLabel = "Auto Design";
    if (cfg.mode === "clone") {
      const selOpt = el.savedVoiceSelect.options[el.savedVoiceSelect.selectedIndex];
      voiceLabel = selOpt && selOpt.value ? `Clone: ${selOpt.text}` : "Clone (select voice)";
    } else {
      const attrs = [cfg.gender, cfg.accent].filter((v) => v && v !== "Auto");
      if (attrs.length) voiceLabel = attrs.join(" · ");
    }
    el.activeVoiceSummary.textContent = `Voice: ${voiceLabel} · ${cfg.language} · ${cfg.speed.toFixed(2)}x`;
  }

  function setSpeed(val) {
    const clamped = Math.max(0.5, Math.min(1.4, Number(val) || 0.85));
    const fixed = clamped.toFixed(2);
    el.speedRange.value = String(clamped);
    el.quickSpeedRange.value = String(Math.min(1.35, clamped));
    el.speedVal.textContent = fixed;
    el.quickSpeedVal.textContent = fixed;
    document.querySelectorAll(".speed-pill").forEach((pill) => {
      const pVal = parseFloat(pill.getAttribute("data-speed") || "0");
      pill.classList.toggle("is-active", Math.abs(pVal - clamped) < 0.015);
    });
    updateActiveVoiceSummary();
    savePreferences();
    renderLines();
  }

  function switchSection(section) {
    const showSettings = section === "settings";
    const showHistory = section === "history";
    const showStudio = !showSettings && !showHistory;
    el.studioView.style.display = showStudio ? "grid" : "none";
    el.historyView.style.display = showHistory ? "flex" : "none";
    el.settingsView.style.display = showSettings ? "flex" : "none";
    el.navStudioBtn.classList.toggle("is-active", showStudio);
    el.navHistoryBtn.classList.toggle("is-active", showHistory);
    el.navSettingsBtn.classList.toggle("is-active", showSettings);
    hideSelectionPopover();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const HISTORY_KEY = "zenstro_clip_history_v1";
  let clipHistory = [];
  let savedExportsCount = 0;

  function updateHistoryBadges() {
    el.clipHistoryCount.textContent = `${clipHistory.length} ${clipHistory.length === 1 ? "item" : "items"}`;
    el.historyCountBadge.textContent = String(clipHistory.length + savedExportsCount);
  }

  function loadClipHistory() {
    try {
      const raw = localStorage.getItem(HISTORY_KEY);
      clipHistory = raw ? JSON.parse(raw) : [];
      if (!Array.isArray(clipHistory)) clipHistory = [];
    } catch {
      clipHistory = [];
    }
    renderClipHistory();
  }

  function saveClipHistory() {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(clipHistory.slice(0, 50)));
    } catch {}
  }

  function recordClipHistory(label, text, durationS, cfg) {
    const clean = (text || "").trim();
    if (!clean) return;
    const entry = {
      id: `h_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      label: label || "Live Clip",
      text: clean,
      duration_s: Number(durationS || 0),
      language: cfg.language || "Auto",
      speed: Number(cfg.speed || 0.85),
      mode: cfg.mode || "design",
      created_at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    };
    clipHistory = [entry, ...clipHistory.filter((x) => !(x.text === clean && Math.abs(x.speed - entry.speed) < 0.01))].slice(0, 50);
    saveClipHistory();
    renderClipHistory();
  }

  function renderClipHistory() {
    updateHistoryBadges();
    el.clipHistoryList.innerHTML = "";
    if (!clipHistory.length) {
      el.clipHistoryList.innerHTML = `<div class="panel-subtitle">No live clips spoken yet. Highlight text or play any line in Studio.</div>`;
      return;
    }

    for (const item of clipHistory) {
      const card = document.createElement("div");
      card.className = "history-clip-item";

      const head = document.createElement("div");
      head.className = "export-head";
      const title = document.createElement("div");
      title.className = "export-meta";
      title.textContent = `${item.label} · ${item.created_at} · ${item.duration_s.toFixed(1)}s · ${item.speed.toFixed(2)}x · ${item.language}`;

      const btns = document.createElement("div");
      btns.className = "action-group";

      const replayBtn = document.createElement("button");
      replayBtn.type = "button";
      replayBtn.className = "btn btn-primary btn-sm";
      replayBtn.textContent = "▶ Replay";
      replayBtn.addEventListener("click", () => {
        switchSection("studio");
        startQueuePlayback([{ label: item.label, text: item.text, lineIndex: null }]);
      });

      const loadBtn = document.createElement("button");
      loadBtn.type = "button";
      loadBtn.className = "btn btn-outline btn-sm";
      loadBtn.textContent = "Load";
      loadBtn.title = "Load text into Studio box";
      loadBtn.addEventListener("click", async () => {
        await segmentAndApplyText(item.text, "from-history.txt");
        switchSection("studio");
        showToast("Loaded text from History into Studio.");
      });

      const dlBtn = document.createElement("button");
      dlBtn.type = "button";
      dlBtn.className = "btn btn-subtle btn-sm";
      dlBtn.textContent = "WAV";
      dlBtn.addEventListener("click", () => downloadLineWav(item.text, `zenstro-${item.id}.wav`));

      btns.append(replayBtn, loadBtn, dlBtn);
      head.append(title, btns);

      const textEl = document.createElement("div");
      textEl.className = "history-clip-text";
      textEl.textContent = item.text;

      card.append(head, textEl);
      el.clipHistoryList.appendChild(card);
    }
  }

  const PREFS_KEY = "zenstro_voice_studio_prefs_v1";
  function savePreferences() {
    try {
      const prefs = {
        voiceMode: state.voiceMode,
        language: el.languageSelect.value,
        sttLang: el.sttLangSelect.value,
        sttAutoSpeak: el.sttAutoSpeakToggle.checked,
        gender: el.genderSelect.value,
        age: el.ageSelect.value,
        pitch: el.pitchSelect.value,
        style: el.styleSelect.value,
        accent: el.accentSelect.value,
        speed: el.speedRange.value,
        steps: el.stepsSelect.value,
        cfg: el.cfgInput.value,
        normalize: el.normalizeToggle.checked,
        denoise: el.denoiseToggle.checked,
        splitSentences: el.splitSentencesToggle.checked,
        gapMs: el.gapSelect.value,
        exportFormat: el.exportFormatSelect.value,
      };
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {}
  }

  function loadPreferences() {
    try {
      const raw = localStorage.getItem(PREFS_KEY);
      if (!raw) return;
      const p = JSON.parse(raw);
      if (p.voiceMode === "clone" || p.voiceMode === "design") setVoiceMode(p.voiceMode);
      if (p.language) el.languageSelect.value = p.language;
      if (p.sttLang) el.sttLangSelect.value = p.sttLang;
      if (typeof p.sttAutoSpeak === "boolean") el.sttAutoSpeakToggle.checked = p.sttAutoSpeak;
      if (p.gender) el.genderSelect.value = p.gender;
      if (p.age) el.ageSelect.value = p.age;
      if (p.pitch) el.pitchSelect.value = p.pitch;
      if (p.style) el.styleSelect.value = p.style;
      if (p.accent) el.accentSelect.value = p.accent;
      if (p.steps) el.stepsSelect.value = p.steps;
      if (p.cfg) el.cfgInput.value = p.cfg;
      if (typeof p.normalize === "boolean") el.normalizeToggle.checked = p.normalize;
      if (typeof p.denoise === "boolean") el.denoiseToggle.checked = p.denoise;
      if (typeof p.splitSentences === "boolean") el.splitSentencesToggle.checked = p.splitSentences;
      if (p.gapMs) el.gapSelect.value = p.gapMs;
      if (p.exportFormat) el.exportFormatSelect.value = p.exportFormat;
      if (p.speed) setSpeed(parseFloat(p.speed));
    } catch {}
  }

  function setVoiceMode(mode) {
    state.voiceMode = mode;
    el.modeDesignBtn.classList.toggle("is-active", mode === "design");
    el.modeCloneBtn.classList.toggle("is-active", mode === "clone");
    el.designSection.style.display = mode === "design" ? "flex" : "none";
    el.cloneSection.style.display = mode === "clone" ? "flex" : "none";
    updateActiveVoiceSummary();
    renderLines();
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    el.viewSplitBtn.classList.toggle("is-active", mode === "split");
    el.viewEditorBtn.classList.toggle("is-active", mode === "editor");
    el.viewLinesBtn.classList.toggle("is-active", mode === "lines");
    el.viewSplitBtn.setAttribute("aria-selected", String(mode === "split"));
    el.viewEditorBtn.setAttribute("aria-selected", String(mode === "editor"));
    el.viewLinesBtn.setAttribute("aria-selected", String(mode === "lines"));

    const showEditor = mode === "split" || mode === "editor";
    const showLines = mode === "split" || mode === "lines";
    el.editorWrap.classList.toggle("is-visible", showEditor);
    el.editorWrap.classList.toggle("is-split", mode === "split");
    el.linesContainer.style.display = showLines ? "block" : "none";
  }

  async function segmentAndApplyText(text, filename = state.filename, preserveSelection = false, skipTextareaUpdate = false) {
    const clean = (text || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    state.filename = filename;
    if (!skipTextareaUpdate) {
      el.rawTextArea.value = clean;
    }

    if (!clean.trim()) {
      state.lines = [];
      state.selectedIndices.clear();
      renderLines();
      updateActionButtons();
      return;
    }

    try {
      const res = await fetch("/api/segment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: clean,
          split_sentences: el.splitSentencesToggle.checked,
        }),
      });
      if (!res.ok) throw new Error("Failed to segment text");
      const data = await res.json();
      state.lines = data.lines || [];
    } catch {
      const fallback = clean.split("\n").map((s) => s.trim()).filter(Boolean);
      state.lines = fallback.map((t, i) => ({
        index: i + 1,
        id: `line-${i + 1}`,
        text: t,
        char_count: t.length,
      }));
    }

    if (!preserveSelection) {
      state.selectedIndices.clear();
      state.lastCheckedIndex = null;
    }
    renderLines();
    updateActionButtons();
  }

  function updateDocMeta() {
    const totalChars = state.lines.reduce((acc, l) => acc + l.text.length, 0);
    el.docMeta.textContent = `${state.filename} · ${state.lines.length} lines · ${totalChars.toLocaleString()} chars`;
    el.cacheStatusHint.textContent = `Session clips cached: ${state.clipCache.size}`;
  }

  function updateActionButtons() {
    const selectedCount = state.selectedIndices.size;
    const hasHighlight = Boolean(state.highlightedText.trim());
    const hasLines = state.lines.length > 0;

    if (selectedCount > 0) {
      el.playSelectedBtn.textContent = `▶ Play Selected (${selectedCount} ${selectedCount === 1 ? "line" : "lines"})`;
      el.playSelectedBtn.disabled = false;
    } else if (hasHighlight) {
      el.playSelectedBtn.textContent = `▶ Play Highlight (${state.highlightedText.trim().length} chars)`;
      el.playSelectedBtn.disabled = false;
    } else {
      el.playSelectedBtn.textContent = "▶ Play Selected";
      el.playSelectedBtn.disabled = true;
    }

    el.playAllBtn.disabled = !hasLines;
    el.convertFullBtn.disabled = !hasLines || Boolean(state.activeJobId);
    el.convertSelectedBtn.disabled = selectedCount === 0 || Boolean(state.activeJobId);
    el.convertSelectedBtn.textContent = selectedCount > 0 ? `Export Selected (${selectedCount})` : "Export Selected";

    const active = state.isPlaying || state.isPaused || state.queue.length > 0;
    el.stopBtn.disabled = !active;
    el.pauseResumeBtn.disabled = !state.isPlaying && !state.isPaused;
    el.pauseResumeBtn.textContent = state.isPaused ? "Resume" : "Pause";
    el.transportToggleBtn.disabled = !state.isPlaying && !state.isPaused;
    el.transportToggleBtn.textContent = state.isPaused ? "Resume" : (state.isPlaying ? "Pause" : "Play");
    el.prevQueueBtn.disabled = state.queuePos <= 0;
    el.nextQueueBtn.disabled = state.queuePos < 0 || state.queuePos >= state.queue.length - 1;
    el.downloadCurrentClipBtn.disabled = !state.activeAudioUrl;
    updateDocMeta();
  }

  function renderLines() {
    updateDocMeta();
    const container = el.linesContainer;
    container.innerHTML = "";

    if (!state.lines.length) {
      container.innerHTML = `
        <div class="empty-state">
          <strong>No script loaded yet</strong>
          Upload a .txt, .md, .docx, or .srt file above, drop a file here, or switch to Raw Editor to paste text.
        </div>`;
      return;
    }

    const cfg = getVoiceConfig();
    const activeItem = state.queuePos >= 0 ? state.queue[state.queuePos] : null;

    for (const line of state.lines) {
      const row = document.createElement("div");
      const isSelected = state.selectedIndices.has(line.index);
      const isActiveLine = activeItem && activeItem.lineIndex === line.index;
      const isLoadingThis = isActiveLine && state.isPlaying && audioPlayer.paused && !state.isPaused && !state.activeAudioUrl;
      const cached = state.clipCache.get(clipSignature(line.text, cfg));

      row.className = "line-row";
      row.setAttribute("role", "listitem");
      row.dataset.index = String(line.index);
      if (isSelected) row.classList.add("is-selected");
      if (isActiveLine) row.classList.add(isLoadingThis ? "is-loading" : "is-playing");

      const check = document.createElement("input");
      check.type = "checkbox";
      check.className = "line-check";
      check.checked = isSelected;
      check.setAttribute("aria-label", `Select line ${line.index}`);
      check.addEventListener("click", (ev) => {
        handleLineCheckboxClick(line.index, ev.shiftKey, check.checked);
      });

      const num = document.createElement("span");
      num.className = "line-num";
      num.textContent = String(line.index).padStart(2, "0");

      const body = document.createElement("div");
      body.className = "line-body";

      if (state.editingIndex === line.index) {
        const editArea = document.createElement("textarea");
        editArea.className = "line-edit-input";
        editArea.rows = Math.max(2, Math.min(5, Math.ceil(line.text.length / 70)));
        editArea.value = line.text;
        const saveRow = document.createElement("div");
        saveRow.className = "action-group";
        saveRow.style.marginTop = "6px";
        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn btn-primary btn-sm";
        saveBtn.textContent = "Save Line";
        saveBtn.addEventListener("click", () => {
          const val = editArea.value.trim();
          if (val) {
            line.text = val;
            line.char_count = val.length;
          }
          state.editingIndex = null;
          el.rawTextArea.value = state.lines.map((l) => l.text).join("\n");
          renderLines();
        });
        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-subtle btn-sm";
        cancelBtn.textContent = "Cancel";
        cancelBtn.addEventListener("click", () => {
          state.editingIndex = null;
          renderLines();
        });
        saveRow.append(saveBtn, cancelBtn);
        body.append(editArea, saveRow);
      } else {
        const textEl = document.createElement("div");
        textEl.className = "line-text";
        textEl.textContent = line.text;
        body.appendChild(textEl);

        const metaRow = document.createElement("div");
        metaRow.className = "line-meta-row";
        metaRow.appendChild(document.createTextNode(`${line.text.length} chars`));

        if (isActiveLine) {
          const pill = document.createElement("span");
          pill.className = `line-pill ${state.isPaused ? "" : "is-playing"}`;
          pill.textContent = state.isPaused ? "Paused" : "Playing Live";
          metaRow.appendChild(pill);
        } else if (cached) {
          const pill = document.createElement("span");
          pill.className = "line-pill is-cached";
          pill.textContent = `${cached.duration.toFixed(1)}s · cached`;
          metaRow.appendChild(pill);
        }
        body.appendChild(metaRow);
      }

      const actions = document.createElement("div");
      actions.className = "line-actions";

      const playSingleBtn = document.createElement("button");
      playSingleBtn.type = "button";
      playSingleBtn.className = "icon-btn play-btn";
      playSingleBtn.title = "Play only this line live";
      playSingleBtn.textContent = "▶";
      playSingleBtn.addEventListener("click", () => {
        startQueuePlayback([{ label: `Line ${String(line.index).padStart(2, "0")}`, text: line.text, lineIndex: line.index }]);
      });

      const playFromBtn = document.createElement("button");
      playFromBtn.type = "button";
      playFromBtn.className = "icon-btn";
      playFromBtn.title = "Play live from this line to end";
      playFromBtn.textContent = "▶+";
      playFromBtn.addEventListener("click", () => {
        const items = state.lines
          .filter((l) => l.index >= line.index)
          .map((l) => ({ label: `Line ${String(l.index).padStart(2, "0")}`, text: l.text, lineIndex: l.index }));
        startQueuePlayback(items);
      });

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "icon-btn";
      editBtn.title = "Edit this line";
      editBtn.textContent = "Edit";
      editBtn.addEventListener("click", () => {
        state.editingIndex = line.index;
        renderLines();
      });

      const dlBtn = document.createElement("button");
      dlBtn.type = "button";
      dlBtn.className = "icon-btn";
      dlBtn.title = "Download WAV for this line";
      dlBtn.textContent = "WAV";
      dlBtn.addEventListener("click", () => downloadLineWav(line.text, `line-${String(line.index).padStart(2, "0")}.wav`));

      actions.append(playSingleBtn, playFromBtn, editBtn, dlBtn);
      row.append(check, num, body, actions);
      container.appendChild(row);
    }

    if (activeItem && activeItem.lineIndex != null) {
      const activeEl = container.querySelector(`.line-row[data-index="${activeItem.lineIndex}"]`);
      if (activeEl) {
        activeEl.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
  }

  function handleLineCheckboxClick(index, isShift, checked) {
    if (isShift && state.lastCheckedIndex !== null) {
      const start = Math.min(state.lastCheckedIndex, index);
      const end = Math.max(state.lastCheckedIndex, index);
      for (let i = start; i <= end; i++) {
        if (checked) state.selectedIndices.add(i);
        else state.selectedIndices.delete(i);
      }
    } else {
      if (checked) state.selectedIndices.add(index);
      else state.selectedIndices.delete(index);
    }
    state.lastCheckedIndex = index;
    renderLines();
    updateActionButtons();
  }

  function hideSelectionPopover() {
    el.selectionPopover.classList.remove("is-visible");
  }

  function showSelectionPopover(anchor) {
    const clean = state.highlightedText.trim();
    if (!clean) {
      hideSelectionPopover();
      return;
    }
    el.popoverMeta.textContent = `${clean.length} chars`;
    el.selectionPopover.classList.add("is-visible");

    const popRect = el.selectionPopover.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    let x = anchor.x - popRect.width / 2;
    x = Math.max(12, Math.min(vw - popRect.width - 12, x));

    let y = anchor.top - popRect.height - 10;
    if (y < 76) {
      y = Math.min(vh - popRect.height - 12, (anchor.bottom || anchor.top + 22) + 10);
    }

    el.selectionPopover.style.left = `${Math.round(x)}px`;
    el.selectionPopover.style.top = `${Math.round(y)}px`;
  }

  function setHighlightedText(text, anchor = null) {
    const clean = (text || "").trim();
    state.highlightedText = clean;
    if (clean.length > 0) {
      const preview = clean.length > 85 ? `${clean.slice(0, 85)}…` : clean;
      el.selectionSnippet.innerHTML = "";
      const tag = document.createElement("span");
      tag.textContent = `Highlight (${clean.length} chars)`;
      el.selectionSnippet.append(tag, document.createTextNode(preview));
      el.selectionCallout.classList.add("is-visible");
      if (anchor) {
        showSelectionPopover(anchor);
      }
    } else {
      el.selectionCallout.classList.remove("is-visible");
      hideSelectionPopover();
    }
    updateActionButtons();
  }

  function inspectEditorSelection(ev) {
    if (state.viewMode === "lines") return;
    const { selectionStart, selectionEnd, value } = el.rawTextArea;
    if (selectionStart !== selectionEnd) {
      const selected = value.slice(selectionStart, selectionEnd).trim();
      if (!selected) {
        setHighlightedText("");
        return;
      }
      let anchor;
      if (ev && typeof ev.clientX === "number" && (ev.clientX > 0 || ev.clientY > 0)) {
        anchor = { x: ev.clientX, top: ev.clientY - 12, bottom: ev.clientY + 18 };
        state.lastSelectionPoint = anchor;
      } else {
        const box = el.rawTextArea.getBoundingClientRect();
        anchor = state.lastSelectionPoint || { x: box.left + 160, top: box.top + 48, bottom: box.top + 72 };
      }
      setHighlightedText(selected, anchor);
    } else if (ev && ev.type === "mouseup") {
      setHighlightedText("");
    }
  }

  function inspectLinesSelection(ev) {
    if (state.viewMode === "editor") return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) {
      if (ev && ev.type === "mouseup") setHighlightedText("");
      return;
    }
    const text = sel.toString().trim();
    if (!text) {
      setHighlightedText("");
      return;
    }
    const anchorNode = sel.anchorNode;
    if (anchorNode && el.linesContainer.contains(anchorNode)) {
      let anchor = null;
      if (sel.rangeCount > 0) {
        const rect = sel.getRangeAt(0).getBoundingClientRect();
        if (rect.width > 0 || rect.height > 0) {
          anchor = { x: rect.left + rect.width / 2, top: rect.top, bottom: rect.bottom };
        }
      }
      if (!anchor && ev && typeof ev.clientX === "number") {
        anchor = { x: ev.clientX, top: ev.clientY - 12, bottom: ev.clientY + 16 };
      }
      setHighlightedText(text, anchor);
    }
  }

  async function fetchClip(text, signal, isPrefetch = false) {
    const cfg = getVoiceConfig();
    if (cfg.mode === "clone" && !cfg.voice_id) {
      throw new Error("Please select or upload a reference voice in Voice Clone mode.");
    }
    const sig = clipSignature(text, cfg);
    const existing = state.clipCache.get(sig);
    if (existing) {
      return existing;
    }

    const res = await fetch("/api/synthesize/line", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...cfg, text }),
      signal,
    });

    if (!res.ok) {
      let detail = `Synthesis failed (${res.status})`;
      try {
        const errData = await res.json();
        if (errData.detail) detail = errData.detail;
      } catch {}
      throw new Error(detail);
    }

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const duration = parseFloat(res.headers.get("X-Synth-Duration") || "0");
    const latency = parseFloat(res.headers.get("X-Synth-Latency") || "0");
    const rtf = parseFloat(res.headers.get("X-Synth-RTF") || "0");
    const cacheHit = res.headers.get("X-Cache-Hit") === "true";

    const entry = { blob, url, duration, latency, rtf, cacheHit };
    state.clipCache.set(sig, entry);
    if (!isPrefetch) updateDocMeta();
    return entry;
  }

  function abortPendingFetches() {
    if (state.activeFetchCtrl) {
      state.activeFetchCtrl.abort();
      state.activeFetchCtrl = null;
    }
    if (state.prefetchFetchCtrl) {
      state.prefetchFetchCtrl.abort();
      state.prefetchFetchCtrl = null;
    }
  }

  function stopPlayback() {
    state.runId += 1;
    abortPendingFetches();
    audioPlayer.pause();
    audioPlayer.removeAttribute("src");
    audioPlayer.load();
    state.queue = [];
    state.queuePos = -1;
    state.isPlaying = false;
    state.isPaused = false;
    state.activeAudioUrl = null;
    state.activeClipMeta = null;

    el.prefetchState.textContent = "Idle";
    el.prefetchState.className = "line-pill";
    el.nowPlayingLabel.textContent = "Stopped";
    el.synthStatsLabel.textContent = "--";
    el.audioScrubber.value = "0";
    el.audioScrubber.disabled = true;
    el.timeCurrent.textContent = "00:00";
    el.timeTotal.textContent = "00:00";

    renderLines();
    updateActionButtons();
  }

  async function startQueuePlayback(items) {
    if (!items || !items.length) return;
    stopPlayback();
    const myRunId = state.runId;
    state.queue = items;
    state.isPlaying = true;
    state.isPaused = false;
    await playQueueIndex(0, myRunId);
  }

  async function playQueueIndex(idx, myRunId) {
    if (myRunId !== state.runId) return;
    if (idx < 0 || idx >= state.queue.length) {
      state.isPlaying = false;
      state.isPaused = false;
      el.prefetchState.textContent = "Finished";
      el.prefetchState.className = "line-pill is-cached";
      el.nowPlayingLabel.textContent = "Queue complete";
      renderLines();
      updateActionButtons();
      return;
    }

    abortPendingFetches();
    state.queuePos = idx;
    state.isPlaying = true;
    state.isPaused = false;
    state.activeAudioUrl = null;

    const item = state.queue[idx];
    el.nowPlayingLabel.textContent = `${item.label} (${idx + 1} / ${state.queue.length})`;
    el.nowPlayingText.textContent = item.text;
    el.synthStatsLabel.textContent = "Synthesizing on GPU...";
    el.prefetchState.textContent = "GPU Busy";
    el.prefetchState.className = "line-pill is-loading";
    renderLines();
    updateActionButtons();

    const ctrl = new AbortController();
    state.activeFetchCtrl = ctrl;

    try {
      const clip = await fetchClip(item.text, ctrl.signal, false);
      if (myRunId !== state.runId) return;

      state.activeAudioUrl = clip.url;
      state.activeClipMeta = clip;
      el.synthStatsLabel.textContent = clip.cacheHit
        ? `${clip.duration.toFixed(2)}s · instant cache`
        : `${clip.duration.toFixed(2)}s in ${clip.latency.toFixed(2)}s (${clip.rtf.toFixed(2)}x RT)`;
      el.audioScrubber.disabled = false;

      audioPlayer.src = clip.url;
      await audioPlayer.play();
      recordClipHistory(item.label, item.text, clip.duration, getVoiceConfig());
      renderLines();
      updateActionButtons();
      refreshHealth();

      // Look-ahead prefetch next line while current line plays
      if (idx + 1 < state.queue.length && myRunId === state.runId) {
        const nextItem = state.queue[idx + 1];
        el.prefetchState.textContent = `Prefetching ${nextItem.label}...`;
        el.prefetchState.className = "line-pill is-loading";
        const pCtrl = new AbortController();
        state.prefetchFetchCtrl = pCtrl;
        fetchClip(nextItem.text, pCtrl.signal, true)
          .then(() => {
            if (myRunId === state.runId) {
              el.prefetchState.textContent = `${nextItem.label} ready`;
              el.prefetchState.className = "line-pill is-cached";
            }
          })
          .catch(() => {});
      } else {
        el.prefetchState.textContent = "Playing Live";
        el.prefetchState.className = "line-pill is-playing";
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      showToast(err.message || "GPU synthesis failed", true);
      stopPlayback();
    }
  }

  audioPlayer.addEventListener("ended", () => {
    const currentRun = state.runId;
    if (state.isPlaying && !state.isPaused) {
      playQueueIndex(state.queuePos + 1, currentRun);
    }
  });

  audioPlayer.addEventListener("timeupdate", () => {
    const dur = audioPlayer.duration;
    const cur = audioPlayer.currentTime;
    if (Number.isFinite(dur) && dur > 0) {
      el.audioScrubber.value = String((cur / dur) * 100);
      el.timeCurrent.textContent = formatSec(cur);
      el.timeTotal.textContent = formatSec(dur);
    }
  });

  el.audioScrubber.addEventListener("input", () => {
    const dur = audioPlayer.duration;
    if (Number.isFinite(dur) && dur > 0) {
      audioPlayer.currentTime = (parseFloat(el.audioScrubber.value) / 100) * dur;
    }
  });

  function togglePauseResume() {
    if (!state.isPlaying && !state.isPaused) return;
    if (state.isPaused) {
      state.isPaused = false;
      state.isPlaying = true;
      audioPlayer.play().catch(() => {});
    } else {
      state.isPaused = true;
      state.isPlaying = false;
      audioPlayer.pause();
    }
    renderLines();
    updateActionButtons();
  }

  async function downloadLineWav(text, filename) {
    try {
      showToast("Preparing line WAV...");
      const ctrl = new AbortController();
      const clip = await fetchClip(text, ctrl.signal, false);
      const a = document.createElement("a");
      a.href = clip.url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      renderLines();
    } catch (err) {
      showToast(err.message || "Could not export line", true);
    }
  }

  async function handleFileUpload(file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("split_sentences", String(el.splitSentencesToggle.checked));
    try {
      const res = await fetch("/api/parse-file", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "File parse failed");
      state.filename = data.filename;
      state.lines = data.lines || [];
      state.selectedIndices.clear();
      state.lastCheckedIndex = null;
      el.rawTextArea.value = data.text || "";
      el.exportTitleInput.value = file.name.replace(/\.[^.]+$/, "") || "Zenstro Voice Export";
      renderLines();
      updateActionButtons();
      showToast(`Loaded ${state.lines.length} lines from ${data.filename}`);
    } catch (err) {
      showToast(err.message || "Failed to read uploaded file", true);
    }
  }

  async function handleCloneUpload() {
    const file = el.cloneFileInput.files && el.cloneFileInput.files[0];
    if (!file) {
      showToast("Choose a reference audio file first.", true);
      return;
    }
    el.uploadCloneBtn.disabled = true;
    el.uploadCloneBtn.textContent = "Encoding on GPU...";
    try {
      const fd = new FormData();
      fd.append("audio", file);
      fd.append("name", el.cloneNameInput.value.trim());
      fd.append("ref_text", el.cloneRefTextInput.value.trim());
      fd.append("auto_transcribe", String(el.autoTranscribeToggle.checked));
      const res = await fetch("/api/voices/clone", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Voice cloning failed");
      await loadMeta();
      el.savedVoiceSelect.value = data.voice.voice_id;
      el.deleteVoiceBtn.disabled = false;
      el.cloneNameInput.value = "";
      el.cloneRefTextInput.value = "";
      el.cloneFileInput.value = "";
      setVoiceMode("clone");
      showToast(`Voice "${data.voice.name}" encoded and ready.`);
    } catch (err) {
      showToast(err.message || "Voice upload failed", true);
    } finally {
      el.uploadCloneBtn.disabled = false;
      el.uploadCloneBtn.textContent = "Save & Encode Voice";
    }
  }

  async function startBatchExport(linesToConvert) {
    if (!linesToConvert.length) {
      showToast("No lines available to convert.", true);
      return;
    }
    const cfg = getVoiceConfig();
    if (cfg.mode === "clone" && !cfg.voice_id) {
      showToast("Select or upload a reference voice first.", true);
      return;
    }

    try {
      const res = await fetch("/api/jobs/full", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...cfg,
          lines: linesToConvert,
          gap_ms: parseInt(el.gapSelect.value || "350", 10),
          export_format: el.exportFormatSelect.value || "wav",
          title: el.exportTitleInput.value.trim() || "Zenstro Voice Export",
        }),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "Could not start export job");

      state.activeJobId = job.job_id;
      el.jobProgressBox.classList.add("is-visible");
      el.jobProgressFill.style.width = "0%";
      el.jobProgressText.textContent = `Synthesizing 0 / ${job.total_lines} lines...`;
      el.jobCurrentLine.textContent = "";
      updateActionButtons();
      pollBatchJob(job.job_id);
    } catch (err) {
      showToast(err.message || "Export failed to start", true);
    }
  }

  function pollBatchJob(jobId) {
    if (state.jobPollTimer) clearTimeout(state.jobPollTimer);
    const tick = async () => {
      try {
        const res = await fetch(`/api/jobs/${jobId}`);
        if (!res.ok) throw new Error("Job status unavailable");
        const job = await res.json();
        const pct = job.total_lines > 0 ? Math.round((job.completed_lines / job.total_lines) * 100) : 0;
        el.jobProgressFill.style.width = `${pct}%`;
        el.jobProgressText.textContent = `Synthesizing ${job.completed_lines} / ${job.total_lines} lines · ${job.elapsed_s}s`;
        el.jobCurrentLine.textContent = job.current_line_text || "";

        if (job.status === "done") {
          state.activeJobId = null;
          el.jobProgressBox.classList.remove("is-visible");
          updateActionButtons();
          await refreshExports();
          refreshHealth();
          showToast(`Saved to History (${job.duration_s}s)`);
          return;
        }
        if (job.status === "cancelled" || job.status === "error") {
          state.activeJobId = null;
          el.jobProgressBox.classList.remove("is-visible");
          updateActionButtons();
          showToast(job.status === "cancelled" ? "Export cancelled." : (job.error || "Export failed"), job.status === "error");
          return;
        }
        state.jobPollTimer = setTimeout(tick, 650);
      } catch {
        state.activeJobId = null;
        el.jobProgressBox.classList.remove("is-visible");
        updateActionButtons();
      }
    };
    tick();
  }

  function populateSelect(selectEl, items, selectedValue) {
    selectEl.innerHTML = "";
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item;
      opt.textContent = item;
      if (selectedValue && item === selectedValue) opt.selected = true;
      selectEl.appendChild(opt);
    }
  }

  async function refreshExports() {
    try {
      const res = await fetch("/api/exports");
      const data = await res.json();
      renderExports(data.exports || []);
    } catch {}
  }

  function renderExports(exportsList) {
    savedExportsCount = exportsList.length;
    updateHistoryBadges();
    el.exportsList.innerHTML = "";
    if (!exportsList.length) {
      el.exportsList.innerHTML = `<div class="panel-subtitle">No full-script exports generated yet.</div>`;
      return;
    }

    for (const item of exportsList) {
      const card = document.createElement("div");
      card.className = "export-item";

      const head = document.createElement("div");
      head.className = "export-head";
      const title = document.createElement("div");
      title.className = "export-title";
      title.textContent = item.title || item.filename;

      const btns = document.createElement("div");
      btns.className = "action-group";
      const dl = document.createElement("a");
      dl.className = "btn btn-outline btn-sm";
      dl.href = item.url;
      dl.download = item.filename;
      dl.textContent = `Download .${(item.format || "wav").toUpperCase()}`;

      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn btn-danger-outline btn-sm";
      del.textContent = "Delete";
      del.addEventListener("click", async () => {
        await fetch(`/api/exports/${item.export_id}`, { method: "DELETE" });
        refreshExports();
      });

      btns.append(dl, del);
      head.append(title, btns);

      const meta = document.createElement("div");
      meta.className = "export-meta";
      const kb = item.size_bytes ? `${Math.round(item.size_bytes / 1024)} KB` : "";
      meta.textContent = `${item.duration_s}s · ${item.lines_count} lines · ${item.language || "Auto"} · ${kb}`;

      const player = document.createElement("audio");
      player.className = "export-audio";
      player.controls = true;
      player.src = item.url;

      card.append(head, meta, player);
      el.exportsList.appendChild(card);
    }
  }

  async function loadMeta() {
    try {
      const res = await fetch("/api/meta");
      const data = await res.json();
      const prevLang = el.languageSelect.value || "Auto";
      populateSelect(el.languageSelect, data.languages || ["Auto", "English", "Hindi"], prevLang);

      const opts = data.voice_design_options || {};
      if (!el.genderSelect.options.length) {
        populateSelect(el.genderSelect, opts.gender || ["Auto", "Male", "Female"], "Auto");
        populateSelect(el.ageSelect, opts.age || ["Auto"], "Auto");
        populateSelect(el.pitchSelect, opts.pitch || ["Auto"], "Auto");
        populateSelect(el.styleSelect, opts.style || ["Default", "Whisper"], "Default");
        populateSelect(el.accentSelect, opts.accent || ["Auto"], "Auto");
      }

      const voices = data.voices || [];
      el.savedVoiceSelect.innerHTML = "";
      if (!voices.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "No cloned voice saved yet";
        el.savedVoiceSelect.appendChild(opt);
        el.deleteVoiceBtn.disabled = true;
      } else {
        for (const v of voices) {
          const opt = document.createElement("option");
          opt.value = v.voice_id;
          opt.textContent = v.name;
          el.savedVoiceSelect.appendChild(opt);
        }
        el.deleteVoiceBtn.disabled = false;
      }

      renderExports(data.exports || []);
      updateInstructPreview();
    } catch (err) {
      showToast("Could not load OmniVoice metadata", true);
    }
  }

  async function refreshHealth() {
    try {
      const res = await fetch("/api/health");
      const h = await res.json();
      el.gpuBadge.classList.remove("is-loading", "is-ready", "is-busy", "is-error");

      if (h.status === "error") {
        el.gpuBadge.classList.add("is-error");
        el.gpuStatusText.textContent = `GPU Error: ${h.error || "Check logs"}`;
      } else if (h.status === "synthesizing") {
        el.gpuBadge.classList.add("is-busy");
        el.gpuStatusText.textContent = `${h.device_name} · Synthesizing`;
      } else if (h.ready) {
        el.gpuBadge.classList.add("is-ready");
        const rtfPart = h.last_rtf ? ` · ${h.last_rtf}x RT` : "";
        el.gpuStatusText.textContent = `${h.device_name} · ${h.dtype.toUpperCase()}${rtfPart}`;
      } else {
        el.gpuBadge.classList.add("is-loading");
        el.gpuStatusText.textContent = "Loading OmniVoice onto CUDA GPU...";
      }

      if (h.vram_total_mb > 0) {
        const usedGb = (h.vram_reserved_mb / 1024).toFixed(2);
        const totalGb = (h.vram_total_mb / 1024).toFixed(1);
        el.vramChip.textContent = `VRAM ${usedGb}/${totalGb} GB`;
      } else {
        el.vramChip.textContent = h.device ? String(h.device).toUpperCase() : "CPU";
      }

      if (state.healthTimer) clearTimeout(state.healthTimer);
      state.healthTimer = setTimeout(refreshHealth, h.ready ? 5000 : 1500);
    } catch {
      if (state.healthTimer) clearTimeout(state.healthTimer);
      state.healthTimer = setTimeout(refreshHealth, 3000);
    }
  }

  // Event wiring
  el.navStudioBtn.addEventListener("click", () => switchSection("studio"));
  el.navHistoryBtn.addEventListener("click", () => switchSection("history"));
  el.navSettingsBtn.addEventListener("click", () => switchSection("settings"));
  el.openVoiceSettingsBtn.addEventListener("click", () => switchSection("settings"));
  el.sttOpenSettingsBtn.addEventListener("click", () => switchSection("settings"));
  el.openHistoryQuickBtn.addEventListener("click", () => switchSection("history"));
  el.historyBackBtn.addEventListener("click", () => switchSection("studio"));
  el.backToStudioBtn.addEventListener("click", () => switchSection("studio"));
  el.clearClipHistoryBtn.addEventListener("click", () => {
    clipHistory = [];
    saveClipHistory();
    renderClipHistory();
    showToast("Live spoken history cleared.");
  });

  el.testVoiceBtn.addEventListener("click", () => {
    const lang = el.languageSelect.value || "Auto";
    const sample = lang === "Hindi"
      ? "नमस्ते! यह ज़ेन्स्ट्रो वॉइस स्टूडियो का शांत और स्पष्ट आवाज़ परीक्षण है।"
      : "Hello, this is a calm voice preview from Zenstro Voice Studio.";
    startQueuePlayback([{ label: "Voice Preview", text: sample, lineIndex: null }]);
  });

  el.viewSplitBtn.addEventListener("click", () => setViewMode("split"));
  el.viewLinesBtn.addEventListener("click", () => setViewMode("lines"));
  el.viewEditorBtn.addEventListener("click", () => setViewMode("editor"));
  el.modeDesignBtn.addEventListener("click", () => {
    setVoiceMode("design");
    savePreferences();
  });
  el.modeCloneBtn.addEventListener("click", () => {
    setVoiceMode("clone");
    savePreferences();
  });

  el.fileUploadInput.addEventListener("change", (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (file) handleFileUpload(file);
    ev.target.value = "";
  });

  ["dragenter", "dragover"].forEach((evt) => {
    el.uploadDropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      el.uploadDropZone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    el.uploadDropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      el.uploadDropZone.classList.remove("is-dragover");
    });
  });
  el.uploadDropZone.addEventListener("drop", (e) => {
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) handleFileUpload(file);
  });

  el.loadSampleBtn.addEventListener("click", () => {
    segmentAndApplyText(SAMPLE_SCRIPT, "sample-bilingual.txt");
    el.exportTitleInput.value = "Zenstro Sample Narration";
  });

  el.clearScriptBtn.addEventListener("click", () => {
    stopPlayback();
    setHighlightedText("");
    state.stt.generation += 1;
    state.stt.insertStart = 0;
    state.stt.insertEnd = 0;
    segmentAndApplyText("", "draft.txt");
  });

  el.splitSentencesToggle.addEventListener("change", () => {
    segmentAndApplyText(el.rawTextArea.value, state.filename, false);
  });

  el.rawTextArea.addEventListener("input", () => {
    if (state.editorSyncTimer) clearTimeout(state.editorSyncTimer);
    state.editorSyncTimer = setTimeout(() => {
      segmentAndApplyText(el.rawTextArea.value, state.filename, true, true);
    }, 200);
  });

  el.selectAllBtn.addEventListener("click", () => {
    state.selectedIndices = new Set(state.lines.map((l) => l.index));
    renderLines();
    updateActionButtons();
  });

  el.clearSelBtn.addEventListener("click", () => {
    state.selectedIndices.clear();
    state.lastCheckedIndex = null;
    renderLines();
    updateActionButtons();
  });

  el.applyRangeBtn.addEventListener("click", () => {
    if (!state.lines.length) return;
    let s = parseInt(el.rangeStart.value || "1", 10);
    let e = parseInt(el.rangeEnd.value || String(state.lines.length), 10);
    if (Number.isNaN(s) || Number.isNaN(e)) return;
    if (s > e) [s, e] = [e, s];
    s = Math.max(1, s);
    e = Math.min(state.lines.length, e);
    state.selectedIndices.clear();
    for (let i = s; i <= e; i++) state.selectedIndices.add(i);
    renderLines();
    updateActionButtons();
  });

  el.playSelectedBtn.addEventListener("click", () => {
    const selectedLines = state.lines
      .filter((l) => state.selectedIndices.has(l.index))
      .map((l) => ({ label: `Line ${String(l.index).padStart(2, "0")}`, text: l.text, lineIndex: l.index }));

    if (selectedLines.length > 0) {
      startQueuePlayback(selectedLines);
    } else if (state.highlightedText.trim()) {
      startQueuePlayback([{ label: "Selected Text", text: state.highlightedText.trim(), lineIndex: null }]);
    }
  });

  el.playAllBtn.addEventListener("click", () => {
    const items = state.lines.map((l) => ({ label: `Line ${String(l.index).padStart(2, "0")}`, text: l.text, lineIndex: l.index }));
    startQueuePlayback(items);
  });

  el.playHighlightBtn.addEventListener("click", () => {
    const phrase = state.highlightedText.trim();
    if (!phrase) return;
    startQueuePlayback([{ label: "Highlighted Text", text: phrase, lineIndex: null }]);
  });

  el.clearHighlightBtn.addEventListener("click", () => setHighlightedText(""));
  el.pauseResumeBtn.addEventListener("click", togglePauseResume);
  el.transportToggleBtn.addEventListener("click", togglePauseResume);
  el.stopBtn.addEventListener("click", stopPlayback);
  el.prevQueueBtn.addEventListener("click", () => {
    if (state.queuePos > 0) playQueueIndex(state.queuePos - 1, state.runId);
  });
  el.nextQueueBtn.addEventListener("click", () => {
    if (state.queuePos + 1 < state.queue.length) playQueueIndex(state.queuePos + 1, state.runId);
  });
  el.downloadCurrentClipBtn.addEventListener("click", () => {
    if (!state.activeAudioUrl) return;
    const a = document.createElement("a");
    a.href = state.activeAudioUrl;
    a.download = "zenstro-live-clip.wav";
    document.body.appendChild(a);
    a.click();
    a.remove();
  });

  // Editor, line highlight & floating popover listeners
  el.rawTextArea.addEventListener("mouseup", inspectEditorSelection);
  el.rawTextArea.addEventListener("keyup", inspectEditorSelection);
  el.rawTextArea.addEventListener("select", inspectEditorSelection);
  el.linesContainer.addEventListener("mouseup", inspectLinesSelection);

  el.selectionPopover.addEventListener("mousedown", (e) => {
    e.preventDefault();
  });

  el.popoverSpeakBtn.addEventListener("click", () => {
    const phrase = state.highlightedText.trim();
    if (!phrase) return;
    startQueuePlayback([{ label: "Selected Text", text: phrase, lineIndex: null }]);
  });

  el.popoverAddLineBtn.addEventListener("click", async () => {
    const phrase = state.highlightedText.trim();
    if (!phrase) return;
    await appendTranscribedLine(phrase, false);
    hideSelectionPopover();
    showToast("Added selected phrase as a new line.");
  });

  el.popoverCloseBtn.addEventListener("click", () => setHighlightedText(""));

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hideSelectionPopover();
  });

  document.addEventListener("mousedown", (e) => {
    if (el.selectionPopover.contains(e.target)) return;
    if (el.linesContainer.contains(e.target) || e.target === el.rawTextArea) return;
    hideSelectionPopover();
  });

  // Live Speech-to-Text (Mic Dictation & Audio File Transcription)
  function downsampleTo16k(floatBuf, inputRate) {
    if (inputRate === 16000) return floatBuf.slice();
    const ratio = inputRate / 16000;
    const outLen = Math.max(1, Math.round(floatBuf.length / ratio));
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(floatBuf.length, Math.floor((i + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j++) {
        sum += floatBuf[j];
        count += 1;
      }
      out[i] = count > 0 ? sum / count : floatBuf[Math.min(start, floatBuf.length - 1)];
    }
    return out;
  }

  function encodeWav16k(samples) {
    const len = samples.length;
    const buf = new ArrayBuffer(44 + len * 2);
    const view = new DataView(buf);
    const writeStr = (offset, s) => {
      for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + len * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, len * 2, true);
    let pos = 44;
    for (let i = 0; i < len; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(pos, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      pos += 2;
    }
    return new Blob([buf], { type: "audio/wav" });
  }

  function mergeFloat32Chunks(chunks) {
    const total = chunks.reduce((acc, c) => acc + c.length, 0);
    const merged = new Float32Array(total);
    let offset = 0;
    for (const c of chunks) {
      merged.set(c, offset);
      offset += c.length;
    }
    return merged;
  }

  function initLiveInsertSpan() {
    const val = el.rawTextArea.value;
    let pos = val.length;
    if (document.activeElement === el.rawTextArea && typeof el.rawTextArea.selectionEnd === "number") {
      pos = el.rawTextArea.selectionEnd;
    }
    if (pos > 0 && val[pos - 1] !== "\n" && val[pos - 1] !== " ") {
      el.rawTextArea.setRangeText("\n", pos, pos, "end");
      pos += 1;
    }
    state.stt.insertStart = pos;
    state.stt.insertEnd = pos;
  }

  function applyLiveTranscriptSpan(text, isFinal) {
    const clean = (text || "").trim();
    if (!clean) return;
    const len = el.rawTextArea.value.length;
    const start = Math.max(0, Math.min(state.stt.insertStart, len));
    const end = Math.max(start, Math.min(state.stt.insertEnd, len));
    const replacement = isFinal ? `${clean}\n` : clean;
    el.rawTextArea.setRangeText(replacement, start, end, "end");
    const nextPos = start + replacement.length;
    if (isFinal) {
      state.stt.insertStart = nextPos;
      state.stt.insertEnd = nextPos;
    } else {
      state.stt.insertStart = start;
      state.stt.insertEnd = nextPos;
    }
    el.rawTextArea.scrollTop = el.rawTextArea.scrollHeight;
    segmentAndApplyText(el.rawTextArea.value, state.filename || "live-dictation.txt", true, true);
  }

  async function appendTranscribedLine(newText, allowAutoSpeak = true) {
    const clean = (newText || "").trim();
    if (!clean) return;
    const existing = el.rawTextArea.value.trimEnd();
    const nextText = existing ? `${existing}\n${clean}` : clean;
    await segmentAndApplyText(nextText, state.filename || "live-dictation.txt", true);
    if (allowAutoSpeak && el.sttAutoSpeakToggle.checked) {
      const last = state.lines[state.lines.length - 1];
      if (last) {
        startQueuePlayback([{ label: `Line ${String(last.index).padStart(2, "0")}`, text: last.text, lineIndex: last.index }]);
      }
    }
  }

  async function sendSttRequest(blob, filename) {
    const fd = new FormData();
    fd.append("audio", blob, filename);
    fd.append("language", el.sttLangSelect.value || "Auto");
    const res = await fetch("/api/stt/transcribe", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Transcription failed");
    return data;
  }

  function sendInterimSnapshot(samples, genToken) {
    if (state.stt.snapshotInFlight || samples.length < 4000) return;
    state.stt.snapshotInFlight = true;
    state.stt.msSinceSnapshot = 0;
    const blob = encodeWav16k(samples);
    sendSttRequest(blob, "live-interim.wav")
      .then((data) => {
        if (genToken !== state.stt.generation || !state.stt.recording) return;
        if (data.text && !data.silent) {
          applyLiveTranscriptSpan(data.text, false);
        }
      })
      .catch(() => {})
      .finally(() => {
        state.stt.snapshotInFlight = false;
      });
  }

  function queueSttBlob(blob, filename = "mic.wav", inlineLive = false) {
    state.stt.pendingUploads += 1;
    el.sttStatusText.textContent = "Transcribing speech on GPU...";
    state.stt.queueChain = state.stt.queueChain
      .then(async () => {
        const data = await sendSttRequest(blob, filename);
        if (data.text && !data.silent) {
          if (inlineLive) {
            applyLiveTranscriptSpan(data.text, true);
            if (el.sttAutoSpeakToggle.checked) {
              const last = state.lines[state.lines.length - 1];
              if (last) {
                startQueuePlayback([{ label: `Line ${String(last.index).padStart(2, "0")}`, text: last.text, lineIndex: last.index }]);
              }
            }
          } else {
            await appendTranscribedLine(data.text, true);
          }
          refreshHealth();
        }
      })
      .catch((err) => {
        showToast(err.message || "Speech-to-Text failed", true);
      })
      .finally(() => {
        state.stt.pendingUploads = Math.max(0, state.stt.pendingUploads - 1);
        if (state.stt.pendingUploads === 0) {
          el.sttStatusText.textContent = state.stt.recording
            ? "Listening live... speak naturally into textarea"
            : "Mic idle · Ready for live dictation";
        }
      });
  }

  function flushSttUtterance() {
    if (!state.stt.speechChunks.length) return;
    const merged = mergeFloat32Chunks(state.stt.speechChunks);
    state.stt.generation += 1;
    state.stt.speechChunks = [];
    state.stt.inSpeech = false;
    state.stt.silenceMs = 0;
    state.stt.speechMs = 0;
    state.stt.msSinceSnapshot = 0;
    if (merged.length >= 4000) {
      queueSttBlob(encodeWav16k(merged), "live-utterance.wav", true);
    }
  }

  async function startLiveMic() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const audioCtx = new AudioCtx();
      const source = audioCtx.createMediaStreamSource(stream);
      const processor = audioCtx.createScriptProcessor(4096, 1, 1);

      state.stt.stream = stream;
      state.stt.audioCtx = audioCtx;
      state.stt.source = source;
      state.stt.processor = processor;
      state.stt.preBuffer = [];
      state.stt.speechChunks = [];
      state.stt.inSpeech = false;
      state.stt.silenceMs = 0;
      state.stt.speechMs = 0;
      state.stt.msSinceSnapshot = 0;
      state.stt.snapshotInFlight = false;
      state.stt.recording = true;
      initLiveInsertSpan();

      processor.onaudioprocess = (ev) => {
        if (!state.stt.recording) return;
        const input = ev.inputBuffer.getChannelData(0);
        const down = downsampleTo16k(input, audioCtx.sampleRate);
        const chunkMs = (down.length / 16000) * 1000;

        let sumSq = 0;
        for (let i = 0; i < down.length; i++) sumSq += down[i] * down[i];
        const rms = Math.sqrt(sumSq / down.length);
        const meterPct = Math.min(100, Math.round(rms * 550));
        el.sttMeterFill.style.width = `${meterPct}%`;

        if (rms > 0.014) {
          if (!state.stt.inSpeech) {
            state.stt.inSpeech = true;
            state.stt.speechChunks.push(...state.stt.preBuffer);
            state.stt.preBuffer = [];
          }
          state.stt.speechChunks.push(down);
          state.stt.speechMs += chunkMs;
          state.stt.msSinceSnapshot += chunkMs;
          state.stt.silenceMs = 0;

          if (state.stt.msSinceSnapshot >= 1500 && !state.stt.snapshotInFlight) {
            sendInterimSnapshot(mergeFloat32Chunks(state.stt.speechChunks), state.stt.generation);
          }
          if (state.stt.speechMs >= 12000) {
            flushSttUtterance();
          }
        } else if (state.stt.inSpeech) {
          state.stt.speechChunks.push(down);
          state.stt.silenceMs += chunkMs;
          if (state.stt.silenceMs >= 900 && state.stt.speechMs >= 350) {
            flushSttUtterance();
          }
        } else {
          state.stt.preBuffer.push(down);
          if (state.stt.preBuffer.length > 3) state.stt.preBuffer.shift();
        }
      };

      const silentGain = audioCtx.createGain();
      silentGain.gain.value = 0;
      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(audioCtx.destination);
      state.stt.silentGain = silentGain;

      el.sttDrawer.classList.add("is-visible");
      el.toggleSttBtn.classList.add("btn-primary");
      el.toggleSttBtn.classList.remove("btn-outline");
      el.sttMicBtn.textContent = "■ Stop Live Mic";
      el.sttMicBtn.classList.add("btn-recording");
      el.quickDictateBtn.textContent = "■ Stop Dictation";
      el.quickDictateBtn.classList.add("btn-recording");
      el.liveDictatePill.style.display = "inline-flex";
      el.liveDictatePill.className = "line-pill is-playing";
      el.sttFlushBtn.disabled = false;
      el.sttStatusText.textContent = "Listening live... speak naturally into textarea";
      el.sttStatusText.classList.add("is-recording");
    } catch (err) {
      showToast("Microphone permission required for live Speech-to-Text.", true);
    }
  }

  function stopLiveMic() {
    state.stt.recording = false;
    flushSttUtterance();
    if (state.stt.processor) {
      state.stt.processor.disconnect();
      state.stt.processor.onaudioprocess = null;
      state.stt.processor = null;
    }
    if (state.stt.silentGain) {
      state.stt.silentGain.disconnect();
      state.stt.silentGain = null;
    }
    if (state.stt.source) {
      state.stt.source.disconnect();
      state.stt.source = null;
    }
    if (state.stt.audioCtx) {
      state.stt.audioCtx.close().catch(() => {});
      state.stt.audioCtx = null;
    }
    if (state.stt.stream) {
      for (const t of state.stt.stream.getTracks()) t.stop();
      state.stt.stream = null;
    }
    el.sttMeterFill.style.width = "0%";
    el.sttMicBtn.textContent = "🎙 Start Live Mic";
    el.sttMicBtn.classList.remove("btn-recording");
    el.quickDictateBtn.textContent = "🎙 Speak Here";
    el.quickDictateBtn.classList.remove("btn-recording");
    el.liveDictatePill.style.display = "none";
    el.sttFlushBtn.disabled = true;
    el.sttStatusText.classList.remove("is-recording");
    if (state.stt.pendingUploads === 0) {
      el.sttStatusText.textContent = "Mic idle · Ready for live dictation";
    }
  }

  el.toggleSttBtn.addEventListener("click", () => {
    const open = el.sttDrawer.classList.toggle("is-visible");
    el.toggleSttBtn.classList.toggle("btn-primary", open);
    el.toggleSttBtn.classList.toggle("btn-outline", !open);
  });

  el.sttMicBtn.addEventListener("click", () => {
    if (state.stt.recording) stopLiveMic();
    else startLiveMic();
  });

  el.quickDictateBtn.addEventListener("click", () => {
    if (state.stt.recording) stopLiveMic();
    else startLiveMic();
  });

  el.sttFlushBtn.addEventListener("click", () => flushSttUtterance());

  el.audioToTextInput.addEventListener("change", (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    el.sttDrawer.classList.add("is-visible");
    queueSttBlob(file, file.name);
    ev.target.value = "";
  });

  document.querySelectorAll(".tag-insert-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tag = btn.getAttribute("data-tag") || "";
      const area = el.rawTextArea;
      const start = area.selectionStart || 0;
      const end = area.selectionEnd || 0;
      area.setRangeText(` ${tag} `, start, end, "end");
      area.focus();
    });
  });

  [el.genderSelect, el.ageSelect, el.pitchSelect, el.styleSelect, el.accentSelect, el.languageSelect, el.savedVoiceSelect].forEach((sel) => {
    sel.addEventListener("change", () => {
      updateInstructPreview();
      savePreferences();
      renderLines();
    });
  });

  [el.sttLangSelect, el.sttAutoSpeakToggle, el.stepsSelect, el.cfgInput, el.normalizeToggle, el.denoiseToggle, el.gapSelect, el.exportFormatSelect].forEach((ctrl) => {
    ctrl.addEventListener("change", () => {
      savePreferences();
      renderLines();
    });
  });

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = PRESETS[btn.getAttribute("data-preset")];
      if (!preset) return;
      el.genderSelect.value = preset.gender;
      el.ageSelect.value = preset.age;
      el.pitchSelect.value = preset.pitch;
      el.styleSelect.value = preset.style;
      el.accentSelect.value = preset.accent;
      updateInstructPreview();
      savePreferences();
      renderLines();
    });
  });

  el.speedRange.addEventListener("input", () => setSpeed(el.speedRange.value));
  el.quickSpeedRange.addEventListener("input", () => setSpeed(el.quickSpeedRange.value));
  document.querySelectorAll(".speed-pill").forEach((btn) => {
    btn.addEventListener("click", () => setSpeed(btn.getAttribute("data-speed")));
  });

  el.uploadCloneBtn.addEventListener("click", handleCloneUpload);
  el.deleteVoiceBtn.addEventListener("click", async () => {
    const id = el.savedVoiceSelect.value;
    if (!id) return;
    await fetch(`/api/voices/${id}`, { method: "DELETE" });
    await loadMeta();
    showToast("Saved voice deleted.");
  });

  el.convertFullBtn.addEventListener("click", async () => {
    if (state.editorSyncTimer) {
      clearTimeout(state.editorSyncTimer);
      state.editorSyncTimer = null;
      await segmentAndApplyText(el.rawTextArea.value, state.filename, true, true);
    }
    const sourceLines = state.lines.map((l) => l.text);
    startBatchExport(sourceLines);
  });

  el.convertSelectedBtn.addEventListener("click", () => {
    const selectedLines = state.lines
      .filter((l) => state.selectedIndices.has(l.index))
      .map((l) => l.text);
    startBatchExport(selectedLines);
  });

  el.cancelJobBtn.addEventListener("click", async () => {
    if (!state.activeJobId) return;
    await fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
  });

  // Boot
  (async function init() {
    loadClipHistory();
    await loadMeta();
    loadPreferences();
    setSpeed(parseFloat(el.speedRange.value || "0.85"));
    updateInstructPreview();
    await segmentAndApplyText(SAMPLE_SCRIPT, "sample-bilingual.txt");
    refreshHealth();
  })();
})();
