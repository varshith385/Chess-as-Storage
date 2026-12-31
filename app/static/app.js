(() => {
  const state = {
    maxUploadBytes: 64 * 1024,
    maxPgnBytes: 2 * 1024 * 1024,
    encodeMode: "text",
    decodeMode: "paste",
    encodedPgn: "",
    encodedGames: [],
    copiedGames: new Set(),
    encodedPgnFilename: "message.pgn",
    decodedResult: null,
    imagePreviewUrl: null,
  };

  const $ = (id) => document.getElementById(id);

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

  function renderStats(containerId, stats) {
    const ratio =
      stats.expansion_ratio === null || stats.expansion_ratio === undefined
        ? "—"
        : `${stats.expansion_ratio}×`;

    const cards = [
      {
        label: "Original size",
        value: formatBytes(stats.original_size),
        sub: `${stats.original_size.toLocaleString()} B`,
      },
      {
        label: "PGN size",
        value: formatBytes(stats.pgn_size),
        sub: `${stats.pgn_size.toLocaleString()} B`,
      },
      {
        label: "Expansion",
        value: ratio,
        sub: "PGN ÷ original",
      },
      {
        label: "Moves",
        value: `${stats.move_count.toLocaleString()}`,
        sub: `plies (${stats.full_moves.toLocaleString()} full)`,
      },
      {
        label: "Games",
        value: `${stats.game_count.toLocaleString()}`,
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
      value.textContent = card.value;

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

  function switchTab(active) {
    const isEncode = active === "encode";
    $("tab-encode").classList.toggle("active", isEncode);
    $("tab-encode").setAttribute("aria-selected", String(isEncode));
    $("panel-encode").classList.toggle("hidden", !isEncode);

    $("tab-decode").classList.toggle("active", !isEncode);
    $("tab-decode").setAttribute("aria-selected", String(!isEncode));
    $("panel-decode").classList.toggle("hidden", isEncode);
  }

  function setEncodeMode(mode) {
    state.encodeMode = mode;
    const isText = mode === "text";
    $("encode-mode-text").classList.toggle("active", isText);
    $("encode-mode-file").classList.toggle("active", !isText);
    $("encode-text-group").classList.toggle("hidden", !isText);
    $("encode-file-group").classList.toggle("hidden", isText);
    clearError("encode-error");
  }

  function setDecodeMode(mode) {
    state.decodeMode = mode;
    const isPaste = mode === "paste";
    $("decode-mode-paste").classList.toggle("active", isPaste);
    $("decode-mode-file").classList.toggle("active", !isPaste);
    $("decode-paste-group").classList.toggle("hidden", !isPaste);
    $("decode-file-group").classList.toggle("hidden", isPaste);
    clearError("decode-error");
  }

  function wireDropzone(dropzoneId, inputId, labelId, emptyLabel) {
    const dropzone = $(dropzoneId);
    const input = $(inputId);
    const label = $(labelId);

    const updateLabel = () => {
      const file = input.files?.[0];
      label.textContent = file ? `${file.name} (${formatBytes(file.size)})` : emptyLabel;
    };

    input.addEventListener("change", updateLabel);
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropzone.classList.remove("dragover");
      if (event.dataTransfer?.files?.length) {
        input.files = event.dataTransfer.files;
        updateLabel();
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

  function extractMoveSnippet(gamePgn) {
    const parts = gamePgn.split("\n\n");
    const moves = (parts[1] || "").replace(/\s+/g, " ").trim();
    return moves.length > 48 ? `${moves.slice(0, 48)}…` : moves;
  }

  function renderGamesList(games) {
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
      const row = document.createElement("div");
      row.className = "game-row";

      const info = document.createElement("div");
      info.className = "game-row-info";

      const badge = document.createElement("span");
      badge.className = "game-row-badge";
      badge.textContent = `Game ${gameNumber}`;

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

      const uploadText = formatBytes(state.maxUploadBytes);
      const pgnText = formatBytes(state.maxPgnBytes);
      $("encode-text-hint").textContent =
        `Max size: ${uploadText}. Encoded as UTF-8 with metadata stored inside the moves.`;
      $("encode-file-hint").textContent =
        `Any file type · Max ${uploadText} · Filename & type stay inside the encoded moves`;
      $("decode-text-hint").textContent = `Max PGN size: ${pgnText}.`;
      $("decode-file-hint").textContent = `Max ${pgnText}`;
    } catch {
      // Keep built-in defaults if config fetch fails.
    }
  }

  // Event wiring
  $("tab-encode").addEventListener("click", () => switchTab("encode"));
  $("tab-decode").addEventListener("click", () => switchTab("decode"));
  $("encode-mode-text").addEventListener("click", () => setEncodeMode("text"));
  $("encode-mode-file").addEventListener("click", () => setEncodeMode("file"));
  $("decode-mode-paste").addEventListener("click", () => setDecodeMode("paste"));
  $("decode-mode-file").addEventListener("click", () => setDecodeMode("file"));

  wireDropzone(
    "encode-dropzone",
    "encode-file",
    "encode-file-label",
    "Drop a file here or click to browse"
  );
  wireDropzone(
    "decode-dropzone",
    "decode-pgn-file",
    "decode-file-label",
    "Drop a .pgn file here or click to browse"
  );

  $("encode-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    clearError("encode-error");

    const formData = new FormData();
    formData.append("mode", state.encodeMode);
    const encodePassword = $("encode-password").value;
    if (encodePassword) {
      formData.append("password", encodePassword);
    }

    if (state.encodeMode === "text") {
      formData.append("text", $("encode-text").value);
    } else {
      const file = $("encode-file").files?.[0];
      if (!file) {
        showError("encode-error", "Please choose a file to encode.");
        return;
      }
      if (file.size > state.maxUploadBytes) {
        showError(
          "encode-error",
          `File is ${formatBytes(file.size)}, which exceeds the ${formatBytes(state.maxUploadBytes)} upload limit.`
        );
        return;
      }
      formData.append("file", file);
    }

    const submitBtn = $("encode-submit");
    setBusy(submitBtn, true, "Encode to PGN", "Encoding…");

    try {
      const response = await fetch("/api/encode", { method: "POST", body: formData });
      const data = await readJsonResponse(response);

      state.encodedPgn = data.pgn;
      state.encodedGames = Array.isArray(data.games) ? data.games : [data.pgn];
      state.copiedGames = new Set();
      state.encodedPgnFilename = data.pgn_filename;
      resetChesscomPanel();
      renderStats("encode-stats", data.stats);
      renderGamesList(state.encodedGames);
      $("encode-pgn-preview").textContent = data.pgn;
      $("encode-result").classList.remove("hidden");
    } catch (error) {
      $("encode-result").classList.add("hidden");
      resetChesscomPanel();
      renderGamesList([]);
      showError("encode-error", error.message);
    } finally {
      setBusy(submitBtn, false, "Encode to PGN", "Encoding…");
    }
  });

  $("encode-clear").addEventListener("click", () => {
    $("encode-text").value = "";
    $("encode-file").value = "";
    $("encode-password").value = "";
    $("encode-file-label").textContent = "Drop a file here or click to browse";
    $("encode-result").classList.add("hidden");
    resetChesscomPanel();
    renderGamesList([]);
    clearError("encode-error");
    state.encodedPgn = "";
    state.encodedGames = [];
    state.copiedGames = new Set();
  });

  $("copy-pgn").addEventListener("click", () => {
    copyText($("copy-pgn"), state.encodedPgn, "Copy PGN");
  });

  $("save-chesscom").addEventListener("click", async () => {
    if (!state.encodedPgn) return;

    const multiGame = state.encodedGames.length > 1;
    const textToCopy = multiGame ? state.encodedGames[0] : state.encodedPgn;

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
        `There are ${state.encodedGames.length} games. Save each numbered game in order below; when decoding later, paste them back together in the same order with a blank line between games.`;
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
    if (!state.encodedPgn) return;
    downloadBlob(
      new Blob([state.encodedPgn], { type: "application/x-chess-pgn;charset=utf-8" }),
      state.encodedPgnFilename
    );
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

    try {
      const response = await fetch("/api/decode", { method: "POST", body: formData });
      const data = await readJsonResponse(response);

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
      const flagText = flags.length ? ` · ${flags.join(" · ")}` : "";
      $("decode-meta").textContent =
        `${data.filename} · ${data.content_type}${flagText} · ${metaSource}`;

      const downloadBtn = $("download-decoded");
      downloadBtn.textContent = `Download ${data.filename}`;

      const textPreview = $("decode-text-preview");
      const copyBtn = $("copy-decoded-text");
      const binaryNote = $("decode-binary-note");

      if (data.is_image && data.image_media_type) {
        const bytes = base64ToBytes(data.data_base64);
        const blob = new Blob([bytes], { type: data.image_media_type });
        state.imagePreviewUrl = URL.createObjectURL(blob);
        const img = $("decode-image-preview");
        img.src = state.imagePreviewUrl;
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
          `Binary file decoded (${data.filename}, ${formatBytes(data.stats.original_size)}). Click "Download ${data.filename}" to save the exact original bytes.`;
        binaryNote.classList.remove("hidden");
      }

      $("decode-result").classList.remove("hidden");
    } catch (error) {
      clearImagePreview();
      $("decode-result").classList.add("hidden");
      showError("decode-error", error.message);
      if (error.code === "password_required" || error.code === "wrong_password") {
        $("decode-password").classList.add("input-attention");
        $("decode-password").focus();
      }
    } finally {
      setBusy(submitBtn, false, "Decode PGN", "Decoding…");
    }
  });

  $("decode-clear").addEventListener("click", () => {
    $("decode-pgn-text").value = "";
    $("decode-pgn-file").value = "";
    $("decode-password").value = "";
    $("decode-password").classList.remove("input-attention");
    $("decode-file-label").textContent = "Drop a .pgn file here or click to browse";
    $("decode-result").classList.add("hidden");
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
    if (!result) return;
    const bytes = base64ToBytes(result.data_base64);
    downloadBlob(
      new Blob([bytes], { type: result.content_type || "application/octet-stream" }),
      result.filename
    );
  });

  loadConfig();
})();
