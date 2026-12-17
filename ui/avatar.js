// Nora's portrait, with a choice of avatar. The page talks to this; it passes each call to the
// avatar on screen and pauses the others, so a hidden avatar costs nothing.
//
//   const avatar = new NoraAvatar(canvas, "after-hours");
//   avatar.use("neon");            // swaps the canvas in place and carries the state over
//   avatar.setState("thinking");   // plus talkPulse, flash, setHot, typing, lookAt
//
// After Hours and Desk are the two modes of NoraSprite (sprite.js, after-hours.js); Neon is
// NeonSprite (sprite-neon.js). Each one draws on its own canvas, because a canvas that has
// had a WebGL context can't get a 2D one.
(function () {
  "use strict";

  const AVATARS = [
    { id: "after-hours", name: "After Hours", about: "painted portrait, animated in WebGL" },
    { id: "desk", name: "Desk", about: "pixel art at her desk" },
    { id: "neon", name: "Neon", about: "small pixel sprite drawn in code" },
  ];
  const known = (id) => AVATARS.some((a) => a.id === id);

  class NoraAvatar {
    constructor(canvas, id) {
      if (!known(id)) id = AVATARS[0].id;
      this.state = "idle";
      this.hot = false;
      this.onResize = null;
      // Only start loading the WebGL portrait if it's the one asked for.
      this.main = new window.NoraSprite(canvas, id !== "after-hours");
      this.main.onResize = () => { if (this.active === this.main) this.onResize?.(); };
      this.active = this.main;
      this.use(id);
    }

    static get list() { return AVATARS; }

    get id() { return this.current; }
    get name() { return AVATARS.find((a) => a.id === this.current).name; }
    get canvas() { return this.active.canvas; }
    // Pixel art (Desk and Neon) only looks right at whole-number zoom. Only the WebGL portrait is
    // smooth, and it carries the "after-hours" class, so this also covers the pixel fallback.
    get integerScale() { return !this.canvas.classList.contains("after-hours"); }

    use(id) {
      if (!known(id)) id = AVATARS[0].id;
      this.current = id;
      const shown = this.canvas;
      let next;
      if (id === "neon") {
        if (!this.neon) {
          const canvas = document.createElement("canvas");
          canvas.id = shown.id;
          canvas.setAttribute("aria-label", shown.getAttribute("aria-label") || "Nora");
          this.neon = new window.NeonSprite(canvas);
        }
        next = this.neon;
      } else {
        // NoraSprite swaps its own canvas when it's on screen; off screen it only remembers which.
        this.main.usePixel(id === "desk");
        next = this.main;
      }
      if (next !== this.active) {
        this.active.pause();
        this.active = next;
        next.resume();
      }
      next.setState(this.state);
      next.setHot(this.hot);
      if (shown.isConnected && this.canvas !== shown) shown.replaceWith(this.canvas);
      this.onResize?.();
    }

    next() {
      const i = AVATARS.findIndex((a) => a.id === this.current);
      this.use(AVATARS[(i + 1) % AVATARS.length].id);
      return this.current;
    }

    setState(state) { this.state = state; this.active.setState(state); }
    setHot(hot) { this.hot = !!hot; this.active.setHot(this.hot); }
    talkPulse() { this.active.talkPulse(); }
    flash(face, ms) { this.active.flash(face, ms); }
    typing(active) { this.active.typing?.(active); }
    lookAt(y) { this.active.lookAt?.(y); }
  }

  window.NoraAvatar = NoraAvatar;
})();
