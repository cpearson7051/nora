// Neon: an 80×100 pixel-art scene (night city, neon rim light) with a 64×80
// violet-haired cyberpunk girl in it. Everything is drawn from shapes in code,
// outlined automatically, and animated by state. One of the avatars avatar.js
// switches between:
//
//   const sprite = new NeonSprite(canvas);
//   sprite.setState("thinking");   // idle thinking talking tool approval reflecting sleeping offline
//   sprite.talkPulse();            // flap the mouth (call on each streamed token)
//   sprite.flash("happy", 1500);   // a short expression: happy | error
//   sprite.setHot(true);           // sweat drop (GPU running hot)
//
// Her headset LEDs carry the state colour (Night Relay: the glowing thing is what's alive).
(function () {
  "use strict";

  const W = 80, H = 100;          // scene
  const OX = 8, OY = 20;          // where the 64×80 character sits in the scene
  const CW = 64, CH = 80;

  const P = {
    O: "#07060c",                  // outline
    H0: "#24164a", H1: "#3d2680", H2: "#5c3cc0", H3: "#8a63f0", H4: "#c4acff", // hair
    S0: "#fde6d4", S1: "#f3caad", S2: "#dda385", S3: "#b67a66",                // skin
    J0: "#0d0f16", J1: "#171a25", J2: "#222736", J3: "#323a52",                // jacket
    K0: "#0e1017", K1: "#23283a", K2: "#3c4560",                               // headset
    V: "#9b6bff", Vg: "#c4a8ff",   // violet trim
    T: "#3ec9b7",                  // teal accent
    C: "#5fe1ff",                  // cyan rim light
    E0: "#22134f", E1: "#5b2fd6", E2: "#9b6bff", E3: "#5fe1ff", Ep: "#0c0820", Ew: "#ffffff", Es: "#ece6fb",
    M0: "#3a1424", M1: "#7a2e45", Mt: "#c95f7a",
    B: "#f39cb0",
  };

  const STATE_LED = {
    idle: "#9b6bff", thinking: "#5fe1ff", talking: "#c4a8ff", tool: "#5ad69a",
    approval: "#f2c46d", reflecting: "#ee6fa8", sleeping: "#5c3cc0", offline: "#2b3040",
    error: "#ff6b7a",
  };

  const ell = (x, y, cx, cy, rx, ry) => {
    const dx = (x + 0.5 - cx) / rx, dy = (y + 0.5 - cy) / ry;
    return dx * dx + dy * dy <= 1;
  };
  function inTri(px, py, ax, ay, bx, by, cx, cy) {
    const s = (x1, y1, x2, y2, x3, y3) => (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3);
    const x = px + 0.5, y = py + 0.5;
    const d1 = s(x, y, ax, ay, bx, by), d2 = s(x, y, bx, by, cx, cy), d3 = s(x, y, cx, cy, ax, ay);
    return !((d1 < 0 || d2 < 0 || d3 < 0) && (d1 > 0 || d2 > 0 || d3 > 0));
  }
  // A tiny deterministic random, so the city looks the same every time.
  function rng(seed) {
    let s = seed >>> 0;
    return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
  }

  // ── Character (local 64×80) ─────────────────────────────────────────
  const BANG_SPIKES = [ // [apex x, apex y, base left, base right] hanging from y = 19, swept right
    [19.5, 34, 14, 24], [24.5, 29, 19, 29], [29, 32, 24, 34], [33.5, 27, 28, 38],
    [38.5, 30, 33, 43], [43, 28, 38, 47], [46.5, 33, 42, 50],
  ];
  const isFace = (x, y) => ell(x, y, 32, 32.5, 12.5, 12.5) || (y >= 32 && ell(x, y, 32, 35.5, 10.2, 11.4));
  const isCap = (x, y) => ell(x, y, 32, 27, 18.5, 17.5) && y <= 20;
  const isBangs = (x, y) => y >= 18 && BANG_SPIKES.some(([ax, ay, l, r]) => inTri(x, y, l, 18.5, r, 18.5, ax, ay));
  function lockSpan(y, right) {
    if (y < 21 || y > (right ? 56 : 61)) return null;
    const t = (y - 21) / 10;
    const width = Math.max(2, Math.round(7.5 - (y - 21) / 6));
    if (!right) { const x0 = 13 + Math.round(1.6 * Math.sin(t)); return [x0, x0 + width - 1]; }
    const x1 = 50 - Math.round(1.6 * Math.sin(t)); return [x1 - width + 1, x1];
  }
  const inLock = (x, y) => [false, true].some((r) => { const s = lockSpan(y, r); return s && x >= s[0] && x <= s[1]; });
  const isHairFront = (x, y) => isCap(x, y) || isBangs(x, y) || inLock(x, y);
  const backEnd = (x) => 63 + ((x * 7) % 5);
  const isHairBack = (x, y) => ell(x, y, 32, 30, 20, 21) || (x >= 13 && x <= 50 && y >= 30 && y <= backEnd(x));
  const isJacket = (x, y) => ell(x, y, 32, 93, 31, 31);
  const isCollar = (x, y) => y >= 50 && y <= 64 && Math.abs(x + 0.5 - 32) <= 8 + (y - 50) * 0.55 && Math.abs(x + 0.5 - 32) >= 5;
  const isEarpiece = (x, y) => y >= 29 && y <= 42 && ((x >= 11 && x <= 18) || (x >= 45 && x <= 52))
    && !((y === 29 || y === 42) && (x === 11 || x === 18 || x === 45 || x === 52));
  const isBand = (x, y) => y <= 30 && ell(x, y, 32, 28, 20, 19) && !ell(x, y, 32, 28, 18.6, 17.6);
  const MIC = [[49, 43], [48, 44], [47, 45], [46, 45], [45, 46], [44, 46], [43, 47], [42, 47], [41, 47]];

  function buildCharacter(dy) {
    const g = Array.from({ length: CH }, () => Array(CW).fill(null));
    const mat = Array.from({ length: CH }, () => Array(CW).fill(null)); // material per pixel, for rim light
    const front = Array.from({ length: CH }, () => Array(CW).fill(false)); // hair in front of the eyes
    const put = (x, y, c, m) => {
      if (x >= 0 && x < CW && y >= 0 && y < CH) { g[y][x] = c; mat[y][x] = m; }
    };
    const each = (fn) => { for (let y = 0; y < CH; y++) for (let x = 0; x < CW; x++) fn(x, y); };

    // Hair behind (moves with the head).
    each((x, y) => {
      if (!isHairBack(x, y - dy)) return;
      put(x, y, (x < 17 || x > 46) ? "H0" : ((x * 5 + y) % 11 === 0 ? "H0" : "H1"), "hair");
    });
    // Neck and choker.
    each((x, y) => {
      const ly = y - dy;
      const half = ly < 50 ? 4 : 4 + (ly - 50) * 0.35;  // flares toward the shoulders
      if (Math.abs(x + 0.5 - 32) <= half && ly >= 44 && ly <= 60) put(x, y, ly <= 47 || x >= 34 ? "S3" : "S2", "skin");
      if (Math.abs(x + 0.5 - 32) <= 4.5 && (ly === 51 || ly === 52)) put(x, y, "K0", "gear");
    });
    // Jacket (does not move), collar, undershirt V, trims.
    each((x, y) => {
      if (!isJacket(x, y) && !isCollar(x, y)) return;
      let c = "J1";
      if (x < 24 && y < 72) c = "J2";
      if (x > 44) c = "J0";
      if (isCollar(x, y)) c = x < 32 ? "J2" : "J1";
      if (y >= 57 && y <= 69 && Math.abs(x + 0.5 - 32) < (69 - y) * 0.45) c = "J0";
      put(x, y, c, "jacket");
    });
    each((x, y) => { // violet trim on the collar's top edge and down the zipper
      if (isCollar(x, y) && !isCollar(x, y - 1)) put(x, y, "V", "jacket");
      if ((x === 31 || x === 32) && y >= 70) put(x, y, (y % 3 === 0) ? "Vg" : "V", "jacket");
    });
    for (let i = 0; i < 10; i++) put(11 + i, 77 - i, "T", "jacket"); // teal stripe on the left shoulder

    // Face, with light from the upper left.
    each((x, y) => {
      const ly = y - dy;
      if (!isFace(x, ly)) return;
      const nx = (x + 0.5 - 32) / 12.5, ny = (ly + 0.5 - 34) / 14;
      const L = -0.6 * nx - 0.4 * ny;
      let c = L > 0.32 ? "S0" : L > -0.28 ? "S1" : L > -0.62 ? "S2" : "S3";
      if (ly >= 46) c = "S2";
      put(x, y, c, "skin");
    });
    // Nose, brows, cheek circuit.
    const F = (x, y, c, m = "skin") => put(x, y + dy, c, m);
    F(32, 40, "S2"); F(32, 41, "S3");
    [[21, 29], [22, 28], [23, 28], [24, 28], [25, 28], [26, 28]].forEach(([x, y]) => F(x, y, "H0", "hair"));
    [[37, 28], [38, 28], [39, 28], [40, 28], [41, 28], [42, 29]].forEach(([x, y]) => F(x, y, "H0", "hair"));
    [[21, 40], [22, 41], [23, 41], [24, 41]].forEach(([x, y]) => F(x, y, "T", "glow"));

    // Hair in front: cap, swept bangs, side locks, a stray strand.
    each((x, y) => {
      const ly = y - dy;
      if (!isHairFront(x, ly)) return;
      const nx = (x + 0.5 - 32) / 18.5, ny = (ly + 0.5 - 27) / 17.5;
      const L = -0.5 * nx - 0.65 * ny;
      let c = L > 0.55 ? "H3" : L > 0.05 ? "H2" : "H1";
      const r = Math.sqrt(nx * nx + ny * ny);
      if (ly >= 12 && ly <= 18 && r > 0.6 && r < 0.74 && x > 16 && x < 38) c = "H4";      // sheen ring
      if (ly >= 19 && (!isHairFront(x - 1, ly) || !isHairFront(x + 1, ly))) c = "H1";      // strand edges
      if (ly >= 20 && isBangs(x, ly) && (x - Math.floor((ly - 19) / 3)) % 5 === 0) c = "H1";  // strand lines
      if (inLock(x, ly) && !isCap(x, ly) && !isBangs(x, ly)) c = (x < 32 ? (x <= lockSpan(ly, false)[0] + 1 ? "H3" : "H2") : "H1");
      put(x, y, c, "hair");
      front[y][x] = true;
    });
    [[33, 9], [34, 8], [35, 7], [36, 7], [37, 8], [38, 9]].forEach(([x, y]) => F(x, y, "H2", "hair"));
    // Shadow the hair casts on the forehead.
    each((x, y) => {
      if (mat[y][x] === "skin" && y > 0 && front[y - 1] && front[y - 1][x] && g[y][x] !== "S3") g[y][x] = "S2";
    });

    // Headset: band, earpieces, mic boom.
    each((x, y) => {
      const ly = y - dy;
      if (isBand(x, ly) && ly >= 6) put(x, y, x < 32 ? "K2" : "K1", "gear");
      if (isEarpiece(x, ly)) {
        const left = x <= 18;
        const ex = left ? x - 11 : x - 45;
        let c = "K1";
        if (ly <= 30 || ex === 0) c = "K2";
        if (ly >= 41 || ex === 7) c = "K0";
        put(x, y, c, "gear");
      }
    });
    MIC.forEach(([x, y]) => F(x, y, "K2", "gear"));
    F(40, 46, "K1", "gear"); F(40, 47, "K1", "gear"); F(39, 47, "K1", "gear");

    // Neon rim light: violet on the left edges, cyan on the right.
    const rim = g.map((row) => row.slice());
    each((x, y) => {
      const m = mat[y][x];
      if (!m || m === "skin" || m === "glow") return;
      if (x + 1 >= CW || !g[y][x + 1]) rim[y][x] = "C";
      else if (x - 1 < 0 || !g[y][x - 1]) rim[y][x] = "V";
    });
    // Outline around the whole figure.
    const out = rim.map((row) => row.slice());
    each((x, y) => {
      if (rim[y][x]) return;
      const near = [[1, 0], [-1, 0], [0, 1], [0, -1]].some(([ax, ay]) => rim[y + ay] && rim[y + ay][x + ax]);
      if (near) out[y][x] = "O";
    });
    return { grid: out, front };
  }

  // ── Backdrop: night sky, two layers of city, a halo behind her head ─
  function buildBackdrop(ctx) {
    for (let y = 0; y < H; y++) {
      const t = y / H;
      const r = Math.round(11 + 18 * t), g = Math.round(12 + 8 * t), b = Math.round(18 + 34 * t);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(0, y, W, 1);
    }
    const rand = rng(7);
    const windows = [];
    for (const [base, color, minH, maxH, wmin, wmax, lit] of [
      [H, "#12131f", 34, 62, 5, 11, 0.10],
      [H, "#0b0c14", 22, 44, 6, 14, 0.16],
    ]) {
      let x = -2;
      while (x < W) {
        const w = Math.floor(wmin + rand() * (wmax - wmin));
        const h = Math.floor(minH + rand() * (maxH - minH));
        ctx.fillStyle = color;
        ctx.fillRect(x, base - h, w, h);
        if (rand() < 0.35) ctx.fillRect(x + Math.floor(w / 2), base - h - 4, 1, 4); // antenna
        for (let wy = base - h + 3; wy < base - 2; wy += 3) {
          for (let wx = x + 1; wx < x + w - 1; wx += 2) {
            if (rand() < lit) windows.push([wx, wy, rand() < 0.6 ? "#f2c46d" : rand() < 0.5 ? "#5fe1ff" : "#9b6bff"]);
          }
        }
        x += w + (rand() < 0.3 ? 1 : 0);
      }
    }
    for (const [wx, wy, c] of windows) { ctx.globalAlpha = 0.55; ctx.fillStyle = c; ctx.fillRect(wx, wy, 1, 1); }
    ctx.globalAlpha = 1;
    // A neon sign on the left.
    ctx.fillStyle = "#ee6fa8";
    ctx.globalAlpha = 0.9;
    ctx.fillRect(2, 50, 5, 1); ctx.fillRect(2, 65, 5, 1); ctx.fillRect(2, 50, 1, 16); ctx.fillRect(6, 50, 1, 16);
    ctx.globalAlpha = 0.6;
    for (let y = 53; y < 64; y += 3) ctx.fillRect(4, y, 1, 2);
    ctx.globalAlpha = 1;
    // Halo ring behind her head.
    ctx.globalAlpha = 0.28;
    ctx.fillStyle = "#9b6bff";
    for (let a = 0; a < 360; a += 1.2) {
      const x = Math.round(OX + 32 + 27 * Math.cos(a * Math.PI / 180) - 0.5);
      const y = Math.round(OY + 28 + 27 * Math.sin(a * Math.PI / 180) - 0.5);
      ctx.fillRect(x, y, 1, 1);
    }
    ctx.globalAlpha = 1;
    return windows;
  }

  // ── Faces: templates drawn on top each frame ───────────────────────
  const EYES = {
    open: ["OOOOOOO", "OaaaaaO", "wWWbbaw", "wWbppbw", "wbbppcw", "wcbccWw", ".gcggc.", "..lll.."],
    up: ["OOOOOOO", "OWWbbaO", "wWbppbw", "wbbppcw", "wcbcccw", ".gggcg.", ".......", "..lll.."],
    down: [".......", ".......", "OOOOOOO", "OaabbaO", "wbbppbw", "wcbppcw", ".gcccg.", "..lll.."],
    wide: ["OOOOOOO", "OaaaaaO", "wWWbbaw", "wWbpbbw", "wbbbbcw", "wcbbcWw", "wgcccgw", ".lllll."],
    closed: [".......", ".......", ".......", ".......", "O.....O", ".OOOOO.", ".......", "......."],
    happy: [".......", ".......", "..OOO..", ".O...O.", "O.....O", ".......", ".......", "......."],
    x: [".......", ".O...O.", "..O.O..", "...O...", "..O.O..", ".O...O.", ".......", "......."],
  };
  const EYE_KEYS = { O: "O", a: "E0", b: "E1", c: "E2", g: "E3", p: "Ep", W: "Ew", w: "Es", l: "S3" };
  const MOUTHS = {
    smirk: ["......", ".....O", ".OOOO.", "......"],
    smile: ["......", "O....O", ".OOOO.", "......"],
    flat: ["......", "......", ".OOOO.", "......"],
    o: ["......", "..OO..", ".OmmO.", "..OO.."],
    open: ["......", ".OOOO.", ".OmtO.", "..OO.."],
    wide: [".OOOO.", "OmmmmO", "OmttmO", ".OOOO."],
    frown: ["......", "..OO..", ".O..O.", "......"],
  };
  const MOUTH_KEYS = { O: "M0", m: "M1", t: "Mt" };

  function glyph(rows) {
    const p = [];
    rows.forEach((row, y) => [...row].forEach((ch, x) => { if (ch === "#") p.push([x, y]); }));
    return p;
  }
  const G = {
    z: glyph(["#####", "...#.", "..#..", ".#...", "#####"]),
    zs: glyph(["###", ".#.", "###"]),
    q: glyph([".###.", "#...#", "...#.", "..#..", "..#..", ".....", "..#.."]),
    bang: glyph(["##", "##", "##", "##", "..", "##"]),
    gearA: glyph([".#.#.", "#####", "##.##", "#####", ".#.#."]),
    gearB: glyph(["#.#.#", ".###.", "##.##", ".###.", "#.#.#"]),
    spark: glyph(["..#..", ".###.", "#####", ".###.", "..#.."]),
    sparkS: glyph([".#.", "###", ".#."]),
    drop: glyph([".#.", ".#.", "###", "###", ".#."]),
  };

  class NeonSprite {
    constructor(canvas) {
      this.canvas = canvas;
      canvas.width = W;
      canvas.height = H;
      this.ctx = canvas.getContext("2d");
      const mk = () => { const c = document.createElement("canvas"); c.width = W; c.height = H; return c; };
      this.backdrop = mk();
      this.windows = buildBackdrop(this.backdrop.getContext("2d"));
      this.frames = [0, 1].map((dy) => {
        const { grid, front } = buildCharacter(dy);
        const c = mk();
        const cx = c.getContext("2d");
        for (let y = 0; y < CH; y++) for (let x = 0; x < CW; x++) {
          if (grid[y][x]) { cx.fillStyle = P[grid[y][x]]; cx.fillRect(OX + x, OY + y, 1, 1); }
        }
        return { canvas: c, front };
      });
      this.state = "idle";
      this.stateSince = performance.now();
      this.flashUntil = 0;
      this.flashFace = null;
      this.mouthUntil = 0;
      this.mouthAlt = false;
      this.nextBlink = performance.now() + 2500;
      this.blinkUntil = 0;
      this.hot = false;
      this._last = 0;
      this._tick = this._tick.bind(this);
      requestAnimationFrame(this._tick);
    }

    setState(state) {
      if (state !== this.state) { this.state = state; this.stateSince = performance.now(); }
    }
    talkPulse() { this.mouthUntil = performance.now() + 110; this.mouthAlt = !this.mouthAlt; }
    flash(face, ms) { this.flashFace = face; this.flashUntil = performance.now() + ms; }
    setHot(hot) { this.hot = !!hot; }

    // The avatar switcher stops a portrait that isn't on screen.
    pause() { this.paused = true; }
    resume() {
      if (!this.paused) return;
      this.paused = false;
      requestAnimationFrame(this._tick);
    }

    _tick(now) {
      if (this.paused) return;
      if (now - this._last >= 66) { this._last = now; this.render(now); }
      requestAnimationFrame(this._tick);
    }

    face(now) {
      const t = now - this.stateSince;
      const flash = now < this.flashUntil ? this.flashFace
        : this.state === "happy" || this.state === "error" ? this.state : null;
      if (flash) {
        if (flash === "happy") return { eyes: "happy", mouth: "smile", blush: true, led: "talking" };
        if (flash === "error") return { eyes: "x", mouth: "frown", overlay: "bang", led: "error" };
      }
      if (now > this.nextBlink) { this.blinkUntil = now + 130; this.nextBlink = now + 2200 + Math.random() * 3800; }
      const blink = now < this.blinkUntil;
      switch (this.state) {
        case "thinking": return { eyes: blink ? "closed" : "up", mouth: "flat", overlay: "dots" };
        case "talking": {
          const open = now < this.mouthUntil;
          return { eyes: blink ? "closed" : "open", mouth: open ? (this.mouthAlt ? "wide" : "open") : "smile" };
        }
        case "tool": return { eyes: "down", mouth: "flat", overlay: "holo" };
        case "approval": return { eyes: blink ? "closed" : "wide", mouth: "o", overlay: "question", blush: true };
        case "reflecting": return { eyes: "closed", mouth: "smile", overlay: "sparkle" };
        case "sleeping": return { eyes: "closed", mouth: "flat", overlay: "z", still: true };
        case "offline": return { eyes: "closed", mouth: "flat", still: true, gray: true };
        default: return { eyes: blink ? "closed" : "open", mouth: t < 1500 ? "smile" : "smirk" };
      }
    }

    render(now) {
      const ctx = this.ctx;
      const face = this.face(now);
      const dy = !face.still && Math.floor(now / 1100) % 2 === 1 ? 1 : 0;
      const frame = this.frames[dy];
      ctx.clearRect(0, 0, W, H);
      ctx.drawImage(this.backdrop, 0, 0);
      // A few windows flicker.
      for (let i = 0; i < this.windows.length; i += 7) {
        const [wx, wy, c] = this.windows[i];
        if (Math.sin(now / 900 + i * 1.7) > 0.6) { ctx.fillStyle = c; ctx.fillRect(wx, wy, 1, 1); }
      }
      ctx.drawImage(frame.canvas, 0, 0);

      const px = (x, y, color) => { ctx.fillStyle = color; ctx.fillRect(OX + x, OY + y, 1, 1); };
      const stamp = (rows, x0, y0, keys, mirrorFlick, skipFront) => {
        rows.forEach((row, ry) => [...row].forEach((ch, rx) => {
          if (ch === ".") return;
          const x = x0 + rx, y = y0 + ry + dy;
          if (skipFront && frame.front[y] && frame.front[y][x]) return;
          px(x, y, P[keys[ch]]);
        }));
      };

      // LEDs: earpieces, choker, mic tip. Colour = state, brightness pulses.
      const ledKey = face.led || (this.state in STATE_LED ? this.state : "idle");
      const speed = { thinking: 260, approval: 220, talking: 140, tool: 340 }[ledKey] || 900;
      const pulse = 0.55 + 0.45 * Math.sin(now / speed);
      ctx.globalAlpha = face.gray ? 0.3 : pulse;
      for (let y = 33; y <= 38; y++) { px(14, y + dy, STATE_LED[ledKey]); px(15, y + dy, STATE_LED[ledKey]); px(48, y + dy, STATE_LED[ledKey]); px(49, y + dy, STATE_LED[ledKey]); }
      px(31, 51 + dy, STATE_LED[ledKey]); px(32, 51 + dy, STATE_LED[ledKey]);
      px(39, 46 + dy, STATE_LED[ledKey]);
      ctx.globalAlpha = 1;

      // Eyes (hair in front stays in front), mouth, blush.
      const eyes = EYES[face.eyes] || EYES.open;
      stamp(eyes, 22, 31, EYE_KEYS, false, true);
      stamp(eyes, 35, 31, EYE_KEYS, false, true);
      if (face.eyes === "open" || face.eyes === "wide" || face.eyes === "up") { px(21, 32 + dy, P.O); px(42, 32 + dy, P.O); }
      stamp(MOUTHS[face.mouth] || MOUTHS.flat, 29, 41, MOUTH_KEYS, false, false);
      if (face.blush) {
        ctx.globalAlpha = 0.75;
        for (let y = 41; y <= 42; y++) for (let x = 0; x < 5; x++) if ((x + y) % 2 === 0) { px(22 + x, y + dy, P.B); px(37 + x, y + dy, P.B); }
        ctx.globalAlpha = 1;
      }

      this.overlay(face.overlay, now, dy);
      if (this.hot && !face.gray) {
        ctx.fillStyle = "#7fc8f8";
        for (const [x, y] of G.drop) ctx.fillRect(OX + 44 + x, OY + 21 + y + dy, 1, 1);
      }
      this.canvas.style.filter = face.gray ? "grayscale(1) brightness(0.6)" : "";
    }

    overlay(kind, now, dy) {
      const ctx = this.ctx;
      const at = (pts, x0, y0, color, alpha = 1) => {
        ctx.globalAlpha = alpha;
        ctx.fillStyle = color;
        for (const [x, y] of pts) ctx.fillRect(x0 + x, y0 + y, 1, 1);
        ctx.globalAlpha = 1;
      };
      const f = Math.floor(now / 380);
      switch (kind) {
        case "dots": { // thought dots rising beside her head
          for (let i = 0; i < 3; i++) {
            if ((f % 4) > i) at([[0, 0], [1, 0], [0, 1], [1, 1]], 61 + i * 4, 18 - i * 3, "#5fe1ff", 0.9);
          }
          break;
        }
        case "z": {
          const k = f % 6;
          at(G.zs, 62, 20 - k, "#8a63f0", 1 - k / 7);
          at(G.z, 66, 12 - (k % 3), "#c4acff", 0.9);
          break;
        }
        case "question": at(G.q, 64, 10 + (f % 2), "#f2c46d"); break;
        case "bang": at(G.bang, 66, 10, "#ff6b7a"); break;
        case "sparkle": {
          const spots = [[62, 14], [18, 22], [68, 30], [10, 14], [56, 6]];
          const [x, y] = spots[f % spots.length];
          at(G.spark, x, y, "#ee6fa8", 0.9);
          const [x2, y2] = spots[(f + 2) % spots.length];
          at(G.sparkS, x2 + 1, y2 + 1, "#c4acff", 0.8);
          break;
        }
        case "holo": { // a holographic panel she's reading
          const x0 = 3, y0 = 68, w = 22, h = 15;
          ctx.globalAlpha = 0.18; ctx.fillStyle = "#5fe1ff"; ctx.fillRect(x0, y0, w, h);
          ctx.globalAlpha = 0.85; ctx.fillStyle = "#5fe1ff";
          ctx.fillRect(x0, y0, w, 1); ctx.fillRect(x0, y0 + h - 1, w, 1);
          ctx.fillRect(x0, y0, 1, h); ctx.fillRect(x0 + w - 1, y0, 1, h);
          ctx.globalAlpha = 0.7;
          for (let i = 0; i < 4; i++) {
            const len = 4 + ((f + i * 3) * 7) % 14;
            ctx.fillRect(x0 + 3, y0 + 3 + i * 3, Math.min(len, w - 6), 1);
          }
          ctx.globalAlpha = 1;
          at(f % 2 ? G.gearA : G.gearB, 63, 12, "#5ad69a");
          break;
        }
      }
    }
  }

  NeonSprite.WIDTH = W;
  NeonSprite.HEIGHT = H;
  window.NeonSprite = NeonSprite;
})();
