(() => {
  // Smooth 60 fps canvas animator for processing strips: pieces glide on arcs
  // with gentle rotation, fading trails, and dissolve into 0s/1s as progress rises.
  const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  const GLYPHS = {
    encode: ["♘", "♗", "♖", "♕", "♙"],
    decode: ["♜", "♞", "♝", "♛", "♚"],
  };

  function makeGlyphSprite(glyph, isDark) {
    const size = 34;
    const c = document.createElement("canvas");
    c.width = size * 2;
    c.height = size * 2;
    const g = c.getContext("2d");
    if (!g) return c;
    g.scale(2, 2);
    g.font = '700 22px "Segoe UI Symbol", "Noto Sans Symbols 2", serif';
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.lineWidth = 2;
    g.strokeStyle = isDark ? "#f0e9db" : "#1e2421";
    g.fillStyle = isDark ? "#1e2421" : "#fffdf9";
    g.strokeText(glyph, size / 2, size / 2);
    g.fillText(glyph, size / 2, size / 2);
    return c;
  }

  function makeBitSprite(bit, color) {
    const size = 16;
    const c = document.createElement("canvas");
    c.width = size * 2;
    c.height = size * 2;
    const g = c.getContext("2d");
    if (!g) return c;
    g.scale(2, 2);
    g.font = '700 11px "JetBrains Mono", "Consolas", monospace';
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillStyle = color;
    g.fillText(bit, size / 2, size / 2);
    return c;
  }

  function createAnimator(canvasId, kind) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) {
      return { start() {}, setProgress() {}, stop() {} };
    }
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) {
      return { start() {}, setProgress() {}, stop() {} };
    }

    const isDark = kind === "decode";
    const pieceSprites = GLYPHS[kind].map((g) => makeGlyphSprite(g, isDark));
    const bitSprites = [
      makeBitSprite("0", "#2c6e49"),
      makeBitSprite("1", "#52b77d"),
      makeBitSprite("0", "#1e2421"),
      makeBitSprite("1", "#2c6e49"),
    ];

    let rafId = null;
    let active = false;
    let progress = 0;
    let lastTime = 0;
    let elapsed = 0;
    let width = 0;
    let height = 0;
    let dpr = 1;
    let bits = [];

    function maxBits() {
      const cores = navigator.hardwareConcurrency || 4;
      if (cores <= 2 || width < 320) return 18;
      if (cores <= 4) return 28;
      return 42;
    }

    function resize() {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(120, Math.floor(rect.width || 360));
      height = Math.max(40, Math.floor(rect.height || 52));
      dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function spawnBit(x, y) {
      if (bits.length >= maxBits()) return;
      bits.push({
        x,
        y,
        vx: (Math.random() - 0.5) * 28 + 18,
        vy: -14 - Math.random() * 24,
        life: 0,
        maxLife: 0.9 + Math.random() * 0.7,
        sprite: bitSprites[Math.floor(Math.random() * bitSprites.length)],
      });
    }

    function drawStatic() {
      resize();
      ctx.clearRect(0, 0, width, height);
      const count = 3;
      for (let i = 0; i < count; i += 1) {
        const x = (width / (count + 1)) * (i + 1);
        ctx.globalAlpha = 0.85;
        ctx.drawImage(pieceSprites[i % pieceSprites.length], x - 14, height * 0.5 - 14, 28, 28);
      }
      ctx.globalAlpha = 1;
    }

    function step(now) {
      if (!active) return;
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (Math.abs((canvas.getBoundingClientRect().width || 0) - width) > 4) {
        resize();
      }

      ctx.clearRect(0, 0, width, height);

      // Subtle guide baseline
      ctx.globalAlpha = 0.14;
      ctx.strokeStyle = "#2c6e49";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(8, height - 8);
      ctx.lineTo(width - 8, height - 8);
      ctx.stroke();

      const gliderCount = 3;
      const bitChance = 0.14 + progress * 0.42;

      for (let i = 0; i < gliderCount; i += 1) {
        const cycle = 5.4;
        const u = ((elapsed + i * (cycle / gliderCount)) % cycle) / cycle;
        const x = -22 + u * (width + 44);
        const arc = Math.sin(u * Math.PI);
        const y = height - 14 - arc * (height - 28);
        const rot = (u - 0.5) * 0.24;
        const fadeEdge = Math.min(1, Math.min(u * 5, (1 - u) * 5));

        // Soft fading trail along the arc behind each piece.
        const trailPts = 8;
        let prev = null;
        for (let k = 0; k <= trailPts; k += 1) {
          const tu = Math.max(0, u - (1 - k / trailPts) * 0.18);
          const tx = -22 + tu * (width + 44);
          const ty = height - 14 - Math.sin(tu * Math.PI) * (height - 28);
          if (prev) {
            ctx.globalAlpha = (k / trailPts) * 0.32 * fadeEdge;
            ctx.strokeStyle = "#4da372";
            ctx.lineWidth = 1.8 * (k / trailPts) + 0.5;
            ctx.beginPath();
            ctx.moveTo(prev.x, prev.y);
            ctx.lineTo(tx, ty);
            ctx.stroke();
          }
          prev = { x: tx, y: ty };
        }

        // Convert piece trails into rising 0/1 bits more densely as progress grows.
        if (u > 0.08 && u < 0.92 && Math.random() < bitChance * dt * 15) {
          spawnBit(x - 6, y + 4);
        }

        // Piece gently transforms slightly more transparent at peak progress conversion.
        ctx.save();
        ctx.globalAlpha = fadeEdge * (0.98 - progress * 0.18);
        ctx.translate(x, y);
        ctx.rotate(rot);
        ctx.drawImage(pieceSprites[i % pieceSprites.length], -14, -14, 28, 28);
        ctx.restore();
      }

      // Update & draw floating 0/1 bit sprites
      const alive = [];
      for (const b of bits) {
        b.life += dt;
        if (b.life >= b.maxLife) continue;
        b.x += b.vx * dt;
        b.y += b.vy * dt;
        const p = b.life / b.maxLife;
        ctx.globalAlpha = Math.sin(p * Math.PI) * 0.85;
        ctx.drawImage(b.sprite, b.x - 8, b.y - 8, 16, 16);
        alive.push(b);
      }
      bits = alive;
      ctx.globalAlpha = 1;

      rafId = requestAnimationFrame(step);
    }

    return {
      start() {
        if (reducedMotionQuery.matches) {
          drawStatic();
          return;
        }
        if (active) return;
        active = true;
        bits = [];
        elapsed = 0;
        resize();
        lastTime = performance.now();
        rafId = requestAnimationFrame(step);
      },
      setProgress(val) {
        progress = Math.max(0, Math.min(1, val || 0));
      },
      stop() {
        active = false;
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
        bits = [];
        ctx.clearRect(0, 0, width, height);
      },
    };
  }

  window.ChessProcessingAnim = {
    encode: createAnimator("encode-processing-canvas", "encode"),
    decode: createAnimator("decode-processing-canvas", "decode"),
  };
})();
