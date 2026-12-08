# Dolores

Interfaz de voz bicameral: Dolores (Claude) planifica y prueba; MiniMax edita código. Se le habla con el micrófono y responde con voz, o se le escribe y responde en texto.

## Requisitos

- Windows
- Python 3.11
- [uv](https://docs.astral.sh/uv/) (administra el virtualenv)
- Node.js (lo usa el Claude Agent SDK)
- Suscripción Pro de Claude Code: Dolores piensa con tu Claude Code

## Instalación

```powershell
uv venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## Cómo se levanta

Doble clic en `iniciar_dolores.bat`: levanta el supervisor y abre la interfaz en Chrome (`http://localhost:8000`). Cerrar esa ventana la apaga.

A mano:

```powershell
.venv\Scripts\python.exe run_dolores.py
```

`run_dolores.py` es el supervisor: mantiene a Dolores viva, la relanza cuando pide reiniciarse y, si una automejora la deja sin poder arrancar, revierte el último cambio con git y vuelve a levantarla con el código anterior.

## Qué sabe hacer

- Cambiar de proyecto por voz ("Abrí el proyecto *nombre*"), registrar y abrir un repo, buscar y leer archivos del proyecto.
- Leer PDFs, Word y Excel, y texto de páginas web, en la PC: a la IA le llegan solo los fragmentos que responden la pregunta.
- Datos en vivo: dólar, clima, hora y fecha, sin mandarlos a la nube.
- Búsqueda semántica local sobre el historial y los documentos, con las rutas fuera del repo y los secretos filtrados.

## Comandos de voz

| Decí | Qué hace |
|---|---|
| "Abrí el proyecto *nombre*" | Cambia al proyecto (lo busca en el registro) |
| "Trabajemos en *C:/ruta/al/repo*" | Registra y abre un repo |

Ver `chainlit.md` para la lista completa.

## Verificación

```powershell
.venv\Scripts\python.exe selftest.py
```
