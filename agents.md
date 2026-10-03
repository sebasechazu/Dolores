---
project_id: dolores
type: app
stack: [python@3.11, chainlit@2.12, claude-agent-sdk, faster-whisper, edge-tts]
package_manager: uv (venv en .venv)
os: windows
agents_md_version: 1
max_attempts: 3
last_sync: 2026-10-03T18:32:55Z
---

# AGENTS.md — Contrato operativo (Dolores sobre sí misma)

> Este proyecto ES Dolores. Todo cambio acá es una automejora: el backend toma un snapshot con git,
> corre el autotest y revierte si algo falla. Pide aprobación solo si toca archivos de seguridad.
> El código nuevo recién corre cuando el humano dice "reiniciate".

## 01 · Profile
<!-- DOLORES:BEGIN profile -->
**Propósito:** Interfaz de voz bicameral: Dolores (Claude, suscripción Pro vía Claude Code) planifica y
prueba; MiniMax (M Plan, vía Claude Code headless) edita código. Multi-proyecto con contexto aislado.

| Acción   | Comando                          | Notas |
|----------|----------------------------------|-------|
| autotest | `.venv\Scripts\python.exe selftest.py` | el backend lo agrega SIEMPRE a la validación |
| compilar | `.venv\Scripts\python.exe -m compileall -q app.py dolores selftest.py` | también obligatorio |
| correr   | `.venv\Scripts\python.exe run_dolores.py` | supervisor; no usar en validación |

**Entry points:** `app.py` (Chainlit) · `run_dolores.py` (supervisor)
**Mapa de módulos:**
- `app.py` — router de voz/intents, estado del orbe, ciclo de vida de Chainlit
- `dolores/strategist.py` — cerebro: sesión de Claude Code por proyecto, herramientas issue_contract / write_memory
- `dolores/executor.py` — MiniMax headless, auditoría con git, validación, entorno aislado
- `dolores/project_manager.py` — registro de proyectos, rutas, edición por secciones de agents.md
- `dolores/voice.py` — VAD, Whisper, TTS en streaming, tope de palabras habladas
- `dolores/intents.py` — comandos deterministas (cambio de proyecto, sí/no, reiniciar, deshacer)
- `dolores/quick.py` — comandos rápidos sin IA (git status/log/branch, tests, build, commit)
- `dolores/turns.py` — arma un turno con los fragmentos de voz de alguien que hace pausas al hablar
- `dolores/global_memory.py` — memoria global (vive en `memoria/global.md`)
- `dolores/selfmod.py` — snapshot, aceptar, revertir y deshacer automejoras
- `prompts/dolores_system.md` — personalidad y reglas de Dolores
- `public/dolores.js`, `public/dolores.css`, `public/theme.json` — interfaz de voz (orbe)
- `selftest.py` — invariantes que ningún cambio puede romper
<!-- DOLORES:END profile -->

## 02 · Active Directive
<!-- DOLORES:BEGIN directive -->
**Objetivo:** _(ninguno — esperando instrucciones del humano)_
<!-- DOLORES:END directive -->

## 03 · Rules
<!-- DOLORES:BEGIN rules -->
### SIEMPRE
- Tocar solo los archivos de `files_allowed`. Acá no hay tolerancia: tocar otro revierte el cambio.
- Mantener las invariantes de `selftest.py`. Si una mejora necesita cambiar una invariante, el
  contrato debe incluir `selftest.py` en `files_allowed` y decir por qué.
- Cambios chicos: una mejora por contrato. Si es grande, dividila en varios contratos.
- Entregar y cerrar con el JSON pedido. La validación la corre el backend.

### NUNCA
- Debilitar la seguridad: el aislamiento de rutas, el entorno sin credenciales del ejecutor,
  la exclusión de ANTHROPIC_API_KEY, los comandos prohibidos, ni la aprobación forzada de automejoras.
- Tocar `.venv/`, `.git/`, `.chainlit/config.toml` (salvo pedido explícito), credenciales o `~/.dolores/`.
- Romper la interfaz solo de voz ni el tope de palabras habladas.
- Agregar dependencias sin que el contrato lo autorice.

### PREGUNTAR ANTES (risk: high — lo decide el backend, no el modelo)
- Solo cambios que tocan archivos de seguridad: executor, selfmod, project_manager, strategist,
  quick, selftest, run_dolores, .gitignore, config de Chainlit.
- El resto (voz, interfaz, prompt, intents, app) corre sin preguntar: snapshot, autotest y reversión
  automática lo protegen, y el humano puede decir "deshacé el último cambio".
- Commitear no requiere permiso (herramienta git_commit). Push: nunca.
<!-- DOLORES:END rules -->

## 04 · Bicameral Memory
<!-- DOLORES:BEGIN memory -->
- 2026-10-03 · El cerebro usa la suscripción Pro vía Claude Code (claude.exe nativo), modelo sonnet.
- 2026-10-03 · MiniMax corre en Claude Code headless con config aislada; nunca tocar ~/.claude global.
- 2026-10-03 · Respuestas habladas ≤25 palabras; el código corta la voz a las 40.
<!-- DOLORES:END memory -->

## 05 · Error Registry
<!-- DOLORES:BEGIN errors -->
| Fecha | Contrato | Comando | Exit | Firma del error | Estado |
|-------|----------|---------|------|-----------------|--------|
<!-- DOLORES:END errors -->

## 06 · Handoff
<!-- DOLORES:BEGIN handoff -->
**C-0001** · ok · Regla que oculta .captions agregada al final de dolores.css | Aplicado al reiniciar.
Archivos: public/dolores.css

**C-0002** · ok · Un turno reune los fragmentos de una persona que hace pausas: se transcriben al
toque y Dolores espera a que termine de hablar de verdad (0,7 s si la frase cerró, 2,5 s si quedó
colgada). El saludo hablado pasa a ser un chime, las oraciones largas se parten en las comas para
que la voz arranque antes, el reinicio recarga la página sola al volver el servidor y el proyecto
activo sobrevive al reinicio y al F5.
Archivos: app.py, dolores/turns.py, dolores/voice.py, dolores/strategist.py,
dolores/project_manager.py, public/dolores.js, public/dolores.css, .chainlit/config.toml

**C-0003** · ok · Si la transcripción de un fragmento falla, el fragmento se descarta y el turno se
reprograma igual, en vez de quedar esperando una respuesta que nunca llega.
Archivos: dolores/turns.py
<!-- DOLORES:END handoff -->
