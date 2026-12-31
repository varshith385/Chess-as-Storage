(() => {
  const SESSION_KEY = "chess_storage_intro_seen";
  const DURATION_MS = 9200;
  const EXIT_MS = 680;

  const COLORS = {
    darkBg: "#131916",
    lightBg: "#f4f1ea",
    lightTile: "#f0e9db",
    darkTile: "#4d7c5f",
    tileSideLight: "#cfc7b6",
    tileSideDark: "#32543f",
    boardFrame: "#1b221e",
    highlightLight: "#e6d884",
    highlightDark: "#87a855",
    whitePiece: "#fffdf9",
    whiteStroke: "#1e2421",
    blackPiece: "#212824",
    blackStroke: "#e6dfd1",
    accent: "#2c6e49",
    accentGlow: "#52b77d",
    ink: "#1e2421",
    muted: "#5a6660",
  };

  // Curated opening formation that looks balanced in 3D perspective.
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

  // Classic opening played rapidly: 1. e4 e5 2. Nf3 Nc6
  const QUICK_MOVES = [
    { id: "wp_e", from: [4, 1], to: [4, 3], start: 4.95, end: 5.38, lift: 0.7 },
    { id: "bp_e", from: [4, 6], to: [4, 4], start: 5.36, end: 5.79, lift: 0.7 },
    { id: "wn2", from: [6, 0], to: [5, 2], start: 5.76, end: 6.26, lift: 1.85 },
    { id: "bn1", from: [1, 7], to: [2, 5], start: 6.22, end: 6.72, lift: 1.85 },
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
  let bgDarkCanvas = null;
  let bgLightCanvas = null;
  let particles = [];
  let titleCanvas = null;
  let titleMetrics = { fontSize: 52, cx: 0, cy: 0 };

  const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
  const lerp = (a, b, t) => a + (b - a) * t;
  const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
  const easeInOutCubic = (t) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  const easeOutBack = (t) => {
    const c1 = 1.3;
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
    if (width < 560 || cores <= 2) return 150;
    if (cores <= 4 || pixels < 550000) return 240;
    if (cores <= 8) return 340;
    return 460;
  }

  function project(x, y, z) {
    const minDim = Math.min(width, height);
    const tile = (minDim * 0.64) / 8;
    const wx = x * tile;
    const wy = y * tile;
    const wz = z * tile;

    const pitch = 0.9;
    const yaw = -0.22;
    const rx = wx * Math.cos(yaw) - wy * Math.sin(yaw);
    const ry = wx * Math.sin(yaw) + wy * Math.cos(yaw);
    const cy = ry * Math.cos(pitch) - wz * Math.sin(pitch);
    const cz = ry * Math.sin(pitch) + wz * Math.cos(pitch);

    const cam = minDim * 1.48;
    const scale = cam / Math.max(120, cam + cz * 0.66);
    return {
      x: width * 0.5 + rx * scale,
      y: height * 0.57 + cy * scale,
      scale,
    };
  }

  function makeBackgroundCanvas(isDark) {
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.floor(width));
    c.height = Math.max(1, Math.floor(height));
    const g = c.getContext("2d");
    if (!g) return c;

    g.fillStyle = isDark ? COLORS.darkBg : COLORS.lightBg;
    g.fillRect(0, 0, c.width, c.height);

    const grad = g.createRadialGradient(
      c.width * 0.5,
      c.height * 0.5,
      Math.min(c.width, c.height) * 0.03,
      c.width * 0.5,
      c.height * 0.5,
      Math.min(c.width, c.height) * 0.65
    );
    if (isDark) {
      grad.addColorStop(0, "rgba(82, 183, 125, 0.24)");
      grad.addColorStop(0.45, "rgba(44, 110, 73, 0.09)");
      grad.addColorStop(1, "rgba(19, 25, 22, 0)");
    } else {
      grad.addColorStop(0, "rgba(44, 110, 73, 0.14)");
      grad.addColorStop(1, "rgba(244, 241, 234, 0)");
    }
    g.fillStyle = grad;
    g.fillRect(0, 0, c.width, c.height);
    return c;
  }

  // Pre-render each unique glyph once so drawFrame only calls GPU-fast drawImage().
  function buildPieceSprites() {
    pieceSprites = new Map();
    const baseSize = Math.round(Math.max(40, Math.min(width, height) * 0.095));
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
      g.lineWidth = Math.max(2, baseSize * 0.065);
      g.lineJoin = "round";
      g.strokeStyle = spec.white ? COLORS.whiteStroke : COLORS.blackStroke;
      g.fillStyle = spec.white ? COLORS.whitePiece : COLORS.blackPiece;
      g.strokeText(spec.glyph, canvasSize / 2, canvasSize / 2);
      g.fillText(spec.glyph, canvasSize / 2, canvasSize / 2);

      pieceSprites.set(key, { canvas: c, size: canvasSize });
    }
  }

  // Pre-render glowing 0/1 bit sprites once to eliminate ctx.font switching in loops.
  function buildBitSprites() {
    bitSprites = [];
    const palette = [COLORS.accent, COLORS.accentGlow, COLORS.ink, COLORS.lightTile];
    const fontSize = width < 520 ? 11 : 13;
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
        bitSprites.push({ canvas: c, size: box, color });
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
        const thickness = 0.22;
        const dist = (7 - rank) * 0.52 + file * 0.36 + Math.abs(file - 3.5) * 0.1;

        tileCache.push({
          file,
          rank,
          isLight: (file + rank) % 2 === 1,
          delay: 1.75 + (dist / 7.5) * 0.92,
          // Cached settled corners avoid 64 * 7 project() calls once board lands.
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

  function buildTitleAndParticles() {
    const text = "Chess as Storage";
    const fontSize = Math.max(30, Math.min(82, Math.floor(width * 0.088)));
    titleMetrics = { fontSize, cx: width * 0.5, cy: height * 0.46 };

    const tc = document.createElement("canvas");
    tc.width = Math.max(1, Math.floor(width * dpr));
    tc.height = Math.max(1, Math.floor(height * dpr));
    const tg = tc.getContext("2d");
    if (!tg) return;
    tg.setTransform(dpr, 0, 0, dpr, 0, 0);
    tg.font = `700 ${fontSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
    tg.textAlign = "center";
    tg.textBaseline = "middle";
    tg.fillStyle = COLORS.ink;
    tg.fillText(text, titleMetrics.cx, titleMetrics.cy);
    const subSize = Math.max(13, Math.floor(fontSize * 0.24));
    tg.font = `500 ${subSize}px "Segoe UI", system-ui, sans-serif`;
    tg.fillStyle = COLORS.muted;
    tg.fillText(
      "Legal chess games · Byte-for-byte storage",
      titleMetrics.cx,
      titleMetrics.cy + fontSize * 0.78
    );
    titleCanvas = tc;

    // Sample pixel targets for binary particles.
    const off = document.createElement("canvas");
    off.width = Math.max(1, Math.floor(width));
    off.height = Math.max(1, Math.floor(height));
    const octx = off.getContext("2d");
    if (!octx) return;
    octx.font = `700 ${fontSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
    octx.textAlign = "center";
    octx.textBaseline = "middle";
    octx.fillStyle = "#000";
    octx.fillText(text, titleMetrics.cx, titleMetrics.cy);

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
      let origin;
      if (i % 3 === 0) {
        const sq = moveSquares[i % moveSquares.length];
        origin = project(sq[0] - 3.5, 3.5 - sq[1], 0.35);
      } else {
        const spec = PIECE_SPECS[i % PIECE_SPECS.length];
        origin = project(spec.file - 3.5, 3.5 - spec.rank, 0.3);
      }

      particles.push({
        sx: origin.x + (Math.random() - 0.5) * 16,
        sy: origin.y + (Math.random() - 0.5) * 16,
        cx: width * 0.5 + (Math.random() - 0.5) * width * 0.62,
        cy: height * 0.22 + Math.random() * height * 0.54,
        tx: target.x,
        ty: target.y,
        sprite: bitSprites[i % bitSprites.length],
        delay: Math.random() * 0.36,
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

    bgDarkCanvas = makeBackgroundCanvas(true);
    bgLightCanvas = makeBackgroundCanvas(false);
    buildTileCache();
    buildPieceSprites();
    buildBitSprites();
    buildTitleAndParticles();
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
    ctx.globalAlpha = alpha * 0.45;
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

    // Soft grounded shadow
    ctx.globalAlpha = alpha * shadowScale * 0.28;
    ctx.fillStyle = "#101512";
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

    // GPU-fast cached sprite draw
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
    ctx.globalAlpha = (1 - progress) * 0.62 * alphaMult;
    ctx.strokeStyle = COLORS.accentGlow;
    ctx.lineWidth = Math.max(1.2, 3 * (1 - progress * 0.55));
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
    const tailT = Math.max(0, headT - 0.38);
    const segments = 10;
    ctx.strokeStyle = COLORS.accentGlow;
    ctx.lineWidth = 2.4;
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
        ctx.globalAlpha = alpha * (i / segments) * 0.68;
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

    // Smooth background crossfade: deep darkness (0..2.2s) -> warm cream palette.
    const lightMix = easeInOutCubic(clamp01((t - 1.9) / 1.8));
    if (bgDarkCanvas && lightMix < 0.999) {
      ctx.globalAlpha = 1;
      ctx.drawImage(bgDarkCanvas, 0, 0);
    }
    if (bgLightCanvas && lightMix > 0.001) {
      ctx.globalAlpha = lightMix;
      ctx.drawImage(bgLightCanvas, 0, 0);
    }

    // Phase 1 (0.0 -> 2.15s): lone glowing pawn + "What if a chess game could remember?"
    if (t < 2.55) {
      const pawnIn = easeOutCubic(clamp01(t / 0.75));
      const pawnOut = 1 - easeInOutCubic(clamp01((t - 1.75) / 0.65));
      const pawnAlpha = pawnIn * pawnOut;

      if (pawnAlpha > 0.01) {
        const pulse = 1 + Math.sin(t * 3.8) * 0.06;
        const glowR = Math.min(width, height) * 0.2 * pulse;
        const gx = width * 0.5;
        const gy = height * 0.44 - (1 - pawnIn) * 20;

        const halo = ctx.createRadialGradient(gx, gy, 4, gx, gy, glowR);
        halo.addColorStop(0, "rgba(82, 183, 125, 0.42)");
        halo.addColorStop(0.5, "rgba(44, 110, 73, 0.14)");
        halo.addColorStop(1, "rgba(19, 25, 22, 0)");
        ctx.globalAlpha = pawnAlpha;
        ctx.fillStyle = halo;
        ctx.fillRect(gx - glowR, gy - glowR, glowR * 2, glowR * 2);

        const sprite = pieceSprites.get("♙_w");
        if (sprite) {
          const s = sprite.size * 1.18;
          ctx.globalAlpha = pawnAlpha;
          ctx.drawImage(sprite.canvas, gx - s * 0.5, gy - s * 0.5, s, s);
        }

        const lineIn = easeOutCubic(clamp01((t - 0.35) / 0.75));
        const lineAlpha = lineIn * pawnOut;
        const lineSize = Math.max(16, Math.min(28, Math.floor(width * 0.032)));
        ctx.globalAlpha = lineAlpha;
        ctx.font = `500 ${lineSize}px "Segoe UI", system-ui, -apple-system, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#f0e9db";
        ctx.fillText(
          "What if a chess game could remember?",
          width * 0.5,
          height * 0.62 - (1 - lineIn) * 10
        );
      }
    }

    // Active move highlights for Phase 4.
    let activeFrom = null;
    let activeTo = null;
    for (const mv of QUICK_MOVES) {
      if (t >= mv.start && t <= mv.end + 0.35) {
        activeFrom = mv.from;
        activeTo = mv.to;
      }
    }

    const boardFade = 1 - easeInOutCubic(clamp01((t - 6.75) / 0.9));

    // Phase 2 (1.75 -> 3.3s): 3D board reveals tile by tile.
    if (t >= 1.72 && boardFade > 0.01) {
      for (const tile of tileCache) {
        const p = clamp01((t - tile.delay) / 0.58);
        if (p <= 0) continue;
        const dropZ = p >= 1 ? 0 : (1 - easeOutBack(p)) * 1.85;
        const isHl =
          (activeFrom && tile.file === activeFrom[0] && tile.rank === activeFrom[1]) ||
          (activeTo && tile.file === activeTo[0] && tile.rank === activeTo[1]);
        drawCachedTile(tile, dropZ, clamp01(p * 1.5) * boardFade, Boolean(isHl));
      }

      // Phase 3 (3.0 -> 4.9s): Pieces fly in on curved paths with trails & landing ripples.
      const pieceStates = [];
      const pieceDissolve = 1 - easeInOutCubic(clamp01((t - 6.65) / 0.62));

      PIECE_SPECS.forEach((spec, idx) => {
        const delay = 3.0 + (idx % 12) * 0.055 + (spec.white ? 0 : 0.14);
        const p = clamp01((t - delay) / 0.78);
        if (p <= 0) return;

        const e = easeOutCubic(p);
        let curFile = spec.file;
        let curRank = spec.rank;
        let wz = 0.02;

        // Check if this piece is playing one of the quick moves.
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
              mv.lift * 1.25,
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
          // Soft landing ripple when each piece touches down.
          const landAge = (t - (delay + 0.78)) / 0.52;
          drawRipple(spec.file, spec.rank, landAge, boardFade * 0.55);
        }

        const alpha = clamp01(p * 2.4) * pieceDissolve;
        if (alpha > 0.01) {
          pieceStates.push({ spec, wx, wy, wz, alpha });
        }
      });

      // Ripples for the quick moves.
      for (const mv of QUICK_MOVES) {
        if (t >= mv.end) {
          drawRipple(mv.to[0], mv.to[1], (t - mv.end) / 0.62, boardFade);
        }
      }

      pieceStates.sort((a, b) => a.wy - b.wy || a.wz - b.wz);
      for (const ps of pieceStates) {
        drawPieceSprite(ps.spec, ps.wx, ps.wy, ps.wz, ps.alpha);
      }
    }

    // Phase 5 (6.6 -> 8.2s): Moves & pieces dissolve into cached 0/1 bit sprites assembling the title.
    if (t >= 6.6) {
      const morphDone = 7.95;
      for (const pt of particles) {
        const local = clamp01((t - 6.6 - pt.delay) / 1.12);
        if (local <= 0) continue;
        const e = easeInOutCubic(local);
        const inv = 1 - e;
        const x = inv * inv * pt.sx + 2 * inv * e * pt.cx + e * e * pt.tx;
        const y = inv * inv * pt.sy + 2 * inv * e * pt.cy + e * e * pt.ty;

        const fadeOut = 1 - easeInOutCubic(clamp01((t - morphDone) / 0.55));
        const alpha = clamp01(local * 2.6) * (0.22 + 0.78 * fadeOut);
        if (alpha <= 0.01) continue;

        ctx.globalAlpha = alpha;
        const s = pt.sprite.size;
        ctx.drawImage(pt.sprite.canvas, x - s * 0.5, y - s * 0.5, s, s);
      }

      // Crisp pre-rendered title sharpens into focus cleanly.
      const titleIn = easeOutCubic(clamp01((t - 7.72) / 0.62));
      if (titleCanvas && titleIn > 0.01) {
        ctx.globalAlpha = titleIn;
        ctx.drawImage(titleCanvas, 0, 0, width, height);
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
