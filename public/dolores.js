// Dolores — orbe de voz. Maneja el micrófono de Chainlit con su atajo nativo ("P")
// y refleja el estado que el servidor envía por cl.send_window_message.
(() => {
  const ORB_CORE = `<div class="sphere"><span class="core"></span><span class="core2"></span><span class="glint"></span></div>`;  // esfera solo CSS
  // Anillos tipo giroscopio (como Rehoboam): su cantidad y estilo dicen el modo; el color sigue a quien piensa
  const RINGS = `<div class="rings" aria-hidden="true"><i></i><i></i><i></i><i></i></div>`;

  let state = "loading";      // hasta que el servidor avisa que cargó (/dolores-ready): orbe girando, sin ofrecer hablar
  let lowpower = false;        // MiniMax piensa en vez de Claude: el orbe se ve azul
  let agent = "";              // quién piensa ahora: "claude" | "minimax" | "executor" | "" (el CSS lo traduce a color)
  let lastModo = "";
  let projectName = "", modoName = "";  // la etiqueta del orbe: "proyecto · modo"
  let active = false;          // conversación de voz abierta
  let speakingUntil = 0;
  let afterSpeech = null;      // estado a mostrar cuando termine el audio
  let speechTimer = null;
  let connectTimer = null;
  let restarting = false;

  // Tras un reinicio la página se recarga sola; al volver se avisa que hay que tocar para seguir
  // (el navegador exige un gesto del usuario para reabrir el micrófono).
  let returning = false;
  try { returning = sessionStorage.getItem("dolores-restarted") === "1"; sessionStorage.removeItem("dolores-restarted"); } catch (_) {}
  if (returning) state = "back";

  // Mientras el servidor carga (reconocimiento de voz, verificación de hablante) el orbe gira y dice "Cargando…":
  // recién cuando está listo pasa a reposo. Si el servidor todavía no responde, sigue cargando.
  (async function esperarCarga() {
    while (state === "loading") {
      let lista = false;
      try {
        const r = await fetch("/dolores-ready", { cache: "no-store" });
        try { lista = !!(await r.json()).ready; } catch (_) { lista = true; }  // un servidor sin este aviso: ya está
      } catch (_) {}  // sin conexión todavía: sigue cargando
      if (lista) {
        if (state === "loading") {
          setState("idle");
          // Cargó todo: abre el micrófono solo para que el saludo se oiga sin tocar nada (Chrome arranca con
          // --autoplay-policy en iniciar_dolores.bat y recuerda el permiso del micrófono). Si falla, queda el toque.
          if (!returning) setTimeout(() => { if (!active && state === "idle") toggle(); }, 1500);
        }
        return;
      }
      await new Promise((r) => setTimeout(r, 700));
    }
  })();
  // El modo se repinta al recibirlo del servidor; el último conocido evita el parpadeo al recargar
  try { lowpower = sessionStorage.getItem("dolores-lowpower") === "1"; } catch (_) {}

  async function waitForServerAndReload() {
    const started = Date.now();
    let sawDown = false;
    while (Date.now() - started < 90000) {
      await new Promise((r) => setTimeout(r, 1000));
      let up = false;
      try { up = (await fetch("/favicon", { cache: "no-store" })).ok; } catch (_) { up = false; }
      if (!up) { sawDown = true; continue; }
      if (sawDown || Date.now() - started > 25000) {  // volvió (o el corte fue más rápido que el sondeo)
        try { sessionStorage.setItem("dolores-restarted", "1"); } catch (_) {}
        location.reload();
        return;
      }
    }
    restarting = false;
    setState("error");
    console.error("Dolores no volvió tras el reinicio");
  }

  // Vigía del servidor: si cae y vuelve (reinicio, caída o automejora) la página recarga sola. No depende
  // de que el aviso "restarting" llegue antes del corte, que sale 0,3 s antes y a veces se pierde: sin esto
  // la pantalla quedaba con el orbe "escuchando" y sin conexión.
  let serverDown = false;
  setInterval(async () => {
    if (restarting) return;
    let up = false;
    try { up = (await fetch("/favicon", { cache: "no-store" })).ok; } catch (_) { up = false; }
    if (!up) {
      if (!serverDown) { serverDown = true; clearTimeout(speechTimer); active = false; setState("restarting"); }
      return;
    }
    if (serverDown) {
      try { sessionStorage.setItem("dolores-restarted", "1"); } catch (_) {}
      location.reload();
    }
  }, 2000);

  function build() {
    if (document.getElementById("dolores-stage")) return;
    const stage = document.createElement("div");
    stage.id = "dolores-stage";
    stage.dataset.state = state;
    stage.innerHTML = `
      <div class="project"></div>
      <button id="dolores-orb" aria-label="Iniciar o detener la conversación de voz" ><canvas class="orb-canvas" aria-hidden="true"></canvas>${RINGS}</button>
      <button class="dolores-link history-btn" aria-label="Ver historial" title="Ver historial">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
      </button>`;
    document.body.appendChild(stage);

    // Los medidores de uso viven fuera del stage: solo se ven con el historial abierto.
    const meters = document.createElement("div");
    meters.id = "dolores-meters";
    meters.className = "meters";
    meters.setAttribute("aria-label", "Uso local de la sesión");
    meters.innerHTML = `
      <span class="meter meter-claude">Claude 0k</span>
      <span class="meter meter-minimax">MiniMax 0k</span>`;
    document.body.appendChild(meters);

    const back = document.createElement("button");
    back.id = "dolores-back";
    back.className = "dolores-link";
    back.textContent = "Volver a la voz";
    document.body.appendChild(back);

    stage.querySelector("#dolores-orb").addEventListener("click", toggle);
    stage.querySelector(".history-btn").addEventListener("click", () => stage.classList.add("hidden"));
    back.addEventListener("click", () => stage.classList.remove("hidden"));
    // Por si la visibilidad del stage cambia por otra vía (no solo por los botones).
    new MutationObserver(() => { syncMeters(); orbKick(); }).observe(stage, { attributes: true, attributeFilter: ["class"] });
    render();
    setupOrb();
  }

  // Orbe en canvas (public/thinking-orbs-engine.js). Si el motor no carga queda la esfera CSS de siempre.
  const ORB_STATES = {
    idle: "breathing", back: "breathing",
    loading: "connecting", preparing: "connecting", connecting: "connecting",
    listening: "listening", thinking: "working", searching: "searching",
    executing: "weaving", speaking: "composing", restarting: "shaping",
    error: "breathing",
  };
  let orb = null;      // { canvas } cuando el motor cargó
  let orbRaf = 0, orbStart = 0;
  const reduceMq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;

  function orbStateOf(s) { return ORB_STATES[s] || "breathing"; }

  function parseColor(str) {
    str = String(str || "").trim();
    let m = /^#([0-9a-f]{6})$/i.exec(str);
    if (m) { const n = parseInt(m[1], 16); return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 }; }
    m = /^#([0-9a-f]{3})$/i.exec(str);
    if (m) { const h = m[1]; return { r: parseInt(h[0] + h[0], 16), g: parseInt(h[1] + h[1], 16), b: parseInt(h[2] + h[2], 16) }; }
    m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/i.exec(str);
    if (m) return { r: Math.round(+m[1]), g: Math.round(+m[2]), b: Math.round(+m[3]) };
    return null;
  }

  function orbActive() {
    const stage = document.getElementById("dolores-stage");
    return !!orb && !document.hidden && !!stage && !stage.classList.contains("hidden")
      && state !== "error" && !(reduceMq && reduceMq.matches);
  }

  function drawOrb(t) {
    const E = window.ThinkingOrbsEngine;
    if (!orb || !E) return;
    const size = orbSize();
    if (!size) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const px = Math.max(1, Math.round(size * dpr));
    if (orb.canvas.width !== px || orb.canvas.height !== px) { orb.canvas.width = px; orb.canvas.height = px; }
    const ctx = orb.canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);
    const stage = document.getElementById("dolores-stage");
    const ink = stage ? getComputedStyle(stage).getPropertyValue("--orb-ink") : "";
    const tint = parseColor(ink) || { r: 217, g: 217, b: 217 };
    const { mode, opts } = E.resolvePreset(orbStateOf(state), 64);
    const frame = E.MODE_FRAMES[mode](size, t, opts);
    E.paintFrame(ctx, frame, true, tint);
  }

  function orbSize() {
    const btn = document.getElementById("dolores-orb");
    return btn ? btn.clientWidth * 0.62 : 0;
  }

  function orbTick(ts) {
    orbRaf = 0;
    if (!orbActive()) { drawOrb(0); return; }
    drawOrb((ts - orbStart) / 1000);
    orbRaf = requestAnimationFrame(orbTick);
  }

  function orbKick() {
    if (!orb) return;
    if (orbActive()) {
      if (!orbRaf) { orbStart = performance.now(); orbRaf = requestAnimationFrame(orbTick); }
    } else {
      if (orbRaf) { cancelAnimationFrame(orbRaf); orbRaf = 0; }
      drawOrb(0);
    }
  }

  function setupOrb() {
    const btn = document.getElementById("dolores-orb");
    if (!btn || btn.dataset.orbReady) return;
    const canvas = btn.querySelector(".orb-canvas");
    if (!canvas) return;
    btn.dataset.orbReady = "1";
    const fallback = () => {
      if (!canvas.parentNode) return;
      canvas.insertAdjacentHTML("beforebegin", ORB_CORE);
      canvas.remove();
      orb = null;
    };
    const start = () => {
      if (!window.ThinkingOrbsEngine) return fallback();
      orb = { canvas };
      if (window.ResizeObserver) new ResizeObserver(() => { if (!orbRaf) drawOrb(0); }).observe(btn);
      orbKick();
    };
    if (window.ThinkingOrbsEngine) return start();
    const s = document.createElement("script");
    s.src = "/public/thinking-orbs-engine.js";
    s.onload = start;
    s.onerror = fallback;
    document.head.appendChild(s);
  }

  function render() {
    const stage = document.getElementById("dolores-stage");
    if (!stage) return;
    stage.dataset.state = state;
    stage.dataset.lowpower = lowpower ? "1" : "0";  // public/dolores.css tiñe el orbe con esto
    stage.dataset.modo = modoName || "asistente";  // los anillos del orbe (public/dolores.css)
    if (lastModo && lastModo !== stage.dataset.modo) {  // cambio de modo: un destello del color nuevo cruza la pantalla
      stage.classList.remove("modo-flash");
      void stage.offsetWidth;
      stage.classList.add("modo-flash");
    }
    lastModo = stage.dataset.modo;
    stage.dataset.agent = agent;                    // y con esto: violeta Claude, azul MiniMax, verde ejecutando
    orbKick();
  }

  function setState(s) {
    // Recién vuelto de un reinicio: el "idle" del saludo inicial no debe pisar el aviso de regreso
    if (returning && s === "idle") s = "back";
    state = s;
    render();
  }

  // Medidores de uso local: solo lectura, nunca tocan el flujo de voz.
  function k(n) {
    const v = Math.max(0, Math.round(Number(n) || 0));
    return v >= 1000 ? `${Math.round(v / 1000)}k` : `${v}`;
  }

  // Los medidores se muestran solo mientras el historial está abierto (stage oculto).
  function syncMeters() {
    const stage = document.getElementById("dolores-stage");
    const meters = document.getElementById("dolores-meters");
    if (!meters || !stage) return;
    const historial = stage.classList.contains("hidden");
    meters.classList.toggle("visible", historial);
    document.body.classList.toggle("dolores-historial", historial);  // con el historial abierto se ve el compositor
  }

  function renderUsage(u) {
    if (!u || typeof u !== "object") return;
    const c = document.querySelector("#dolores-meters .meter-claude");
    const m = document.querySelector("#dolores-meters .meter-minimax");
    if (c) c.textContent = `Claude ${k(u.claude)}`;
    if (m) m.textContent = `MiniMax ${k(u.minimax)}`;
  }

  // Chainlit escucha la tecla "p" (fuera de inputs) para abrir/cerrar el micrófono.
  function pressChainlitMic() {
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    for (const type of ["keydown", "keyup"]) {
      document.dispatchEvent(new KeyboardEvent(type, { key: "p", code: "KeyP", keyCode: 80, which: 80, bubbles: true }));
    }
  }

  function toggle() {
    if (state === "loading") return;  // todavía cargando: tocar el orbe no hace nada
    returning = false;
    active = !active;
    pressChainlitMic();
    if (active) {
      setState("connecting");
      clearTimeout(connectTimer);  // si el permiso del micrófono falla, volver a reposo
      connectTimer = setTimeout(() => { if (state === "connecting") { active = false; setState("idle"); } }, 8000);
    } else {
      setState("idle");
    }
  }

  window.addEventListener("message", (event) => {
    const msg = event.data;
    if (!msg || typeof msg !== "object" || !("dolores" in msg)) return;
    const next = msg.dolores;

    if (restarting) return;  // el servidor se está yendo: ignorar lo que quede en vuelo
    if (next === "restarting") {
      restarting = true;
      clearTimeout(speechTimer);
      if (active) { active = false; pressChainlitMic(); }  // dejar de escuchar mientras se reinicia
      setState("restarting");
      waitForServerAndReload();
      return;
    }

    if (msg.usage !== undefined) renderUsage(msg.usage);
    if (msg.lowpower !== undefined) {
      lowpower = !!msg.lowpower;
      try { sessionStorage.setItem("dolores-lowpower", lowpower ? "1" : "0"); } catch (_) {}
      render();
    }
    if (msg.project !== undefined || msg.modo !== undefined) {
      if (msg.project !== undefined) projectName = msg.project || "";
      if (msg.modo !== undefined) modoName = msg.modo || "";
      const p = document.querySelector("#dolores-stage .project");
      if (p) p.textContent = projectName;  // asistente y debug no llevan texto: el modo se ve en los anillos del orbe
      render();
    }

    if (next === "speaking") {
      speakingUntil = Math.max(Date.now(), speakingUntil) + (msg.ms || 0);
      if (msg.agent !== undefined) agent = msg.agent || "";  // habla con el color de quien pensó la respuesta
      setState("speaking");
      clearTimeout(speechTimer);
      speechTimer = setTimeout(() => {
        agent = "";  // terminó de hablar: vuelve al color neutro de Dolores
        setState(afterSpeech || (active ? "listening" : "idle"));
        afterSpeech = null;
      }, speakingUntil - Date.now());
      return;
    }
    if (next === "listening" || next === "idle") {
      if (next === "listening") { active = true; clearTimeout(connectTimer); }
      if (next === "idle") active = false;
      if (Date.now() < speakingUntil) { afterSpeech = next; return; }  // no cortar el audio en curso
      agent = "";  // escuchando o en reposo: nadie piensa
    }
    if (next !== "listening" && next !== "idle") agent = msg.agent || "";  // pensando/ejecutando: color de quien trabaja
    setState(next);
  });

  document.addEventListener("visibilitychange", orbKick);
  if (reduceMq && reduceMq.addEventListener) reduceMq.addEventListener("change", orbKick);

  document.addEventListener("keydown", (e) => {
    if (e.code === "Space" && !e.repeat && !["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) {
      e.preventDefault();
      toggle();
    }
  });

  // Chainlit monta su app de forma asíncrona: asegurar el escenario aunque re-renderice
  new MutationObserver(build).observe(document.documentElement, { childList: true, subtree: true });
  if (document.readyState !== "loading") build(); else document.addEventListener("DOMContentLoaded", build);
  // Abrir el micrófono solo: tras un reinicio, y al iniciar cuando es la ventana nativa (dolores_app.py), donde
  // el permiso ya está concedido y pywebview inyecta window.pywebview. En un navegador común puede exigir un
  // toque y entonces queda "Volví · tocá para seguir" / "Tocá para hablar".
  setTimeout(() => { if ((returning || window.pywebview) && !active) toggle(); }, 2500);
})();
