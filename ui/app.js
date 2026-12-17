// Nora chat window: one WebSocket to Nora's server for messages and live events.
// Runs in the desktop apps (app/ is Tauri, app-dotnet/ is .NET), or in a browser when Nora serves
// this page herself.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const tauri = window.__TAURI__;
  const inTauri = !!tauri || location.protocol === "tauri:" || location.hostname === "tauri.localhost";
  const host = window.noraHost || null; // set by the .NET app before the page loads
  const servedByNora = !inTauri && !host && /^https?:$/.test(location.protocol);

  // ── Settings (kept in this window's local storage) ───────────────
  const SETTINGS_KEY = "nora.settings";
  let settings = {};
  try { settings = JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}; } catch (_) { settings = {}; }
  const saveSettings = () => localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));

  // A link like http://host:8790/#token=… saves the token, then drops it from the address bar.
  const hashParams = new URLSearchParams(location.hash.slice(1));
  if (hashParams.get("token")) {
    settings.token = hashParams.get("token");
    saveSettings();
    history.replaceState(null, "", location.pathname + location.search);
  }
  const serverUrl = () => (settings.url || (servedByNora ? location.origin : "")).trim().replace(/\/+$/, "");

  // ── State ─────────────────────────────────────────────────────────
  // The portrait, in whichever avatar was picked last. (settings.pixel is from the earlier
  // on/off switch for the desk pixel art.)
  const sprite = new window.NoraAvatar($("sprite"), settings.avatar || (settings.pixel ? "desk" : "after-hours"));
  const root = document.documentElement;
  const log = $("log");
  const input = $("input");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  // The avatar and the page's accent colour (--signal in style.css) follow the same state.
  function look(state) {
    sprite.setState(state);
    root.dataset.state = state;
  }
  let flashTimer = null;
  function flashLook(face, ms) {
    sprite.flash(face, ms);
    root.dataset.flash = face;
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => { delete root.dataset.flash; }, ms);
  }
  let ws = null;
  let connected = false;
  let everConnected = false;
  let retryMs = 1000;
  let retryTimer = null;
  let status = {};
  let lastState = { state: "idle", source: "", detail: "" };
  let waitTimer = null;
  let unseen = 0;
  const approvals = new Map();
  let lastAnswered = "";   // description of the last approval card, so its "denied" tool card isn't shown twice
  let typingEl = null;      // the "Nora is thinking" dots at the end of the log
  let lastDay = "";         // day of the last message, for the date dividers
  let turn = newTurn();

  function newTurn() { return { bubble: null, lastReply: null, memories: [], gotToken: false, raw: "", paint: 0 }; }

  // ── Connection ────────────────────────────────────────────────────
  function connect() {
    clearTimeout(retryTimer);
    const base = serverUrl();
    if (!base || !settings.token) {
      setOffline("not connected");
      showBanner("Add Nora's address and token in settings (⚙) to connect.");
      openSettings();
      return;
    }
    const url = base.replace(/^http/i, "ws") + "/api/ws?token=" + encodeURIComponent(settings.token);
    let socket;
    try {
      socket = new WebSocket(url);
    } catch (e) {
      showBanner("That server address doesn't look right: " + base);
      setOffline("not connected");
      return;
    }
    ws = socket;
    setConn(false, "connecting");
    socket.onopen = () => { retryMs = 1000; hideBanner(); };
    socket.onmessage = (m) => {
      let event;
      try { event = JSON.parse(m.data); } catch (_) { return; }
      handle(event);
    };
    socket.onclose = () => {
      if (ws !== socket) return;
      connected = false;
      updateComposer();
      setConn(false, everConnected ? "reconnecting" : "offline");
      setOffline("can't reach Nora");
      showBanner(everConnected
        ? "Lost the connection to Nora. Reconnecting…"
        : "Can't connect to Nora at " + base + ". Check the address and token, and that Nora is running. Retrying…");
      retryTimer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 30000);
    };
  }

  function reconnect() {
    if (ws) { const old = ws; ws = null; old.close(); }
    everConnected = false;
    connect();
  }

  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(obj)); return true; }
    return false;
  }

  // ── Events from Nora ──────────────────────────────────────────────
  function handle(ev) {
    const mine = ev.source === "app";
    switch (ev.type) {
      case "hello":
        connected = true;
        everConnected = true;
        updateComposer();
        setConn(true, "connected · " + serverUrl().replace(/^https?:\/\//, ""));
        log.replaceChildren();
        typingEl = null;
        lastDay = "";
        for (const t of ev.history || []) addMsg(t.role === "user" ? "user" : "nora", t.content, "history", t.timestamp);
        approvals.clear();
        for (const a of ev.pending_approvals || []) addApproval(a);
        turn = newTurn();
        applyStatus(ev.status || {});
        onState({ state: "idle", source: "", detail: "" });
        scrollToEnd(true);
        updateJump();
        jump.classList.remove("new");
        break;
      case "status": applyStatus(ev); break;
      case "state": onState(ev); break;
      case "queued": if (mine) { addMsg("user", ev.text); scrollToEnd(true); } break;
      case "memories": if (mine) turn.memories = ev.items || []; break;
      case "token":
        sprite.talkPulse();
        if (mine) appendToken(ev.text);
        break;
      case "reply": if (mine) finishReply(ev.text); break;
      case "tool":
        if (mine && !(ev.denied && ev.description === lastAnswered)) addTool(ev);
        break;
      case "done": if (mine) finishTurn(ev); break;
      case "approval_request": addApproval(ev); attention(); break;
      case "approval_resolved": resolveApproval(ev); break;
      case "notice":
        addNote((ev.source === "discord" ? "Discord · " : "") + ev.text, ev.severity >= 2 ? "attention" : "");
        if (ev.severity >= 2) attention();
        break;
      case "error":
        flashLook("error", 4000);
        if (mine) {
          showTyping(false);
          addNote("Something went wrong: " + ev.message, "error");
        }
        break;
    }
  }

  function onState(ev) {
    lastState = ev;
    clearTimeout(waitTimer);
    const portrait = document.querySelector(".portrait");
    portrait.classList.toggle("alive", ["thinking", "talking", "tool", "reflecting"].includes(ev.state));
    portrait.classList.toggle("attention", ev.state === "approval");
    const where = describeSource(ev.source);
    // Dots in the log only while she's working on something you sent from here.
    showTyping(ev.state === "thinking" && ev.source === "app");
    switch (ev.state) {
      case "thinking":
        look("thinking");
        setActivity(where ? "thinking (" + where + ")…" : "thinking…");
        // Most of a long wait is the shared 9B finishing someone else's request.
        waitTimer = setTimeout(() => {
          if (lastState === ev) setActivity("waiting for the brain; it's busy with the game bots…");
        }, 3000);
        break;
      case "talking":
        look("talking");
        setActivity(where ? "talking " + where : "talking…");
        break;
      case "tool":
        look("tool");
        setActivity("running: " + (ev.detail || "a tool"));
        break;
      case "approval":
        look("approval");
        setActivity("needs your OK");
        break;
      case "reflecting":
        look("reflecting");
        setActivity(ev.detail || "reflecting…");
        break;
      default:
        setRestingState();
    }
  }

  function setRestingState() {
    if (!connected) return;
    if (status.cooling) {
      look("sleeping");
      setActivity("brain is cooling off" + (status.gpu ? " (GPU " + status.gpu.temp + "°C)" : ""));
    } else if (status.brain && status.brain !== "up") {
      look("sleeping");
      setActivity(status.brain === "loading" ? "brain is waking up…" : "brain is offline");
    } else {
      look("idle");
      setActivity("here");
    }
  }

  function setOffline(text) {
    look("offline");
    setActivity(text);
    document.querySelector(".portrait").classList.remove("alive", "attention");
    for (const id of ["chip-brain", "chip-gpu", "chip-memory"]) $(id).className = "chip";
  }

  function describeSource(source) {
    if (!source || source === "app" || source === "background") return "";
    if (source === "cli") return "in the terminal";
    if (source === "goal") return "on a goal";
    const [platform, channel] = source.split(":");
    const name = platform.charAt(0).toUpperCase() + platform.slice(1);
    return "on " + name + (channel ? " #" + channel : "");
  }

  function applyStatus(s) {
    status = s || {};
    const brain = $("chip-brain");
    if (status.cooling) { brain.textContent = "brain cooling"; brain.className = "chip warn"; }
    else if (status.brain === "up") { brain.textContent = "brain up"; brain.className = "chip good"; }
    else if (status.brain === "loading") { brain.textContent = "brain loading"; brain.className = "chip warn"; }
    else { brain.textContent = "brain down"; brain.className = "chip bad"; }
    if (status.model) brain.title = status.model;

    const gpu = $("chip-gpu");
    if (status.gpu) {
      const t = status.gpu.temp;
      gpu.textContent = "gpu " + t + "°C · " + status.gpu.util + "%";
      gpu.className = "chip " + (t >= 85 ? "bad" : t >= 80 ? "warn" : "good");
      sprite.setHot(t >= 80);
    } else {
      gpu.textContent = "gpu ?";
      gpu.className = "chip";
      sprite.setHot(false);
    }

    const mem = $("chip-memory");
    mem.textContent = status.memories == null ? "memories ?" : status.memories + (status.memories === 1 ? " memory" : " memories");
    mem.title = status.memory_mode ? "Long-term memories (" + status.memory_mode + " search)" : "Long-term memories";
    if (lastState.state === "idle") setRestingState();
  }

  // ── Conversation rendering ───────────────────────────────────────
  function nearBottom() { return log.scrollHeight - log.scrollTop - log.clientHeight < 80; }
  function scrollToEnd(force) { if (force || nearBottom()) log.scrollTop = log.scrollHeight; }

  // New things go above the typing dots, so the dots stay last.
  function add(el) {
    const stick = nearBottom();
    if (typingEl && typingEl.parentNode === log) log.insertBefore(el, typingEl);
    else log.append(el);
    if (stick) log.scrollTop = log.scrollHeight;
    else $("jump").classList.add("new");
    return el;
  }

  function showTyping(on) {
    if (on && !typingEl) {
      typingEl = document.createElement("div");
      typingEl.className = "typing";
      typingEl.setAttribute("aria-label", "Nora is thinking");
      typingEl.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
      const stick = nearBottom();
      log.append(typingEl);
      if (stick) log.scrollTop = log.scrollHeight;
    } else if (!on && typingEl) {
      typingEl.remove();
      typingEl = null;
    }
  }

  // Back to the latest message, when you've scrolled up to read.
  const jump = $("jump");
  function updateJump() {
    const away = !nearBottom();
    jump.hidden = !away;
    if (!away) jump.classList.remove("new");
  }
  log.addEventListener("scroll", updateJump, { passive: true });
  jump.onclick = () => log.scrollTo({ top: log.scrollHeight, behavior: reducedMotion.matches ? "auto" : "smooth" });

  function dayLabel(d) {
    const today = new Date();
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (d.toDateString() === today.toDateString()) return "Today";
    if (d.toDateString() === yesterday.toDateString()) return "Yesterday";
    const sameYear = d.getFullYear() === today.getFullYear();
    return d.toLocaleDateString([], sameYear ? { weekday: "short", month: "short", day: "numeric" }
      : { year: "numeric", month: "short", day: "numeric" });
  }

  function dayDivider(d) {
    const day = d.toDateString();
    if (day === lastDay) return;
    lastDay = day;
    const el = document.createElement("div");
    el.className = "divider";
    el.textContent = dayLabel(d);
    add(el);
  }

  function clock(ts) {
    const d = ts ? new Date(ts) : new Date();
    return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function addMsg(role, text, extra, ts) {
    const when = ts ? new Date(ts) : new Date();
    if (!isNaN(when)) dayDivider(when);
    const el = document.createElement("div");
    el.className = "msg " + role + (extra ? " " + extra : "");
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? "You: " : "Nora: ";
    const body = document.createElement("div");
    body.className = "text";
    // She writes Markdown; you write plain text.
    if (role === "user") body.textContent = text;
    else body.replaceChildren(window.NoraMarkdown.render(text, { caret: extra === "streaming" }));
    const time = document.createElement("time");
    time.className = "when";
    time.textContent = clock(ts);
    if (!isNaN(when)) { time.dateTime = when.toISOString(); el.title = when.toLocaleString(); }
    el.append(who, body, time);
    el.textEl = body;
    add(el);
    if (extra !== "history" && extra !== "streaming") followMessage(el);
    return el;
  }

  // Read only layout after scrolling. Do not send draft content or typing events.
  function followMessage(el) {
    requestAnimationFrame(() => {
      const bounds = el.getBoundingClientRect();
      const portrait = sprite.canvas.getBoundingClientRect();
      const viewport = log.getBoundingClientRect();
      if (!portrait.height || bounds.bottom < viewport.top || bounds.bottom > viewport.bottom + 1) return;
      const y = (bounds.bottom - portrait.top) / portrait.height;
      sprite.lookAt(2 * y - 1);
    });
  }

  function addNote(text, cls) {
    const el = document.createElement("div");
    el.className = "note" + (cls ? " " + cls : "");
    el.textContent = text;
    return add(el);
  }

  const streamSize = new ResizeObserver(entries => {
    for (const { target } of entries) {
      if (target === turn.bubble) followMessage(target);
    }
  });

  function appendToken(text) {
    if (!turn.bubble) {
      turn.bubble = addMsg("nora", "", "streaming");
      streamSize.disconnect();
      streamSize.observe(turn.bubble);
    }
    turn.raw += text;
    turn.gotToken = true;
    // Tokens can arrive in bursts; draw once per frame.
    if (!turn.paint) {
      const mine = turn;
      turn.paint = requestAnimationFrame(() => {
        mine.paint = 0;
        if (!mine.bubble) return;
        const stick = nearBottom();
        mine.bubble.textEl.replaceChildren(window.NoraMarkdown.render(mine.raw, { caret: true }));
        if (stick) log.scrollTop = log.scrollHeight;
      });
    }
  }

  function paintFinal(bubble, text) {
    bubble.textEl.replaceChildren(window.NoraMarkdown.render(text));
    bubble.classList.remove("streaming");
  }

  function finishReply(text) {
    streamSize.disconnect();
    cancelAnimationFrame(turn.paint);
    turn.paint = 0;
    const stick = nearBottom();
    const bubble = turn.bubble || addMsg("nora", "");
    paintFinal(bubble, text);
    if (stick) log.scrollTop = log.scrollHeight;
    followMessage(bubble);
    turn.lastReply = bubble;
    turn.bubble = null;
    if (document.hidden) attention();
  }

  function addTool(ev) {
    const card = document.createElement("details");
    card.className = "card" + (ev.success ? "" : " failed");
    if (settings.showTools && ev.output) card.open = true;
    const summary = document.createElement("summary");
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = ev.denied ? "denied" : ev.success ? "ran" : "failed";
    const what = document.createElement("span");
    what.className = "what";
    what.textContent = ev.description || ev.name;
    what.title = ev.description || ev.name;
    summary.append(tag, what);
    card.append(summary);
    if (ev.output) {
      const pre = document.createElement("pre");
      pre.textContent = ev.output;
      card.append(pre);
    }
    add(card);
  }

  function finishTurn(ev) {
    showTyping(false);
    if (turn.bubble) {
      // The stream ended without a final reply event: show what arrived, without the cursor.
      cancelAnimationFrame(turn.paint);
      paintFinal(turn.bubble, turn.raw);
      turn.lastReply = turn.bubble;
    }
    const meta = document.createElement("div");
    meta.className = "meta";
    const parts = [];
    if (ev.wait_ms != null && ev.wait_ms >= 1500) parts.push("first word after " + (ev.wait_ms / 1000).toFixed(1) + "s");
    parts.push((ev.total_ms / 1000).toFixed(1) + "s");
    if (ev.model_calls > 1) parts.push(ev.model_calls + " brain calls");
    const timing = document.createElement("span");
    timing.textContent = parts.join(" · ");
    meta.append(timing);

    const memories = turn.memories;
    if (memories.length) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "remembered " + memories.length + (memories.length === 1 ? " thing" : " things");
      btn.title = "Memories added to this reply's prompt";
      let list = null;
      btn.onclick = () => {
        if (list) { list.remove(); list = null; return; }
        list = document.createElement("ul");
        list.className = "memlist";
        for (const m of memories) {
          const li = document.createElement("li");
          li.textContent = m;
          list.append(li);
        }
        meta.after(list);
      };
      meta.append(btn);
    }
    if (turn.lastReply || turn.gotToken) add(meta);
    if (!turn.lastReply && !turn.gotToken) addNote("(no reply)");
    else sprite.flash("happy", 1400);
    turn = newTurn();
  }

  function addApproval(ev) {
    if (approvals.has(ev.id)) return;
    const card = document.createElement("div");
    card.className = "card approval";
    const head = document.createElement("div");
    head.className = "head";
    const title = document.createElement("div");
    title.textContent = "Nora wants to " + ev.action.replace(/_/g, " ") + ":";
    const code = document.createElement("code");
    code.textContent = ev.description.replace(/^Run command: /, "");
    const choices = document.createElement("div");
    choices.className = "choices";
    const allow = Object.assign(document.createElement("button"), { type: "button", className: "allow", textContent: "Allow" });
    const deny = Object.assign(document.createElement("button"), { type: "button", className: "deny", textContent: "Deny" });
    const answer = (approved) => {
      if (send({ type: "approval", id: ev.id, approved })) { allow.disabled = deny.disabled = true; }
    };
    allow.onclick = () => answer(true);
    deny.onclick = () => answer(false);
    choices.append(allow, deny);
    head.append(title, code, choices);
    card.append(head);
    approvals.set(ev.id, { card, choices, description: ev.description });
    add(card);
    scrollToEnd(true);
  }

  function resolveApproval(ev) {
    const entry = approvals.get(ev.id);
    if (!entry) return;
    entry.card.classList.add("resolved");
    lastAnswered = entry.description;
    const result = document.createElement("div");
    result.textContent = ev.approved ? "Allowed" : ev.reason === "timed out" ? "No answer in time, so denied" : "Denied";
    entry.choices.replaceWith(result);
    approvals.delete(ev.id);
  }

  // ── Header bits ───────────────────────────────────────────────────
  function setActivity(text) { $("activity").textContent = text; }
  function setConn(up, text) {
    $("conn").classList.toggle("up", up);
    $("conn").title = text;
    $("conn-text").textContent = text;
  }

  // The painted portrait fills its pane (CSS crops it to fit). The pixel avatars only look right at
  // whole-number zoom, so they're sized to the largest whole multiple that fits, centred.
  const stage = $("stage");
  sprite.onResize = fitPortrait;
  function fitPortrait() {
    const canvas = sprite.canvas;
    if (sprite.integerScale) {
      stage.dataset.fit = "pixel";
      const w = canvas.width, h = canvas.height;
      const scale = Math.max(1, Math.floor(Math.min(stage.clientWidth / w, stage.clientHeight / h)));
      canvas.style.width = w * scale + "px";
      canvas.style.height = h * scale + "px";
    } else {
      stage.dataset.fit = "cover";
      canvas.style.width = canvas.style.height = "100%";
    }
  }
  new ResizeObserver(fitPortrait).observe(stage);
  window.addEventListener("resize", fitPortrait);
  function showBanner(text) { const b = $("banner"); b.textContent = text; b.hidden = false; }
  function hideBanner() { $("banner").hidden = true; }

  function attention() {
    if (!document.hidden) return;
    unseen += 1;
    document.title = "(" + unseen + ") Nora";
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) { unseen = 0; document.title = "Nora"; }
  });

  // ── Composer ──────────────────────────────────────────────────────
  function updateComposer() {
    $("send").disabled = !connected;
    input.placeholder = connected ? "Talk to Nora…" : "Not connected";
  }
  function autosize() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  }
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || !connected) return;
    if (send({ type: "message", text })) {
      input.value = "";
      sprite.typing(false);
      autosize();
    }
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $("composer").requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    autosize();
    sprite.typing(input.value.length > 0);
  });
  input.addEventListener("blur", () => sprite.typing(false));

  // ── Avatar switcher ───────────────────────────────────────────────
  const avatarButton = $("avatar-next");
  for (const a of window.NoraAvatar.list) $("set-avatar").add(new Option(a.name + " · " + a.about, a.id));
  function showAvatar() {
    avatarButton.textContent = sprite.name + " ›";
    avatarButton.title = "Portrait: " + sprite.name + ". Click to try the next one.";
  }
  function rememberAvatar() {
    settings.avatar = sprite.id;
    delete settings.pixel;
    saveSettings();
    showAvatar();
  }
  function useAvatar(id) { sprite.use(id); rememberAvatar(); }
  avatarButton.onclick = () => { sprite.next(); rememberAvatar(); };
  showAvatar();

  // ── Settings dialog ───────────────────────────────────────────────
  const dialog = $("settings");
  function openSettings() {
    $("set-url").value = settings.url || "";
    $("set-url").placeholder = servedByNora ? location.origin : "http://100.x.y.z:8790";
    $("set-token").value = settings.token || "";
    $("set-avatar").value = sprite.id;
    $("set-tools").checked = !!settings.showTools;
    if (!dialog.open) dialog.showModal();
  }
  $("open-settings").onclick = openSettings;
  dialog.addEventListener("close", () => {
    if (dialog.returnValue !== "save") return;
    const before = serverUrl() + "|" + settings.token;
    settings.url = $("set-url").value.trim();
    settings.token = $("set-token").value.trim();
    if ($("set-avatar").value !== sprite.id) useAvatar($("set-avatar").value);
    settings.showTools = $("set-tools").checked;
    saveSettings();
    if (serverUrl() + "|" + settings.token !== before || !connected) reconnect();
  });

  // ── Keep on top (desktop app only) ────────────────────────────────
  const appWindow = tauri && tauri.window && tauri.window.getCurrentWindow ? tauri.window.getCurrentWindow() : host;
  if (appWindow) {
    const pin = $("pin");
    pin.hidden = false;
    const applyPin = () => {
      pin.classList.toggle("on", !!settings.pinned);
      appWindow.setAlwaysOnTop(!!settings.pinned).catch(() => {});
    };
    pin.onclick = () => { settings.pinned = !settings.pinned; saveSettings(); applyPin(); };
    applyPin();
  }

  updateComposer();
  connect();
  input.focus();
})();
