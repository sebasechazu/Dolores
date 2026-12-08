---
project_id: dolores
type: app
stack: [python@3.11, chainlit@2.12, claude-agent-sdk, faster-whisper, edge-tts]
package_manager: uv (venv en .venv)
os: windows
agents_md_version: 1
max_attempts: 3
last_sync: 2026-10-09T01:11:03Z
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
- 2026-10-03 · Verificación de hablante con resemblyzer (dolores/voice_id.py): decir "grabá mi voz" enrola el perfil; si hay perfil, comandos de otra voz se ignoran (score < 0.60, umbral medido con la voz del dueño; ver dolores/voice_id.py).
- 2026-10-03 · Latencia de inicio de turno reducida: END_SILENCE_MS 500, TURN_GRACE_S 0.4, TURN_GRACE_INCOMPLETE_S 1.6 (antes 800/0.7/2.5).
- 2026-10-03 · Flujo más dinámico: END_SILENCE_MS 350, TURN_GRACE_S 0.25, TURN_GRACE_INCOMPLETE_S 1.1 (antes 500/0.4/1.6).
- 2026-10-04 · Los errores C-0001/C-0002 del 23:07/23:09 (snapshot roto por memoria ignorada en git) ya quedaron resueltos en el commit dbb18fe; el registro de errores lo gestiona el backend, no se edita a mano.
<!-- DOLORES:END memory -->

## 05 · Error Registry
<!-- DOLORES:BEGIN errors -->
| Fecha | Contrato | Comando | Exit | Firma del error | Estado |
|-------|----------|---------|------|-----------------|--------|
| 2026-10-03 21:11 | C-0001 | `minimax` | -1 | MiniMax tocó archivos fuera del contrato: ['tests/'] / REVERTIDO: el código quedó como antes. | resuelto |
| 2026-10-03 21:14 | C-0002 | `.venv\Scripts\python.exe -m pytest tests/ -q` | 1 | C:\Dolores\.venv\Scripts\python.exe: No module named pytest | abierto |
| 2026-10-03 21:16 | C-0003 | `.venv\Scripts\python.exe -m pytest tests/ -q` | 1 | E       AssertionError: assert ('chat', '/undo') == ('undo', '') | resuelto |
| 2026-10-03 21:17 | C-0004 | `.venv\Scripts\python.exe -m pytest tests/ -q` | 1 | E       AssertionError: assert 'mañana reiniate' == 'mañana reiniciate' | resuelto |
| 2026-10-03 21:18 | C-0005 | `minimax` | -1 | MiniMax bloqueado: El archivo a editar no existe; hay que rehacer C-0004 primero / REVERTIDO: el código quedó como antes | resuelto |
| 2026-10-03 21:30 | C-0001 | `python -m pytest tests -q` | 1 | C:\Users\sebas\AppData\Local\Python\pythoncore-3.14-64\python.exe: No module named pytest | resuelto |
| 2026-10-03 21:35 | C-0001 | `python selftest.py` | 1 | Traceback (most recent call last): | resuelto |
| 2026-10-03 23:07 | C-0001 | `minimax` | -1 | Sin snapshot no hay automejora: git add -A -- . :(exclude)memoria: The following paths are ignored by one of your .gitig | resuelto |
| 2026-10-03 23:09 | C-0002 | `minimax` | -1 | Sin snapshot no hay automejora: git add -A -- . :(exclude)memoria: The following paths are ignored by one of your .gitig | abierto |
| 2026-10-08 19:31 | C-0002 | `"C:\Dolores\.venv\Scripts\python.exe" selftest.py` | 1 | ok   permisos de agents.md: Dolores no escribe errors ni handoff | abierto |
<!-- DOLORES:END errors -->

## 06 · Handoff
<!-- DOLORES:BEGIN handoff -->
**C-0005** · ok · pregunta de pc_ejecutar conversacional, sin comando crudo, con test nuevo | la prueba nueva falla sin el arreglo: lo cubre | Aplicado al reiniciar.
Archivos: dolores/strategist.py, tests/test_pregunta_pc_ejecutar.py
<!-- DOLORES:END handoff -->
