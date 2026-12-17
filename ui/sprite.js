// Night Relay portrait. nora.png contains three head layers above the eye,
// mouth, hair, room and jacket sprites. All coordinates are native pixels.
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

  // Each gesture has a short rise and fall. Let the eyes lead a change of
  // direction, then let the tips of the hair catch up with the head.
  function gesture(t, start, end, ramp = 300) {
    return Math.max(0, Math.min(1, (t - start) / ramp, (end - t) / ramp));
  }

  const breathMs = {
    idle: 4600, thinking: 4100, talking: 3500, tool: 3900, approval: 4300,
    happy: 3500, reflecting: 5400, error: 4000, sleeping: 6200, offline: 7600,
  };

  // lift and turn are offsets in native pixels. Keep them separate from
  // breathing so a short nod doesn't move the shoulders or the background.
  function expression(state, t, phrase) {
    let gaze, mouth, lift = 0, turn = 0;
    switch (state) {
      case "idle": {
        const beat = t % 15700;
        if ((beat > 1150 && beat < 2450) || (beat > 9600 && beat < 11200)) gaze = "reading";
        if ((beat > 3900 && beat < 6550) || (beat > 12700 && beat < 13900)) gaze = "looking";
        if (beat > 4350 && beat < 6100) mouth = "smile";
        break;
      }
      case "thinking": {
        const beat = t % 8900;
        if ((beat > 850 && beat < 1780) || (beat > 6830 && beat < 7460)) gaze = "scan";
        if (beat > 3100 && beat < 4720) gaze = "up";
        if (beat > 3510 && beat < 5040) mouth = "thoughtful";
        turn = gesture(beat, 930, 1950) - gesture(beat, 3260, 4920);
        lift = 3 * gesture(beat, 3160, 5050, 420) + gesture(beat, 6900, 7700);
        break;
      }
      case "talking": {
        const beat = t % 6900;
        if ((beat > 1240 && beat < 2050) || (beat > 4950 && beat < 5530)) gaze = "aside";
        turn = gesture(beat, 1330, 2200) + gesture(beat, 5010, 5690);
        // One emphasis per phrase, even if many tokens arrive at once.
        const accent = phrase % 2100;
        lift = 2 * gesture(accent, 0, 630, 220) + gesture(accent, 920, 1460, 210);
        mouth = "speech";
        break;
      }
      case "tool": {
        const beat = t % 3700;
        if ((beat > 490 && beat < 1230) || (beat > 2190 && beat < 2630)) gaze = "scan";
        turn = gesture(beat, 560, 1460) + gesture(beat, 2250, 2860);
        lift = 1.5 * gesture(beat, 1390, 2040);
        break;
      }
      case "approval": {
        const beat = t % 6200;
        gaze = beat < 1600 ? "question" : beat > 4380 && beat < 5300 ? "reading" : "direct";
        lift = 2 * gesture(beat, 0, 1700);
        turn = gesture(beat, 4450, 5500);
        break;
      }
      case "happy": {
        const beat = t % 5100;
        const grin = beat > 240 && beat < 890;
        if (grin) gaze = "grin";
        mouth = grin ? "grin" : "open";
        lift = 2 * gesture(beat, 0, 590, 200) + gesture(beat, 630, 1060, 200);
        break;
      }
      case "error":
        if (t < 420 || t % 4800 > 3850) gaze = "up";
        lift = 2 * gesture(t, 0, 570, 140);
        turn = gesture(t, 460, 970, 180) - gesture(t, 980, 1560, 180);
        break;
      case "reflecting":
        gaze = "closed";
        mouth = "smile";
        lift = 2 * gesture(t % 7200, 900, 3900, 1100);
        break;
      case "sleeping":
        gaze = "rest";
        mouth = "rest";
        break;
      case "offline":
        gaze = "closed";
        break;
    }
    return { gaze, mouth, lift, turn };
  }

  function drawPose(ctx, pose, state, t, face, still) {
    const phase = t * 2 * Math.PI / breathMs[state];
    const lift = lag => (1 - Math.cos(phase - lag)) / 2;
    const depth = state === "offline" ? 0.45 : 1;
    const shoulder = Math.round(3 * depth * lift(0));
    const head = Math.round(1.8 * depth * lift(0.34) + face.lift);
    const hair = Math.round(2 * depth * lift(0.78) + face.lift * 0.5);
    const turn = Math.round(face.turn);
    const sway = still ? 0 : Math.round(depth * (Math.sin(phase - 0.9) + 0.5 * Math.sin(phase * 1.7)));
    const layer = 272;
    ctx.drawImage(atlas, 0, layer, W, H, 0, 0, W, H);
    ctx.drawImage(atlas, 2 * W, layer + 140, W, H - 140, 0, 140 - shoulder, W, H - 140);
    if (shoulder) {
      ctx.drawImage(atlas, 2 * W, layer + H - 2, W, 1, 0, H - shoulder, W, shoulder);
    }
    ctx.drawImage(atlas, 530, 224, 38, 74, 140 + sway, 128 - hair, 38, 74);
    ctx.drawImage(atlas, pose * W, 0, W, H, turn, -head, W, H);
    ctx.drawImage(atlas, 569, 224, 49, 65, 34 + sway, 126 - hair, 49, 65);
    // Keep every eye, mouth and earpiece cel registered with the moving head.
    ctx.translate(turn, -head);
  }

  const brows = { question: 216, up: 296, aside: 376, rest: 456, grin: 536 };
  const eyes = { scan: [240, 224], direct: [240, 248], reading: [448, 224], looking: [448, 248] };
  const lips = {
    smile: [320, 248], open: [352, 224], grin: [416, 248],
    thoughtful: [216, 340], rest: [248, 340],
  };
  // Closed, slightly open, round, wide, narrow and mid-vowel.
  const shapes = [[320, 224], [352, 224], [384, 224], [416, 224], [352, 248], [384, 248]];
  const syllables = [1, 5, 3, 5, 0, 4, 2, 4, 1, 5, 0, 1, 3, 5, 1, 4, 0, 5, 1, 2, 4];

  function drawFace(ctx, pose, face, blink, speaking, phrase, still) {
    const y = pose === 1 ? 82 : 72;
    const gaze = face.gaze;
    if (gaze === "closed") {
      ctx.drawImage(atlas, pose * 80, 248, 80, 24, 80, y, 80, 24);
    } else if (gaze === "rest" || gaze === "grin" || (gaze in brows && blink < 0)) {
      ctx.drawImage(atlas, brows[gaze], 300, 80, 40, 80, y - 14, 80, 40);
    } else if (blink >= 0) {
      ctx.drawImage(atlas, pose * 80, blink < 50 || blink >= 150 ? 224 : 248, 80, 24, 80, y, 80, 24);
    } else if (gaze in eyes) {
      ctx.drawImage(atlas, ...eyes[gaze], 80, 24, 80, y, 80, 24);
    }

    let mouth = lips[face.mouth];
    if (face.mouth === "speech") {
      const index = Math.floor(phrase / 100) % syllables.length;
      mouth = still ? lips.open : shapes[speaking ? syllables[index] : 0];
    }
    if (mouth) {
      const [x, y] = pose === 1 ? [114, 128] : [118, 118];
      ctx.drawImage(atlas, ...mouth, 32, 24, x, y, 32, 24);
    }
  }

  class NoraSprite {
    constructor(canvas, pixel = false) {
      this.pixel = this.canvas = canvas;
      this.born = performance.now();
      this.typingUntil = this.readUntil = 0;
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
      this.usePixel(pixel);
      if (atlas.complete && atlas.naturalWidth) this.tick();
      else atlas.addEventListener("load", this.tick, { once: true });
    }

    // Use separate canvases because a WebGL canvas cannot switch to a 2D context.
    usePixel(pixel) {
      this.preferPixel = pixel;
      if (!pixel && !this.photo && window.createAfterHours) {
        this.photo = this.pixel.cloneNode(false);
        this.photo.classList.add("after-hours");
        this.photo.width = 720;
        this.photo.height = 900;
        const fallback = error => {
          console.warn("After Hours unavailable, using pixel art", error);
          this.drawPhoto = null;
          this.usePixel(true);
        };
        window.createAfterHours(this.photo, fallback).then(draw => {
          this.drawPhoto = draw;
          this.usePixel(this.preferPixel);
        }).catch(fallback);
      }
      const next = !pixel && this.drawPhoto ? this.photo : this.pixel;
      if (next === this.canvas) return;
      this.canvas.replaceWith(next);
      this.canvas = next;
      this.onResize?.();
      this.tick();
    }

    // The avatar switcher stops a portrait that isn't on screen.
    pause() {
      this.paused = true;
      clearTimeout(this.timer);
    }

    resume() {
      this.paused = false;
      this.tick();
    }

    typing(active) {
      this.typingUntil = active ? performance.now() + 1600 : 0;
    }

    lookAt(vertical) {
      this.messageY = Math.max(-1, Math.min(1, vertical));
      this.readUntil = performance.now() + 825;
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
      const now = performance.now();
      if (now >= this.mouthUntil) this.phraseSince = now;
      this.mouthUntil = now + 175;
    }

    flash(face, ms) {
      this.flashFace = face;
      this.flashSince = performance.now();
      this.flashUntil = this.flashSince + ms;
      this.tick();
    }

    setHot(hot) {
      if (this.hot === hot) return;
      this.hot = hot;
      this.tick();
    }

    tick() {
      clearTimeout(this.timer);
      if (this.paused || document.hidden || (this.canvas === this.pixel && !atlas.naturalWidth)) return;
      const now = performance.now();
      const flashing = now < this.flashUntil && this.state !== "offline";
      const state = flashing ? this.flashFace : this.state;
      const still = reduced.matches;
      if (this.canvas === this.photo) {
        if (now >= this.blink + 250) this.blink = now + 2400 + Math.random() * 3400;
        this.drawPhoto(this, state, now, still);
      } else {
        this.render(state, now, still);
      }
      this.canvas.style.filter = state === "offline" ? "grayscale(1) brightness(0.62)"
        : state === "sleeping" ? "brightness(0.72)" : "";
      if (!still) this.timer = setTimeout(this.tick, state === "offline" || state === "sleeping" ? 100 : this.canvas === this.photo ? 33 : 50);
      else if (flashing) this.timer = setTimeout(this.tick, this.flashUntil - now + 1);
    }

    render(state, now, still) {
      const ctx = this.ctx;
      const start = now < this.flashUntil ? this.flashSince : this.since;
      const t = still ? 0 : now - start;
      const down = ["thinking", "tool", "error", "sleeping"].includes(state);
      const smile = ["talking", "happy", "reflecting"].includes(state);
      const pose = down ? 1 : smile ? 2 : 0;
      const speaking = state === "talking" && !still && now < this.mouthUntil;
      const phrase = speaking ? now - this.phraseSince : 0;
      const face = expression(state, t, phrase);
      if (now >= this.blink + 200) this.blink = now + 2400 + Math.random() * 3400;
      const blink = still ? -1 : now - this.blink;

      ctx.save();
      drawPose(ctx, pose, state, t, face, still);
      drawFace(ctx, pose, face, blink, speaking, phrase, still);
      headset(ctx, state, t, speaking);
      if (this.hot && state !== "offline") icon(ctx, "heat", 87, 99, "#7fc8f8");
      ctx.restore();
    }
  }

  NoraSprite.WIDTH = W;
  NoraSprite.HEIGHT = H;
  window.NoraSprite = NoraSprite;
})();
