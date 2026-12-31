(() => {
  const SESSION_KEY = "chess_storage_intro_seen";
  const DURATION_MS = 5100;
  const EXIT_MS = 650;

  const COLORS = {
    bg: "#f4f1ea",
    lightTile: "#f0e9db",
    darkTile: "#4d7c5f",
    tileSideLight: "#d8d0c0",
    tileSideDark: "#365a44",
    boardFrame: "#1e2421",
    whitePiece: "#fffdf9",
    whiteStroke: "#1e2421",
    blackPiece: "#1e2421",
    blackStroke: "#d8d0c0",
    accent: "#2c6e49",
    accentGlow: "#46a36e",
    ink: "#1e2421",
    muted: "#5a6660",
  };

  // Curated opening formation that looks rich and balanced in 3D perspective.
  const PIECE_SPECS = [
    { file: 0, rank: 0, glyph: "♖", white: true, from: [-4.5, -2.5, 4.2] },
    { file: 1, rank: 0, glyph: "♘", white: true, from: [-3.5, 1.5, 4.8] },
    { file: 2, rank: 0, glyph: "♗", white: true, from: [-2.0, -3.2, 3.8] },
    { file: 3, rank: 0, glyph: "♕", white: true, from: [-0.8, 3.4, 5.0] },
    { file: 4, rank: 0, glyph: "♔", white: true, from: [0.9, -3.6, 5.2] },
    { file: 5, rank: 0, glyph: "♗", white: true, from: [2.2, 2.8, 4.1] },
    { file: 6, rank: 0, glyph: "♘", white: true, from: [3.8, -1.6, 4.6], heroKnight: true },
    { file: 7, rank: 0, glyph: "♖", white: true, from: [4.6, 2.2, 4.0] },
    { file: 1, rank: 1, glyph: "♙", white: true, from: [-3.2, 2.6, 3.4] },
    { file: 3, rank: 1, glyph: "♙", white: true, from: [-0.4, 3.0, 3.6] },
    { file: 4, rank: 1, glyph: "♙", white: true, from: [0.8, -2.4, 3.5] },
    { file: 6, rank: 1, glyph: "♙", white: true, from: [3.4, 2.2, 3.3] },

    { file: 0, rank: 7, glyph: "♜", white: false, from: [-4.4, 2.8, 4.4] },
    { file: 1, rank: 7, glyph: "♞", white: false, from: [-3.0, -2.8, 4.6] },
    { file: 2, rank: 7, glyph: "♝", white: false, from: [-1.8, 3.6, 3.9] },
    { file: 3, rank: 7, glyph: "♛", white: false, from: [-0.6, -3.8, 5.0] },
    { file: 4, rank: 7, glyph: "♚", white: false, from: [0.8, 3.8, 5.1] },
    { file: 5, rank: 7, glyph: "♝", white: false, from: [2.4, -3.0, 4.0] },
    { file: 6, rank: 7, glyph: "♞", white: false, from: [3.9, 2.4, 4.5] },
    { file: 7, rank: 7, glyph: "♜", white: false, from: [4.8, -2.4, 4.2] },
    { file: 2, rank: 6, glyph: "♟", white: false, from: [-2.4, -2.8, 3.2] },
    { file: 4, rank: 6, glyph: "♟", white: false, from: [0.6, 3.1, 3.5] },
    { file: 5, rank: 6, glyph: "♟", white: false, from: [2.1, -2.9, 3.4] },
  ];

  const overlay = document.getElementById("intro-overlay");
  const canvas = document.getElementById("intro-canvas");
  const skipBtn = document.getElementById("intro-skip");
  const replayBtn = document.getElementById("replay-intro");
  const pageShell = document.querySelector(".page-shell");

  if (!overlay || !canvas || !skipBtn || !pageShell) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  let rafId = null;
  let running = false;
  let exiting = false;
  let exitTimer = null;
  let startTime = 0;
  let width = 0;
  let height = 0;
  let dpr = 1;
  let tileOrder = [];
  let particles = [];
  let titleMetrics = { fontSize: 48, cx: 0, cy: 0 };

  const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
  const lerp = (a, b, t) => a + (b - a) * t;
  const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
  const easeInOutCubic = (t) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  const easeOutBack = (t) => {
    const c1 = 1.45;
    const c3 = c1 + 1;
    return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
  };

  function hasSeenIntro() {
    try {
      return window.sessionStorage.getItem(SESSION_KEY) === "1";
    } catch {
      return false;
    }
  }

  function markIntroSeen() {
    try {
      window.sessionStorage.setItem(SESSION_KEY, "1");
    } catch {
      // Ignore storage errors in restricted browsing modes.
    }
  }

  // Simple 3D-to-2D perspective projection for the tilted board.
  function project(x, y, z, tiltOffset = 0) {
    const minDim = Math.min(width, height);
    const boardSpan = minDim * 0.62;
    const tile = boardSpan / 8;

    // Board center coordinates in world units (-4..+4).
    const wx = x * tile;
    const wy = y * tile;
    const wz = z * tile;

    const pitch = 0.88 + tiltOffset; // ~50 deg tilt
    const yaw = -0.22;

    // Rotate around Z (yaw) then X (pitch).
    const rx = wx * Math.cos(yaw) - wy * Math.sin(yaw);
    const ry = wx * Math.sin(yaw) + wy * Math.cos(yaw);

    const cy = ry * Math.cos(pitch) - wz * Math.sin(pitch);
    const cz = ry * Math.sin(pitch) + wz * Math.cos(pitch);

    const cameraDist = minDim * 1.45;
    const scale = cameraDist / Math.max(120, cameraDist + cz * 0.68);
    return {
      x: width / 2 + rx * scale,
      y: height * 0.56 + cy * scale,
      scale,
      depth: cz,
    };
  }

  function buildTileOrder() {
    tileOrder = [];
    for (let rank = 0; rank < 8; rank += 1) {
      for (let file = 0; file < 8; file += 1) {
        // Wave from back-left corner outward so tiles cascade cinematically.
        const dist = (7 - rank) * 0.55 + file * 0.35 + Math.abs(file - 3.5) * 0.1;
        tileOrder.push({ file, rank, delay: (dist / 7.5) * 0.72 });
      }
    }
    // Sort back-to-front by world rank/file for clean painter's order.
    tileOrder.sort((a, b) => (b.rank - a.rank) || (a.file - b.file));
  }

  function buildParticlesFromTitle() {
    particles = [];
    const text = "Chess as Storage";
    const fontSize = Math.max(30, Math.min(82, Math.floor(width * 0.088)));
    titleMetrics = { fontSize, cx: width / 2, cy: height * 0.46 };

    const off = document.createElement("canvas");
    off.width = Math.max(1, Math.floor(width));
    off.height = Math.max(1, Math.floor(height));
    const octx = off.getContext("2d");
    if (!octx) return;

    octx.clearRect(0, 0, off.width, off.height);
    octx.fillStyle = "#000";
    octx.font = `700 ${fontSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
    octx.textAlign = "center";
    octx.textBaseline = "middle";
    octx.fillText(text, titleMetrics.cx, titleMetrics.cy);

    const img = octx.getImageData(0, 0, off.width, off.height).data;
    const step = width < 520 ? 5 : 6;
    const targets = [];

    for (let y = 0; y < off.height; y += step) {
      for (let x = 0; x < off.width; x += step) {
        if (img[(y * off.width + x) * 4 + 3] > 140) {
          targets.push({ x, y });
        }
      }
    }

    // Cap particle count so low-power devices stay silky smooth.
    const maxParticles = 420;
    const stride = targets.length > maxParticles ? targets.length / maxParticles : 1;

    for (let i = 0; i * stride < targets.length; i += 1) {
      const target = targets[Math.floor(i * stride)];
      const piece = PIECE_SPECS[i % PIECE_SPECS.length];
      const pf = piece.heroKnight ? 5 : piece.file;
      const pr = piece.heroKnight ? 2 : piece.rank;
      const origin = project(pf - 3.5, 3.5 - pr, 0.35);

      particles.push({
        sx: origin.x + (Math.random() - 0.5) * 18,
        sy: origin.y + (Math.random() - 0.5) * 14,
        cx: width / 2 + (Math.random() - 0.5) * width * 0.65,
        cy: height * 0.25 + Math.random() * height * 0.55,
        tx: target.x,
        ty: target.y,
        bit: Math.random() > 0.5 ? "1" : "0",
        color:
          i % 5 === 0
            ? COLORS.ink
            : i % 3 === 0
              ? COLORS.accentGlow
              : COLORS.accent,
        delay: Math.random() * 0.28,
        size: width < 520 ? 9 : 11,
      });
    }
  }

  function resize() {
    dpr = Math.min(2, window.devicePixelRatio || 1);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildTileOrder();
    buildParticlesFromTitle();
  }

  function drawTile(file, rank, dropZ, alpha, highlight) {
    const x0 = file - 4;
    const x1 = x0 + 1;
    const y0 = 3 - rank;
    const y1 = y0 + 1;
    const thickness = 0.22;

    const tl = project(x0, y0, dropZ);
    const tr = project(x1, y0, dropZ);
    const br = project(x1, y1, dropZ);
    const bl = project(x0, y1, dropZ);

    const blb = project(x0, y1, dropZ - thickness);
    const brb = project(x1, y1, dropZ - thickness);
    const trb = project(x1, y0, dropZ - thickness);

    const isLight = (file + rank) % 2 === 1;
    const topColor = highlight
      ? isLight
        ? "#e6d884"
        : "#87a855"
      : isLight
        ? COLORS.lightTile
        : COLORS.darkTile;
    const frontColor = isLight ? COLORS.tileSideLight : COLORS.tileSideDark;

    ctx.save();
    ctx.globalAlpha = alpha;

    // Front bevel
    ctx.beginPath();
    ctx.moveTo(bl.x, bl.y);
    ctx.lineTo(br.x, br.y);
    ctx.lineTo(brb.x, brb.y);
    ctx.lineTo(blb.x, blb.y);
    ctx.closePath();
    ctx.fillStyle = frontColor;
    ctx.fill();

    // Right bevel
    ctx.beginPath();
    ctx.moveTo(br.x, br.y);
    ctx.lineTo(tr.x, tr.y);
    ctx.lineTo(trb.x, trb.y);
    ctx.lineTo(brb.x, brb.y);
    ctx.closePath();
    ctx.fillStyle = COLORS.boardFrame;
    ctx.globalAlpha = alpha * 0.45;
    ctx.fill();

    // Top face
    ctx.globalAlpha = alpha;
    ctx.beginPath();
    ctx.moveTo(tl.x, tl.y);
    ctx.lineTo(tr.x, tr.y);
    ctx.lineTo(br.x, br.y);
    ctx.lineTo(bl.x, bl.y);
    ctx.closePath();
    ctx.fillStyle = topColor;
    ctx.fill();
    ctx.strokeStyle = "rgba(30, 36, 33, 0.08)";
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.restore();
  }

  function drawPieceAt(glyph, isWhite, wx, wy, wz, alpha) {
    const ground = project(wx, wy, 0.01);
    const pos = project(wx, wy, wz);
    const shadowScale = clamp01(1 - wz * 0.14);

    ctx.save();
    ctx.globalAlpha = alpha * shadowScale * 0.28;
    ctx.fillStyle = "#161c19";
    ctx.beginPath();
    ctx.ellipse(
      ground.x,
      ground.y + 3 * ground.scale,
      14 * ground.scale * (0.65 + shadowScale * 0.35),
      6 * ground.scale * (0.65 + shadowScale * 0.35),
      0,
      0,
      Math.PI * 2
    );
    ctx.fill();
    ctx.restore();

    const size = Math.max(20, Math.min(width, height) * 0.062) * pos.scale;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.font = `700 ${size}px "Segoe UI Symbol", "Noto Sans Symbols 2", "Segoe UI", serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineWidth = Math.max(1.5, size * 0.06);
    ctx.strokeStyle = isWhite ? COLORS.whiteStroke : COLORS.blackStroke;
    ctx.fillStyle = isWhite ? COLORS.whitePiece : COLORS.blackPiece;
    ctx.strokeText(glyph, pos.x, pos.y - size * 0.22);
    ctx.fillText(glyph, pos.x, pos.y - size * 0.22);
    ctx.restore();
  }

  function drawFrame(elapsedMs) {
    const t = elapsedMs / 1000;
    ctx.clearRect(0, 0, width, height);

    // Subtle warm radial glow behind the board.
    const glow = ctx.createRadialGradient(
      width / 2,
      height * 0.52,
      Math.min(width, height) * 0.04,
      width / 2,
      height * 0.52,
      Math.min(width, height) * 0.65
    );
    glow.addColorStop(0, "rgba(44, 110, 73, 0.14)");
    glow.addColorStop(1, "rgba(244, 241, 234, 0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);

    const boardFade = 1 - easeInOutCubic(clamp01((t - 3.1) / 0.85));
    const knightT = easeInOutCubic(clamp01((t - 2.2) / 0.72));

    // Phase 1: 3D board assembles tile by tile (0.0s -> 1.3s).
    if (boardFade > 0.01) {
      // Soft base shadow underneath board as it settles.
      const baseAlpha = easeOutCubic(clamp01((t - 0.3) / 0.9)) * boardFade * 0.18;
      if (baseAlpha > 0.005) {
        const c1 = project(-4.2, -4.2, -0.35);
        const c2 = project(4.2, -4.2, -0.35);
        const c3 = project(4.2, 4.2, -0.35);
        const c4 = project(-4.2, 4.2, -0.35);
        ctx.save();
        ctx.globalAlpha = baseAlpha;
        ctx.fillStyle = "#161c19";
        ctx.beginPath();
        ctx.moveTo(c1.x, c1.y);
        ctx.lineTo(c2.x, c2.y);
        ctx.lineTo(c3.x, c3.y);
        ctx.lineTo(c4.x, c4.y);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }

      for (const tile of tileOrder) {
        const p = clamp01((t - tile.delay) / 0.56);
        if (p <= 0) continue;
        const dropZ = (1 - easeOutBack(p)) * 1.9;
        const isKnightStart = tile.file === 6 && tile.rank === 0 && t > 2.2;
        const isKnightEnd = tile.file === 5 && tile.rank === 2 && t > 2.35;
        drawTile(tile.file, tile.rank, dropZ, clamp01(p * 1.4) * boardFade, isKnightStart || isKnightEnd);
      }

      // Phase 2 & 3: Pieces fly in (0.95s -> 2.15s) then knight makes L-move (2.2s -> 2.92s).
      const pieceStates = [];
      PIECE_SPECS.forEach((spec, idx) => {
        const flyDelay = 0.95 + (idx % 12) * 0.048 + (spec.white ? 0 : 0.08);
        const p = clamp01((t - flyDelay) / 0.62);
        if (p <= 0) return;

        const eased = easeOutCubic(p);
        let targetX = spec.file - 3.5;
        let targetY = 3.5 - spec.rank;
        let targetZ = 0.02;

        if (spec.heroKnight && t > 2.2) {
          // L-shaped move: g1 (6,0) -> f3 (5,2) along a crisp parabolic jump.
          const destX = 5 - 3.5;
          const destY = 3.5 - 2;
          targetX = lerp(targetX, destX, knightT);
          targetY = lerp(targetY, destY, knightT);
          targetZ = 0.02 + Math.sin(knightT * Math.PI) * 2.15;
        }

        const arcLift = Math.sin(p * Math.PI) * 0.9;
        const wx = lerp(spec.from[0], targetX, eased);
        const wy = lerp(spec.from[1], targetY, eased);
        const wz = lerp(spec.from[2], targetZ, eased) + (p < 1 ? arcLift : 0);

        const dissolveFade = 1 - easeInOutCubic(clamp01((t - 2.95) / 0.45));
        const alpha = clamp01(p * 2.2) * dissolveFade;
        if (alpha <= 0.01) return;

        pieceStates.push({ spec, wx, wy, wz, alpha });
      });

      // Landing ring ripple for the hero knight move.
      if (t >= 2.86 && t <= 3.55) {
        const rp = clamp01((t - 2.86) / 0.65);
        const lp = project(5 - 3.5, 3.5 - 2, 0.04);
        ctx.save();
        ctx.globalAlpha = (1 - rp) * 0.65 * boardFade;
        ctx.strokeStyle = COLORS.accent;
        ctx.lineWidth = 3 * (1 - rp * 0.5);
        ctx.beginPath();
        ctx.ellipse(
          lp.x,
          lp.y,
          (10 + rp * 48) * lp.scale,
          (5 + rp * 24) * lp.scale,
          0,
          0,
          Math.PI * 2
        );
        ctx.stroke();
        ctx.restore();
      }

      // Draw knight trail arc while airborne.
      if (t > 2.2 && t < 3.15) {
        ctx.save();
        ctx.globalAlpha = Math.sin(clamp01((t - 2.2) / 0.95) * Math.PI) * 0.55;
        ctx.strokeStyle = COLORS.accentGlow;
        ctx.lineWidth = 3;
        ctx.setLineDash([6, 6]);
        ctx.beginPath();
        const steps = 16;
        for (let i = 0; i <= steps; i += 1) {
          const u = (i / steps) * knightT;
          const tx = lerp(6 - 3.5, 5 - 3.5, u);
          const ty = lerp(3.5 - 0, 3.5 - 2, u);
          const tz = 0.2 + Math.sin(u * Math.PI) * 2.15;
          const pt = project(tx, ty, tz);
          if (i === 0) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        }
        ctx.stroke();
        ctx.restore();
      }

      // Depth-sort pieces back-to-front.
      pieceStates.sort((a, b) => a.wy - b.wy || a.wz - b.wz);
      for (const ps of pieceStates) {
        drawPieceAt(ps.spec.glyph, ps.spec.white, ps.wx, ps.wy, ps.wz, ps.alpha);
      }
    }

    // Phase 4: Pieces dissolve into streams of 0s and 1s forming "Chess as Storage" (2.95s -> 4.35s).
    if (t >= 2.95) {
      const morphEnd = 4.28;
      ctx.save();
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";

      for (const pt of particles) {
        const local = clamp01((t - 2.95 - pt.delay) / 1.05);
        if (local <= 0) continue;
        const e = easeInOutCubic(local);
        const inv = 1 - e;
        const x = inv * inv * pt.sx + 2 * inv * e * pt.cx + e * e * pt.tx;
        const y = inv * inv * pt.sy + 2 * inv * e * pt.cy + e * e * pt.ty;

        const bitFadeOut = 1 - easeInOutCubic(clamp01((t - morphEnd) / 0.48));
        const alpha = clamp01(local * 2.4) * (0.28 + 0.72 * bitFadeOut);
        if (alpha <= 0.01) continue;

        ctx.globalAlpha = alpha;
        ctx.fillStyle = pt.color;
        ctx.font = `700 ${pt.size}px "JetBrains Mono", "Consolas", monospace`;
        ctx.fillText(pt.bit, x, y);
      }
      ctx.restore();

      // Solid title sharpens into view right as the binary stream lands.
      const titleIn = easeOutCubic(clamp01((t - 3.92) / 0.55));
      if (titleIn > 0.01) {
        ctx.save();
        ctx.globalAlpha = titleIn;
        ctx.font = `700 ${titleMetrics.fontSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = COLORS.ink;
        ctx.fillText("Chess as Storage", titleMetrics.cx, titleMetrics.cy);

        const subIn = easeOutCubic(clamp01((t - 4.12) / 0.45));
        ctx.globalAlpha = subIn;
        ctx.font = `500 ${Math.max(13, Math.floor(titleMetrics.fontSize * 0.25))}px "Segoe UI", system-ui, sans-serif`;
        ctx.fillStyle = COLORS.muted;
        ctx.fillText(
          "Legal chess games · Byte-for-byte storage",
          titleMetrics.cx,
          titleMetrics.cy + titleMetrics.fontSize * 0.78
        );
        ctx.restore();
      }
    }
  }

  function triggerAppEntrance() {
    pageShell.classList.remove("is-entering");
    void pageShell.offsetWidth;
    pageShell.classList.add("is-entering");
  }

  function finishIntro(instant = false) {
    if (!running && !exiting) return;
    running = false;
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    markIntroSeen();
    document.body.classList.remove("intro-active");
    triggerAppEntrance();

    if (instant) {
      exiting = false;
      overlay.classList.add("hidden");
      overlay.classList.remove("is-exiting");
      return;
    }

    exiting = true;
    overlay.classList.add("is-exiting");
    clearTimeout(exitTimer);
    exitTimer = setTimeout(() => {
      exiting = false;
      overlay.classList.add("hidden");
      overlay.classList.remove("is-exiting");
    }, EXIT_MS);
  }

  function loop(now) {
    if (!running) return;
    const elapsed = now - startTime;
    drawFrame(elapsed);
    if (elapsed >= DURATION_MS) {
      finishIntro(false);
      return;
    }
    rafId = requestAnimationFrame(loop);
  }

  function playIntro() {
    if (reducedMotionQuery.matches) {
      markIntroSeen();
      overlay.classList.add("hidden");
      overlay.classList.remove("is-exiting");
      document.body.classList.remove("intro-active");
      return;
    }

    clearTimeout(exitTimer);
    exiting = false;
    running = true;
    overlay.classList.remove("hidden", "is-exiting");
    document.body.classList.add("intro-active");
    resize();
    startTime = performance.now();
    rafId = requestAnimationFrame(loop);
  }

  skipBtn.addEventListener("click", () => finishIntro(false));

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && running) {
      event.preventDefault();
      finishIntro(false);
    }
  });

  window.addEventListener("resize", () => {
    if (running) resize();
  });

  if (replayBtn) {
    replayBtn.addEventListener("click", () => {
      if (reducedMotionQuery.matches) return;
      playIntro();
    });
  }

  if (!hasSeenIntro() && !reducedMotionQuery.matches) {
    playIntro();
  } else {
    overlay.classList.add("hidden");
    document.body.classList.remove("intro-active");
  }
})();
