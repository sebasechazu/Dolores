"""Verificacion en navegador del orbe canvas (sin levantar Dolores real).

Levanta un stub HTTP con public/, abre Chromium headless y comprueba estados,
pixeles, animacion, colores (--orb-ink), fallback CSS y pausa con .hidden.
Uso: .venv\\Scripts\\python.exe tests\\orbe_browser_check.py
"""
import json
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
OUT_PNG = Path(__file__).resolve().parent / "orbe_thinking.png"

INDEX = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>orbe check</title>
<link rel="stylesheet" href="/public/dolores.css">
</head><body>
<script src="/public/dolores.js"></script>
</body></html>"""

TYPES = {".js": "application/javascript", ".css": "text/css", ".png": "image/png",
         ".svg": "image/svg+xml", ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            return self._send(200, INDEX.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/dolores-ready":
            return self._send(200, b'{"ready": true}', "application/json")
        if path == "/favicon":
            return self._send(200, b"", "image/x-icon")
        if path.startswith("/public/"):
            rel = path[len("/public/"):]
            target = (PUBLIC / rel).resolve()
            try:
                target.relative_to(PUBLIC.resolve())
            except ValueError:
                return self._send(403)
            if target.is_file():
                return self._send(200, target.read_bytes(), TYPES.get(target.suffix, "application/octet-stream"))
        return self._send(404, b"not found")


def png_width(data):
    return struct.unpack(">I", data[16:20])[0]


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    failures = []

    def check(name, ok, detail=""):
        print(("ok   " if ok else "FAIL ") + name + ((" — " + detail) if detail else ""))
        if not ok:
            failures.append(name)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 420, "height": 420})
            console_errors, page_errors = [], []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(base + "/", wait_until="load")
            page.wait_for_selector("#dolores-stage", timeout=5000)
            page.wait_for_selector("canvas.orb-canvas", timeout=5000)
            page.wait_for_function("window.ThinkingOrbsEngine && document.querySelector('#dolores-stage').dataset.state === 'idle'", timeout=5000)

            def send(msg):
                page.evaluate("m => window.postMessage(m, '*')", msg)

            def wait_state(s):
                page.wait_for_function("s => document.querySelector('#dolores-stage').dataset.state === s", arg=s, timeout=3000)

            def canvas_stats():
                return page.evaluate("""() => {
                    const c = document.querySelector('canvas.orb-canvas');
                    const ctx = c.getContext('2d');
                    const d = ctx.getImageData(0, 0, c.width, c.height).data;
                    let nonzero = 0;
                    for (let i = 3; i < d.length; i += 4) if (d[i] > 0) nonzero++;
                    return { nonzero, url: c.toDataURL() };
                }""")

            def ink():
                return page.evaluate("() => getComputedStyle(document.querySelector('#dolores-stage')).getPropertyValue('--orb-ink').trim().toLowerCase()")

            # 1) --orb-ink por agente/estado
            ink_cases = [
                ("neutro (idle)", {"dolores": "idle"}, "idle", "#d9d9d9"),
                ("violeta (claude)", {"dolores": "thinking", "agent": "claude"}, "thinking", "#9b7be0"),
                ("verde (executor)", {"dolores": "executing", "agent": "executor"}, "executing", "#38a86c"),
                ("azul (minimax)", {"dolores": "thinking", "agent": "minimax"}, "thinking", "#3b9be0"),
                ("rojo (error)", {"dolores": "error"}, "error", "#e0453b"),
            ]
            inks = {}
            for label, msg, st, expected in ink_cases:
                send(msg)
                wait_state(st)
                inks[label] = ink()
                check(f"--orb-ink {label}", inks[label] == expected, f"obtenido {inks[label]!r}, esperado {expected}")
            check("--orb-ink distinto en cada caso", len(set(inks.values())) == len(ink_cases), str(sorted(set(inks.values()))))

            # 2) estados: data-state, pixeles no transparentes, animacion
            states = [
                ("idle", {"dolores": "idle"}),
                ("listening", {"dolores": "listening"}),
                ("thinking", {"dolores": "thinking", "agent": "claude"}),
                ("searching", {"dolores": "searching"}),
                ("executing", {"dolores": "executing", "agent": "executor"}),
            ]
            for st, msg in states:
                send(msg)
                wait_state(st)
                time.sleep(0.15)
                a = canvas_stats()
                check(f"estado {st}: data-state", True)
                check(f"estado {st}: canvas dibuja", a["nonzero"] > 0, f"{a['nonzero']} pixeles con alpha>0")
                if st == "thinking":
                    # guardar captura chica del orbe en thinking
                    box = page.locator("canvas.orb-canvas").bounding_box()
                    if box and box["width"] <= 400:
                        shot = page.locator("canvas.orb-canvas").screenshot()
                    else:
                        cx = (box["x"] + box["width"] / 2) if box else 210
                        cy = (box["y"] + box["height"] / 2) if box else 210
                        w = min(400, 420)
                        shot = page.screenshot(clip={"x": max(0, cx - w / 2), "y": max(0, cy - w / 2), "width": w, "height": w})
                    OUT_PNG.write_bytes(shot)
                    check("captura thinking escrita", OUT_PNG.exists() and OUT_PNG.stat().st_size > 0, f"{OUT_PNG.name}, ancho={png_width(shot)}px")
                    check("captura <= 400 px de ancho", png_width(shot) <= 400, f"{png_width(shot)}px")
                if st != "idle":
                    b = canvas_stats()
                    time.sleep(0.4)
                    c = canvas_stats()
                    check(f"estado {st}: anima", b["url"] != c["url"], "toDataURL difiere a ~400ms")

            # 3) pausa: stage.hidden congela el canvas
            send({"dolores": "thinking", "agent": "claude"})
            wait_state("thinking")
            page.evaluate("() => document.getElementById('dolores-stage').classList.add('hidden')")
            time.sleep(0.2)
            p1 = canvas_stats()["url"]
            time.sleep(0.45)
            p2 = canvas_stats()["url"]
            check("pausa con .hidden congela canvas", p1 == p2, "capturas iguales")
            page.evaluate("() => document.getElementById('dolores-stage').classList.remove('hidden')")
            time.sleep(0.2)
            p3 = canvas_stats()["url"]
            time.sleep(0.4)
            p4 = canvas_stats()["url"]
            check("al quitar .hidden vuelve a animar", p3 != p4, "toDataURL difiere")

            # 4) speaking (ultimo por su temporizador interno)
            send({"dolores": "speaking", "agent": "minimax", "ms": 60000})
            wait_state("speaking")
            time.sleep(0.15)
            s1 = canvas_stats()
            check("estado speaking: data-state", True)
            check("estado speaking: canvas dibuja", s1["nonzero"] > 0, f"{s1['nonzero']} pixeles con alpha>0")
            time.sleep(0.4)
            s2 = canvas_stats()
            check("estado speaking: anima", s1["url"] != s2["url"], "toDataURL difiere a ~400ms")

            errors = [e for e in console_errors if "favicon" not in e.lower()]
            check("sin errores de consola", not errors, "; ".join(errors)[:160])
            check("sin pageerror", not page_errors, "; ".join(page_errors)[:160])

            # 5) fallback sin engine: esfera CSS .sphere, sin canvas
            fb = browser.new_page(viewport={"width": 420, "height": 420})
            fb_console, fb_pageerr = [], []
            fb.on("console", lambda m: fb_console.append(m.text) if m.type == "error" else None)
            fb.on("pageerror", lambda e: fb_pageerr.append(str(e)))
            fb.route("**/public/thinking-orbs-engine.js", lambda route: route.abort())
            fb.goto(base + "/", wait_until="load")
            fb.wait_for_selector("#dolores-stage .sphere", timeout=5000)
            time.sleep(0.2)
            has_canvas = fb.evaluate("() => !!document.querySelector('canvas.orb-canvas')")
            has_sphere = fb.evaluate("() => !!document.querySelector('#dolores-stage .sphere')")
            check("fallback: existe .sphere", has_sphere)
            check("fallback: no existe canvas.orb-canvas", not has_canvas)
            rebuild = [e for e in fb_pageerr]
            check("fallback: sin pageerror", not rebuild, "; ".join(rebuild)[:160])
            # El abort del script bloqueado genera un error de red esperado en consola.
            other_fb = [e for e in fb_console if "thinking-orbs-engine" not in e and not (
                "Failed to load resource" in e and "ERR_FAILED" in e)]
            check("fallback: sin otros errores de consola", not other_fb, "; ".join(other_fb)[:160])
        finally:
            browser.close()
    server.shutdown()

    if failures:
        print(f"FALLO: {len(failures)} chequeo(s): " + ", ".join(failures))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
