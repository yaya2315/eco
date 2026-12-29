# Eco · tu memoria de bolsillo

Eco escucha en tu teléfono y guarda **solo los momentos que tú le pides**. Tu laptop los convierte en notas, tareas y recordatorios.

```
 Honor X7a                        Laptop HP (Ryzen 5)                  Tú
 ┌──────────────────────┐  Wi-Fi  ┌───────────────────────────┐   ┌──────────────────────────┐
 │ Búfer de 3 min en RAM │ ──────▶ │ Whisper  → transcribe      │ ─▶│ Notas .md (Obsidian)      │
 │ "Guardar momento"     │         │ IA       → tareas, datos   │   │ Telegram: avisos,         │
 │ = 3 min antes + 1 después       │ SQLite   → recordatorios   │   │ recordatorios y resumen   │
 └──────────────────────┘         └───────────────────────────┘   └──────────────────────────┘
```

**Modo dashcam:** el micrófono llena un búfer en memoria que se sobrescribe solo. Nada se guarda en disco hasta que tocas **Guardar momento**. En ese momento Eco guarda los últimos 3 minutos y graba 1 minuto más. Las dos duraciones se ajustan desde la app.

Puedes guardar un momento desde cuatro lugares:

- el botón grande de la app;
- el **widget** de la pantalla de inicio;
- la notificación;
- el **botón rápido** del panel, que funciona incluso con la pantalla bloqueada.

Si lo tocas otra vez mientras guarda, alarga el momento.

---

## Qué hay en el proyecto

| Carpeta | Qué es |
|---|---|
| `android/` | App Android en Kotlin, sin librerías extra. |
| `servidor/` | Servidor en Python para la laptop: Whisper, IA, notas y bot de Telegram. |
| `.github/workflows/apk.yml` | Compila el APK en la nube de GitHub cada vez que haces push. Así no necesitas instalar Android Studio. |

---

## Puesta en marcha (unos 30 minutos)

### 1. Sube el proyecto a GitHub

1. Crea un repositorio **privado** llamado `eco` en github.com. No le agregues README.
2. Abre una terminal en la carpeta `eco` y ejecuta lo siguiente, cambiando `TU_USUARIO` por tu usuario de GitHub:

```bash
git init
git add .
git commit -m "Eco v1: app modo dashcam + servidor de la laptop"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/eco.git
git push -u origin main
```

> El repo tiene que ser privado: incluye la llave con la que se firma tu APK.

### 2. Descarga el APK

1. En GitHub, entra a la pestaña **Actions** y abre **Construir APK de Eco**. Tarda unos 4 minutos.
2. Cuando termine, abajo aparece **Artifacts → Eco-apk**. Descárgalo y descomprímelo.
3. Pasa `app-debug.apk` al teléfono por cable, Drive o mandándotelo por Telegram.

### 3. Instala en el Honor

1. Abre el APK. Si el teléfono lo pide, permite **instalar apps desconocidas** para esa app.
2. Abre Eco y acepta los permisos de **micrófono, notificaciones y ubicación**. La ubicación es opcional.
3. Toca **Batería** dentro de la app y acepta. Luego, en los ajustes del Honor:
   **Ajustes › Batería › Inicio de aplicaciones › Eco** → apaga *Gestionar automáticamente* y deja las tres opciones encendidas.
   Si te saltas este paso, MagicOS va a cerrar Eco a media mañana.
4. Agrega el botón rápido: desliza el panel hacia abajo, toca el **lápiz** (editar) y arrastra **Guardar momento** a tus botones.

### 4. Prepara la laptop

1. Instala **Python 3.12** desde python.org y marca *Add python.exe to PATH*.
2. Dentro de `servidor/`, haz doble clic en **`instalar.bat`**. Instala todo y crea tu `config.toml`.
3. Abre `config.toml` y llena estos campos:
   - `token`: una clave larga que inventes. Es la misma que vas a escribir en la app.
   - La sección `[ia]`: lee el paso 5.
   - La sección `[telegram]`: lee el paso 6.
4. Clic derecho en **`abrir_firewall.bat`** → *Ejecutar como administrador*. Solo hay que hacerlo una vez.
5. Para revisar que todo esté bien, abre una terminal en `servidor/` y ejecuta `iniciar.bat --probar`.
6. Para encender Eco, haz doble clic en **`iniciar.bat`**. Te va a mostrar algo como `Dirección para la app: 192.168.1.50:8765`.
7. En la app del teléfono, escribe esa **dirección** y el **token**, y toca **Probar**.

> **Consejo:** la IP de la laptop cambia cuando cambias de red. Para tener una dirección fija que funcione en cualquier red, sigue el paso 7 (Tailscale).

La primera vez que llegue un audio, Whisper descarga el modelo `small` (unos 500 MB). Después ya no necesita descargar nada.

### 5. Elige la IA

**Opción A: Claude** (recomendada). Entiende mucho mejor el contexto y resuelve bien fechas como "el viernes".
- Crea una API key en la Claude Console (console.anthropic.com) y pégala en `claude_api_key`.
- Se cobra por uso. Con Haiku cada momento cuesta muy poco, pero no es gratis, así que pon un límite de gasto en la consola.
- Ten en cuenta que el **texto** transcrito sale a internet. El audio no.

**Opción B: Ollama** (todo se queda en tu laptop y es gratis).
- Instálalo desde ollama.com y ejecuta `ollama pull qwen3.5:4b` (unos 3 GB). Si no lo tienes, Eco usa `qwen2.5:3b`, que entiende bastante menos.
- En `config.toml` pon `proveedor = "ollama"`.
- Es más lento en tu Ryzen que en la nube, pero nada sale de tu casa.

**Opción C: Gemini** (rápido y con capa gratis, de Google).
- En aistudio.google.com toca **Get API key › Create API key** y cópiala.
- En `config.toml`, sección `[ia]`: `proveedor = "gemini"` y la clave en `gemini_api_key`. Reinicia Eco y prueba con `python eco_servidor.py --probar`.
- La capa gratis tiene **límite de pedidos por minuto y por día** (Google lo cambia seguido; el tuyo lo ves en aistudio.google.com/rate-limit). Eco espacia los pedidos, y si se acaba el cupo del día o no hay internet, **sigue solo con Ollama**: no se pierde nada. Por eso conviene dejar Ollama instalado.
- Ten en cuenta: en la capa gratis Google puede usar lo que le mandas para mejorar sus productos. Sale a internet el **texto** de tus momentos y reuniones (el audio no; las fotos se leen en la laptop).

**Las dos a la vez: Ollama para todo y Gemini solo para preguntar a tus reuniones.** Transcribir y anotar sigue en la laptop; cuando abres una reunión o clase ya grabada y le haces preguntas, responde Gemini en segundos, leyendo la transcripción completa (con Ollama solo lee unos pedazos). Si Gemini no responde, contesta Ollama como siempre. En `config.toml`:

```toml
[ia]
proveedor = "ollama"
gemini_api_key = "…"          # tu clave de aistudio.google.com
gemini_preguntas = true
```

Así solo sale a internet la reunión a la que le preguntas, y solo cuando le preguntas. Cada pregunta gasta un pedido del cupo gratis.

**Tú eliges quién responde.** Encima de donde escribes la pregunta (en el panel y en la app) está **Responde**:
- **Gemini — rápida y corta:** en segundos, directo y listo para decirlo.
- **Gemini — detallada:** también en segundos, pero a fondo: la respuesta directa y después, por secciones, los detalles, el porqué, nombres, cifras, fechas, acuerdos y lo que quedó pendiente (de 300 a 700 palabras, según cuánto se habló del tema). Necesita la app **1.3.32** o más nueva para verse bien en el teléfono.
- **Ollama — larga y ordenada:** en tu laptop; tarda unos minutos, pero responde completo, con viñetas.

Cada respuesta dice quién la dio («Eco · Gemini · 10:31»). Si elegiste Gemini y no pudo (sin internet o sin cupo), responde Ollama y lo verás anotado. Eco recuerda lo que elegiste.

**Siempre el mejor modelo (sin importar cuánto tarde).** Por defecto Eco cambia solo a uno más rápido y peor cuando la laptop va con batería, hay mucha cola o el modelo bueno todavía no está bajado. Para que **nunca** lo haga, en `config.toml`:

```toml
[whisper]
modelo_preciso = "large-v3"   # el Whisper más preciso (se baja solo la primera vez, ~3 GB)
beam_preciso = 5
siempre = true                # nunca cambia a uno rápido
liberar_min = 3               # suelta la memoria entre partes para que quepa la IA

[ia]
proveedor = "ollama"
ollama_mejor = "qwen3.5:9b"   # ollama pull qwen3.5:9b
ollama_siempre = true         # nunca usa el modelo de reserva; si falta, Eco lo baja solo
ollama_espera_s = 3600        # un modelo grande en CPU tarda más en cada respuesta
ollama_contexto = 12288
```

Con `siempre = true`, si no hay internet para bajar el modelo, el audio espera en cola y se reintenta: nunca se transcribe con uno peor.

### 6. Conecta Telegram

1. En Telegram, abre **@BotFather**, escribe `/newbot` y ponle un nombre. Copia el **token** que te da y pégalo en `[telegram] token`.
2. Reinicia Eco y escríbele `/start` a tu bot. Te va a responder con tu **chat_id**.
3. Pega ese número en `[telegram] chat_id` y reinicia Eco otra vez.

Más fácil: con el token puesto, en el panel la fila **Telegram** muestra **Conectar Telegram**. Ábrelo, toca **Iniciar** y listo (no hay que copiar el chat_id).

### 7. Dirección fija con Tailscale (recomendado)

Tailscale crea una red privada entre tu laptop y tu teléfono. La laptop recibe una dirección `100.x.y.z` que **no cambia nunca**, y funciona aunque estén en redes distintas, incluso con datos móviles.

1. **Laptop:** descarga Tailscale desde tailscale.com/download, instálalo e inicia sesión (con Google, por ejemplo).
2. **Teléfono:** instala Tailscale desde la Play Store, inicia sesión **con la misma cuenta** y actívalo.
3. Vuelve a correr **`abrir_firewall.bat`** como administrador (abre el puerto solo para tus dispositivos de Tailscale).
4. Enciende Eco: la ventana te muestra la dirección fija `100.x.y.z:8765`. Ponla en la app y toca **Probar**.
5. Para que no se desconecte:
   - en el Honor: **Ajustes › Batería › Inicio de aplicaciones › Tailscale**, apaga *Gestionar automáticamente* y deja las tres opciones encendidas;
   - activa **VPN siempre activada** para Tailscale (Ajustes › Más conexiones › VPN › ⚙ junto a Tailscale).

Solo tus dispositivos con tu cuenta pueden entrar a esa red. Eco además sigue pidiendo tu token.

### 8. Eco siempre encendido + tu panel

Haz doble clic en **`instalar_inicio.bat`** y acepta el permiso de administrador. Eso:

- instala lo que necesita la app de Eco;
- hace que Eco **encienda solo** cada vez que inicias sesión en Windows, sin ventana negra, y que se reinicie solo si se cae;
- ajusta la energía para que, **conectada a la corriente**, la laptop no se duerma ni con la tapa cerrada (con batería se comporta como siempre);
- crea el acceso directo **Eco** en el escritorio y en el menú Inicio;
- lo enciende de una vez.

Eco vive junto al reloj (ícono de anillos). Clic → abre tu **panel**; clic derecho → carpeta de notas, registro o **Apagar Eco**.

**El panel** (`http://localhost:8765`) muestra la línea de tu día, cada momento con sus tareas, datos e ideas, tus pendientes, una búsqueda en todo lo guardado y el estado de Eco. También lo puedes abrir desde el celular con Tailscale: `http://100.x.y.z:8765` y tu token.

**Pendientes que no se borran.** La columna *Pendientes* junta lo que tienes por hacer de **todos** los días, y abajo, en *Para recordar*, lo que dijiste para no olvidar (de tus momentos, notas de voz y fotos; lo de clases y anuncios se queda en su momento). Nada se va al cambiar el día: solo cuando lo marcas. Puedes escribir un pendiente nuevo arriba y, con el ícono del calendario, ponerle fecha y hora a cualquiera; con fecha, va a tu Google Calendar y te llega el aviso por Telegram. Las deudas ("le debo 10 dólares a Steven") cuentan como pendientes.

> Si la laptop está **dormida o apagada**, no puede recibir nada: los momentos esperan en el teléfono y se suben solos cuando la enciendes.

Para quitarlo: **`desinstalar_inicio.bat`**. Tus notas y datos no se tocan.

### 9. Modo clase, modo reunión, preguntas y respaldo

**Modo clase y reunión (laptop).** Graba lo que suena en la laptop (Meet, Zoom, Teams), no tu micrófono. En el panel (y en el ícono de la bandeja) eliges si es una **clase** o una **reunión**, y Eco recuerda lo último que elegiste: una reunión se guarda y se trata igual que la del teléfono (crónica completa, **puntos clave** al principio, acuerdos, tareas, transcripción y Telegram), y aparece en *Mis reuniones y clases* de la app. Una clase deja tareas, fechas y temas de examen.
- Empieza desde el panel (**Grabar la clase**, con nombre opcional) o con clic derecho en el ícono › **Grabar la clase**.
- Cada 10 minutos Eco transcribe lo grabado; al terminar te manda por Telegram las tareas, fechas y temas de examen.
- Si pasan 20 minutos en silencio, se termina sola.
- La transcripción completa queda en `notas/transcripciones/`.

**Modo reunión (teléfono).** En la app, despliega **Reuniones y pendientes** y toca **Iniciar modo reunión**: graba por horas hasta que tocas **Terminar reunión** (en la app o en la notificación).
- Usa unos 15 MB por hora y sube una parte cada 10 minutos, así que la laptop va adelantando el trabajo.
- Mientras dura la reunión, el botón de momentos se apaga: la reunión ya lo graba todo.
- **Crónica:** al terminar, la IA de la laptop te cuenta toda la reunión como una charla, no como puntos sueltos: un título por tema, todo lo que se habló explicado, los acuerdos y los silencios ("hubo un momento de silencio de casi un minuto"). Eco anota la hora y las pausas de 20 s o más en la transcripción para poder contarlo. Te llega completa por Telegram (después del resumen, en uno o varios mensajes), y queda en `notas/transcripciones/`, en el panel y en el teléfono.
- **En el teléfono:** cuando la laptop termina de contártela, llega una notificación "Tu reunión ya está lista". Tócala, o despliega **Reuniones y pendientes** y abre **Mis reuniones y clases**, para leerla y compartirla. La lista y la crónica se piden a la laptop, así que necesitas estar en tu red o en Tailscale.
- **Pendientes en el teléfono:** en la pantalla de Eco, despliega **Reuniones y pendientes** y toca **Ver mis pendientes**: muestra lo mismo que la columna Pendientes del panel, agrupado en Vencidos, Hoy, Próximos y Sin fecha. Toca una tarea para marcarla (o desmarcarla) y usa la caja de arriba para agregar una, con fecha y hora si quieres. También se pide a la laptop: necesitas tu red o Tailscale.
- En `config.toml`, sección `[sesiones]`: `cronica_reunion` (por defecto `true`), `cronica_clase` (`false`), `puntos_clave` (`true`: una lista de puntos clave antes de la crónica), `tipo_laptop` (`"clase"` o `"reunion"`: lo que graba la laptop si no eliges), `silencio_marca_s` (20) y `marca_hora_s` (120). Cuesta más IA que un resumen: una reunión de una hora son varias llamadas largas.

**Pregúntale a Eco.**
- En Telegram, escribe una pregunta con signo de interrogación: *¿Qué dejó de tarea el profe de física?*
- En el panel, cambia a **Preguntarle a Eco** arriba a la derecha.
- Eco busca en todo lo guardado (momentos, clases, reuniones) y te dice de dónde lo sacó.

**Conectar el teléfono con un QR.** Así no escribes la dirección ni el token a mano:
1. En la laptop, abre el panel y toca **Conectar el teléfono con un QR**, o usa clic derecho en el ícono › **Conectar el teléfono (QR)**.
2. En la app, en **Tu laptop**, toca **Escanear código QR** y apunta al código.

La app se queda con la dirección fija de Tailscale (o la del Wi-Fi si no tienes Tailscale) y prueba la conexión sola.
- El código lleva tu token: solo se muestra en la pantalla de la laptop. No le tomes foto.
- El escáner es el de Google Play Services, así que no pide permiso de cámara; la primera vez necesita internet para bajarse.

**Respaldo diario.** Una copia ZIP de tus notas y tu base de datos en `OneDrive\Eco respaldos`; guarda las últimas 14.
- Necesitas tener **OneDrive** iniciado en la laptop.
- En el panel ves cuándo fue la última copia y puedes hacer una al momento con **Respaldar ahora**.
- Tus claves (`config.toml`, Google y GitHub) no se copian a la nube.

**Notas de voz y fotos por Telegram.**
- Mándale una **nota de voz** al bot: Eco la transcribe y la anota igual que un momento. Sirve para dictarte cosas ("mañana llevar la bata").
- Mándale una **foto** de la pizarra, del cuaderno o de la hoja de tareas: Eco lee el texto, saca las fechas y tareas, y guarda la foto en `notas/fotos/`. Si escribes algo junto a la foto, también lo toma en cuenta.
- Con Ollama, leer fotos necesita un modelo de visión. Instálalo una vez en PowerShell:
  ```
  ollama pull qwen2.5vl:3b
  ```
  En tu Ryzen tarda uno o dos minutos por foto. Si falta el modelo, Eco te avisa por Telegram y guarda la foto para leerla después.

**Tres avisos al día.** Te llegan por Telegram, aunque no tengas nada pendiente:
- **8:00 de la mañana:** lo de hoy, los exámenes y entregas de la semana, lo que se te pasó y lo que viene.
- **12:00 del mediodía:** lo que te falta hoy, lo de mañana y lo que se te pasó.
- **8:00 de la noche:** cómo estuvo tu día y lo que queda por hacer.

Si la laptop estaba dormida, el aviso te llega cuando despierte: el de la mañana hasta las 12:00, el del mediodía hasta las 8 de la noche y el de la noche hasta la medianoche. Las horas se cambian con `hora_manana`, `hora_mediodia` y `hora_resumen` en `config.toml` (los dos primeros se apagan con `""`). En cualquier momento: `/semana`.

**Editar y borrar desde el panel.** Toca el lápiz junto al título de un momento:
- cambia el título, el resumen y la importancia;
- edita, cambia de tipo (tarea, para no olvidar, idea), agrega o quita renglones, y ponle fecha y hora a las tareas: el aviso se recalcula solo;
- **Borrar momento** lo quita con sus tareas, foto y transcripción (pide confirmación).

Atajos: `Ctrl + Enter` guarda, `Esc` cancela.

**Widget.** Mantén presionada la pantalla de inicio › **Widgets** › **Eco**. Muestra si Eco está escuchando y tiene un botón grande de **Guardar momento** (o *Encender* / *Reanudar*, según cómo esté).

**Doble toque a subir volumen.** Con Eco escuchando, exactamente dos toques rápidos a **subir volumen** guardan un momento con la pantalla apagada o bloqueada y el teléfono en la bolsa. Sientes la misma vibración corta y el volumen vuelve a donde estaba. Un toque, tres o el botón sostenido suben el volumen como siempre. Para que Android le pase los botones con la pantalla apagada, Eco reproduce silencio absoluto mientras escucha y el teléfono está bloqueado (gasta un poquito más de batería). **Con el teléfono desbloqueado se pausa**, porque ese silencio puede hacer que WhatsApp no reproduzca los stickers con sonido; ahí usa el widget, la notificación o la voz (dentro de la app de Eco sí funciona, para probarlo). Si el volumen multimedia está al máximo, Eco lo baja 2 pasos mientras no suena nada y te los devuelve apenas desbloqueas o pones música. Mientras suena música o un video, y durante llamadas, se pausa. Se apaga en la app, en el ícono del cronómetro; debajo del interruptor te dice qué vio cuando lo pruebas.

**Alertas de salud.** Cada 5 minutos Eco revisa sus piezas y te avisa por Telegram (una vez, y otra si sigue igual 12 horas después) cuando:
- Ollama no responde o le falta un modelo;
- Google se desconectó o Classroom/Calendar fallan;
- el teléfono lleva 3 horas sin reportarse (salvo que lo hayas apagado tú);
- hay audios sin procesar desde hace más de 2 horas;
- queda poco espacio en la laptop o el respaldo lleva días fallando.

Cuando se arregla, te dice «✅». De 22:00 a 6:30 las alertas esperan a la mañana. Las mismas alertas salen arriba en el panel.

**Whisper más preciso con corriente.** Con la laptop enchufada, Eco transcribe con el modelo `medium` (más preciso, más lento); con batería, o si hay mucho en cola, usa el rápido (`small`). La primera vez baja `medium` solo (~1.5 GB).

**Preguntas por significado.** «Pregúntale a Eco» busca por palabras y también por significado: si preguntas por «energía», encuentra la clase de «trabajo y potencia». Necesita un modelo chico de Ollama (una vez, en PowerShell):
```
ollama pull embeddinggemma
```
En la búsqueda del panel, si hay pocos resultados exactos, salen también los parecidos (con la etiqueta *Parecido*).

**Pausa por batería.** Con **20 %** de batería y sin cargador, Eco deja de escuchar solo y te lo dice en la notificación. Vuelve solo cuando conectas el cargador (o pasa del 25 %). Si lo necesitas igual, toca **Reanudar**. El modo reunión no se corta: si lo iniciaste, sigue grabando.

### 10. Classroom y Google Calendar

Eco trae tus tareas de **Classroom** a tus pendientes (con su fecha, aviso y enlace para abrirlas) y pone tus pendientes con fecha en un calendario **«Eco»** de Google Calendar. Solo lee Classroom; en Calendar solo toca su propio calendario.

**Una sola vez, la llave en Google Cloud (unos 5 minutos):**

1. Entra a **console.cloud.google.com** con tu **Gmail personal** (las cuentas del colegio a veces no dejan crear proyectos). Arriba, **Seleccionar proyecto › Proyecto nuevo** → nombre `Eco` → **Crear**.
2. Menú › **APIs y servicios › Biblioteca**. Busca y **habilita** estas dos:
   - **Google Classroom API**
   - **Google Calendar API**
3. Menú › **Google Auth Platform** (o *Pantalla de consentimiento de OAuth*) › **Comenzar**:
   - nombre de la app: `Eco`; correo de asistencia: tu Gmail;
   - público: **Externo**;
   - correo de contacto: tu Gmail → **Crear**.
4. En **Público**, toca **Publicar app** y confirma. Si la dejas «en prueba», Google te desconecta cada 7 días.
5. En **Clientes**, toca **Crear cliente**:
   - tipo de aplicación: **App de escritorio**; nombre: `Eco laptop`;
   - **Crear** → **Descargar JSON**.

**Conectar:**

1. En la laptop, abre el panel. En **Classroom y Calendar**, arrastra el archivo `.json` que bajaste (o tócalo para elegirlo).
2. Toca **Conectar con Google** y entra con tu **cuenta del colegio**.
3. Si aparece *«Google no verificó esta app»*: **Configuración avanzada › Ir a Eco**. La app es tuya y nadie más la usa.
4. Marca todas las casillas y toca **Continuar**. Te llega un mensaje a Telegram con tus clases y tareas.

A partir de ahí:
- Eco revisa Classroom cada 20 minutos y te avisa por Telegram de cada tarea nueva. Si el profe cambia la fecha, se actualiza; cuando la entregas, se marca como hecha.
- Las tareas de Classroom no se copian al calendario «Eco», porque Classroom ya las pone en tu calendario del colegio.
- **Anuncios:** Eco lee los anuncios de la última semana de cada clase, descarta los saludos y saca las fechas de exámenes y entregas que el profe avisa ahí (también en inglés). Cada anuncio útil queda como un momento «Anuncio de Classroom» y te llega por Telegram. Si al conectar no diste ese permiso, el panel te pide volver a conectar.

> **Si el colegio lo bloquea**, Google dice que tu institución no permite la app, o el panel dice que el colegio no deja leer Classroom. Eso lo decide el administrador del colegio. Puedes conectar tu **Gmail personal** para tener al menos el calendario.

### 11. La app se actualiza sola

Cada vez que GitHub compila una versión nueva de la app, **el teléfono te avisa solo** con una notificación: *«Hay una versión nueva de Eco»*. La toca y la instalas encima, sin perder nada. No tienes que entrar a GitHub ni pasar el APK a mano.

**Así funciona:**

1. Haces `git push` con cambios en la app. Actions la compila (unos 4 minutos) y la publica en *Releases*.
2. El teléfono revisa cada 15 minutos, aunque Eco no esté escuchando (y también cada vez que abres Eco). La baja **directo de internet**: no hace falta que la laptop esté prendida ni cerca.
3. Toca el aviso (o abre Eco) › **Actualizar**. La primera vez Android pide permitir *«instalar desde esta fuente»*: actívalo y vuelve.
4. Confirma **Actualizar**. Si Eco estaba escuchando, te deja un aviso para volver a encenderlo con un toque.

Si no la instalas, te lo recuerda cada 4 horas.

**Opcional: que también la baje la laptop.** Si la laptop tiene la versión nueva, el teléfono la prefiere (está en tu casa, baja más rápido) y la laptop te avisa por Telegram. Para eso necesita un permiso de GitHub de solo lectura, una sola vez:

1. En github.com, toca tu foto › **Settings › Developer settings › Personal access tokens › Fine-grained tokens › Generate new token**.
2. Llénalo así:
   - nombre: `Eco laptop`; vencimiento: 1 año;
   - **Repository access › Only select repositories** → `eco`;
   - **Permissions › Repository permissions › Actions: Read-only**.
3. **Generate token** y cópialo (empieza con `github_pat_`).
4. En el panel de la laptop, en **Eco en esta laptop › App del teléfono**, pégalo y toca **Guardar**. La laptop revisa cada 10 minutos.

> Esta versión de la app es la primera que se revisa sola en internet: si tu teléfono tiene una más vieja, actualízala una última vez como antes. Las siguientes llegan solas.

**A mano, si algo falla:** en el teléfono abre `github.com/yaya2315/eco/releases/latest`, toca **Eco-1.3.N.apk** e instálala encima. No pierdes tus ajustes ni tus contactos.

---

## Uso diario

- **Pasa algo importante:** toca *Guardar momento*. Vas a sentir una vibración corta.
- **Con la voz:** di **«Eco, recuérdame…»** (o «Eco, anota…», «Eco, haz…»). Mira la sección [Activar con la voz](#activar-con-la-voz-eco-recuérdame).
- **Subida:** con Tailscale, los momentos se suben solos desde donde estés mientras la laptop esté encendida. Sin Tailscale, se suben cuando el teléfono está en el mismo Wi-Fi que la laptop. También puedes tocar *Subir ahora*.
- **¿Necesitas uno ya? Ponlo primero.** Todo va en orden de grabación: primero se sube del teléfono y después la laptop lo transcribe y lo anota. Si hay varios esperando y necesitas uno antes:
  - **En el teléfono** (app 1.3.32 o más nueva): toca **Ver la fila y elegir qué va primero**, debajo de *Pendiente*. Ves lo que falta subir y lo que espera en la laptop; toca **Primero** en el que necesitas. Lo que eliges aquí también pasa primero en la laptop.
  - **En el panel:** cuando dice «Procesando un momento y N más en espera», toca **Elegir qué va primero**.
  - Si eliges una reunión o clase, pasan adelante todas sus partes, también las que todavía no llegan. Lo que ya se está transcribiendo termina primero (no se corta a la mitad). Lo último que eliges va antes que lo que elegiste antes.
- **Telegram:**
  - te manda cada momento ya analizado;
  - te avisa tres veces al día: a las **8:00 am** (hoy y la semana), a las **12:00** (lo que te falta) y a las **8:00 pm** (cómo estuvo tu día);
  - te avisa **1 hora antes** de lo que tiene hora. Lo que solo tiene fecha sale en el aviso de las 8:00 am.
- **Comandos del bot:**
  - `/hoy` — resumen de hoy;
  - `/semana` — lo que viene en los próximos 7 días;
  - `/pendientes` — lo que tienes por hacer;
  - `/hecho 12` — marca como hecha la tarea número 12;
  - `/buscar examen` — busca en todo lo guardado;
  - `/finanzas`, `/gasto 3.50 almuerzo`, `/ingreso 150 logo`, `/deshacer` — tu dinero (sección [Finanzas](#finanzas-lo-que-ganas-y-lo-que-gastas)).
- **Notas rápidas:** escríbele cualquier cosa al bot, por ejemplo *"examen de física el martes"*, y queda anotado con su fecha. También sirven una **nota de voz** o una **foto** de la pizarra.
- **Panel:** el acceso directo **Eco** o el ícono junto al reloj abren tu panel con todo lo guardado.
- **Notas en Markdown:** quedan en `servidor/notas/`, una por día más `Pendientes.md`. Si quieres verlas en Obsidian, apunta `carpeta` en `config.toml` a tu bóveda.

## Eco no estorba a tus otras apps

Mientras Eco escucha, el micrófono está ocupado. Por eso Eco **se pausa solo un momento** cuando otra app lo necesita, y vuelve a escuchar unos segundos después de que terminas. No tienes que apagarlo.

- **Otra app graba:** notas de voz de WhatsApp, videos con la cámara, la grabadora, el dictado del teclado. Eco suelta el micrófono al instante.
- **Llamadas y videollamadas:** normales, de WhatsApp, Meet, Zoom, Teams… Eco se pausa toda la llamada.
- **Abres una app que graba o suena:** WhatsApp, la cámara, Instagram, TikTok, Telegram, Snapchat y apps así. Así no ven el micrófono ocupado y te dejan grabar. Esto necesita un permiso extra: en la app de Eco toca **Dar «Acceso al uso»** y activa Eco en la lista. Sin ese permiso Eco igual se pausa cuando otra app graba y en llamadas, pero no sabe que abriste WhatsApp.
- **Sonidos de otras apps (stickers de WhatsApp):** al desbloquear el teléfono, Eco apaga el silencio que usa para el doble toque de volumen. No necesita permisos.

Mientras está en pausa, la notificación, el widget y la app dicen **«En pausa un momento»** y por qué. Nada de ese rato se guarda. Si una reunión está grabando, Eco **no** se pausa (para no cortarla). Lo apagas o lo enciendes en la app con **Pausar solo para no estorbar a otras apps**.

## Pregúntale a una reunión o clase

Eliges una reunión o clase ya grabada y le preguntas lo que quieras, **tal como te lo preguntaron a ti**: *«¿A qué edad entran al Campa Jóvenes?»*, *«¿Qué se acordó del retiro?»*, *«¿Dejaron tarea?»*. Eco busca en **toda la transcripción** los pedazos donde se habló de eso (por significado, no solo por palabras exactas), los junta con el resumen, los puntos clave y las tareas, y te da la respuesta **directa, lista para decirla o copiarla**. Debajo te muestra **a qué hora se dijo**: tócala y ves lo que se dijo en ese momento.

- **En la laptop:** en el panel, arriba, el apartado **Reuniones**. A la izquierda eliges la grabación (filtra por *Reuniones* o *Clases*, o búscala por nombre o fecha) y a la derecha conversas. También puedes tocar **Preguntarle a esta reunión** en cualquier reunión o clase de la línea del día.
- **En el teléfono:** **Reuniones y pendientes** › **Mis reuniones y clases** › elige una › **Preguntarle a esta reunión**. Arriba eliges *Reuniones* o *Clases*.
- **La conversación es una sola:** lo que preguntas en el teléfono lo ves en el panel y al revés. Recuerda lo que ya preguntaste, así que puedes seguir con *«¿y cuánto cuesta?»*. Con **Borrar conversación** empiezas de cero (la grabación y sus notas se quedan).
- **Si no se habló de eso, te lo dice** («En la reunión no se habló de eso») en vez de inventar. No sabe quién dijo cada cosa: la grabación no separa voces.
- **Cuánto tarda:** la IA corre en tu laptop (gratis y privada), así que cada respuesta tarda. Con tu reunión de 20 minutos tardó de 4 a 7 minutos mientras la laptop transcribía otra grabación; con la laptop desocupada es bastante menos. La pregunta se guarda al instante: puedes cerrar la pantalla y volver, la respuesta te espera ahí.
- Funciona con todo lo que se grabó como reunión o clase (laptop o teléfono). Si una grabación no guardó la transcripción, responde con el resumen y las notas.

En `config.toml`, sección `[chat]`: `activo` (`true`) y `fragmentos` (`3`): cuántos pedazos de la transcripción lee por pregunta. Más pedazos = respuestas con más contexto, pero más lentas.

## Apuntes en Notion

Eco puede dejar cada reunión (o clase) como una **página de apuntes de cuaderno** en tu Notion: arriba un resumen corto, luego los **puntos clave**, los **apuntes por tema** (frases cortas, como los tomarías a mano), lo que hay que **hacer** (con casillas para marcar), y datos e ideas. Opcionalmente, al final, desplegables con la crónica o la transcripción literal.

**Para conectarlo (una sola vez)**

1. Entra a [notion.so/profile/integrations](https://www.notion.so/profile/integrations) → **Nueva integración** (interna) → copia el **secreto**.
2. En Notion crea una base de datos para tus reuniones (por ejemplo «Reuniones y clases»). Ábrela, toca **···** → **Conexiones** y añade tu integración.
3. Copia la dirección de esa base de datos y, en tu `config.toml`, pon:

   ```toml
   [notion]
   token = "el secreto que copiaste"
   destino = "la dirección de la base de datos"
   ```

4. Reinicia Eco.

El token va **solo en `config.toml`** (no se sube a GitHub y no se lo pegues a nadie en un chat). Lo que se manda a Notion es el resumen, los puntos, los apuntes y las tareas; la crónica y la transcripción solo si activas `incluir_cronica` o `incluir_transcripcion`.

**Cómo funciona**

- Al terminar una **reunión**, Eco arma los apuntes (tarda unos minutos, usa tu IA local) y te avisa por Telegram con el enlace. Para que también se manden las clases: `tipos = ["reunion", "clase"]`.
- `/notion` en Telegram manda a Notion la última clase o reunión (o te da el enlace si ya está). `/notion otra` crea una copia nueva. Sirve para reintentar si Notion falló o para mandar algo grabado antes.
- Si algo falla (token, permisos, sin internet), Eco te lo dice por Telegram y no pierde nada: la reunión sigue guardada en Eco.

## Finanzas: lo que ganas y lo que gastas

Eco también lleva tu dinero. No se conecta a ningún banco ni pide contraseñas: solo guarda lo que tú anotas.

**Dónde está**

- **Panel de la laptop:** arriba, junto al nombre, cambia de **Memoria** a **Finanzas** (o toca la tecla `G` para anotar un gasto). Todo cabe en la pantalla sin deslizar: a la izquierda anotas, al centro están los números, la dona y la gráfica de líneas (pasa el mouse para ver cada día, semana o mes), y debajo una tarjeta con pestañas (Presupuestos, Metas, Pagos fijos, Consejos); a la derecha, los movimientos. Para abrirlo directo: `http://localhost:8765/#finanzas`.
- **Teléfono:** arriba de la app eliges **Eco** o **Finanzas** (igual que en el panel). En Finanzas: las pestañas *Gastos* e *Ingresos*, la dona del día, semana, mes o año con cada categoría debajo, el botón **+** para anotar, el **micrófono** para dictar y un menú lateral (☰) con Movimientos, Gráficos, Presupuestos, Metas de ahorro, Pagos de cada mes y Cuentas.
- **Telegram y voz:** escríbele o dile a Eco lo que pasó (abajo están los ejemplos).

**Qué tiene**

- **Cuentas separadas:** empiezas con *Personal* y *Empresa* (puedes cambiarles el nombre o agregar más, por ejemplo *Black Hole Code*). Una cuenta solo separa lo que anotas.
- **Día, semana, mes y año:** los mismos números para el periodo que elijas, con flechas para ir hacia atrás.
- **Números grandes:** lo que entró, lo que salió, lo que apartaste y **lo que te queda**: lo que de verdad tienes en esa cuenta. Si el periodo no empezó en cero (por ejemplo, en el mes, si el sueldo cayó el mes pasado), debajo sale cuánto subió o bajó en ese periodo. Si alguna vez no cuadra con lo que tienes en la mano, usa **Ajustar saldo** (en el panel, junto a las cuentas; en la app, en Cuentas o al tocar el saldo): escribes cuánto tienes de verdad y Eco guarda la diferencia como un ajuste, que no cuenta como gasto ni como ingreso.
- **Gráficos:** una dona con tus gastos por categoría y una gráfica de líneas curvas con los últimos 7 días, 6 semanas, 6 meses o los 12 meses del año (en rojo lo que salió; punteado, lo que entró). Cada categoría tiene su propio símbolo, igual en el panel y en la app.
- **Categorías:** comida y súper, comer fuera, transporte, educación, salud, trabajo y herramientas, tecnología, suscripciones, casa y servicios, ropa y cuidado, ocio, regalos y familia, saldo y recargas, deudas, publicidad, impuestos y otros. Para ingresos: clientes y proyectos, sueldo, mesada y familia, ventas, regalos, reembolsos y otros. Las que más usas salen primero.
- **Movimientos:** la lista de todo lo anotado. Si te equivocaste, puedes **editarlos** o borrarlos, tanto en el panel como en el teléfono: en la app toca el movimiento y elige *Editar* (se abre la misma pantalla de añadir con sus datos puestos: cambia el monto, gasto/ingreso, la categoría, la fecha, la cuenta o el comentario y toca *Guardar cambios*). Lo apartado para una meta no se edita: se borra y se aparta de nuevo.

**Cómo anotar un gasto o un ingreso**

| Dónde | Cómo |
|---|---|
| Panel o app | Elige *Gasto* o *Ingreso*, escribe el monto, toca la categoría y **Añadir**. |
| Telegram | Escribe `gasté 3.50 en almuerzo`, `pagué 25 de internet`, `me pagaron 150 por el logo`. También `/gasto 3.50 almuerzo` e `/ingreso 150 logo`. |
| Voz | «**Eco, anota que gasté cinco dólares en pupusas**». También sirve una nota de voz por Telegram. |
| Micrófono de la app | En Finanzas toca el **micrófono** (junto al **+**) y di «gasté 3 dólares en pupusas». Eco te muestra lo que entendió (*$3.00 · Comer fuera · Pupusas*) y eliges **Guardar**, **Corregir** o **Cancelar**. Lo entiende la laptop; si no está al alcance, lo entiende el teléfono solo. |
| Widget | Mantén presionada la pantalla de inicio › **Widgets** › **Eco Finanzas**. Muestra **cuánto te queda este mes** y **cuánto puedes gastar por día**; el **+** abre directo la pantalla para anotar y el micrófono abre Finanzas ya escuchando. |

Eco reconoce la categoría por las palabras (almuerzo → Comer fuera, bus → Transporte) y te contesta con lo que anotó. Si se equivocó, `/deshacer` borra lo último. Lo de clientes y publicidad va a tu cuenta de empresa; lo demás, a la cuenta que elijas con `/cuenta personal` o `/cuenta empresa` (o di «…de la empresa» en la frase).

Frases como *«pagar la luz el viernes»* o *«le debo 10 a Steven»* **no** son gastos: siguen yendo a Pendientes.

**El teléfono funciona sin la laptop**

La app guarda en el teléfono una copia de tus finanzas, así que no necesitas tener la laptop encendida ni estar en tu Wi-Fi:

- **Anotar nunca espera.** Tocas **+**, escribes el monto y listo: se guarda en el teléfono al instante y ya cuenta en la dona, el saldo y los presupuestos. También puedes **editar** o **borrar** un movimiento y **apartar dinero** para una meta sin conexión.
- **Se sube solo.** Cuando la laptop vuelve a estar al alcance, la app sube lo que anotaste, corregiste o borraste (al abrir Finanzas, cada medio minuto mientras la tienes abierta y, si Eco está escuchando, cada 2 minutos aunque no la abras). No se duplica aunque se reintente. Lo que aún no sube dice *«sin subir»*, y arriba una línea te dice cuántos cambios esperan.
- **Y al revés.** Lo que anotas en el panel, por Telegram o por voz baja al teléfono en la siguiente conexión, y después lo puedes ver sin la laptop (cualquier día, semana, mes o año).
- **Lo único que sí necesita la laptop** es crear o cambiar cuentas, presupuestos, metas nuevas y pagos fijos (y marcar un pago fijo como pagado). Si no está al alcance, la app te lo dice y no pierdes nada.

La primera vez que el teléfono se conecta baja todo; después solo baja cuando algo cambió. Para esto la laptop debe tener esta versión de Eco (`git pull` y reiniciar).

**Sin conexión:** si anotas en el teléfono y la laptop no está al alcance, el movimiento se guarda en el teléfono y se sube solo cuando vuelva la conexión.

**La ayuda para ahorrar**

1. **Metas de ahorro:** dile a Eco para qué ahorras, cuánto y (si quieres) para cuándo. Calcula **cuánto apartar cada semana**. Con *Apartar dinero* (o `ahorré 10` por Telegram) ese dinero sale de «Te queda» y se suma a la meta.
2. **Presupuestos:** un tope por mes para una categoría. Eco te avisa por Telegram al llegar al **80 %** y cuando te pasas. En la app se activa el **sentido arácnido**: el teléfono vibra con su patrón (tic, tic, tiiic), la pantalla late en rojo y arriba sale el aviso; el símbolo de esa categoría se pone rojo. También salta si hoy ya gastaste más de lo que puedes por día. Cada aviso suena una sola vez.
3. **Cuánto puedes gastar por día:** con lo que te queda del mes, menos tus pagos fijos, entre los días que faltan.
4. **Tu racha:** los días seguidos sin pasarte de ese monto por día. Se dibuja como una telaraña que gana un anillo cada día (en la app, debajo de la dona; en el panel, junto a los consejos). Si hoy te pasas, se pone roja y mañana empiezas otra.
5. **Sugerencia al cobrar:** cada vez que anotas un ingreso te propone apartar una parte (20 % si no lo cambias).
6. **Pagos de cada mes:** internet, colegiatura, suscripciones… Te avisa **un día antes** y el mismo día; cuando lo pagues, `/pagado 3` (o el botón *Ya lo pagué*) lo anota.

**Lo que Eco te manda por Telegram**

- A las **8:30 pm**, si ese día no anotaste nada: te pregunta si gastaste o ganaste algo (solo si has usado Finanzas en el último mes).
- Los **domingos a las 6 pm**: tu semana en dinero (cuánto entró y salió, en qué se fue, comparado con la semana pasada).
- El **día 1**: cómo cerró el mes.
- `/finanzas` (o `/finanzas semana`, `/finanzas hoy`, `/finanzas año`) cuando tú quieras, y preguntas como *«¿cuánto gasté esta semana?»*.

Todo se ajusta en `config.toml`, sección `[finanzas]`: `moneda`, `ahorro_pct`, `hora_recordatorio`, `resumen_semanal`, `hora_semanal`, `resumen_mensual` y `activo = false` para apagar el apartado (por ejemplo, en el Eco de otra persona). Los datos van en la misma base de datos de Eco, así que entran en el respaldo diario.

## Actualizar la app

Cambias el código y luego ejecutas:

```bash
git add .
git commit -m "Describe el cambio"
git push
```

Actions vuelve a compilar el APK. Si ya pegaste el permiso de GitHub en el panel (paso 11), la app del teléfono te ofrece **Actualizar** sola. Si no, lo bajas de Actions y lo instalas encima: tus ajustes se conservan.

---

## Para que entienda mejor

- **Transcripción:** con la laptop enchufada Eco usa Whisper **large-v3-turbo** (casi tan preciso como el más grande y bastante más rápido; se baja solo la primera vez, ~1.6 GB). Mientras usas la laptop trabaja solo en la mitad de los núcleos, para no trabarte, y cuando la dejas sola usa todos (más abajo, en «Velocidad»). Con batería usa `small`.
- **Nombres:** Whisper recibe tu nombre, tus clases y los nombres de personas que Eco ya anotó, para escribir "Steven" y no "Estiven". Puedes agregar más en `config.toml` → `[whisper] palabras = ["…"]`.
- **El toque:** el teléfono le dice a la laptop en qué segundo tocaste *Guardar*. La IA sabe que lo importante está alrededor de ese punto y que lo de mucho antes puede ser la tele u otra conversación, así que ya no mezcla temas.
- **La IA:** si instalaste `qwen3.5:4b`, Eco lo usa sin el modo "pensar" (en tu CPU tardaría minutos). Te lo sugiere por Telegram si falta.
- **Para grabar mejor:** el micrófono principal del Honor está abajo. En la bolsa del pantalón el audio sale apagado; en la bolsa de la camisa, con el micrófono hacia afuera, o sobre la mesa se entiende mucho mejor.

## Activar con la voz: «Eco, recuérdame…»

Sin tocar nada: dices **«Eco»** y una orden, y Eco guarda lo que ya estaba escuchando **más lo que le pides**, hasta que te callas (máximo 30 segundos). Lo que pediste queda como tarea o dato, con fecha y hora si las dices, y por Telegram te llega **«Me pediste: …»**.

- Ejemplos: *«Eco, recuérdame pagarle a Steven el viernes»*, *«Eco, anota que el examen es el martes a las 2»*, *«Eco, recuérdame eso»* (usa lo que se acababa de decir), *«Eco, haz una lista de lo que falta para el robot»*.
- Palabras que lo activan, después de «Eco»: recuérdame / recordame / acordate, anota, apunta, guarda, haz / haceme, pon / poneme, avísame, agenda, escribe, toma (nota), busca.
- Cuando te escucha, la pantalla se ilumina con un **borde azul difuminado** mientras hablas (se va cuando te callas) y el teléfono **vibra dos veces**. El borde necesita el permiso **Mostrar sobre otras apps**: la app te ofrece el botón *Permitir el borde azul* y luego *Probar el borde azul*. No tapa nada ni bloquea tus toques. Con la pantalla **bloqueada**, Android esconde ese tipo de capa: para verlo también ahí, activa **Eco: alerta por WhatsApp** en Ajustes › Accesibilidad (el mismo del envío automático de emergencia).
- Para probarlo con la app abierta: debajo del interruptor dice **«Oigo voz…»** cuando escucha a alguien hablar cerca.
- **Encenderlo:** en la app, sección del momento (el cronómetro) → **Activar con la voz**. La primera vez el teléfono baja un modelo de voz de tu laptop (unos 40 MB, una sola vez; la laptop lo baja de internet si no lo tiene).
- **Privacidad:** el modelo corre **dentro del teléfono, sin internet**, y solo entiende «Eco + orden»: todo lo demás le suena a ruido. Solo trabaja cuando hay voz cerca, para no gastar batería.
- **Doble revisión:** en la laptop, Whisper confirma que de verdad dijiste «Eco». Si el teléfono se activó por error (nadie dijo «Eco»), ese audio se borra y no se guarda nada.
- Funciona con la pantalla apagada, mientras Eco está escuchando (no en pausa ni en modo reunión).

## Emergencia: «¿Estás bien?»

- En la app, ícono de la **sirena** → agrega hasta 5 contactos y pon tu nombre. Toca **Enviar prueba** para que sepan que los pusiste.
- Si un momento que guardaste (o una nota de voz o de texto) suena a peligro —un asalto, una amenaza, que te siguen, un accidente, alguien pidiendo ayuda—, la laptop te pregunta en el teléfono **«¿Estás bien?»** (y por Telegram).
- **Nunca se manda nada solo.** El mensaje con tu ubicación sale únicamente si, en la pantalla de emergencia, **mantienes presionado el botón rojo 2 segundos**. Si lo sueltas antes, no pasa nada. «Estoy bien» descarta la pregunta.
- **Por WhatsApp, sin tocar nada:** en la sección de la sirena toca **Activar envío automático** y, en Ajustes › Accesibilidad, enciende **«Eco: alerta por WhatsApp»** (una sola vez). Al confirmar una alerta, Eco abre el chat de cada contacto y toca **Enviar** por ti, uno tras otro. Ese servicio solo actúa en la alerta que confirmaste (20 segundos por contacto): no lee tus chats ni hace nada más. Si el teléfono tiene PIN, te lo pide una vez para poder abrir WhatsApp. Si Android dice «ajuste restringido»: Ajustes › Apps › Eco › ⋮ › *Permitir ajustes restringidos*.
- Sin el envío automático, Eco abre cada chat con el mensaje listo y tú tocas Enviar. Los números de El Salvador de 8 dígitos llevan el +503 solo.
- **Sin internet:** Eco lo detecta y manda **SMS** (no necesitan datos, solo señal). Si tampoco hay señal, reintenta cada 30 segundos mientras la pantalla siga abierta. Si mandas por WhatsApp sin internet, WhatsApp lo guarda y lo envía cuando vuelve la conexión.
- **SMS también con internet** (encendido de fábrica): el SMS llega aunque no puedas seguir tocando la pantalla. Lo puedes apagar en la sección de la sirena.
- **Avisar ahora** abre la misma pantalla sin esperar a la laptop. Cada contacto tiene además **Llamar**, y abajo está **Llamar al 911**.
- Cómo decide: primero busca palabras de peligro (sin IA); si encuentra alguna, la IA revisa si es real o es una película, una canción o "ayúdame con la tarea". Lo de clases y reuniones no se revisa.
- Para que llegue rápido, guarda el momento con el doble toque de volumen: la pregunta aparece cuando la laptop termina de analizarlo (un par de minutos). Si estás lejos de tu Wi-Fi, la laptop solo lo recibe con Tailscale.

## Eco para otra persona (por ejemplo, tu abuelo)

Su teléfono usa **tu laptop** como cerebro: no necesita computadora propia. En tu laptop corre un segundo Eco, aparte del tuyo:

- **Su propio puerto** (8766, el tuyo sigue en 8765), su token, sus momentos, sus pendientes y su respaldo (`OneDrive\Eco respaldos\abuelo`). No ve nada tuyo ni tú mezclas lo suyo.
- **Su propio bot de Telegram** para sus recordatorios.
- Guarda momentos, recordatorios y **Emergencia**. Sin Modo clase, sin Classroom ni Calendar.
- Usa la **misma IA y el mismo Whisper** que el tuyo (ya están instalados). Si los dos mandan audio a la vez, se turnan; y si él no manda nada en 20 minutos, su Whisper sale de la memoria para que tu laptop no se ponga lenta.
- Solo funciona mientras tu laptop esté encendida y con tu sesión iniciada. Si estaba apagada, su teléfono guarda los momentos y los sube después.

### En tu laptop (5 minutos)

1. Crea su bot: en Telegram, **@BotFather** → `/newbot`. Copia el token (tiene que ser un bot nuevo, no el tuyo).
2. Doble clic en `servidor\nuevo_perfil.bat` → **Sí** al permiso de administrador. Escribe su nombre y pega el token del bot (clic derecho para pegar).
3. Se abre **su panel** (un acceso directo «Eco de …» queda en el escritorio) con el QR y el enlace para su teléfono.

Se enciende solo con Windows igual que el tuyo. Su configuración queda en `servidor\perfiles\<nombre>\config.toml` (nunca se sube a GitHub).

### Su teléfono (en otra casa)

1. **Tailscale.** Él instala **Tailscale** de Play Store y entra con su cuenta de Google. Tú, en [login.tailscale.com](https://login.tailscale.com) → Machines → los tres puntos de tu laptop → **Share** → **Copy invite link**, y se lo mandas. Él lo abre y acepta. Así su teléfono llega **solo a tu laptop**, no a tu teléfono ni a nada más.
2. **El enlace de Eco.** En su panel → **Conectar el teléfono con un QR** → **Enviar por WhatsApp**. Él abre ese enlace con Tailscale encendido y sigue cuatro botones: **Descargar Eco**, **Conectar Eco**, **Abrir Telegram** y Encender.
3. **Emergencia.** Que te ponga como contacto: si algo le pasa y lo confirma, te llega a ti también.

Si están juntos, es más rápido: escanea el QR de su panel con su teléfono.

La app se le actualiza sola, igual que la tuya: tu Eco baja cada versión de GitHub y la comparte con el suyo. Para quitarlo: Programador de tareas → borra la tarea «Eco (nombre)» y la carpeta `servidor\perfiles\nombre`.

## Privacidad: cómo está pensado

- El audio vive **solo en la RAM** del teléfono y se sobrescribe cada pocos minutos.
- Al **pausar** o **apagar** Eco, lo que había en memoria se borra.
- Se crea un archivo **solo cuando tú tocas Guardar** (o dices «Eco, …»: eso lo reconoce el teléfono sin internet). Ese archivo se borra del teléfono apenas llega a la laptop, y se borra de la laptop apenas se transcribe (`guardar_audio = false`).
- Por defecto se guardan **las notas, no la conversación completa** (`guardar_transcripcion = false`).
- A la IA se le pide anotar de otras personas solo lo necesario para tus tareas, y **nunca** contraseñas, códigos ni tarjetas.
- La laptop solo acepta audios que traen tu token. El bot de Telegram solo le responde a tu `chat_id`.
- Tus contactos de emergencia viven **solo en el teléfono**; la laptop no los conoce. Eco no lee tu agenda: solo el contacto que tú eliges.
- Las demás personas no saben que Eco está escuchando. Grabarlas sin que sepan puede ser ilegal y, en el colegio, ir contra las normas. Lo más sano es usarlo para tus propias cosas, avisar cuando guardas algo de una conversación y pausarlo donde no corresponde.

## Velocidad: por qué tarda y qué hace Eco para ir más rápido

Todo corre en tu laptop, gratis y sin mandar tus grabaciones a nadie. El precio es el tiempo: Whisper y la IA usan el procesador (no hay tarjeta de video) y la **memoria RAM**, y en esta laptop la memoria es de un solo canal (una sola tarjeta de 16 GB), lo que deja a la IA escribiendo más o menos palabra y media por segundo.

**Lo que Eco ya hace solo:**
- **Whisper por lotes** (`[whisper] lote = 4`): transcribe varios pedazos a la vez. Medido con tu grabación: unas **2 veces más rápido**, con el mismo contenido. Además quita muletillas sueltas («eh», «mmm») y palabras repetidas pegadas («para para»).
- **La IA tiene prioridad:** mientras la IA responde algo (una pregunta en el chat, el análisis de una reunión, los apuntes de Notion), Whisper hace una pausa entre un pedazo y otro y sigue apenas termina. Juntos se estorbaban y cada uno iba a menos de la mitad.
- **El chat lee poco:** a la IA de la laptop solo le pasa las notas cortas y los pedazos de la transcripción que hablan de tu pregunta.
- **No te traba la laptop** (`[procesador] cuidar_uso = true`). Mientras la usas (tocaste el teclado o el mouse en los últimos 3 minutos, ves algo en pantalla completa o el modo clase está grabando), Whisper y la IA local:
  - trabajan solo en la mitad de los núcleos (en tu Ryzen, 2 de 4): la otra mitad queda libre para ti;
  - bajan a prioridad **inactiva**: solo usan lo que tus programas dejan sin usar;
  - se ponen en **modo de eficiencia** (la hojita verde del Administrador de tareas): van más despacio y gastan menos energía, y a tus núcleos les queda margen para subir la velocidad.

  A Ollama le pone lo mismo solo mientras le responde a Eco, y luego se lo devuelve como estaba. Ojo: Ollama corre su modelo (`llama-server.exe`) con prioridad «por encima de lo normal», más alta que la de tus programas, y por eso la laptop también se trababa cuando Eco analizaba. La grabación de la laptop, el panel y el bot siguen con prioridad alta, así que el audio no se corta y te responden rápido. Cuando dejas la laptop sola, por ejemplo de noche, todo vuelve a la normal y Eco va igual de rápido que antes.

**Lo que más ayudaría (tú decides):**
- **Una segunda tarjeta de memoria** igual a la que tienes (DDR4 SODIMM 2666) pone la memoria en doble canal: la IA escribe casi al doble de rápido. Revisa primero si tu laptop tiene una ranura libre.
- **Dejarla enchufada** mientras transcribe: con batería el procesador va más lento.

## Problemas comunes

| Pasa esto | Prueba esto |
|---|---|
| "No encuentro la laptop" | El teléfono tiene que estar en el **mismo Wi-Fi**. Revisa que corriste `abrir_firewall.bat` y que la IP no cambió. |
| Eco se detiene solo | Revisa los ajustes de batería del Honor (paso 3.3). Si Android lo cierra, Eco te deja una notificación para reactivarlo. |
| Sale `timed out` al descargar Whisper | Apaga Eco y haz doble clic en **`descargar_modelo.bat`**. Baja el modelo con calma y reintenta solo si se corta. Cuando termine, enciende Eco. Los audios que ya llegaron se procesan solos; si falla el internet, Eco los reintenta cada pocos minutos. |
| La transcripción tarda mucho | En `config.toml` usa `modelo = "base"`. |
| La laptop se pone lenta mientras Eco trabaja | Revisa que en `config.toml` no esté `cuidar_uso = false` en `[procesador]` y que `[whisper] hilos` sea `0`. Con eso Eco te deja libre la mitad del procesador. |
| La transcripción sale con errores | Usa `modelo = "medium"` o `beam = 3`. Lleva el teléfono en la bolsa de la camisa, no en la del pantalón. |
| Telegram no responde | Revisa `token` y `chat_id`, y ejecuta `iniciar.bat --probar`. |
| Falla la compilación en Actions | Copia el error del log y pásamelo. |
| Google dice `redirect_uri_mismatch` o «cliente no válido» | El cliente de Google Cloud tiene que ser de tipo **App de escritorio** (paso 10.5), no «Aplicación web». |
| Google te desconecta cada semana | La app quedó «en prueba»: en Google Cloud › **Público** toca **Publicar app** y vuelve a conectar. |
| No suenan los stickers de WhatsApp con Eco encendido | Actualiza la app de Eco a la **1.3.31** o más nueva. |
| No puedo grabar con Eco encendido | En la app revisa que esté activo **Pausar solo para no estorbar a otras apps** y dale el permiso **«Acceso al uso»**. |
| La app no ofrece Actualizar | Revisa en el panel la fila **App del teléfono**. Si dice que el token no sirve, crea otro (paso 11). La versión nueva tarda hasta media hora en llegar a la laptop. |

## Lo que viene

- **v2:** registro de ubicación del día y resumen con mapa.
- **v3:**
  - modo *siempre escuchando* opcional;
