---
project_id: mi-proyecto            # slug único; debe coincidir con el registro de Dolores
type: desconocido                  # web | api | script | lib | cli | monorepo
stack: []                          # Dolores lo completa al explorar el código
package_manager: desconocido
os: windows
agents_md_version: 1
max_attempts: 3                    # intentos de MiniMax antes de escalar al humano
last_sync: 2026-10-03T00:00:00Z    # lo actualiza el backend
---

# AGENTS.md — Contrato operativo

> Lectores: **Dolores** (Estratega) planifica · **MiniMax** (Ejecutor) implementa · **Backend** valida.
> Las zonas entre marcadores `DOLORES:BEGIN/END` las edita el sistema. No borres los marcadores.
> MiniMax: leé este archivo completo antes de cada contrato. Si algo contradice al contrato,
> gana **03 · Rules**, después el contrato, después tu criterio.

## 01 · Profile
<!-- DOLORES:BEGIN profile -->
_SIN COMPLETAR — Dolores: explorá el código y completá este perfil antes de planificar._

**Propósito:** —

| Acción  | Comando | Notas |
|---------|---------|-------|
| install | —       |       |
| build   | —       | validación obligatoria si existe |
| test    | —       | modo no interactivo |
| lint    | —       |       |

**Entry points:** —
**Mapa de módulos:** —
**Doc profunda:** `docs/` (no duplicar acá)
<!-- DOLORES:END profile -->

## 02 · Active Directive
<!-- DOLORES:BEGIN directive -->
**Objetivo:** _(ninguno — esperando instrucciones de Dolores)_
**Criterio de éxito:** —
**Tareas:**
- [ ] —
<!-- DOLORES:END directive -->

## 03 · Rules
<!-- DOLORES:BEGIN rules -->
### SIEMPRE
- Tocar solo archivos listados en `files_allowed` del contrato. Si necesitás otro, frená y reportá.
- Seguir el estilo existente del archivo que editás.
- Entregar y cerrar con el JSON pedido. Los `validate_commands` los corre el backend, no vos:
  si fallan, recibís un contrato nuevo con el error.

### NUNCA
- Ejecutar `git push`, `git reset --hard`, `rm -rf` o equivalentes.
- Tocar `.env*`, credenciales, ni archivos fuera de la raíz del proyecto.
- Agregar dependencias que el contrato no autorice.
- Silenciar errores (`@ts-ignore`, `# type: ignore`, `eslint-disable`) para pasar la validación.

### PREGUNTAR ANTES (risk: high)
- Borrar archivos · migraciones de base · upgrades mayores · CI/CD · seguridad.
<!-- DOLORES:END rules -->

## 04 · Bicameral Memory
<!-- DOLORES:BEGIN memory -->
_Decisiones vigentes, una línea cada una, máximo 15. Las obsoletas se eliminan._
<!-- DOLORES:END memory -->

## 05 · Error Registry
<!-- DOLORES:BEGIN errors -->
| Fecha | Contrato | Comando | Exit | Firma del error | Estado |
|-------|----------|---------|------|-----------------|--------|
<!-- DOLORES:END errors -->

## 06 · Handoff
<!-- DOLORES:BEGIN handoff -->
_Último reporte del Ejecutor (lo escribe el backend)._
<!-- DOLORES:END handoff -->
