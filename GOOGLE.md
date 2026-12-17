# Conectar Dolores con Google Calendar y Gmail

Se hace una sola vez, unos 10 minutos. Todo queda en tu PC (`memoria\google\`, que git ignora).

## 1. Crear el proyecto en Google Cloud
1. Entrá a https://console.cloud.google.com con tu cuenta de Gmail.
2. Arriba, selector de proyectos → **Proyecto nuevo** → nombre `Dolores` → Crear.
3. Menú → **APIs y servicios → Biblioteca**. Buscá y **habilitá**: *Gmail API* y *Google Calendar API*.

## 2. Pantalla de consentimiento
1. **APIs y servicios → Pantalla de consentimiento de OAuth** (o "Google Auth Platform").
2. Tipo de usuario: **Externo**. Nombre de la app: `Dolores`. Tu mail como contacto.
3. En **Usuarios de prueba** agregá tu propia cuenta de Gmail.
4. Al final, **publicá la app** (estado "En producción"). Si la dejás en "Prueba", Google vence el permiso cada 7 días y
   hay que repetir el paso 4. En producción te va a mostrar "app no verificada": es tuya, es normal (Avanzado → Continuar).

## 3. Credenciales
1. **APIs y servicios → Credenciales → Crear credenciales → ID de cliente de OAuth**.
2. Tipo de aplicación: **App de escritorio**. Nombre: `Dolores`.
3. **Descargá el JSON** y guardalo como `<carpeta del repo>\memoria\google\credentials.json` (creá la carpeta si no existe).

## 4. Autorizar
```
.venv\Scripts\python.exe google_auth.py
```
Se abre el navegador: elegí tu cuenta y aceptá los permisos (calendario: ver y crear eventos; Gmail: leer y enviar).
Cuando diga "Listo: Google conectado", reiniciá Dolores.

## Qué puede hacer
- "¿Qué tengo hoy / mañana / esta semana?": responde directo, sin IA.
- Resumir y buscar mails, leerlos, redactar respuestas (con Claude: el contenido de tus mails no va a MiniMax).
- Crear eventos y enviar mails: **siempre te pregunta y espera tu "sí" por voz** antes de hacerlo.
- Mails: marcar como leídos o no leídos, archivar y mandar a la papelera (recuperable; nunca borra para siempre; máximo 20 por orden). Eventos:
  cambiar hora o título y borrar (Calendar los guarda 30 días). Todo con tu "sí" por voz. Pide el permiso `gmail.modify`: corré `google_auth.py` de nuevo.
- Antes de aprobar, si la pregunta quedó cortada ("Está cortado"), decí **leelo** y Dolores lee completo lo que va a ejecutar.
- Tareas (Google Tasks): "¿qué tengo pendiente?", "agregá leche a la lista de compras", "tachá leche de la lista de compras".
  Pide un permiso más: la primera vez corré `google_auth.py` de nuevo (y la API de Tasks tiene que estar habilitada en el proyecto).
- Avisos: un evento que empieza en 10 minutos y los mails importantes nuevos. Se apagan con `DOLORES_GOOGLE_AVISOS=0`.
- Al arrancar (una vez por día) dice la agenda de hoy y cuántos mails importantes hay sin leer. Se apaga con `DOLORES_GOOGLE_RESUMEN=0`.

## Revocar
Google → Cuenta → Seguridad → Accesos de terceros → Dolores → Quitar acceso. Y borrá `memoria\google\token.json`.
