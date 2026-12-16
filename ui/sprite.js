// Night Relay portrait. nora.png holds three 216×224 poses, then two rows
// of 80×24 eye cels and mouth cels. Below those are the idle layers. All coordinates are native pixels.
(function () {
  "use strict";

  const W = 216, H = 224;
  const atlas = new Image();
  atlas.src = new URL("nora.png", document.currentScript.src).href;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const LED = {
    idle: "#9b6bff", thinking: "#a99bf5", talking: "#ceafff", tool: "#5ad69a",
    approval: "#f2c46d", reflecting: "#a99bf5", happy: "#ceafff", error: "#ff6b7a",
  };
  const glyphs = {
    approval: ["01110", "10001", "00001", "00110", "00100", "00000", "00100"],
    error: ["010", "010", "010", "010", "000", "010"],
    reflecting: ["00100", "00100", "11111", "00100", "00100"],
    heat: ["00100", "00100", "01110", "01110", "11111", "11111", "01110"],
  };

  function icon(ctx, name, x, y, color) {
    ctx.fillStyle = color;
    glyphs[name].forEach((row, j) => {
      for (let i = 0; i < row.length; i++) if (row[i] === "1") ctx.fillRect(x + i, y + j, 1, 1);
    });
  }

  function headset(ctx, state, t, speaking) {
    const color = LED[state];
    if (!color) return;
    const active = state !== "idle";
    const pulse = (1 + Math.cos(t * 2 * Math.PI / 2800)) / 2;
    ctx.save();
    ctx.beginPath();
    ctx.fillStyle = color;
    ctx.globalAlpha = active ? 0.72 + 0.28 * pulse : 0.14 + 0.16 * pulse;
    ctx.shadowColor = color;
    ctx.shadowBlur = active ? 5 : 0;
    // Broken LED ring, centred at the ear in all three poses.
    for (let y = -9; y <= 9; y++) {
      for (let x = -8; x <= 8; x++) {
        const r = x * x + y * y * 0.75;
        if (r >= 38 && r <= 62 && !(x > 0 && Math.abs(y) < 4)) {
          ctx.rect(56 + x, 103 + y, 1, 1);
        }
      }
    }
    ctx.fill();
    ctx.restore();

    ctx.fillStyle = color;
    if (state === "talking" || state === "tool") {
      const step = Math.floor(t / (speaking ? 105 : 240));
      for (let i = 0; i < 3; i++) {
        const h = state === "tool" ? (step % 3 === i ? 4 : 1)
          : speaking ? [3, 5, 7, 3, 6, 2, 4][(step + 2 * i) % 7] : 2;
        ctx.fillRect(53 + i * 3, 107 - h, 2, h);
      }
    } else if (state === "thinking") {
      for (let i = 0; i <= Math.floor(t / 360) % 3; i++) ctx.fillRect(53 + i * 3, 103, 2, 2);
    } else if (glyphs[state]) {
      icon(ctx, state, state === "error" ? 55 : 54, 100, color);
    }
  }

  // The room stays put. Shoulders lead each breath, followed by the head and
  // the two loose locks. Whole-pixel offsets keep the sprite edges crisp.
  function idlePose(ctx, t) {
    const phase = t * 2 * Math.PI / 4600;
    const lift = lag => (1 - Math.cos(phase - lag)) / 2;
    const shoulder = Math.round(3 * lift(0));
    const head = Math.round(1.8 * lift(0.34));
    const hair = Math.round(2 * lift(0.78));
    const sway = Math.round(Math.sin(phase - 0.9) + 0.5 * Math.sin(phase * 1.7));
    const layer = 272;
    ctx.drawImage(atlas, 0, layer, W, H, 0, 0, W, H);
    // The upper part of the jacket tile holds the two curls.
    ctx.drawImage(atlas, 2 * W, layer + 140, W, H - 140, 0, 140 - shoulder, W, H - 140);
    if (shoulder) {
      ctx.drawImage(atlas, 2 * W, layer + H - 2, W, 1, 0, H - shoulder, W, shoulder);
    }
    ctx.drawImage(atlas, 530, 224, 38, 74, 140 + sway, 128 - hair, 38, 74);
    ctx.drawImage(atlas, W, layer, W, H, 0, -head, W, H);
    ctx.drawImage(atlas, 569, 224, 49, 65, 34 + sway, 126 - hair, 49, 65);
    ctx.translate(0, -head);
  }

  class NoraSprite {
    constructor(canvas) {
      this.canvas = canvas;
      canvas.width = W;
      canvas.height = H;
      this.ctx = canvas.getContext("2d", { alpha: false });
      this.ctx.imageSmoothingEnabled = false;
      this.state = "idle";
      this.since = performance.now();
      this.blink = this.since + 2400;
      this.mouthUntil = this.flashUntil = 0;
      this.hot = false;
      this.tick = this.tick.bind(this);
      document.addEventListener("visibilitychange", this.tick);
      reduced.addEventListener("change", this.tick);
      if (atlas.complete && atlas.naturalWidth) this.tick();
      else atlas.addEventListener("load", this.tick, { once: true });
    }

    setState(state) {
      if (this.state === state) return;
      this.state = state;
      this.since = performance.now();
      this.mouthUntil = 0;
      // The server returns to idle immediately after a reply. Keep the smile.
      if (state !== "idle") this.flashUntil = 0;
      this.tick();
    }

    talkPulse() {
      // A token burst extends a syllable. Never flap once per token.
      this.mouthUntil = performance.now() + 175;
    }

    flash(face, ms) {
      this.flashFace = face;
      this.flashUntil = performance.now() + ms;
      this.tick();
    }

    setHot(hot) {
      if (this.hot === hot) return;
      this.hot = hot;
      this.tick();
    }

    tick() {
      clearTimeout(this.timer);
      if (document.hidden || !atlas.naturalWidth) return;
      const now = performance.now();
      const flashing = now < this.flashUntil && this.state !== "offline";
      const state = flashing ? this.flashFace : this.state;
      const still = reduced.matches || state === "sleeping" || state === "offline";
      this.render(state, now, still);
      if (!still) this.timer = setTimeout(this.tick, 50);
      else if (flashing) this.timer = setTimeout(this.tick, this.flashUntil - now + 1);
    }

    render(state, now, still) {
      const ctx = this.ctx;
      const t = still ? 0 : now - this.since;
      const down = ["thinking", "tool", "error", "sleeping"].includes(state);
      const smile = ["talking", "happy", "reflecting"].includes(state);
      const pose = down ? 1 : smile ? 2 : 0;
      ctx.save();
      const idle = state === "idle" && !still;
      if (idle) idlePose(ctx, t);
      else ctx.drawImage(atlas, pose * W, 0, W, H, 0, 0, W, H);

      // Look down at the chat, then back at the reader. The smile trails
      // the gaze on the longer of the two glances.
      const beat = t % 15700;
      const reading = idle && ((beat > 1150 && beat < 2450) || (beat > 9600 && beat < 11200));
      const looking = idle && ((beat > 3900 && beat < 6550) || (beat > 12700 && beat < 13900));

      const eyes = (x, y) => ctx.drawImage(atlas, x, y, 80, 24, 80, down ? 82 : 72, 80, 24);
      if (now >= this.blink + 200) this.blink = now + 2400 + Math.random() * 3400;
      const blink = still ? -1 : now - this.blink;
      if (["offline", "sleeping", "reflecting"].includes(state)) {
        eyes(pose * 80, H + 24);
      } else if (blink >= 0) {
        eyes(pose * 80, H + (blink < 50 || blink >= 150 ? 0 : 24));
      } else if (reading) {
        eyes(448, H);
      } else if (looking) {
        eyes(448, H + 24);
      } else if (state === "approval") {
        eyes(240, H + 24);
      } else if (down && !still && t % 5100 > 3980) {
        eyes(240, H);
      }

      const speaking = state === "talking" && !still && now < this.mouthUntil;
      if (idle && beat > 4350 && beat < 6100) {
        ctx.drawImage(atlas, 320, H + 24, 32, 24, 118, 118, 32, 24);
      } else if (smile) {
        const mouth = speaking ? [1, 3, 1, 0, 2, 1, 3, 1, 2, 0, 1][Math.floor(t / 105) % 11]
          : state === "happy" || (still && state === "talking") ? 1 : 0;
        ctx.drawImage(atlas, 320 + mouth * 32, H, 32, 24, 118, 118, 32, 24);
      }
      headset(ctx, state, t, speaking);
      if (this.hot && state !== "offline") icon(ctx, "heat", 87, 99, "#7fc8f8");
      ctx.restore();
      this.canvas.style.filter = state === "offline" ? "grayscale(1) brightness(0.62)"
        : state === "sleeping" ? "brightness(0.72)" : "";
    }
  }

  NoraSprite.WIDTH = W;
  NoraSprite.HEIGHT = H;
  window.NoraSprite = NoraSprite;
})();
