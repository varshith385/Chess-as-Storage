(() => {
  const SESSION_KEY = "chess_storage_intro_seen";
  const DURATION_MS = 12300;
  const EXIT_MS = 850;

  // Warm editorial light palette matching styles.css throughout the entire intro.
  const COLORS = {
    bg: "#f4f1ea",
    lightTile: "#f0e9db",
    darkTile: "#4d7c5f",
    tileSideLight: "#d8d0c0",
    tileSideDark: "#365c45",
    boardFrame: "#1e2421",
    highlightLight: "#e6d884",
    highlightDark: "#87a855",
    whitePiece: "#fffdf9",
    whiteStroke: "#24302a",
    blackPiece: "#222925",
    blackStroke: "#f0e9db",
    accent: "#2c6e49",
    accentSoft: "#4da372",
    ink: "#1e2421",
    muted: "#5a6660",
  };

  const TITLE_TEXT = "Chess as Storage";
  const SUBTITLE_TEXT = "Legal chess games · Byte-for-byte storage";
  const TAGLINE_TEXT = "What if a chess game could remember?";

  const PIECE_SPECS = [
    { id: "wr1", file: 0, rank: 0, glyph: "♖", white: true, from: [-4.6, -2.6, 4.1], cp: [-2.8, -0.5, 4.8] },
    { id: "wn1", file: 1, rank: 0, glyph: "♘", white: true, from: [-3.8, 1.4, 4.6], cp: [-2.6, 2.2, 5.2] },
    { id: "wb1", file: 2, rank: 0, glyph: "♗", white: true, from: [-2.3, -3.4, 3.8], cp: [-1.1, -1.6, 4.5] },
    { id: "wq", file: 3, rank: 0, glyph: "♕", white: true, from: [-0.9, 3.6, 4.9], cp: [-0.2, 1.4, 5.8] },
    { id: "wk", file: 4, rank: 0, glyph: "♔", white: true, from: [0.9, -3.7, 5.0], cp: [0.3, -1.4, 6.0] },
    { id: "wb2", file: 5, rank: 0, glyph: "♗", white: true, from: [2.4, 2.9, 4.0], cp: [1.5, 1.2, 4.6] },
    { id: "wn2", file: 6, rank: 0, glyph: "♘", white: true, from: [3.9, -1.7, 4.5], cp: [2.8, -0.6, 5.3] },
    { id: "wr2", file: 7, rank: 0, glyph: "♖", white: true, from: [4.8, 2.1, 4.0], cp: [3.4, 1.0, 4.7] },
    { id: "wp_e", file: 4, rank: 1, glyph: "♙", white: true, from: [0.6, -2.6, 3.6], cp: [0.5, -0.8, 4.2] },
    { id: "wp_d", file: 3, rank: 1, glyph: "♙", white: true, from: [-0.6, 2.8, 3.5], cp: [-0.4, 1.1, 4.0] },
    { id: "wp_b", file: 1, rank: 1, glyph: "♙", white: true, from: [-3.2, 2.4, 3.3], cp: [-2.2, 1.4, 3.8] },
    { id: "wp_g", file: 6, rank: 1, glyph: "♙", white: true, from: [3.5, 2.1, 3.3], cp: [2.4, 1.2, 3.8] },

    { id: "br1", file: 0, rank: 7, glyph: "♜", white: false, from: [-4.5, 2.7, 4.3], cp: [-2.8, 1.5, 5.0] },
    { id: "bn1", file: 1, rank: 7, glyph: "♞", white: false, from: [-3.1, -2.9, 4.5], cp: [-2.2, -1.6, 5.2] },
    { id: "bb1", file: 2, rank: 7, glyph: "♝", white: false, from: [-1.8, 3.5, 3.9], cp: [-1.0, 1.9, 4.6] },
    { id: "bq", file: 3, rank: 7, glyph: "♛", white: false, from: [-0.6, -3.7, 4.9], cp: [-0.2, -1.8, 5.7] },
    { id: "bk", file: 4, rank: 7, glyph: "♚", white: false, from: [0.8, 3.7, 5.0], cp: [0.3, 1.8, 5.8] },
    { id: "bb2", file: 5, rank: 7, glyph: "♝", white: false, from: [2.4, -3.1, 4.0], cp: [1.4, -1.6, 4.7] },
    { id: "bn2", file: 6, rank: 7, glyph: "♞", white: false, from: [4.0, 2.4, 4.4], cp: [2.8, 1.4, 5.1] },
    { id: "br2", file: 7, rank: 7, glyph: "♜", white: false, from: [4.9, -2.5, 4.2], cp: [3.2, -1.2, 4.8] },
    { id: "bp_e", file: 4, rank: 6, glyph: "♟", white: false, from: [0.7, 3.0, 3.5], cp: [0.5, 1.3, 4.2] },
    { id: "bp_c", file: 2, rank: 6, glyph: "♟", white: false, from: [-2.4, -2.8, 3.3], cp: [-1.7, -1.5, 3.9] },
    { id: "bp_f", file: 5, rank: 6, glyph: "♟", white: false, from: [2.2, -2.8, 3.4], cp: [1.5, -1.4, 4.0] },
  ];

  // Calm, elegant opening sequence: 1. e4 e5 2. Nf3 Nc6
  const QUICK_MOVES = [
    { id: "wp_e", from: [4, 1], to: [4, 3], start: 5.85, end: 6.45, lift: 0.72 },
    { id: "bp_e", from: [4, 6], to: [4, 4], start: 6.32, end: 6.92, lift: 0.72 },
    { id: "wn2", from: [6, 0], to: [5, 2], start: 6.82, end: 7.45, lift: 1.9 },
    { id: "bn1", from: [1, 7], to: [2, 5], start: 7.28, end: 7.9, lift: 1.9 },
  ];

  const overlay = document.getElementById("intro-overlay");
  const canvas = document.getElementById("intro-canvas");
  const skipBtn = document.getElementById("intro-skip");
  const replayBtn = document.getElementById("replay-intro");
  const pageShell = document.querySelector(".page-shell");

  if (!overlay || !canvas || !skipBtn || !pageShell) return;
  const ctx = canvas.getContext("2d", { alpha: true });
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
  let tileCache = [];
  let pieceSprites = new Map();
  let bitSprites = [];
  let bgCanvas = null;
  let particles = [];
  let letterLayouts = [];
  let titleMetrics = { fontSize: 52, cx: 0, cy: 0, width: 320 };

  const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
  const lerp = (a, b, t) => a + (b - a) * t;
  const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
  const easeInOutCubic = (t) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  const easeOutBack = (t) => {
    const c1 = 1.15;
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

  function deviceParticleBudget() {
    const cores = navigator.hardwareConcurrency || 4;
    const pixels = width * height;
    if (width < 560 || cores <= 2) return 140;
    if (cores <= 4 || pixels < 550000) return 220;
    if (cores <= 8) return 320;
    return 420;
  }

  function project(x, y, z) {
    const minDim = Math.min(width, height);
    const tile = (minDim * 0.62) / 8;
    const wx = x * tile;
    const wy = y * tile;
    const wz = z * tile;

    const pitch = 0.9;
    const yaw = -0.22;
    const rx = wx * Math.cos(yaw) - wy * Math.sin(yaw);
    const ry = wx * Math.sin(yaw) + wy * Math.cos(yaw);
    const cy = ry * Math.cos(pitch) - wz * Math.sin(pitch);
    const cz = ry * Math.sin(pitch) + wz * Math.cos(pitch);

    const cam = minDim * 1.5;
    const scale = cam / Math.max(120, cam + cz * 0.64);
    return {
      x: width * 0.5 + rx * scale,
      y: height * 0.57 + cy * scale,
      scale,
    };
  }

  function makeLightBackgroundCanvas() {
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.floor(width));
    c.height = Math.max(1, Math.floor(height));
    const g = c.getContext("2d");
    if (!g) return c;

    g.fillStyle = COLORS.bg;
    g.fillRect(0, 0, c.width, c.height);

    const grad = g.createRadialGradient(
      c.width * 0.5,
      c.height * 0.48,
      Math.min(c.width, c.height) * 0.04,
      c.width * 0.5,
      c.height * 0.48,
      Math.min(c.width, c.height) * 0.68
    );
    grad.addColorStop(0, "rgba(255, 253, 249, 0.92)");
    grad.addColorStop(0.55, "rgba(44, 110, 73, 0.055)");
    grad.addColorStop(1, "rgba(244, 241, 234, 0)");
    g.fillStyle = grad;
    g.fillRect(0, 0, c.width, c.height);
    return c;
  }

  function buildPieceSprites() {
    pieceSprites = new Map();
    const baseSize = Math.round(Math.max(38, Math.min(width, height) * 0.092));
    const canvasSize = Math.ceil(baseSize * 1.6);

    for (const spec of PIECE_SPECS) {
      const key = `${spec.glyph}_${spec.white ? "w" : "b"}`;
      if (pieceSprites.has(key)) continue;

      const c = document.createElement("canvas");
      c.width = canvasSize * dpr;
      c.height = canvasSize * dpr;
      const g = c.getContext("2d");
      if (!g) continue;

      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.font = `700 ${baseSize}px "Segoe UI Symbol", "Noto Sans Symbols 2", "Segoe UI", serif`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.lineWidth = Math.max(1.8, baseSize * 0.055);
      g.lineJoin = "round";
      g.strokeStyle = spec.white ? COLORS.whiteStroke : COLORS.blackStroke;
      g.fillStyle = spec.white ? COLORS.whitePiece : COLORS.blackPiece;
      g.strokeText(spec.glyph, canvasSize / 2, canvasSize / 2);
      g.fillText(spec.glyph, canvasSize / 2, canvasSize / 2);

      pieceSprites.set(key, { canvas: c, size: canvasSize });
    }
  }

  function buildBitSprites() {
    bitSprites = [];
    const palette = [
      "rgba(44, 110, 73, 0.85)",
      "rgba(77, 163, 114, 0.78)",
      "rgba(30, 36, 33, 0.65)",
      "rgba(90, 102, 96, 0.6)",
    ];
    const fontSize = width < 520 ? 11 : 12;
    const box = Math.ceil(fontSize * 1.8);

    for (const color of palette) {
      for (const bit of ["0", "1"]) {
        const c = document.createElement("canvas");
        c.width = box * dpr;
        c.height = box * dpr;
        const g = c.getContext("2d");
        if (!g) continue;
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        g.font = `700 ${fontSize}px "JetBrains Mono", "Consolas", monospace`;
        g.textAlign = "center";
        g.textBaseline = "middle";
        g.fillStyle = color;
        g.fillText(bit, box / 2, box / 2);
        bitSprites.push({ canvas: c, size: box });
      }
    }
  }

  function buildTileCache() {
    tileCache = [];
    for (let rank = 0; rank < 8; rank += 1) {
      for (let file = 0; file < 8; file += 1) {
        const x0 = file - 4;
        const x1 = x0 + 1;
        const y0 = 3 - rank;
        const y1 = y0 + 1;
        const thickness = 0.2;
        const dist = (7 - rank) * 0.5 + file * 0.36 + Math.abs(file - 3.5) * 0.1;

        tileCache.push({
          file,
          rank,
          isLight: (file + rank) % 2 === 1,
          delay: 1.95 + (dist / 7.5) * 1.25,
          tl: project(x0, y0, 0),
          tr: project(x1, y0, 0),
          br: project(x1, y1, 0),
          bl: project(x0, y1, 0),
          blb: project(x0, y1, -thickness),
          brb: project(x1, y1, -thickness),
          trb: project(x1, y0, -thickness),
          x0,
          x1,
          y0,
          y1,
          thickness,
        });
      }
    }
    tileCache.sort((a, b) => (b.rank - a.rank) || (a.file - b.file));
  }

  // Pre-render each letter individually for crisp 60 fps letter-by-letter reveal.
  function buildLettersAndParticles() {
    const fontSize = Math.max(30, Math.min(80, Math.floor(width * 0.086)));
    const font = `700 ${fontSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;

    ctx.font = font;
    const totalW = ctx.measureText(TITLE_TEXT).width;
    const startX = width * 0.5 - totalW * 0.5;
    const cy = height * 0.46;
    titleMetrics = { fontSize, cx: width * 0.5, cy, width: totalW };

    letterLayouts = [];
    let cursor = startX;
    for (let i = 0; i < TITLE_TEXT.length; i += 1) {
      const ch = TITLE_TEXT[i];
      ctx.font = font;
      const w = ctx.measureText(ch).width;
      const boxW = Math.max(12, Math.ceil(w + 18));
      const boxH = Math.ceil(fontSize * 1.6);

      const lc = document.createElement("canvas");
      lc.width = boxW * dpr;
      lc.height = boxH * dpr;
      const lg = lc.getContext("2d");
      if (lg) {
        lg.setTransform(dpr, 0, 0, dpr, 0, 0);
        lg.font = font;
        lg.textAlign = "center";
        lg.textBaseline = "middle";
        lg.fillStyle = COLORS.ink;
        lg.fillText(ch, boxW / 2, boxH / 2);
      }

      letterLayouts.push({
        ch,
        x: cursor + w * 0.5,
        y: cy,
        canvas: lc,
        boxW,
        boxH,
        delay: 8.15 + i * 0.068,
      });
      cursor += w;
    }

    // Sample pixel targets for gentle 0/1 stream converging toward the title.
    const off = document.createElement("canvas");
    off.width = Math.max(1, Math.floor(width));
    off.height = Math.max(1, Math.floor(height));
    const octx = off.getContext("2d");
    if (!octx) return;
    octx.font = font;
    octx.textAlign = "center";
    octx.textBaseline = "middle";
    octx.fillStyle = "#000";
    octx.fillText(TITLE_TEXT, width * 0.5, cy);

    const img = octx.getImageData(0, 0, off.width, off.height).data;
    const step = width < 520 ? 5 : 6;
    const targets = [];
    for (let y = 0; y < off.height; y += step) {
      for (let x = 0; x < off.width; x += step) {
        if (img[(y * off.width + x) * 4 + 3] > 140) targets.push({ x, y });
      }
    }

    const budget = deviceParticleBudget();
    const stride = targets.length > budget ? targets.length / budget : 1;
    const moveSquares = [
      [4, 3],
      [4, 4],
      [5, 2],
      [2, 5],
    ];

    particles = [];
    for (let i = 0; i * stride < targets.length; i += 1) {
      const target = targets[Math.floor(i * stride)];
      const origin =
        i % 3 === 0
          ? project(
              moveSquares[i % moveSquares.length][0] - 3.5,
              3.5 - moveSquares[i % moveSquares.length][1],
              0.3
            )
          : project(
              PIECE_SPECS[i % PIECE_SPECS.length].file - 3.5,
              3.5 - PIECE_SPECS[i % PIECE_SPECS.length].rank,
              0.28
            );

      particles.push({
        sx: origin.x + (Math.random() - 0.5) * 18,
        sy: origin.y + (Math.random() - 0.5) * 18,
        cx: width * 0.5 + (Math.random() - 0.5) * width * 0.58,
        cy: height * 0.25 + Math.random() * height * 0.5,
        tx: target.x,
        ty: target.y,
        sprite: bitSprites[i % bitSprites.length],
        delay: Math.random() * 0.42,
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

    bgCanvas = makeLightBackgroundCanvas();
    buildTileCache();
    buildPieceSprites();
    buildBitSprites();
    buildLettersAndParticles();
  }

  function drawLightSweep(centerRatio, alpha) {
    if (alpha <= 0.005) return;
    const bandW = width * 0.34;
    const cx = lerp(-bandW, width + bandW, centerRatio);

    ctx.save();
    ctx.globalAlpha = alpha;
    const grad = ctx.createLinearGradient(cx - bandW * 0.5, 0, cx + bandW * 0.5, height * 0.35);
    grad.addColorStop(0, "rgba(255, 253, 249, 0)");
    grad.addColorStop(0.5, "rgba(255, 253, 249, 0.72)");
    grad.addColorStop(1, "rgba(255, 253, 249, 0)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(cx - bandW * 0.5, 0);
    ctx.lineTo(cx + bandW * 0.5, 0);
    ctx.lineTo(cx + bandW * 0.2, height);
    ctx.lineTo(cx - bandW * 0.8, height);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function drawCachedTile(tile, dropZ, alpha, highlight) {
    let tl, tr, br, bl, blb, brb, trb;
    if (dropZ === 0) {
      ({ tl, tr, br, bl, blb, brb, trb } = tile);
    } else {
      tl = project(tile.x0, tile.y0, dropZ);
      tr = project(tile.x1, tile.y0, dropZ);
      br = project(tile.x1, tile.y1, dropZ);
      bl = project(tile.x0, tile.y1, dropZ);
      blb = project(tile.x0, tile.y1, dropZ - tile.thickness);
      brb = project(tile.x1, tile.y1, dropZ - tile.thickness);
      trb = project(tile.x1, tile.y0, dropZ - tile.thickness);
    }

    const topColor = highlight
      ? tile.isLight
        ? COLORS.highlightLight
        : COLORS.highlightDark
      : tile.isLight
        ? COLORS.lightTile
        : COLORS.darkTile;

    ctx.globalAlpha = alpha;
    // Front bevel
    ctx.beginPath();
    ctx.moveTo(bl.x, bl.y);
    ctx.lineTo(br.x, br.y);
    ctx.lineTo(brb.x, brb.y);
    ctx.lineTo(blb.x, blb.y);
    ctx.closePath();
    ctx.fillStyle = tile.isLight ? COLORS.tileSideLight : COLORS.tileSideDark;
    ctx.fill();

    // Right bevel
    ctx.globalAlpha = alpha * 0.28;
    ctx.beginPath();
    ctx.moveTo(br.x, br.y);
    ctx.lineTo(tr.x, tr.y);
    ctx.lineTo(trb.x, trb.y);
    ctx.lineTo(brb.x, brb.y);
    ctx.closePath();
    ctx.fillStyle = COLORS.boardFrame;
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
  }

  function drawPieceSprite(spec, wx, wy, wz, alpha) {
    const key = `${spec.glyph}_${spec.white ? "w" : "b"}`;
    const sprite = pieceSprites.get(key);
    if (!sprite) return;

    const ground = project(wx, wy, 0.01);
    const pos = project(wx, wy, wz);
    const shadowScale = clamp01(1 - wz * 0.14);

    ctx.globalAlpha = alpha * shadowScale * 0.2;
    ctx.fillStyle = "#1e2421";
    ctx.beginPath();
    ctx.ellipse(
      ground.x,
      ground.y + 2 * ground.scale,
      14 * ground.scale * (0.65 + shadowScale * 0.35),
      6 * ground.scale * (0.65 + shadowScale * 0.35),
      0,
      0,
      Math.PI * 2
    );
    ctx.fill();

    const drawSize = sprite.size * 0.62 * pos.scale;
    ctx.globalAlpha = alpha;
    ctx.drawImage(
      sprite.canvas,
      pos.x - drawSize * 0.5,
      pos.y - drawSize * 0.64,
      drawSize,
      drawSize
    );
  }

  function drawRipple(file, rank, progress, alphaMult) {
    if (progress <= 0 || progress >= 1) return;
    const pt = project(file - 3.5, 3.5 - rank, 0.03);
    ctx.globalAlpha = (1 - progress) * 0.48 * alphaMult;
    ctx.strokeStyle = COLORS.accent;
    ctx.lineWidth = Math.max(1.2, 2.2 * (1 - progress * 0.55));
    ctx.beginPath();
    ctx.ellipse(
      pt.x,
      pt.y,
      (8 + progress * 44) * pt.scale,
      (4 + progress * 22) * pt.scale,
      0,
      0,
      Math.PI * 2
    );
    ctx.stroke();
  }

  function drawTrailCurve(sx, sy, sz, cx, cy, cz, tx, ty, tz, headT, alpha) {
    if (headT <= 0.02 || alpha <= 0.01) return;
    const tailT = Math.max(0, headT - 0.36);
    const segments = 10;
    ctx.strokeStyle = COLORS.accentSoft;
    ctx.lineWidth = 2;
    ctx.lineCap = "round";

    let prev = null;
    for (let i = 0; i <= segments; i += 1) {
      const u = lerp(tailT, headT, i / segments);
      const inv = 1 - u;
      const x = inv * inv * sx + 2 * inv * u * cx + u * u * tx;
      const y = inv * inv * sy + 2 * inv * u * cy + u * u * ty;
      const z = inv * inv * sz + 2 * inv * u * cz + u * u * tz;
      const pt = project(x, y, z);
      if (prev) {
        ctx.globalAlpha = alpha * (i / segments) * 0.5;
        ctx.beginPath();
        ctx.moveTo(prev.x, prev.y);
        ctx.lineTo(pt.x, pt.y);
        ctx.stroke();
      }
      prev = pt;
    }
  }

  function drawFrame(elapsedMs) {
    const t = elapsedMs / 1000;
    ctx.clearRect(0, 0, width, height);

    if (bgCanvas) {
      ctx.globalAlpha = 1;
      ctx.drawImage(bgCanvas, 0, 0);
    }

    // Soft ambient light sweep crossing the warm ivory canvas.
    if (t < 2.6) {
      drawLightSweep(clamp01(t / 2.6), 0.55 * Math.sin(clamp01(t / 2.6) * Math.PI));
    }

    // Stage 1 (0.0 -> 2.35s): calm ivory opening with a serene pawn & tagline.
    if (t < 2.6) {
      const pawnIn = easeOutCubic(clamp01(t / 0.95));
      const pawnOut = 1 - easeInOutCubic(clamp01((t - 1.85) / 0.65));
      const pawnAlpha = pawnIn * pawnOut;

      if (pawnAlpha > 0.01) {
        const pulse = 1 + Math.sin(t * 2.4) * 0.05;
        const glowR = Math.min(width, height) * 0.19 * pulse;
        const gx = width * 0.5;
        const gy = height * 0.44 - (1 - pawnIn) * 18;

        const halo = ctx.createRadialGradient(gx, gy, 4, gx, gy, glowR);
        halo.addColorStop(0, "rgba(44, 110, 73, 0.14)");
        halo.addColorStop(0.55, "rgba(44, 110, 73, 0.04)");
        halo.addColorStop(1, "rgba(244, 241, 234, 0)");
        ctx.globalAlpha = pawnAlpha;
        ctx.fillStyle = halo;
        ctx.fillRect(gx - glowR, gy - glowR, glowR * 2, glowR * 2);

        const sprite = pieceSprites.get("♙_w");
        if (sprite) {
          const s = sprite.size * 1.15;
          ctx.globalAlpha = pawnAlpha;
          ctx.drawImage(sprite.canvas, gx - s * 0.5, gy - s * 0.5, s, s);
        }

        const lineIn = easeOutCubic(clamp01((t - 0.38) / 0.95));
        const lineAlpha = lineIn * pawnOut;
        const lineSize = Math.max(16, Math.min(26, Math.floor(width * 0.028)));
        ctx.globalAlpha = lineAlpha;
        ctx.font = `500 ${lineSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = COLORS.ink;
        ctx.fillText(TAGLINE_TEXT, width * 0.5, height * 0.62 - (1 - lineIn) * 10);
      }
    }

    let activeFrom = null;
    let activeTo = null;
    for (const mv of QUICK_MOVES) {
      if (t >= mv.start && t <= mv.end + 0.4) {
        activeFrom = mv.from;
        activeTo = mv.to;
      }
    }

    const boardFade = 1 - easeInOutCubic(clamp01((t - 7.7) / 1.0));

    // Stage 2 (1.95 -> 4.0s): soft 3D board emerges tile by tile.
    if (t >= 1.9 && boardFade > 0.01) {
      for (const tile of tileCache) {
        const p = clamp01((t - tile.delay) / 0.72);
        if (p <= 0) continue;
        const dropZ = p >= 1 ? 0 : (1 - easeOutBack(p)) * 1.65;
        const isHl =
          (activeFrom && tile.file === activeFrom[0] && tile.rank === activeFrom[1]) ||
          (activeTo && tile.file === activeTo[0] && tile.rank === activeTo[1]);
        drawCachedTile(tile, dropZ, clamp01(p * 1.45) * boardFade, Boolean(isHl));
      }

      // Stage 3 & 4 (3.6 -> 7.9s): curved piece arrivals then 1. e4 e5 2. Nf3 Nc6.
      const pieceStates = [];
      const pieceDissolve = 1 - easeInOutCubic(clamp01((t - 7.55) / 0.75));

      PIECE_SPECS.forEach((spec, idx) => {
        const delay = 3.55 + (idx % 12) * 0.07 + (spec.white ? 0 : 0.16);
        const p = clamp01((t - delay) / 0.92);
        if (p <= 0) return;

        const e = easeOutCubic(p);
        let curFile = spec.file;
        let curRank = spec.rank;
        let wz = 0.02;

        for (const mv of QUICK_MOVES) {
          if (mv.id !== spec.id) continue;
          if (t >= mv.end) {
            curFile = mv.to[0];
            curRank = mv.to[1];
          } else if (t >= mv.start) {
            const mt = easeInOutCubic(clamp01((t - mv.start) / (mv.end - mv.start)));
            curFile = lerp(mv.from[0], mv.to[0], mt);
            curRank = lerp(mv.from[1], mv.to[1], mt);
            wz = 0.02 + Math.sin(mt * Math.PI) * mv.lift;

            drawTrailCurve(
              mv.from[0] - 3.5, 3.5 - mv.from[1], 0.18,
              lerp(mv.from[0], mv.to[0], 0.5) - 3.5,
              3.5 - lerp(mv.from[1], mv.to[1], 0.5),
              mv.lift * 1.22,
              mv.to[0] - 3.5, 3.5 - mv.to[1], 0.18,
              mt,
              boardFade
            );
          }
        }

        const tx = curFile - 3.5;
        const ty = 3.5 - curRank;

        let wx = tx;
        let wy = ty;
        if (p < 1) {
          const inv = 1 - e;
          wx = inv * inv * spec.from[0] + 2 * inv * e * spec.cp[0] + e * e * tx;
          wy = inv * inv * spec.from[1] + 2 * inv * e * spec.cp[1] + e * e * ty;
          wz = inv * inv * spec.from[2] + 2 * inv * e * spec.cp[2] + e * e * 0.02;

          drawTrailCurve(
            spec.from[0], spec.from[1], spec.from[2],
            spec.cp[0], spec.cp[1], spec.cp[2],
            tx, ty, 0.12,
            e,
            (1 - e * 0.35) * boardFade
          );
        } else {
          drawRipple(spec.file, spec.rank, (t - (delay + 0.92)) / 0.65, boardFade * 0.45);
        }

        const alpha = clamp01(p * 2.2) * pieceDissolve;
        if (alpha > 0.01) pieceStates.push({ spec, wx, wy, wz, alpha });
      });

      for (const mv of QUICK_MOVES) {
        if (t >= mv.end) {
          drawRipple(mv.to[0], mv.to[1], (t - mv.end) / 0.72, boardFade * 0.8);
        }
      }

      pieceStates.sort((a, b) => a.wy - b.wy || a.wz - b.wz);
      for (const ps of pieceStates) {
        drawPieceSprite(ps.spec, ps.wx, ps.wy, ps.wz, ps.alpha);
      }
    }

    // Stage 5 (7.5 -> 9.4s): subtle 0/1 streams converge toward the letter-by-letter title.
    if (t >= 7.5) {
      const bitFadeOut = 1 - easeInOutCubic(clamp01((t - 9.0) / 0.7));
      if (bitFadeOut > 0.01) {
        for (const pt of particles) {
          const local = clamp01((t - 7.5 - pt.delay) / 1.35);
          if (local <= 0) continue;
          const e = easeInOutCubic(local);
          const inv = 1 - e;
          const x = inv * inv * pt.sx + 2 * inv * e * pt.cx + e * e * pt.tx;
          const y = inv * inv * pt.sy + 2 * inv * e * pt.cy + e * e * pt.ty;
          const alpha = clamp01(local * 2.2) * 0.85 * bitFadeOut;
          if (alpha <= 0.01) continue;

          ctx.globalAlpha = alpha;
          const s = pt.sprite.size;
          ctx.drawImage(pt.sprite.canvas, x - s * 0.5, y - s * 0.5, s, s);
        }
      }

      // Stage 6 (8.15 -> 9.6s): "Chess as Storage" reveals letter by letter, then holds >= 2.5s.
      for (const l of letterLayouts) {
        const p = clamp01((t - l.delay) / 0.55);
        if (p <= 0) continue;
        const e = easeOutCubic(p);
        const yOff = (1 - e) * 14;
        ctx.globalAlpha = e;
        ctx.drawImage(l.canvas, l.x - l.boxW * 0.5, l.y - l.boxH * 0.5 + yOff, l.boxW, l.boxH);
      }

      // Fine green underline draws outward beneath the title.
      const lineP = easeOutCubic(clamp01((t - 9.05) / 0.75));
      if (lineP > 0.01) {
        const halfW = Math.min(width * 0.34, titleMetrics.width * 0.48) * lineP;
        ctx.globalAlpha = 0.72 * lineP;
        ctx.strokeStyle = COLORS.accent;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(titleMetrics.cx - halfW, titleMetrics.cy + titleMetrics.fontSize * 0.56);
        ctx.lineTo(titleMetrics.cx + halfW, titleMetrics.cy + titleMetrics.fontSize * 0.56);
        ctx.stroke();
      }

      const subP = easeOutCubic(clamp01((t - 9.2) / 0.65));
      if (subP > 0.01) {
        const subSize = Math.max(13, Math.floor(titleMetrics.fontSize * 0.24));
        ctx.globalAlpha = subP;
        ctx.font = `500 ${subSize}px "Segoe UI", system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = COLORS.muted;
        ctx.fillText(
          SUBTITLE_TEXT,
          titleMetrics.cx,
          titleMetrics.cy + titleMetrics.fontSize * 0.92 + (1 - subP) * 8
        );
      }

      // Gentle slow light sweep across the finished title during the >= 2.5s hold.
      if (t >= 9.65 && t <= 12.1) {
        const sp = clamp01((t - 9.65) / 2.2);
        drawLightSweep(sp, 0.52 * Math.sin(sp * Math.PI));
      }
    }

    ctx.globalAlpha = 1;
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
