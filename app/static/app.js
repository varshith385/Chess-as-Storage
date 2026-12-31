(() => {
  const MANY_GAMES_THRESHOLD = 20;
  const COPY_PGN_MAX_BYTES = 1024 * 1024;
  const ENCODE_FILE_EMPTY_LABEL = "Drop a file here, paste with Ctrl+V, or click to browse";
  const PREVIEWABLE_IMAGE_TYPES = new Set([
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
  ]);
  const IMAGE_EXT_BY_TYPE = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
  };

  const state = {
    maxUploadBytes: 3 * 1024 * 1024,
    maxPgnBytes: 96 * 1024 * 1024,
    minPasswordLength: 8,
    rsBytesPerGame: 119,
    speed: {
      bytes_per_game: 128,
      encode_games_per_sec: 30,
      decode_games_per_sec: 45,
      encode_games_per_sec_parallel: 100,
      decode_games_per_sec_parallel: 150,
      parallel_threshold_games: 24,
    },
    encodeMode: "text",
    decodeMode: "paste",
    encodedPgnPreview: "",
    encodedPgnSize: 0,
    encodedFullPgn: null,
    encodedPgnTruncated: false,
    encodedDownloadUrl: null,
    encodedGames: [],
    encodedGameLabels: [],
    copiedGames: new Set(),
    encodedPgnFilename: "message.pgn",
    selectedFile: null,
    encodeFilePreviewUrl: null,
    decodedResult: null,
    imagePreviewUrl: null,
    replays: [],
    viewerGameIndex: 0,
    viewerPly: 0,
    viewerTimer: null,
    encodeJobId: null,
    encodePollTimer: null,
    decodeJobId: null,
    decodePollTimer: null,
    maxTraceBytes: 8,
    learnTrace: null,
    learnStepIndex: 0,
    learnTimer: null,
    learnLoadedOnce: false,
  };

  // Minimal self-contained SVG chess pieces (standard silhouettes, no external assets).
  const PIECE_SVGS = (() => {
    const white = { fill: "#fffdf7", stroke: "#1f2622", detail: "#1f2622" };
    const black = { fill: "#232a26", stroke: "#101412", detail: "#e9efe9" };
    const templates = {
      P: (c) =>
        `<circle cx="22.5" cy="14" r="5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>` +
        `<path d="M16 25c0-4 13-4 13 0l2 9H14l2-9z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<rect x="11" y="34" width="23" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>`,
      R: (c) =>
        `<path d="M11 10h4v4h5v-4h5v4h5v-4h4v8H11v-8z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<path d="M14 18h17l2 16H12l2-16z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<rect x="10" y="34" width="25" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>`,
      N: (c) =>
        `<path d="M13 34c0-9 2-15 8-19l-2-5 5 2 3-3 3 5c3 4 4 9 3 14l-5 1-3-5c-3 2-3 5-2 10H13z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<circle cx="24" cy="16" r="1.4" fill="${c.detail}"/>` +
        `<rect x="10" y="34" width="25" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>`,
      B: (c) =>
        `<circle cx="22.5" cy="9" r="2.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.8"/>` +
        `<path d="M22.5 11.5c5 4 7.5 8.5 7.5 12.5 0 4-3 7-7.5 7S15 28 15 24c0-4 2.5-8.5 7.5-12.5z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>` +
        `<path d="M19 21h7M22.5 17.5v7" stroke="${c.detail}" stroke-width="2" stroke-linecap="round"/>` +
        `<rect x="11" y="34" width="23" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>` +
        `<path d="M14 31h17l1 3H13l1-3z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.8"/>`,
      Q: (c) =>
        `<path d="M9 14l5 12 4-15 4.5 13L27 11l4 15 5-12-3 19H12L9 14z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<circle cx="9" cy="13" r="2" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>` +
        `<circle cx="18" cy="10" r="2" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>` +
        `<circle cx="27" cy="10" r="2" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>` +
        `<circle cx="36" cy="13" r="2" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>` +
        `<rect x="11" y="34" width="23" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>`,
      K: (c) =>
        `<path d="M22.5 6v8M18.5 10h8" stroke="${c.stroke}" stroke-width="2.5" stroke-linecap="round"/>` +
        `<path d="M15 19c0-4 7.5-6 7.5-2 0-4 7.5-2 7.5 2 0 4-3 7-3 11H18c0-4-3-7-3-11z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<rect x="11" y="34" width="23" height="4" rx="1.5" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2"/>` +
        `<path d="M14 30h17l1 4H13l1-4z" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.8"/>`,
    };
    const out = {};
    for (const [piece, draw] of Object.entries(templates)) {
      out[piece] = `<svg class="board-piece" viewBox="0 0 45 45" aria-hidden="true">${draw(white)}</svg>`;
      out[piece.toLowerCase()] = `<svg class="board-piece" viewBox="0 0 45 45" aria-hidden="true">${draw(black)}</svg>`;
    }
    return out;
  })();

  const FILES = ["a", "b", "c", "d", "e", "f", "g", "h"];

  const $ = (id) => document.getElementById(id);

  const EYE_ICON =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/>' +
    '<circle cx="12" cy="12" r="3"/>' +
    "</svg>";

  const EYE_OFF_ICON =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/>' +
    '<path d="M9.9 4.24A10.94 10.94 0 0 1 12 5c7 0 11 7 11 7a21.77 21.77 0 0 1-3.17 4.35"/>' +
    '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/>' +
    '<line x1="1" y1="1" x2="23" y2="23"/>' +
    "</svg>";

  function formatDuration(seconds) {
    const s = Math.max(1, Math.round(seconds));
    if (s < 60) return `~${s}s`;
    const mins = Math.floor(s / 60);
    const rem = s % 60;
    return rem > 0 ? `~${mins}m ${rem}s` : `~${mins}m`;
  }

  function evaluatePasswordStrength(pw) {
    if (!pw) return { score: 0, label: "", cls: "" };
    if (pw.length < state.minPasswordLength) {
      return { score: 1, label: "Too short", cls: "level-weak" };
    }
    let classes = 0;
    if (/[a-z]/.test(pw)) classes += 1;
    if (/[A-Z]/.test(pw)) classes += 1;
    if (/\d/.test(pw)) classes += 1;
    if (/[^a-zA-Z0-9]/.test(pw)) classes += 1;

    if (pw.length >= 16 && classes >= 3) return { score: 4, label: "Strong", cls: "level-strong" };
    if (pw.length >= 12 && classes >= 3) return { score: 3, label: "Good", cls: "level-good" };
    if (pw.length >= 10 && classes >= 2) return { score: 2, label: "Fair", cls: "level-fair" };
    return { score: 1, label: "Weak", cls: "level-weak" };
  }

  function updatePasswordStrengthUI() {
    const pw = $("encode-password").value;
    const wrap = $("password-strength-wrap");
    const confirmGroup = $("encode-confirm-group");
    if (!pw) {
      wrap.classList.add("hidden");
      confirmGroup.classList.add("hidden");
      $("encode-password-confirm").value = "";
      return;
    }
    const result = evaluatePasswordStrength(pw);
    const bar = $("password-strength-bar");
    bar.value = result.score;
    bar.className = `strength-bar ${result.cls}`;
    $("password-strength-label").textContent = result.label;
    wrap.classList.remove("hidden");
    confirmGroup.classList.remove("hidden");
  }

  function wirePasswordToggles() {
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
      btn.innerHTML = EYE_ICON;
      btn.addEventListener("click", () => {
        const input = $(btn.dataset.togglePassword);
        if (!input) return;
        const showing = input.type === "text";
        input.type = showing ? "password" : "text";
        btn.innerHTML = showing ? EYE_ICON : EYE_OFF_ICON;
        const label = showing ? "Show password" : "Hide password";
        btn.setAttribute("aria-label", label);
        btn.setAttribute("aria-pressed", String(!showing));
        btn.title = label;
      });
    });
  }

  function estimateEncodeTime() {
    const el = $("encode-estimate");
    let byteLen = 0;
    if (state.encodeMode === "text") {
      byteLen = new TextEncoder().encode($("encode-text").value).length;
    } else {
      byteLen = state.selectedFile?.size || 0;
    }
    if (byteLen === 0) {
      el.classList.add("hidden");
      return;
    }
    const sp = state.speed;
    const approxEnvBytes = byteLen + 180;
    const recovery = Number($("encode-recovery")?.value || 0);
    let games;
    if (recovery > 0) {
      const chunkBytes = state.rsBytesPerGame || 119;
      const maxData = 255 - recovery;
      const maxBlockBytes = maxData * chunkBytes;
      const blocks = Math.max(1, Math.ceil(approxEnvBytes / maxBlockBytes));
      const dataGames = Math.max(1, Math.ceil(approxEnvBytes / chunkBytes));
      games = dataGames + blocks * recovery;
    } else {
      games = Math.max(1, Math.ceil(approxEnvBytes / (sp.bytes_per_game || 128)));
    }
    const isParallel = games >= (sp.parallel_threshold_games || 24);
    const rate = isParallel ? sp.encode_games_per_sec_parallel : sp.encode_games_per_sec;
    const overhead = (isParallel ? 5 : 0) + ($("encode-password").value ? 0.5 : 0);
    const seconds = overhead + games / Math.max(1, rate);
    const recSuffix = recovery > 0 ? ` (incl. recovery)` : "";
    el.textContent = `Estimated: ~${games.toLocaleString()} ${games === 1 ? "game" : "games"}${recSuffix} · ${formatDuration(seconds)}`;
    el.classList.remove("hidden");
  }

  function estimateDecodeTime() {
    const el = $("decode-estimate");
    let byteLen = 0;
    if (state.decodeMode === "paste") {
      const txt = $("decode-pgn-text").value;
      if (!txt.trim()) {
        el.classList.add("hidden");
        return;
      }
      byteLen = new TextEncoder().encode(txt).length;
    } else {
      byteLen = $("decode-pgn-file").files?.[0]?.size || 0;
      if (byteLen === 0) {
        el.classList.add("hidden");
        return;
      }
    }
    const sp = state.speed;
    const games = Math.max(1, Math.round(byteLen / 2050));
    const isParallel = games >= (sp.parallel_threshold_games || 24);
    const rate = isParallel ? sp.decode_games_per_sec_parallel : sp.decode_games_per_sec;
    const overhead = (isParallel ? 4 : 0) + ($("decode-password").value ? 0.5 : 0);
    const seconds = overhead + games / Math.max(1, rate);
    el.textContent = `Estimated: ~${games.toLocaleString()} ${games === 1 ? "game" : "games"} · ${formatDuration(seconds)}`;
    el.classList.remove("hidden");
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function showError(elementId, message) {
    const el = $(elementId);
    el.textContent = message;
    el.classList.remove("hidden");
  }

  function clearError(elementId) {
    const el = $(elementId);
    el.textContent = "";
    el.classList.add("hidden");
  }

  function setBusy(button, busy, label, busyLabel) {
    button.disabled = busy;
    button.textContent = busy ? busyLabel : label;
  }

  const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  function animateStatValue(el, target, formatter, durationMs = 950) {
    if (reducedMotionQuery.matches || !Number.isFinite(target) || target <= 0) {
      el.textContent = formatter(target);
      return;
    }
    const start = performance.now();
    const tick = (now) => {
      const p = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = formatter(target * eased);
      if (p < 1) {
        requestAnimationFrame(tick);
      } else {
        el.textContent = formatter(target);
      }
    };
    el.textContent = formatter(0);
    requestAnimationFrame(tick);
  }

  function triggerSuccessBadge(id) {
    const badge = $(id);
    if (!badge) return;
    badge.classList.remove("hidden", "is-pulsing");
    void badge.offsetWidth;
    badge.classList.add("is-pulsing");
  }

  function renderStats(containerId, stats) {
    const hasRatio =
      stats.expansion_ratio !== null && stats.expansion_ratio !== undefined;

    const cards = [
      {
        label: "Original size",
        target: stats.original_size,
        format: (v) => formatBytes(Math.round(v)),
        sub: `${stats.original_size.toLocaleString()} B`,
      },
      {
        label: "PGN size",
        target: stats.pgn_size,
        format: (v) => formatBytes(Math.round(v)),
        sub: `${stats.pgn_size.toLocaleString()} B`,
      },
      {
        label: "Expansion",
        target: hasRatio ? stats.expansion_ratio : null,
        format: (v) => (v === null ? "—" : `${v.toFixed(2)}×`),
        sub: "PGN ÷ original",
      },
      {
        label: "Moves",
        target: stats.move_count,
        format: (v) => Math.round(v).toLocaleString(),
        sub: `plies (${stats.full_moves.toLocaleString()} full)`,
      },
      {
        label: "Games",
        target: stats.game_count,
        format: (v) => Math.round(v).toLocaleString(),
        sub: stats.game_count === 1 ? "single game" : "chained games",
      },
    ];

    const container = $(containerId);
    container.innerHTML = "";
    for (const card of cards) {
      const div = document.createElement("div");
      div.className = "stat-card";

      const label = document.createElement("div");
      label.className = "stat-label";
      label.textContent = card.label;

      const value = document.createElement("div");
      value.className = "stat-value";
      if (card.target === null) {
        value.textContent = "—";
      } else {
        animateStatValue(value, card.target, card.format);
      }

      const sub = document.createElement("div");
      sub.className = "stat-sub";
      sub.textContent = card.sub;

      div.append(label, value, sub);
      container.append(div);
    }
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    // Delay revocation slightly so browsers finish starting the download.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function base64ToBytes(base64) {
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }

  async function readJsonResponse(response) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      // Non-JSON error (e.g. proxy error) still gets a readable fallback message.
    }
    if (!response.ok) {
      const error = new Error(data?.detail || `Request failed (HTTP ${response.status}).`);
      error.code = data?.error_code || null;
      throw error;
    }
    return data;
  }

  function replayClass(el, className) {
    el.classList.remove("anim-enter-right", "anim-enter-left", "anim-swap-right", "anim-swap-left");
    // Force reflow so rapid repeated switches restart the short entrance cleanly.
    void el.offsetWidth;
    el.classList.add(className);
  }

  function switchTab(active) {
    const isEncode = active === "encode";
    const isDecode = active === "decode";
    const isLearn = active === "learn";
    const tabsNav = $("main-tabs");
    if (tabsNav) tabsNav.dataset.active = active;

    $("tab-encode").classList.toggle("active", isEncode);
    $("tab-encode").setAttribute("aria-selected", String(isEncode));
    $("panel-encode").classList.toggle("hidden", !isEncode);

    $("tab-decode").classList.toggle("active", isDecode);
    $("tab-decode").setAttribute("aria-selected", String(isDecode));
    $("panel-decode").classList.toggle("hidden", !isDecode);

    const learnTab = $("tab-learn");
    const learnPanel = $("panel-learn");
    if (learnTab && learnPanel) {
      learnTab.classList.toggle("active", isLearn);
      learnTab.setAttribute("aria-selected", String(isLearn));
      learnPanel.classList.toggle("hidden", !isLearn);
    }

    if (!isLearn) {
      stopLearnPlayback();
    } else if (!state.learnLoadedOnce) {
      state.learnLoadedOnce = true;
      runLearnTrace();
    }

    const activePanel = isEncode ? $("panel-encode") : isDecode ? $("panel-decode") : learnPanel;
    if (activePanel) {
      replayClass(activePanel, isEncode ? "anim-enter-left" : "anim-enter-right");
    }
  }

  function setEncodeMode(mode) {
    state.encodeMode = mode;
    const isText = mode === "text";
    const sw = $("encode-mode-switch");
    if (sw) sw.dataset.mode = isText ? "text" : "file";
    $("encode-mode-text").classList.toggle("active", isText);
    $("encode-mode-file").classList.toggle("active", !isText);
    $("encode-text-group").classList.toggle("hidden", !isText);
    $("encode-file-group").classList.toggle("hidden", isText);
    replayClass(isText ? $("encode-text-group") : $("encode-file-group"), isText ? "anim-swap-left" : "anim-swap-right");
    clearError("encode-error");
    estimateEncodeTime();
    updateEncodeSubmitState();
  }

  function clearEncodeFilePreview() {
    if (state.encodeFilePreviewUrl) {
      URL.revokeObjectURL(state.encodeFilePreviewUrl);
      state.encodeFilePreviewUrl = null;
    }
    const img = $("encode-file-preview");
    if (img) {
      img.removeAttribute("src");
      img.alt = "Selected image preview";
    }
    $("encode-file-preview-wrap")?.classList.add("hidden");
  }

  function updateEncodeSubmitState() {
    const submitBtn = $("encode-submit");
    const hint = $("encode-empty-hint");
    if (!submitBtn || !hint) return;

    let ready = false;
    let message = "Add a message or file first";

    if (state.encodeMode === "text") {
      ready = $("encode-text").value.trim().length > 0;
    } else if (state.selectedFile) {
      if (state.selectedFile.size === 0) {
        message = "Selected file is empty — choose a non-empty file";
      } else if (state.selectedFile.size <= state.maxUploadBytes) {
        ready = true;
      } else {
        message = "";
      }
    }

    if (!state.encodeJobId) {
      submitBtn.disabled = !ready;
    }
    hint.textContent = message;
    hint.classList.toggle("hidden", ready || !message);
  }

  function setSelectedEncodeFile(file) {
    clearError("encode-error");
    clearEncodeFilePreview();
    const input = $("encode-file");
    const label = $("encode-file-label");
    const dropzone = $("encode-dropzone");

    if (!file) {
      state.selectedFile = null;
      input.value = "";
      label.textContent = ENCODE_FILE_EMPTY_LABEL;
      dropzone.classList.remove("has-file");
      estimateEncodeTime();
      updateEncodeSubmitState();
      return;
    }

    if (file.size > state.maxUploadBytes) {
      state.selectedFile = null;
      input.value = "";
      label.textContent = ENCODE_FILE_EMPTY_LABEL;
      dropzone.classList.remove("has-file");
      showError(
        "encode-error",
        `"${file.name}" is ${formatBytes(file.size)}, which exceeds the ${formatBytes(state.maxUploadBytes)} upload limit.`
      );
      estimateEncodeTime();
      updateEncodeSubmitState();
      return;
    }

    state.selectedFile = file;
    label.textContent = `${file.name} (${formatBytes(file.size)})`;
    dropzone.classList.add("has-file");

    // Keep the native input synced when possible (pasted/dropped files).
    try {
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
    } catch {
      // Fallback relies on state.selectedFile directly during submit.
    }

    const mime = (file.type || "").toLowerCase();
    if (file.size > 0 && PREVIEWABLE_IMAGE_TYPES.has(mime)) {
      state.encodeFilePreviewUrl = URL.createObjectURL(file);
      const img = $("encode-file-preview");
      img.src = state.encodeFilePreviewUrl;
      img.alt = `Preview of ${file.name}`;
      $("encode-file-preview-wrap").classList.remove("hidden");
    }

    estimateEncodeTime();
    updateEncodeSubmitState();
  }

  function fileFromClipboardBlob(blob, baseName = "screenshot") {
    const mime = (blob.type || "").toLowerCase();
    const ext = IMAGE_EXT_BY_TYPE[mime] || "";
    const existingName = typeof blob.name === "string" ? blob.name.trim() : "";
    if (blob instanceof File && existingName) {
      return blob;
    }
    return new File([blob], `${baseName}${ext}`, {
      type: mime || "application/octet-stream",
    });
  }

  function isEncodeTabActive() {
    return !$("panel-encode").classList.contains("hidden");
  }

  function setDecodeMode(mode) {
    state.decodeMode = mode;
    const isPaste = mode === "paste";
    const sw = $("decode-mode-switch");
    if (sw) sw.dataset.mode = isPaste ? "text" : "file";
    $("decode-mode-paste").classList.toggle("active", isPaste);
    $("decode-mode-file").classList.toggle("active", !isPaste);
    $("decode-paste-group").classList.toggle("hidden", !isPaste);
    $("decode-file-group").classList.toggle("hidden", isPaste);
    replayClass(isPaste ? $("decode-paste-group") : $("decode-file-group"), isPaste ? "anim-swap-left" : "anim-swap-right");
    clearError("decode-error");
    estimateDecodeTime();
  }

  function wireDropzone(dropzoneId, inputId, labelId, emptyLabel, onFileChange) {
    const dropzone = $(dropzoneId);
    const input = $(inputId);
    const label = $(labelId);

    const handleFile = () => {
      const file = input.files?.[0] || null;
      if (onFileChange) {
        onFileChange(file);
        return;
      }
      label.textContent = file ? `${file.name} (${formatBytes(file.size)})` : emptyLabel;
      dropzone.classList.toggle("has-file", Boolean(file));
    };

    input.addEventListener("change", handleFile);
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropzone.classList.remove("dragover");
      if (event.dataTransfer?.files?.length) {
        if (onFileChange) {
          onFileChange(event.dataTransfer.files[0]);
        } else {
          input.files = event.dataTransfer.files;
          handleFile();
        }
      }
    });
  }

  function clearImagePreview() {
    if (state.imagePreviewUrl) {
      URL.revokeObjectURL(state.imagePreviewUrl);
      state.imagePreviewUrl = null;
    }
    const img = $("decode-image-preview");
    img.removeAttribute("src");
    $("decode-image-preview-wrap").classList.add("hidden");
  }

  function triggerDownloadUrl(url, filename) {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename || "";
    document.body.append(link);
    link.click();
    link.remove();
  }

  function stopPolling(kind) {
    const key = kind === "encode" ? "encodePollTimer" : "decodePollTimer";
    if (state[key] !== null) {
      clearTimeout(state[key]);
      state[key] = null;
    }
  }

  function hideProgress(kind) {
    stopPolling(kind);
    const prefix = kind === "encode" ? "encode" : "decode";
    $(`${prefix}-progress`).classList.add("hidden");
    $(`${prefix}-progress-bar`).value = 0;
    $(`${prefix}-cancel`).disabled = false;
    window.ChessProcessingAnim?.[kind]?.stop();
  }

  function updateProgress(kind, job) {
    const prefix = kind === "encode" ? "encode" : "decode";
    const pct = Math.round((job.progress || 0) * 100);
    $(`${prefix}-progress-bar`).value = pct;
    let extra = "";
    if (typeof job.eta_seconds === "number" && job.eta_seconds >= 0 && job.status === "running") {
      extra =
        job.eta_seconds === 0
          ? " · finishing…"
          : ` · ${formatDuration(job.eta_seconds)} remaining`;
    } else if (job.status === "running" && job.total_games > 10) {
      extra = " · estimating time…";
    }
    $(`${prefix}-progress-text`).textContent = `${job.message || "Working…"} (${pct}%)${extra}`;
    $(`${prefix}-progress`).classList.remove("hidden");
    const anim = window.ChessProcessingAnim?.[kind];
    if (anim) {
      anim.setProgress(job.progress || 0);
      anim.start();
    }
  }

  function pollJob(kind, jobId, onDone, onError, onCancelled) {
    stopPolling(kind);
    const timerKey = kind === "encode" ? "encodePollTimer" : "decodePollTimer";
    const idKey = kind === "encode" ? "encodeJobId" : "decodeJobId";

    const tick = async () => {
      if (state[idKey] !== jobId) return;
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
        const job = await readJsonResponse(res);
        if (state[idKey] !== jobId) return;

        if (job.status === "done") {
          state[idKey] = null;
          hideProgress(kind);
          onDone(job.result);
          return;
        }
        if (job.status === "cancelled") {
          state[idKey] = null;
          hideProgress(kind);
          onCancelled();
          return;
        }
        if (job.status === "error") {
          state[idKey] = null;
          hideProgress(kind);
          const err = new Error(job.error || "Job failed.");
          err.code = job.error_code || null;
          onError(err);
          return;
        }

        updateProgress(kind, job);
        state[timerKey] = setTimeout(tick, 350);
      } catch (err) {
        state[idKey] = null;
        hideProgress(kind);
        onError(err);
      }
    };

    state[timerKey] = setTimeout(tick, 120);
  }

  async function cancelActiveJob(kind) {
    const idKey = kind === "encode" ? "encodeJobId" : "decodeJobId";
    const prefix = kind === "encode" ? "encode" : "decode";
    const jobId = state[idKey];
    if (!jobId) return;

    $(`${prefix}-cancel`).disabled = true;
    $(`${prefix}-progress-text`).textContent = "Cancelling…";
    try {
      await fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
    } catch {
      // Polling will finish cleanup.
    }
  }

  function extractMoveSnippet(gamePgn) {
    const parts = gamePgn.split("\n\n");
    const moves = (parts[1] || "").replace(/\s+/g, " ").trim();
    return moves.length > 48 ? `${moves.slice(0, 48)}…` : moves;
  }

  function renderGamesList(games, gameLabels = []) {
    const section = $("encode-games-section");
    const list = $("encode-games-list");
    list.innerHTML = "";

    if (!Array.isArray(games) || games.length <= 1) {
      section.classList.add("hidden");
      return;
    }

    $("encode-games-title").textContent = `Games (${games.length})`;
    games.forEach((gamePgn, index) => {
      const gameNumber = index + 1;
      const isRecovery = gameLabels[index] === "recovery";
      const row = document.createElement("div");
      row.className = "game-row";

      const info = document.createElement("div");
      info.className = "game-row-info";

      const badge = document.createElement("span");
      badge.className = isRecovery ? "game-row-badge is-recovery" : "game-row-badge";
      badge.textContent = isRecovery ? `Game ${gameNumber} · Recovery` : `Game ${gameNumber}`;

      const snippet = document.createElement("span");
      snippet.className = "game-row-snippet";
      snippet.textContent = extractMoveSnippet(gamePgn);
      info.append(badge, snippet);

      const actions = document.createElement("div");
      actions.className = "game-row-actions";

      const copiedTag = document.createElement("span");
      copiedTag.className = "game-copied-tag";
      copiedTag.textContent = state.copiedGames.has(index) ? "Copied ✓" : "";
      copiedTag.dataset.gameIndex = String(index);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-secondary btn-small";
      const idleLabel = `Copy Game ${gameNumber}`;
      copyBtn.textContent = idleLabel;
      copyBtn.addEventListener("click", async () => {
        const ok = await copyText(copyBtn, gamePgn, idleLabel);
        if (ok) {
          state.copiedGames.add(index);
          copiedTag.textContent = "Copied ✓";
        }
      });

      actions.append(copiedTag, copyBtn);
      row.append(info, actions);
      list.append(row);
    });

    section.classList.remove("hidden");
  }

  function resetChesscomPanel() {
    $("chesscom-steps").classList.add("hidden");
    $("chesscom-steps-note").classList.add("hidden");
    $("chesscom-steps-note").textContent = "";
  }

  function stopViewerPlayback() {
    if (state.viewerTimer !== null) {
      clearInterval(state.viewerTimer);
      state.viewerTimer = null;
    }
    const playBtn = $("viewer-play");
    if (playBtn) playBtn.textContent = "▶ Play";
  }

  function parseBoardPlacement(boardFen) {
    const squares = {};
    const ranks = boardFen.split("/");
    for (let r = 0; r < 8; r += 1) {
      const rankNumber = 8 - r;
      let fileIdx = 0;
      for (const ch of ranks[r] || "") {
        if (ch >= "1" && ch <= "8") {
          fileIdx += Number(ch);
        } else {
          squares[`${FILES[fileIdx]}${rankNumber}`] = ch;
          fileIdx += 1;
        }
      }
    }
    return squares;
  }

  function renderViewerBoard() {
    const replay = state.replays[state.viewerGameIndex];
    if (!replay) return;

    const ply = state.viewerPly;
    const isStart = ply === 0;
    const moveObj = isStart ? null : replay.moves[ply - 1];
    const fen = isStart ? replay.initial_fen : moveObj.fen;
    const pieces = parseBoardPlacement(fen);
    const fromSq = moveObj ? moveObj.uci.slice(0, 2) : null;
    const toSq = moveObj ? moveObj.uci.slice(2, 4) : null;

    const boardEl = $("viewer-board");
    boardEl.innerHTML = "";

    for (let r = 0; r < 8; r += 1) {
      const rank = 8 - r;
      for (let f = 0; f < 8; f += 1) {
        const file = FILES[f];
        const sq = `${file}${rank}`;
        const cell = document.createElement("div");
        const isLight = (r + f) % 2 === 0;
        cell.className = `board-square ${isLight ? "light" : "dark"}`;
        if (sq === fromSq || sq === toSq) {
          cell.classList.add("highlight");
        }
        cell.setAttribute("role", "gridcell");

        if (f === 0) {
          const rankLabel = document.createElement("span");
          rankLabel.className = "board-coord board-coord-rank";
          rankLabel.textContent = String(rank);
          cell.append(rankLabel);
        }
        if (r === 7) {
          const fileLabel = document.createElement("span");
          fileLabel.className = "board-coord board-coord-file";
          fileLabel.textContent = file;
          cell.append(fileLabel);
        }

        const piece = pieces[sq];
        if (piece && PIECE_SVGS[piece]) {
          cell.insertAdjacentHTML("beforeend", PIECE_SVGS[piece]);
        }

        boardEl.append(cell);
      }
    }

    const totalPlies = replay.moves.length;
    const status = $("viewer-status");
    if (isStart) {
      status.textContent = `Start position · ${totalPlies} plies`;
    } else {
      const moveNum = Math.ceil(ply / 2);
      const dots = ply % 2 === 1 ? "." : "...";
      status.textContent = `Ply ${ply}/${totalPlies} · ${moveNum}${dots} ${moveObj.san}`;
    }

    const slider = $("viewer-slider");
    slider.max = String(totalPlies);
    slider.value = String(ply);

    $("viewer-start").disabled = ply <= 0;
    $("viewer-prev").disabled = ply <= 0;
    $("viewer-next").disabled = ply >= totalPlies;
    $("viewer-end").disabled = ply >= totalPlies;

    const moveButtons = $("viewer-moves").querySelectorAll(".viewer-move-btn");
    moveButtons.forEach((btn) => {
      const isActive = Number(btn.dataset.ply) === ply;
      btn.classList.toggle("active", isActive);
      if (isActive) {
        btn.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function renderViewerMoves() {
    const replay = state.replays[state.viewerGameIndex];
    const container = $("viewer-moves");
    container.innerHTML = "";
    if (!replay) return;

    for (let i = 0; i < replay.moves.length; i += 2) {
      const numEl = document.createElement("div");
      numEl.className = "viewer-move-num";
      numEl.textContent = `${i / 2 + 1}.`;
      container.append(numEl);

      for (let side = 0; side < 2; side += 1) {
        const moveIdx = i + side;
        if (moveIdx < replay.moves.length) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "viewer-move-btn";
          btn.dataset.ply = String(moveIdx + 1);
          btn.textContent = replay.moves[moveIdx].san;
          btn.addEventListener("click", () => {
            stopViewerPlayback();
            state.viewerPly = moveIdx + 1;
            renderViewerBoard();
          });
          container.append(btn);
        } else {
          container.append(document.createElement("div"));
        }
      }
    }
  }

  function setReplays(replays, truncated) {
    stopViewerPlayback();
    state.replays = Array.isArray(replays) ? replays : [];
    state.viewerGameIndex = 0;
    state.viewerPly = 0;

    const viewer = $("board-viewer");
    if (state.replays.length === 0) {
      viewer.classList.add("hidden");
      return;
    }

    const select = $("viewer-game-select");
    select.innerHTML = "";
    if (state.replays.length > 1) {
      state.replays.forEach((replay, idx) => {
        const opt = document.createElement("option");
        opt.value = String(idx);
        opt.textContent = `Game ${replay.game_number} (${replay.moves.length} plies)`;
        select.append(opt);
      });
      select.classList.remove("hidden");
    } else {
      select.classList.add("hidden");
    }

    const truncatedNote = $("viewer-truncated-note");
    if (truncated) {
      truncatedNote.textContent = `Showing first ${state.replays.length} games`;
      truncatedNote.classList.remove("hidden");
    } else {
      truncatedNote.textContent = "";
      truncatedNote.classList.add("hidden");
    }

    renderViewerMoves();
    renderViewerBoard();
    viewer.classList.remove("hidden");
  }

  function toggleViewerPlayback() {
    if (state.viewerTimer !== null) {
      stopViewerPlayback();
      return;
    }
    const replay = state.replays[state.viewerGameIndex];
    if (!replay || replay.moves.length === 0) return;

    if (state.viewerPly >= replay.moves.length) {
      state.viewerPly = 0;
      renderViewerBoard();
    }

    const speedMs = Number($("viewer-speed").value) || 700;
    $("viewer-play").textContent = "⏸ Pause";
    state.viewerTimer = setInterval(() => {
      const current = state.replays[state.viewerGameIndex];
      if (!current || state.viewerPly >= current.moves.length) {
        stopViewerPlayback();
        return;
      }
      state.viewerPly += 1;
      renderViewerBoard();
    }, speedMs);
  }

  async function copyText(button, text, idleLabel) {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copied!";
      setTimeout(() => {
        button.textContent = idleLabel;
      }, 1500);
      return true;
    } catch {
      button.textContent = "Copy failed";
      setTimeout(() => {
        button.textContent = idleLabel;
      }, 1500);
      return false;
    }
  }

  async function loadConfig() {
    try {
      const res = await fetch("/api/config");
      if (!res.ok) return;
      const cfg = await res.json();
      state.maxUploadBytes = cfg.max_upload_bytes;
      state.maxPgnBytes = cfg.max_pgn_bytes;
      if (typeof cfg.min_password_length === "number") {
        state.minPasswordLength = cfg.min_password_length;
      }
      if (typeof cfg.rs_bytes_per_game === "number") {
        state.rsBytesPerGame = cfg.rs_bytes_per_game;
      }
      if (typeof cfg.max_trace_bytes === "number") {
        state.maxTraceBytes = cfg.max_trace_bytes;
        updateLearnByteCount();
      }
      if (cfg.speed) {
        state.speed = cfg.speed;
      }

      const uploadText = formatBytes(state.maxUploadBytes);
      const pgnText = formatBytes(state.maxPgnBytes);
      $("encode-text-hint").textContent =
        `Supports any language and emoji · Max size: ${uploadText} · Metadata stays inside the moves.`;
      $("encode-file-hint").textContent =
        `Any file type · Max ${uploadText} · Filename & type stay inside the encoded moves`;
      $("decode-text-hint").textContent = `Max PGN size: ${pgnText}.`;
      $("decode-file-hint").textContent = `Max ${pgnText}`;

      const publicBanner = $("public-site-banner");
      if (publicBanner) {
        if (cfg.public_site) {
          const jobsNote =
            cfg.max_concurrent_jobs === 1
              ? "1 job at a time"
              : `${cfg.max_concurrent_jobs} jobs at a time`;
          publicBanner.textContent =
            `Public demo · Max size: ${uploadText} (${jobsNote}). This runs on a shared server — please don't upload private or sensitive files.`;
          publicBanner.classList.remove("hidden");
        } else {
          publicBanner.textContent = "";
          publicBanner.classList.add("hidden");
        }
      }
    } catch {
      // Keep built-in defaults if config fetch fails.
    }
  }

  // Event wiring
  $("tab-encode").addEventListener("click", () => switchTab("encode"));
  $("tab-decode").addEventListener("click", () => switchTab("decode"));
  $("tab-learn")?.addEventListener("click", () => switchTab("learn"));
  $("encode-mode-text").addEventListener("click", () => setEncodeMode("text"));
  $("encode-mode-file").addEventListener("click", () => setEncodeMode("file"));
  $("decode-mode-paste").addEventListener("click", () => setDecodeMode("paste"));
  $("decode-mode-file").addEventListener("click", () => setDecodeMode("file"));

  wireDropzone(
    "encode-dropzone",
    "encode-file",
    "encode-file-label",
    ENCODE_FILE_EMPTY_LABEL,
    setSelectedEncodeFile
  );
  wireDropzone(
    "decode-dropzone",
    "decode-pgn-file",
    "decode-file-label",
    "Drop a .pgn file here or click to browse"
  );

  $("encode-paste-clipboard").addEventListener("click", async () => {
    clearError("encode-error");
    if (!navigator.clipboard || typeof navigator.clipboard.read !== "function") {
      showError(
        "encode-error",
        "Your browser does not support the clipboard button here — press Ctrl+V instead."
      );
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      for (const item of items) {
        const imageType =
          item.types.find((t) => PREVIEWABLE_IMAGE_TYPES.has(t.toLowerCase())) ||
          item.types.find((t) => t.toLowerCase().startsWith("image/"));
        if (imageType) {
          const blob = await item.getType(imageType);
          const file = fileFromClipboardBlob(blob, "clipboard-image");
          setEncodeMode("file");
          setSelectedEncodeFile(file);
          return;
        }
      }
      showError(
        "encode-error",
        "No image found on the clipboard. Copy a screenshot or image first."
      );
    } catch {
      showError(
        "encode-error",
        "Clipboard access was blocked — press Ctrl+V on this tab instead."
      );
    }
  });

  document.addEventListener("paste", (event) => {
    if (!isEncodeTabActive()) return;
    const clipboard = event.clipboardData;
    if (!clipboard) return;

    let pastedFile = null;
    if (clipboard.items?.length) {
      for (const item of clipboard.items) {
        if (item.kind === "file") {
          pastedFile = item.getAsFile();
          if (pastedFile) break;
        }
      }
    }
    if (!pastedFile && clipboard.files?.length) {
      pastedFile = clipboard.files[0];
    }
    if (!pastedFile) return;

    // Preserve normal text paste when copying rich text (e.g. HTML + plain text) inside a text input.
    const active = document.activeElement;
    const inTextControl =
      active && (active.tagName === "TEXTAREA" || active.tagName === "INPUT");
    const hasPlainText = Array.from(clipboard.types || []).includes("text/plain");
    if (inTextControl && hasPlainText) return;

    event.preventDefault();
    const file = fileFromClipboardBlob(pastedFile, "screenshot");
    setEncodeMode("file");
    setSelectedEncodeFile(file);
  });

  $("encode-cancel").addEventListener("click", () => cancelActiveJob("encode"));
  $("decode-cancel").addEventListener("click", () => cancelActiveJob("decode"));

  $("encode-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    clearError("encode-error");

    const formData = new FormData();
    formData.append("mode", state.encodeMode);
    formData.append("recovery_per_block", $("encode-recovery")?.value || "0");
    const encodePassword = $("encode-password").value;
    if (encodePassword) {
      if (encodePassword.length < state.minPasswordLength) {
        showError(
          "encode-error",
          `Password must be at least ${state.minPasswordLength} characters long.`
        );
        $("encode-password").focus();
        return;
      }
      const confirmPassword = $("encode-password-confirm").value;
      if (encodePassword !== confirmPassword) {
        showError("encode-error", "Passwords do not match.");
        $("encode-password-confirm").focus();
        return;
      }
      formData.append("password", encodePassword);
      formData.append("password_confirm", confirmPassword);
    }

    if (state.encodeMode === "text") {
      const textValue = $("encode-text").value;
      if (!textValue.trim()) {
        showError("encode-error", "Add a message or file first.");
        updateEncodeSubmitState();
        return;
      }
      formData.append("text", textValue);
    } else {
      const file = state.selectedFile || $("encode-file").files?.[0];
      if (!file) {
        showError("encode-error", "Add a message or file first.");
        updateEncodeSubmitState();
        return;
      }
      if (file.size === 0) {
        showError(
          "encode-error",
          "The selected file is empty. Please choose a non-empty file."
        );
        updateEncodeSubmitState();
        return;
      }
      if (file.size > state.maxUploadBytes) {
        showError(
          "encode-error",
          `File is ${formatBytes(file.size)}, which exceeds the ${formatBytes(state.maxUploadBytes)} upload limit.`
        );
        updateEncodeSubmitState();
        return;
      }
      formData.append("file", file);
    }

    const submitBtn = $("encode-submit");
    setBusy(submitBtn, true, "Encode to PGN", "Encoding…");
    $("encode-result").classList.add("hidden");
    $("encode-success-badge")?.classList.add("hidden");
    $("encode-recovery-note")?.classList.add("hidden");
    resetChesscomPanel();
    renderGamesList([]);
    setReplays([], false);

    try {
      const response = await fetch("/api/jobs/encode", { method: "POST", body: formData });
      const started = await readJsonResponse(response);
      state.encodeJobId = started.job_id;
      updateProgress("encode", started);

      pollJob(
        "encode",
        started.job_id,
        (data) => {
          setBusy(submitBtn, false, "Encode to PGN", "Encoding…");
          updateEncodeSubmitState();
          state.encodedPgnPreview = data.pgn_preview || "";
          state.encodedPgnSize = data.stats.pgn_size || 0;
          state.encodedFullPgn = null;
          state.encodedPgnTruncated = Boolean(data.pgn_truncated);
          state.encodedDownloadUrl = data.download_url;
          state.encodedGames = Array.isArray(data.games) ? data.games : [];
          state.encodedGameLabels = Array.isArray(data.game_labels) ? data.game_labels : [];
          state.copiedGames = new Set();
          state.encodedPgnFilename = data.pgn_filename;
          resetChesscomPanel();
          renderStats("encode-stats", data.stats);

          const encRecNote = $("encode-recovery-note");
          if (encRecNote) {
            if (data.recovery_per_block > 0) {
              const blkLabel = data.block_count === 1 ? "1 block" : `${data.block_count.toLocaleString()} blocks`;
              encRecNote.textContent =
                `Recovery enabled (Reed-Solomon): can survive ${data.recovery_per_block} missing or damaged game(s) per block ` +
                `(${data.data_game_count.toLocaleString()} data + ${data.recovery_game_count.toLocaleString()} recovery = ` +
                `${data.stats.game_count.toLocaleString()} games across ${blkLabel}).`;
              encRecNote.classList.remove("hidden");
            } else {
              encRecNote.textContent = "";
              encRecNote.classList.add("hidden");
            }
          }

          const tooManyForChesscom = data.stats.game_count > MANY_GAMES_THRESHOLD;
          $("save-chesscom").classList.toggle("hidden", tooManyForChesscom);
          $("many-games-disclaimer").classList.toggle("hidden", !tooManyForChesscom);
          renderGamesList(tooManyForChesscom ? [] : state.encodedGames, state.encodedGameLabels);

          const copyBtn = $("copy-pgn");
          copyBtn.classList.remove("hidden");
          const tooBigToCopy = state.encodedPgnSize > COPY_PGN_MAX_BYTES;
          copyBtn.disabled = tooBigToCopy;
          copyBtn.title = tooBigToCopy
            ? "PGN is over 1 MB — use Download .pgn instead"
            : "Copy all encoded games";

          const previewNote = $("encode-preview-note");
          if (tooBigToCopy) {
            previewNote.textContent =
              `Showing first ${formatBytes(state.encodedPgnPreview.length)} of ${formatBytes(state.encodedPgnSize)}. Copy PGN is disabled above 1 MB — use Download .pgn.`;
            previewNote.classList.remove("hidden");
          } else if (state.encodedPgnTruncated) {
            previewNote.textContent =
              `Showing first ${formatBytes(state.encodedPgnPreview.length)} of ${formatBytes(state.encodedPgnSize)}. Copy PGN fetches all games; Download .pgn saves the file.`;
            previewNote.classList.remove("hidden");
          } else {
            previewNote.textContent = "";
            previewNote.classList.add("hidden");
          }

          setReplays(data.replays, data.replays_truncated);
          $("encode-pgn-preview").textContent = state.encodedPgnPreview;
          $("encode-result").classList.remove("hidden");
          triggerSuccessBadge("encode-success-badge");
        },
        (error) => {
          setBusy(submitBtn, false, "Encode to PGN", "Encoding…");
          updateEncodeSubmitState();
          $("encode-result").classList.add("hidden");
    $("encode-success-badge")?.classList.add("hidden");
          resetChesscomPanel();
          renderGamesList([]);
          setReplays([], false);
          showError("encode-error", error.message);
        },
        () => {
          setBusy(submitBtn, false, "Encode to PGN", "Encoding…");
          updateEncodeSubmitState();
          showError("encode-error", "Encoding cancelled.");
        }
      );
    } catch (error) {
      hideProgress("encode");
      setBusy(submitBtn, false, "Encode to PGN", "Encoding…");
      updateEncodeSubmitState();
      showError("encode-error", error.message);
    }
  });

  $("encode-clear").addEventListener("click", () => {
    if (state.encodeJobId) cancelActiveJob("encode");
    hideProgress("encode");
    state.encodeJobId = null;
    setBusy($("encode-submit"), false, "Encode to PGN", "Encoding…");
    $("encode-text").value = "";
    $("encode-file").value = "";
    state.selectedFile = null;
    clearEncodeFilePreview();
    $("encode-password").value = "";
    $("encode-password-confirm").value = "";
    if ($("encode-recovery")) $("encode-recovery").value = "0";
    $("encode-recovery-note")?.classList.add("hidden");
    updatePasswordStrengthUI();
    estimateEncodeTime();
    $("encode-file-label").textContent = ENCODE_FILE_EMPTY_LABEL;
    $("encode-dropzone").classList.remove("has-file");
    updateEncodeSubmitState();
    $("encode-result").classList.add("hidden");
    $("encode-success-badge")?.classList.add("hidden");
    $("many-games-disclaimer").classList.add("hidden");
    $("encode-preview-note").classList.add("hidden");
    $("save-chesscom").classList.remove("hidden");
    $("copy-pgn").classList.remove("hidden");
    $("copy-pgn").disabled = false;
    $("copy-pgn").title = "";
    resetChesscomPanel();
    renderGamesList([]);
    setReplays([], false);
    clearError("encode-error");
    state.encodedPgnPreview = "";
    state.encodedPgnSize = 0;
    state.encodedFullPgn = null;
    state.encodedPgnTruncated = false;
    state.encodedDownloadUrl = null;
    state.encodedGames = [];
    state.encodedGameLabels = [];
    state.copiedGames = new Set();
  });

  $("viewer-game-select").addEventListener("change", (event) => {
    stopViewerPlayback();
    state.viewerGameIndex = Number(event.target.value) || 0;
    state.viewerPly = 0;
    renderViewerMoves();
    renderViewerBoard();
  });

  $("viewer-start").addEventListener("click", () => {
    stopViewerPlayback();
    state.viewerPly = 0;
    renderViewerBoard();
  });

  $("viewer-prev").addEventListener("click", () => {
    stopViewerPlayback();
    state.viewerPly = Math.max(0, state.viewerPly - 1);
    renderViewerBoard();
  });

  $("viewer-next").addEventListener("click", () => {
    const replay = state.replays[state.viewerGameIndex];
    if (!replay) return;
    stopViewerPlayback();
    state.viewerPly = Math.min(replay.moves.length, state.viewerPly + 1);
    renderViewerBoard();
  });

  $("viewer-end").addEventListener("click", () => {
    const replay = state.replays[state.viewerGameIndex];
    if (!replay) return;
    stopViewerPlayback();
    state.viewerPly = replay.moves.length;
    renderViewerBoard();
  });

  $("viewer-play").addEventListener("click", toggleViewerPlayback);

  $("viewer-speed").addEventListener("change", () => {
    if (state.viewerTimer !== null) {
      stopViewerPlayback();
      toggleViewerPlayback();
    }
  });

  $("viewer-slider").addEventListener("input", (event) => {
    stopViewerPlayback();
    state.viewerPly = Number(event.target.value) || 0;
    renderViewerBoard();
  });

  $("board-viewer").addEventListener("keydown", (event) => {
    const replay = state.replays[state.viewerGameIndex];
    if (!replay) return;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      stopViewerPlayback();
      state.viewerPly = Math.max(0, state.viewerPly - 1);
      renderViewerBoard();
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      stopViewerPlayback();
      state.viewerPly = Math.min(replay.moves.length, state.viewerPly + 1);
      renderViewerBoard();
    } else if (event.key === "Home") {
      event.preventDefault();
      stopViewerPlayback();
      state.viewerPly = 0;
      renderViewerBoard();
    } else if (event.key === "End") {
      event.preventDefault();
      stopViewerPlayback();
      state.viewerPly = replay.moves.length;
      renderViewerBoard();
    } else if (event.key === " ") {
      event.preventDefault();
      toggleViewerPlayback();
    }
  });

  $("copy-pgn").addEventListener("click", async () => {
    const copyBtn = $("copy-pgn");
    if (copyBtn.disabled || state.encodedPgnSize > COPY_PGN_MAX_BYTES) return;

    if (!state.encodedPgnTruncated) {
      if (!state.encodedPgnPreview) return;
      await copyText(copyBtn, state.encodedPgnPreview, "Copy PGN");
      return;
    }

    if (state.encodedFullPgn) {
      await copyText(copyBtn, state.encodedFullPgn, "Copy PGN");
      return;
    }

    if (!state.encodedDownloadUrl) return;
    copyBtn.disabled = true;
    copyBtn.textContent = "Fetching…";
    try {
      const res = await fetch(state.encodedDownloadUrl);
      if (!res.ok) throw new Error("Could not fetch full PGN.");
      const fullText = await res.text();
      state.encodedFullPgn = fullText;
      copyBtn.disabled = false;
      await copyText(copyBtn, fullText, "Copy PGN");
    } catch {
      copyBtn.disabled = false;
      copyBtn.textContent = "Copy failed";
      setTimeout(() => {
        copyBtn.textContent = "Copy PGN";
      }, 1500);
    }
  });

  $("save-chesscom").addEventListener("click", async () => {
    if (!state.encodedGames.length || state.encodedGames.length > MANY_GAMES_THRESHOLD) return;

    const multiGame = state.encodedGames.length > 1;
    const textToCopy = multiGame ? state.encodedGames[0] : state.encodedPgnPreview;

    // Open synchronously inside the click handler so browsers don't block it as a popup.
    window.open("https://www.chess.com/analysis", "_blank", "noopener,noreferrer");

    const copied = await copyText(
      $("save-chesscom"),
      textToCopy,
      "Save to Chess.com"
    );

    const title = $("chesscom-steps-title");
    const note = $("chesscom-steps-note");

    if (multiGame) {
      if (copied) {
        state.copiedGames.add(0);
        const tag = $("encode-games-list").querySelector('[data-game-index="0"]');
        if (tag) tag.textContent = "Copied ✓";
      }
      title.textContent = copied
        ? `Game 1 of ${state.encodedGames.length} copied! Save it on Chess.com:`
        : `Could not auto-copy. Use "Copy Game 1" below and save on Chess.com:`;
      note.textContent =
        `There are ${state.encodedGames.length} games. Save each numbered game in order below; when decoding later, paste them back together in any order.`;
      note.classList.remove("hidden");
    } else {
      title.textContent = copied
        ? "PGN copied! Save it on Chess.com:"
        : "Could not auto-copy — click \"Copy PGN\" first, then save on Chess.com:";
      note.classList.add("hidden");
      note.textContent = "";
    }

    $("chesscom-steps").classList.remove("hidden");
  });

  $("download-pgn").addEventListener("click", () => {
    if (!state.encodedDownloadUrl) return;
    triggerDownloadUrl(state.encodedDownloadUrl, state.encodedPgnFilename);
  });

  $("decode-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    clearError("decode-error");
    clearImagePreview();
    $("decode-password").classList.remove("input-attention");

    const formData = new FormData();
    const decodePassword = $("decode-password").value;
    if (decodePassword) {
      formData.append("password", decodePassword);
    }
    if (state.decodeMode === "paste") {
      const pgnText = $("decode-pgn-text").value;
      if (!pgnText.trim()) {
        showError("decode-error", "Please paste PGN text to decode.");
        return;
      }
      formData.append("pgn_text", pgnText);
    } else {
      const file = $("decode-pgn-file").files?.[0];
      if (!file) {
        showError("decode-error", "Please choose a .pgn file to decode.");
        return;
      }
      if (file.size > state.maxPgnBytes) {
        showError(
          "decode-error",
          `PGN file is ${formatBytes(file.size)}, which exceeds the ${formatBytes(state.maxPgnBytes)} upload limit.`
        );
        return;
      }
      formData.append("pgn_file", file);
    }

    const submitBtn = $("decode-submit");
    setBusy(submitBtn, true, "Decode PGN", "Decoding…");
    $("decode-result").classList.add("hidden");
    $("decode-success-badge")?.classList.add("hidden");
    $("decode-recovery-note")?.classList.add("hidden");

    try {
      const response = await fetch("/api/jobs/decode", { method: "POST", body: formData });
      const started = await readJsonResponse(response);
      state.decodeJobId = started.job_id;
      updateProgress("decode", started);

      pollJob(
        "decode",
        started.job_id,
        (data) => {
          setBusy(submitBtn, false, "Decode PGN", "Decoding…");
          state.decodedResult = data;
          renderStats("decode-stats", data.stats);

          const metaSource = data.has_envelope
            ? "Metadata recovered from encoded moves"
            : "No metadata envelope (raw codec PGN)";
          const flags = [];
          if (data.compressed) flags.push("compressed");
          if (data.encrypted) flags.push("encrypted");
          if (data.checksum_verified) flags.push("checksum verified ✓");
          if (data.file_id) flags.push(`file ID ${data.file_id}`);
          if (data.reordered) flags.push("reordered automatically");
          if (data.recovery_per_block > 0) flags.push(`RS recovery (${data.recovery_per_block}/block)`);
          if (data.recovered_games > 0) {
            flags.push(`${data.recovered_games} ${data.recovered_games === 1 ? "game" : "games"} recovered`);
          }
          const flagText = flags.length ? ` · ${flags.join(" · ")}` : "";
          $("decode-meta").textContent =
            `${data.filename} · ${data.content_type}${flagText} · ${metaSource}`;

          const decRecNote = $("decode-recovery-note");
          if (decRecNote) {
            const parts = [];
            if (data.recovered_games > 0) {
              parts.push(
                `Recovered ${data.recovered_games.toLocaleString()} missing or damaged data ` +
                `${data.recovered_games === 1 ? "game" : "games"} using Reed-Solomon.`
              );
            } else if (data.missing_games > 0) {
              parts.push(
                `${data.missing_games.toLocaleString()} recovery ` +
                `${data.missing_games === 1 ? "game was" : "games were"} missing — all data games were intact.`
              );
            }
            if (data.damaged_games > 0) {
              parts.push(
                `${data.damaged_games.toLocaleString()} damaged ` +
                `${data.damaged_games === 1 ? "game was" : "games were"} detected and treated as missing.`
              );
            }
            if (parts.length > 0) {
              decRecNote.textContent = parts.join(" ");
              decRecNote.classList.remove("hidden");
            } else {
              decRecNote.textContent = "";
              decRecNote.classList.add("hidden");
            }
          }

          const downloadBtn = $("download-decoded");
          downloadBtn.textContent = `Download ${data.filename}`;

          const textPreview = $("decode-text-preview");
          const copyBtn = $("copy-decoded-text");
          const binaryNote = $("decode-binary-note");

          if (data.is_image && data.preview_url) {
            const img = $("decode-image-preview");
            img.src = data.preview_url;
            img.alt = `Preview of ${data.filename}`;
            $("decode-image-preview-wrap").classList.remove("hidden");
            textPreview.classList.add("hidden");
            copyBtn.classList.add("hidden");
            binaryNote.classList.add("hidden");
          } else if (data.is_text && data.text_preview !== null) {
            textPreview.textContent = data.text_preview;
            textPreview.classList.remove("hidden");
            copyBtn.classList.remove("hidden");
            binaryNote.classList.add("hidden");
          } else {
            textPreview.classList.add("hidden");
            copyBtn.classList.add("hidden");
            binaryNote.textContent =
              `File decoded (${data.filename}, ${formatBytes(data.stats.original_size)}). Click "Download ${data.filename}" to save the exact original bytes.`;
            binaryNote.classList.remove("hidden");
          }

          $("decode-result").classList.remove("hidden");
          triggerSuccessBadge("decode-success-badge");
        },
        (error) => {
          setBusy(submitBtn, false, "Decode PGN", "Decoding…");
          state.decodedResult = null;
          clearImagePreview();
          $("decode-result").classList.add("hidden");
    $("decode-success-badge")?.classList.add("hidden");
    $("decode-recovery-note")?.classList.add("hidden");
          showError("decode-error", error.message);
          if (error.code === "password_required" || error.code === "wrong_password") {
            $("decode-password").classList.add("input-attention");
            $("decode-password").focus();
          }
        },
        () => {
          setBusy(submitBtn, false, "Decode PGN", "Decoding…");
          showError("decode-error", "Decoding cancelled.");
        }
      );
    } catch (error) {
      hideProgress("decode");
      setBusy(submitBtn, false, "Decode PGN", "Decoding…");
      clearImagePreview();
      showError("decode-error", error.message);
    }
  });

  $("decode-clear").addEventListener("click", () => {
    if (state.decodeJobId) cancelActiveJob("decode");
    hideProgress("decode");
    state.decodeJobId = null;
    setBusy($("decode-submit"), false, "Decode PGN", "Decoding…");
    $("decode-pgn-text").value = "";
    $("decode-pgn-file").value = "";
    $("decode-password").value = "";
    $("decode-password").classList.remove("input-attention");
    estimateDecodeTime();
    $("decode-file-label").textContent = "Drop a .pgn file here or click to browse";
    $("decode-dropzone").classList.remove("has-file");
    $("decode-result").classList.add("hidden");
    $("decode-success-badge")?.classList.add("hidden");
    $("decode-recovery-note")?.classList.add("hidden");
    clearImagePreview();
    clearError("decode-error");
    state.decodedResult = null;
  });

  $("copy-decoded-text").addEventListener("click", () => {
    if (!state.decodedResult?.text_preview) return;
    copyText($("copy-decoded-text"), state.decodedResult.text_preview, "Copy text");
  });

  $("download-decoded").addEventListener("click", () => {
    const result = state.decodedResult;
    if (!result?.download_url) return;
    triggerDownloadUrl(result.download_url, result.filename);
  });

  $("encode-password").addEventListener("input", () => {
    updatePasswordStrengthUI();
    estimateEncodeTime();
  });
  $("encode-recovery")?.addEventListener("change", estimateEncodeTime);
  $("encode-text").addEventListener("input", () => {
    estimateEncodeTime();
    updateEncodeSubmitState();
  });
  $("decode-pgn-text").addEventListener("input", estimateDecodeTime);
  $("decode-pgn-file").addEventListener("change", estimateDecodeTime);
  $("decode-password").addEventListener("input", estimateDecodeTime);

  // ---------- How It Works Visualizer ----------

  function stopLearnPlayback() {
    if (state.learnTimer !== null) {
      clearInterval(state.learnTimer);
      state.learnTimer = null;
    }
    const btn = $("learn-play");
    if (btn) btn.textContent = "▶ Autoplay";
  }

  function updateLearnByteCount() {
    const input = $("learn-text");
    const label = $("learn-byte-count");
    if (!input || !label) return;
    const byteLen = new TextEncoder().encode(input.value).length;
    label.textContent = `(${byteLen} / ${state.maxTraceBytes} bytes)`;
  }

  function getLearnSteps() {
    if (!state.learnTrace) return [];
    return [...state.learnTrace.encode_steps, ...state.learnTrace.decode_steps];
  }

  function renderLearnBoard(fen, fromSq, toSq) {
    const boardEl = $("learn-board");
    if (!boardEl) return;
    const pieces = parseBoardPlacement(fen);
    boardEl.innerHTML = "";

    for (let r = 0; r < 8; r += 1) {
      const rank = 8 - r;
      for (let f = 0; f < 8; f += 1) {
        const file = FILES[f];
        const sq = `${file}${rank}`;
        const cell = document.createElement("div");
        const isLight = (r + f) % 2 === 0;
        cell.className = `board-square ${isLight ? "light" : "dark"}`;
        if (sq === fromSq || sq === toSq) {
          cell.classList.add("highlight");
        }
        cell.setAttribute("role", "gridcell");

        if (f === 0) {
          const rankLabel = document.createElement("span");
          rankLabel.className = "board-coord board-coord-rank";
          rankLabel.textContent = String(rank);
          cell.append(rankLabel);
        }
        if (r === 7) {
          const fileLabel = document.createElement("span");
          fileLabel.className = "board-coord board-coord-file";
          fileLabel.textContent = file;
          cell.append(fileLabel);
        }

        const piece = pieces[sq];
        if (piece && PIECE_SVGS[piece]) {
          cell.insertAdjacentHTML("beforeend", PIECE_SVGS[piece]);
        }
        boardEl.append(cell);
      }
    }
  }

  function renderLearnBytes(step) {
    const trace = state.learnTrace;
    const grid = $("learn-bytes-grid");
    if (!trace || !grid) return;
    grid.innerHTML = "";

    const isDecode = step.phase === "decode";
    const activeStart = step.bit_start;
    const activeEnd = step.bit_end;

    for (const byteInfo of trace.bytes) {
      const chip = document.createElement("div");
      chip.className = byteInfo.kind === "data" ? "byte-chip is-data" : "byte-chip";

      const head = document.createElement("div");
      head.className = "byte-chip-head";
      const lbl = document.createElement("span");
      lbl.textContent = byteInfo.label;
      const hx = document.createElement("span");
      hx.textContent = `0x${byteInfo.hex}`;
      head.append(lbl, hx);

      const bitsWrap = document.createElement("div");
      bitsWrap.className = "byte-chip-bits";
      for (let i = 0; i < 8; i += 1) {
        const bitPos = byteInfo.bit_start + i;
        const cell = document.createElement("span");
        cell.className = "bit-cell";
        cell.textContent = byteInfo.bits[i];
        if (bitPos >= activeStart && bitPos < activeEnd) {
          cell.classList.add(isDecode ? "is-decode-active" : "is-active");
        } else if (bitPos < activeStart) {
          cell.classList.add("is-done");
        } else if (isDecode) {
          cell.classList.add("is-pending");
        }
        bitsWrap.append(cell);
      }

      chip.append(head, bitsWrap);
      grid.append(chip);
    }
  }

  function renderLearnStep() {
    const trace = state.learnTrace;
    const steps = getLearnSteps();
    if (!trace || steps.length === 0) return;

    const idx = Math.max(0, Math.min(steps.length - 1, state.learnStepIndex));
    state.learnStepIndex = idx;
    const step = steps[idx];
    const isDecode = step.phase === "decode";
    const encLen = trace.encode_steps.length;
    const dots = step.turn === "white" ? "." : "...";

    const badge = $("learn-phase-badge");
    badge.textContent = isDecode ? "Phase 2 · Decoding" : "Phase 1 · Encoding";
    badge.classList.toggle("is-decode", isDecode);

    const phaseStep = isDecode ? idx - encLen + 1 : idx + 1;
    const phaseTotal = isDecode ? trace.decode_steps.length : encLen;
    $("learn-step-counter").textContent =
      `Step ${idx + 1} of ${steps.length} (move ${phaseStep}/${phaseTotal})`;

    $("learn-back").disabled = idx <= 0;
    $("learn-next").disabled = idx >= steps.length - 1;
    const slider = $("learn-slider");
    slider.max = String(steps.length - 1);
    slider.value = String(idx);

    $("learn-bytes-subtitle").textContent = isDecode
      ? `Rebuilding ${trace.length_prefix_bytes}-byte length + ${trace.byte_length} data byte(s) from the moves`
      : `${trace.length_prefix_bytes}-byte length prefix (${trace.byte_length}) + ${trace.byte_length} UTF-8 byte(s)`;

    renderLearnBytes(step);

    const explainCard = $("learn-explain");
    explainCard.classList.toggle("is-decode", isDecode);
    if (!isDecode) {
      $("learn-action-title").textContent =
        `Move ${step.move_number}${dots} ${step.san} (${step.uci})`;
      $("learn-bits-badge").textContent =
        step.bits_fit === 0 ? "0 bits (forced)" : `bits ${step.chunk_bits} → #${step.chosen_index}`;
      const padText =
        step.padding_bits > 0
          ? ` The last ${step.padding_bits} bit(s) are 0-padding so the final move index is full width — the decoder ignores them using the stored length.`
          : "";
      const secText =
        step.section === "length"
          ? "reading from the 4-byte length prefix"
          : step.section === "data"
            ? "reading from your message bytes"
            : "crossing from the length prefix into your message";
      $("learn-explain-text").textContent =
        step.bits_fit === 0
          ? `Only 1 legal move is available, so 0 bits fit and ${step.san} is forced.`
          : `There are ${step.legal_move_count} legal moves sorted by UCI, so floor(log₂(${step.legal_move_count})) = ${step.bits_fit} bits fit (indices 0–${step.usable_count - 1}). ` +
            `Taking ${step.raw_bits} (${secText}) gives index ${step.chosen_index}, which picks ${step.san}.${padText}`;
    } else {
      $("learn-action-title").textContent =
        `Replay ${step.move_number}${dots} ${step.san} (${step.uci})`;
      $("learn-bits-badge").textContent =
        step.bits_fit === 0 ? "0 bits (forced)" : `#${step.chosen_index} → bits ${step.chunk_bits}`;
      let extra = "";
      if (step.just_read_length) {
        extra = ` Length header complete: decoder now knows the message is ${step.expected_length} byte(s).`;
      }
      if (step.stopped_after_len) {
        extra += step.padding_bits > 0
          ? ` All ${step.expected_length} data byte(s) are recovered — ignoring ${step.padding_bits} padding bit(s) and stopping!`
          : ` All ${step.expected_length} data byte(s) are recovered — decoding stops here!`;
      }
      $("learn-explain-text").textContent =
        `${step.san} (${step.uci}) is move #${step.chosen_index} out of ${step.legal_move_count} sorted legal moves, ` +
        `so it restores ${step.bits_fit} bit(s) (${step.chunk_bits || "none"}).${extra}`;
    }

    const mathStrip = $("learn-math-strip");
    mathStrip.innerHTML = "";
    const chips = [
      `${step.legal_move_count} legal moves`,
      `floor(log₂(${step.legal_move_count})) = ${step.bits_fit} bits`,
      `usable: 0–${step.usable_count - 1}`,
      `chosen: #${step.chosen_index}`,
    ];
    if (step.padding_bits > 0) {
      chips.push(`${step.padding_bits} pad bit(s)`);
    }
    for (const label of chips) {
      const span = document.createElement("span");
      span.className = "learn-math-chip";
      span.textContent = label;
      mathStrip.append(span);
    }

    $("learn-board-status").textContent = `${step.move_number}${dots} ${step.san}`;
    renderLearnBoard(step.fen_after, step.from_sq, step.to_sq);

    $("learn-moves-note").textContent =
      step.usable_count < step.legal_move_count
        ? `${step.legal_move_count - step.usable_count} extra move(s) unused`
        : "all moves usable";
    const movesGrid = $("learn-moves-grid");
    movesGrid.innerHTML = "";
    let chosenEl = null;
    for (const mv of step.legal_moves) {
      const chip = document.createElement("div");
      chip.className = "learn-move-chip";
      if (!mv.usable) chip.classList.add("is-unused");
      if (mv.chosen) {
        chip.classList.add(isDecode ? "is-chosen-decode" : "is-chosen");
        chosenEl = chip;
      }
      const num = document.createElement("span");
      num.className = "learn-move-idx";
      num.textContent = String(mv.index);
      const txt = document.createElement("span");
      txt.textContent = `${mv.uci}`;
      chip.title = `#${mv.index}: ${mv.san} (${mv.uci})${mv.usable ? "" : " — outside 0.." + (step.usable_count - 1)}`;
      chip.append(num, txt);
      movesGrid.append(chip);
    }
    if (chosenEl) {
      chosenEl.scrollIntoView({ block: "nearest" });
    }

    $("learn-pgn").textContent = trace.pgn;
    const decodedBox = $("learn-decoded-box");
    const verifyBadge = $("learn-verify-badge");
    if (isDecode && step.stopped_after_len) {
      decodedBox.textContent = `"${trace.decoded_text}" (${trace.byte_length} bytes recovered from ${trace.decode_steps.length} moves)`;
      verifyBadge.classList.toggle("hidden", !trace.decoded_match);
    } else if (isDecode) {
      const lenPart =
        step.expected_length !== null
          ? `Length = ${step.expected_length} byte(s)`
          : `Reading length header (${step.completed_bytes}/4 bytes)`;
      const hexPart = step.decoded_hex_so_far ? ` · bytes: ${step.decoded_hex_so_far}` : "";
      decodedBox.textContent = `${lenPart}${hexPart}`;
      verifyBadge.classList.add("hidden");
    } else {
      decodedBox.textContent = "Step forward into Decoding to replay the PGN back into exact bytes.";
      verifyBadge.classList.add("hidden");
    }
  }

  function toggleLearnPlayback() {
    if (state.learnTimer !== null) {
      stopLearnPlayback();
      return;
    }
    const steps = getLearnSteps();
    if (!steps.length) return;
    if (state.learnStepIndex >= steps.length - 1) {
      state.learnStepIndex = 0;
      renderLearnStep();
    }
    const delayMs = Number($("learn-speed")?.value) || 1400;
    $("learn-play").textContent = "⏸ Pause";
    state.learnTimer = setInterval(() => {
      const list = getLearnSteps();
      if (state.learnStepIndex >= list.length - 1) {
        stopLearnPlayback();
        return;
      }
      state.learnStepIndex += 1;
      renderLearnStep();
    }, delayMs);
  }

  async function runLearnTrace() {
    stopLearnPlayback();
    clearError("learn-error");
    const text = $("learn-text")?.value ?? "";
    const byteLen = new TextEncoder().encode(text).length;
    if (byteLen === 0) {
      showError("learn-error", "Enter a short message (1 to 8 bytes) to step through.");
      $("learn-stage")?.classList.add("hidden");
      return;
    }
    if (byteLen > state.maxTraceBytes) {
      showError(
        "learn-error",
        `Please use at most ${state.maxTraceBytes} bytes of text (yours is ${byteLen} bytes).`
      );
      $("learn-stage")?.classList.add("hidden");
      return;
    }

    const btn = $("learn-submit");
    setBusy(btn, true, "Trace steps", "Tracing…");
    try {
      const formData = new FormData();
      formData.append("text", text);
      const res = await fetch("/api/how-it-works", { method: "POST", body: formData });
      const data = await readJsonResponse(res);
      state.learnTrace = data;
      state.learnStepIndex = 0;
      $("learn-stage").classList.remove("hidden");
      renderLearnStep();
    } catch (error) {
      $("learn-stage")?.classList.add("hidden");
      showError("learn-error", error.message);
    } finally {
      setBusy(btn, false, "Trace steps", "Tracing…");
    }
  }

  $("learn-text")?.addEventListener("input", updateLearnByteCount);
  $("learn-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    runLearnTrace();
  });
  $("learn-back")?.addEventListener("click", () => {
    stopLearnPlayback();
    state.learnStepIndex = Math.max(0, state.learnStepIndex - 1);
    renderLearnStep();
  });
  $("learn-next")?.addEventListener("click", () => {
    stopLearnPlayback();
    const maxIdx = Math.max(0, getLearnSteps().length - 1);
    state.learnStepIndex = Math.min(maxIdx, state.learnStepIndex + 1);
    renderLearnStep();
  });
  $("learn-play")?.addEventListener("click", toggleLearnPlayback);
  $("learn-speed")?.addEventListener("change", () => {
    if (state.learnTimer !== null) {
      stopLearnPlayback();
      toggleLearnPlayback();
    }
  });
  $("learn-slider")?.addEventListener("input", (event) => {
    stopLearnPlayback();
    state.learnStepIndex = Number(event.target.value) || 0;
    renderLearnStep();
  });
  $("learn-jump-encode")?.addEventListener("click", () => {
    stopLearnPlayback();
    state.learnStepIndex = 0;
    renderLearnStep();
  });
  $("learn-jump-decode")?.addEventListener("click", () => {
    if (!state.learnTrace) return;
    stopLearnPlayback();
    state.learnStepIndex = state.learnTrace.encode_steps.length;
    renderLearnStep();
  });

  wirePasswordToggles();
  updateEncodeSubmitState();
  updateLearnByteCount();
  loadConfig();
})();
