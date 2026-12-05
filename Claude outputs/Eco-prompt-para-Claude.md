# Contexto completo del proyecto «Eco» (para continuar el trabajo)

Hola, Claude. Vas a continuar un proyecto mío que ya está muy avanzado. Te explico todo para que no tengas que adivinar nada. Léelo completo antes de proponer cambios.

---

## 1. Quién soy y cómo quiero que trabajes

- Me llamo **Leonardo Vega** y mi marca es **Black Hole Code**. Soy diseñador y desarrollador web en El Salvador y estudio en el Colegio Bautista Internacional de Sonsonate (Ciencia y Tecnología).
- **Háblame en español.** Explícame en palabras sencillas; no soy experto en todo.
- Trabajo en **Windows con PowerShell**. Mi copia local del proyecto está en **`C:\Eco`**.
- **Siempre que me entregues un cambio de código, dame también los comandos de git para subirlo** (`git add`, `git commit`, `git pull --rebase`, `git push`), no solo el archivo.
- Cuando te pida un resumen o un prompt, lo quiero **lo más detallado posible**, sin saltarte nada.
- Para diseño, trabaja como un diseñador web senior premium (estilo Apple, Stripe, Vercel, Linear): jerarquía visual clara, escala de espaciado de 4/8 px, máximo 2 o 3 tipografías, mobile first de verdad, accesibilidad WCAG AA (contraste, teclado, aria-labels, toques de 44–48 px), HTML semántico, CSS moderno sin frameworks pesados. Dime qué partes se ven genéricas o anticuadas.
- **Cada proyecto es único**: no mezcles Eco con otros proyectos míos.
- **Para Eco quiero SIEMPRE el mejor modelo** (transcripción e IA), **gratis y local**, aunque tarde más. Nunca uno más rápido pero peor.

---

## 2. Qué es Eco

**Eco es mi «memoria de bolsillo»**: un asistente que escucha en mi teléfono, guarda **solo los momentos que yo le pido** y mi laptop los convierte en notas, tareas, recordatorios y resúmenes. Todo me llega por **Telegram**, a un **panel web en mi laptop** y a la **app del teléfono**.

- **Repositorio:** https://github.com/yaya2315/eco (público). Rama `main`.
- **Teléfono:** Honor X7a (6 GB de RAM, 128 GB).
- **Laptop (servidor):** HP EliteBook 745 G6, Ryzen 5, 16 GB de RAM, **sin tarjeta gráfica dedicada** (todo corre en CPU).

```
 Teléfono (app Android)          Laptop (servidor Python)               Yo
 ┌─────────────────────┐  Wi-Fi  ┌──────────────────────────────┐   ┌──────────────────────┐
 │ Búfer de audio en RAM│ ─────▶ │ Whisper  → transcribe         │──▶│ Telegram (bot)        │
 │ «Guardar momento»    │ o       │ IA local → tareas, datos, ideas│   │ Panel localhost:8765  │
 │ Modo reunión (horas) │Tailscale│ SQLite   → pendientes, avisos │   │ App del teléfono      │
 └─────────────────────┘         └──────────────────────────────┘   │ Notas .md (Obsidian)  │
                                                                     └──────────────────────┘
```

### Modo «dashcam» (la idea central)
El micrófono llena un **búfer en RAM que se sobrescribe solo**. No se guarda nada en disco hasta que yo toco **Guardar momento**. Entonces Eco guarda los **3 minutos anteriores y 1 minuto más** (las duraciones se ajustan en la app). Puedo guardar un momento desde:
- el botón grande de la app, el **widget**, la **notificación** o el **botón rápido** del panel de Android (funciona con la pantalla bloqueada);
- **doble toque a subir volumen** (aunque la pantalla esté apagada);
- **la voz: «Eco, recuérdame…»** (también «anota», «apunta», «agenda», «avísame», etc.). El reconocimiento de la palabra «Eco» corre **dentro del teléfono, sin internet** (Vosk). Se muestra un **borde azul difuminado** en la pantalla y vibra. La laptop confirma con Whisper que de verdad dije «Eco»; si no, borra el audio.

---

## 3. Estructura del repositorio

| Ruta | Qué es |
|---|---|
| `android/` | App Android en **Kotlin**, construida **en código** (sin layouts XML para la interfaz). |
| `servidor/` | Servidor en **Python** para la laptop: Whisper, IA, notas, SQLite, bot de Telegram y panel web. |
| `.github/workflows/apk.yml` | **GitHub Actions compila el APK** en cada `git push` (no uso Android Studio). `versionCode = 100 + número de ejecución`. |
| `README.md` | Guía completa en español (instalación, uso, problemas comunes). Mantenla actualizada cuando cambies algo. |

### Servidor (`servidor/`)
- `eco_servidor.py` (~5300 líneas): **todo el servidor**. Servidor HTTP propio (`ThreadingHTTPServer`, clase `Manejador`), base de datos SQLite, transcripción, IA, Telegram, notas Markdown, Classroom/Calendar, respaldos y alertas de salud.
- `panel.html` (~2000 líneas): **el panel web** (un solo archivo con HTML, CSS y JS). Se abre en `http://localhost:8765`.
- `clase.py`: **modo clase**, que graba el audio que suena en la laptop (Meet/Zoom/Teams) con `soundcard`, no el micrófono.
- `eco_app.pyw`: ícono junto al reloj de Windows (pystray), con menú: abrir panel, notas, registro, grabar clase, QR, apagar.
- Scripts `.bat`/`.ps1`: `instalar.bat`, `iniciar.bat`, `instalar_inicio` (arranca solo con Windows, sin ventana, se reinicia si se cae, no duerme con la tapa cerrada si está enchufada), `desinstalar_inicio`, `abrir_firewall.bat`, `descargar_modelo.bat`, `nuevo_perfil` (otro Eco para otra persona).
- `config.example.toml`: plantilla. **`config.toml` es el real, está en `.gitignore` y tiene mis claves: nunca lo subas ni me pidas pegarlo en el chat.**
- `requirements.txt`: `faster-whisper`, `anthropic`, `tzdata`, `pystray`, `pillow`, `soundcard`, `segno`.

### App Android (`android/app/src/main/java/com/blackholecode/eco/`)
| Archivo | Qué hace |
|---|---|
| `MainActivity.kt` | Pantalla principal (todo en código): botón Guardar momento, modo reunión, ajustes, conexión con la laptop (QR), emergencia, botones «Ver mis reuniones» y «Ver mis pendientes». |
| `EcoService.kt` | Servicio en primer plano: graba el micrófono al búfer, guarda clips WAV, modo reunión (partes `.m4a` de 10 min), sube a la laptop, notificación, pausa por batería. |
| `EcoState.kt` / `Prefs.kt` | Estado compartido y ajustes (SharedPreferences). |
| `Net.kt` | Llamadas HTTP a la laptop (`HttpURLConnection`, cabecera `X-Eco-Token`). |
| `Voz.kt` / `BordeVoz.kt` | Activación por voz «Eco, …» con Vosk y el borde azul. |
| `VolumeKeys.kt` | Doble toque a subir volumen. |
| `Multimedia.kt` | **Nuevo:** detecta si otra app (YouTube, TikTok, música, juego) suena por el altavoz, para no grabar ese audio. |
| `ReunionesActivity.kt` | Lista de reuniones y lectura de la **crónica** de cada una. |
| `PendientesActivity.kt` | **Nuevo:** ver, marcar y agregar pendientes desde el teléfono. |
| `Emergencia.kt`, `EmergenciaActivity.kt`, `EnvioWhatsapp.kt` | Pantalla «¿Estás bien?» y envío de alerta por WhatsApp (servicio de accesibilidad) o SMS. |
| `EcoWidget.kt`, `EcoTile.kt` | Widget de inicio y botón rápido. |
| `Updater.kt` | La app se actualiza sola: la laptop baja el APK nuevo de GitHub y el teléfono ofrece «Actualizar». |
| `Wav.kt` | Escribe los WAV. |

Dependencias de la app: Vosk (`com.alphacephei:vosk-android`), JNA, y el escáner de QR de Google Play Services. Kotlin 2.0.21, minSdk 26.

---

## 4. Cómo funciona el flujo

1. El teléfono guarda un clip (WAV) o una parte de reunión (`.m4a`) con un JSON de metadatos (hora de inicio, segundo en que toqué Guardar, ubicación, si fue por voz, y ahora los tramos en que sonaba un video).
2. Lo sube con **`POST /subir`** y la cabecera **`X-Eco-Token`**. Si la laptop está apagada o lejos, espera en el teléfono y se sube después. Fuera de casa uso **Tailscale** (dirección fija `100.x.y.z`).
3. La laptop **transcribe con faster-whisper**, le pasa el texto a la **IA**, que devuelve título, resumen, importancia, **tareas** (con fecha/hora), **datos para no olvidar** e **ideas**.
4. Se guarda en **SQLite** (`datos/`), se escriben **notas Markdown** (`notas/`, una por día más `Pendientes.md`; se puede apuntar a una bóveda de Obsidian) y me llega por **Telegram**.
5. Los pendientes **no se borran al cambiar el día**: solo cuando los marco. Los que tienen fecha van a un calendario «Eco» de **Google Calendar** y me avisan por Telegram.

### Rutas HTTP principales del servidor
- Del teléfono: `/subir`, `/latido`, `/estado`, `/alerta`, `/app/version`, `/app/voz`, `/reuniones`, `/reunion`, `/instalar`.
- Del panel y también del teléfono (con token): `/api/estado`, `/api/dias`, `/api/momentos`, `/api/momento`, `/api/momento/borrar`, `/api/pendientes`, `/api/recordar`, `/api/pendiente` (agregar), `/api/tarea` (marcar), `/api/item/fecha`, `/api/preguntar`, `/api/foto`, `/api/clase`, `/api/google`, `/api/github`, `/api/respaldo`, `/api/telegram`, `/api/conectar`.
- **Seguridad:** desde fuera de la laptop todo exige `X-Eco-Token`; lo que cambia datos (POST) exige además la cabecera `X-Eco-Panel: 1`. El bot de Telegram solo responde a mi `chat_id`.

### Secciones de `config.toml`
`[usuario]`, `[servidor]` (puerto 8765, token), `[whisper]`, `[ia]`, `[telegram]`, `[notas]`, `[sesiones]`, `[respaldo]`, `[peligro]`, `[salud]`, `[google]`, `[github]`.

---

## 5. Modelos de IA (configuración actual)

- **Transcripción:** Whisper **`large-v3-turbo`** con `beam_preciso = 5` y **`siempre = true`** (nunca cambia a uno más rápido, ni con batería ni con cola larga). `liberar_min = 3` suelta la memoria entre partes para que quepa la IA grande. Hay `palabras = [...]` para que escriba bien los nombres (ej. «Steven»).
- **IA:** **Ollama local**, `ollama_mejor = "qwen3.5:9b"` con **`ollama_siempre = true`**, `ollama_espera_s = 3600`, `ollama_contexto = 12288`. De reserva, `qwen2.5:3b`. Si falta el modelo, Eco lo baja solo (`ollama pull`).
- Otros modelos de Ollama: `qwen2.5vl:3b` para **leer fotos** y `embeddinggemma` para **búsqueda por significado**.
- Existe la opción `proveedor = "claude"` (API de Anthropic), pero uso Ollama porque quiero todo gratis y local.
- En `eco_servidor.py`, la elección la hacen `elegir_modelo()` (Whisper) y `modelo_chat()` (Ollama).

---

## 6. Todas las funciones que ya existen

**Momentos y notas**
- Guardar momento (dashcam), por voz, doble toque de volumen, widget, notificación, botón rápido.
- Notas de voz y **fotos por Telegram** (lee la pizarra o el cuaderno y saca tareas y fechas).
- Notas rápidas escribiéndole al bot («examen de física el martes»).
- Editar y borrar momentos desde el panel (título, resumen, importancia, tareas, tipo, fechas).

**Modo reunión (teléfono)**
- Graba por horas hasta que lo detengo; sube una parte cada 10 minutos (~15 MB/hora).
- **Crónica narrada:** al terminar, la IA me cuenta **toda la reunión como una charla**, no como puntos sueltos: un título por tema, todo explicado, los acuerdos y los silencios («hubo un momento de silencio de casi un minuto»). Whisper añade marcas `[HH:MM]` y `[silencio de X]` para poder contarlo. Se narra por bloques de 1200 palabras con contexto del bloque anterior.
- La crónica llega por **Telegram** (en varios mensajes, después del resumen), se ve en el **panel** y en la app (**Ver mis reuniones**), con notificación «Tu reunión ya está lista».
- Opciones en `[sesiones]`: `cronica_reunion = true`, `cronica_clase = false`, `silencio_marca_s = 20`, `marca_hora_s = 120`.

**Modo clase (laptop)**: graba el audio de la laptop, transcribe cada 10 minutos, al final manda tareas, fechas y temas de examen; se corta solo tras 20 minutos de silencio.

**Pregúntale a Eco**: en Telegram (con «?») o en el panel. Busca por palabras y por significado, y dice de dónde lo sacó.

**Telegram**: cada momento analizado, resumen de la mañana a las 6:30, aviso 1 hora antes de lo que tiene hora, aviso a las 7:00 de lo que solo tiene fecha, resumen a las 9 pm. Comandos: `/hoy`, `/semana`, `/pendientes`, `/hecho 12`, `/buscar …`.

**Google**: Classroom (trae tareas y anuncios con fechas de examen, revisa cada 20 min, avisa de tareas nuevas) y Calendar (calendario «Eco» propio). Uso un cliente OAuth «App de escritorio» con mi Gmail personal y me conecto con la cuenta del colegio.

**Emergencia «¿Estás bien?»**: si un momento suena a peligro (primero palabras clave, luego la IA lo confirma), el teléfono pregunta. **Nunca se envía nada solo**: hay que mantener presionado el botón rojo 2 segundos. Envía mi ubicación por WhatsApp (automático con accesibilidad) y SMS (también sin internet). Hasta 5 contactos que viven solo en el teléfono. Botones Llamar y 911.

**Otros**: respaldo diario ZIP en `OneDrive\Eco respaldos` (guarda 14, sin claves); alertas de salud por Telegram (Ollama caído, Google desconectado, teléfono sin reportarse 3 h, audios atascados, poco disco); pausa por batería al 20 %; conexión del teléfono con **QR**; la app **se actualiza sola** desde la laptop (token de GitHub de solo lectura para Actions).

**Eco para otra persona (mi abuelo)**: un segundo Eco en mi misma laptop (puerto 8766, su propio token, su propio bot de Telegram, sus propios datos). Él se conecta por Tailscale compartido. Tiene momentos, recordatorios y emergencia, pero no Classroom ni Calendar. Su computadora tiene solo 4 GB de RAM, por eso usa la mía.

**Privacidad**: el audio solo vive en RAM; se crea un archivo solo cuando lo pido; se borra del teléfono al subir y de la laptop al transcribir (`guardar_audio = false`); por defecto se guardan las notas, no la transcripción completa (`guardar_transcripcion = false`); nunca se anotan contraseñas, códigos ni tarjetas.

---

## 7. Lo último que se hizo (noviembre 2026)

1. **Crónica de reuniones** en el servidor, el panel, Telegram y la app (`ReunionesActivity`).
2. **Siempre el mejor modelo**: opciones `whisper.siempre` y `ia.ollama_siempre`; Whisper `large-v3-turbo` y Ollama `qwen3.5:9b`; descarga automática del modelo de Ollama.
3. **No grabar videos ni música del propio teléfono** (el micrófono oía el altavoz):
   - En la app, `Multimedia.kt` detecta cuando otra app suena por el altavoz (no con audífonos). Mientras suena, el búfer graba **silencio** y se apuntan los tramos en los metadatos (`multimedia_ms`, `filtrar_multimedia`).
   - En el modo reunión no se corta la grabación: la laptop **quita los segmentos de Whisper** que caen en esos tramos y deja la marca `[sonaba un video o música]`, que la crónica menciona en una línea.
   - Si un momento era solo un video, no se guarda. La IA también tiene la instrucción de ignorar audio que suene a video, anuncio, TV o música.
   - Interruptor en la app: «No grabar videos ni música del teléfono» (encendido por defecto).
4. **Panel rediseñado a pantalla completa**: tres columnas de lado a lado (Momentos, Pendientes, Eco/ajustes), cada una baja por su cuenta (la página no se desplaza); en pantallas chicas son pestañas. **Pendientes agrupados** en Vencidos, Hoy, Próximos y Sin fecha, con filtros por urgencia y conteo, filtro por texto, grupos plegables y dos columnas en pantallas anchas. Herramientas nuevas: **Copiar lista** (checklist), **Copiar el día** (Markdown) y **atajos de teclado** (`/` buscar, `P` preguntar, `N` nuevo pendiente, `←` `→` días, `T` hoy).
5. **Pendientes en el teléfono** (`PendientesActivity.kt`): botón «Ver mis pendientes»; los mismos grupos y filtros; tocar una tarea la marca o desmarca; caja para agregar con fecha y hora opcionales.

Los dos últimos commits en GitHub son: «Panel a pantalla completa, Pendientes agrupados y no grabar videos del teléfono» y «App: pantalla de Pendientes (ver, marcar y agregar desde el teléfono)».

---

## 8. Lo que falta o está pendiente de confirmar

- **Probar en mi Honor X7a** la pantalla de Pendientes y el filtro de videos (no se han probado en un teléfono real). Revisar que GitHub Actions haya compilado en verde e instalar el APK nuevo.
- Medir cuánto tarda de verdad Whisper `large-v3-turbo` y `qwen3.5:9b` en mi CPU con una reunión larga.
- Límite conocido del filtro de videos: si hablo mientras suena un video por el altavoz, eso tampoco se guarda; un video en otro aparato (tele, otra laptop) solo lo filtra la IA, que puede fallar.
- **Ideas de herramientas nuevas que quedaron propuestas** (quiero seguir agregando cosas útiles):
  1. Resumen semanal por Telegram cada domingo.
  2. Posponer pendientes con botones «mañana» y «próxima semana» (panel y Telegram).
  3. ~~Pendientes en el celular~~ (ya hecho).
  4. «Personas»: juntar todo lo relacionado con alguien («¿qué le debo a Steven?»).
  5. Detectar pendientes repetidos y ofrecer unirlos.
- Del README («Lo que viene»): registro de ubicación del día con mapa; modo «siempre escuchando» opcional.

---

## 9. Reglas para trabajar en este proyecto

- **No rompas lo que ya funciona.** Antes de cambiar algo, lee el código relacionado (son archivos grandes: busca la función exacta).
- **Respeta el estilo**: nombres de funciones y comentarios en **español**, mensajes para mí en español claro, la app hecha en código (sin XML de interfaz), el panel en un solo archivo.
- Usa la paleta y el estilo actuales del panel y la app (fondo `#0A0A12`, superficies `#14141F`/`#1C1C2A`, borde `#2A2A3D`, texto `#EEEEF6`, acento violeta `#6B5BF5`/`#B8AEFF`, rojo `#FF5C7A`, ámbar `#FFB547`, verde `#3DDC97`).
- **Nunca pongas claves en el código ni en el repo** (`config.toml`, tokens de Telegram, Google, GitHub). Usa `config.example.toml` para documentar opciones nuevas.
- Cuando agregues una opción, ponla en `DEFAULTS` del servidor, en `config.example.toml` y en el `README.md`.
- No puedo compilar la app en mi laptop: **GitHub Actions la compila**. Revisa bien el Kotlin (que sea compatible con minSdk 26) porque un error rompe el APK.
- Cuando termines, dime qué cambió en pocas líneas y dame los **comandos de git** para subirlo desde `C:\Eco` en PowerShell.

Con esto ya sabes todo. Mi primera petición es: **[escribe aquí lo que quieres que haga]**.
