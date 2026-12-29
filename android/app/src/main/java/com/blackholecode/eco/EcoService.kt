package com.blackholecode.eco

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.location.Location
import android.location.LocationManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.widget.Toast
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import kotlin.math.max
import kotlin.math.min

/**
 * Corazón de Eco: mantiene el micrófono abierto y guarda los últimos minutos
 * en un búfer circular EN MEMORIA que se sobrescribe solo. Nada toca el disco
 * hasta que tú pides "Guardar momento"; entonces se escribe un .wav con lo de
 * antes + lo de después, y se sube a tu laptop en cuanto esté al alcance.
 */
class EcoService : Service() {

    companion object {
        const val ACTION_START = "com.blackholecode.eco.START"
        const val ACTION_SAVE = "com.blackholecode.eco.SAVE"
        const val ACTION_PAUSE = "com.blackholecode.eco.PAUSE"
        const val ACTION_RELOAD = "com.blackholecode.eco.RELOAD"
        const val ACTION_UPLOAD = "com.blackholecode.eco.UPLOAD"
        const val ACTION_STOP = "com.blackholecode.eco.STOP"
        const val ACTION_REUNION_INICIAR = "com.blackholecode.eco.REUNION_INICIAR"
        const val ACTION_REUNION_TERMINAR = "com.blackholecode.eco.REUNION_TERMINAR"
        /** Encender o apagar «Eco, recuérdame…» (cuando cambias el interruptor o llega el modelo). */
        const val ACTION_VOZ = "com.blackholecode.eco.VOZ"

        /** Modo reunión: AAC mono a 32 kbps (~15 MB por hora), una parte cada 10 minutos. */
        private const val REUNION_PARTE_MS = 10 * 60_000L
        private const val REUNION_MAX_MS = 8 * 60 * 60_000L

        const val SAMPLE_RATE = 16_000
        private const val CH_ACTIVE = "eco_activo"
        const val CH_ALERTS = "eco_avisos"
        private const val NOTIF_ID = 7
        private const val NOTIF_STOPPED = 8
        const val NOTIF_UPDATE = 9
        private const val NOTIF_REUNION = 2000   // + id de la reunión: una notificación por cada una
        private const val REUNION_ESPERA_MAX_MS = 12 * 60 * 60_000L  // tras 12 h dejamos de esperar su crónica
        const val NOTIF_UPDATED = 10
        private const val UPLOAD_EVERY_MS = 120_000L
        /** Cada cuántas vueltas de subida (de 2 min) se pregunta si hay app nueva: 16 min. */
        private const val UPDATE_EVERY_ROUNDS = 8
        /** Cada cuántas vueltas se avisa a la laptop "sigo vivo": 10 min. */
        private const val LATIDO_EVERY_ROUNDS = 5
        private const val ALERTA_RAPIDA_MS = 20_000L
        private const val VIGILAR_MS = 10 * 60_000L
        private const val ACCENT = 0xFFE2343B.toInt()

        /** Pausa automática por batería: a este % sin cargador se pausa; vuelve al cargar o al pasar de 25 %. */
        const val BATERIA_PAUSA = 20
        const val BATERIA_REANUDAR = 25

        fun send(context: Context, action: String) {
            val intent = Intent(context, EcoService::class.java).setAction(action)
            if (action == ACTION_START || action == ACTION_REUNION_INICIAR) context.startForegroundService(intent)
            else context.startService(intent)
        }

        fun pendingDir(context: Context): File = File(context.filesDir, "pendientes").apply { mkdirs() }
        fun meetingDir(context: Context): File = File(context.filesDir, "reunion").apply { mkdirs() }

        fun isUploadable(f: File) = f.name.endsWith(".wav") || f.name.endsWith(".m4a")

        private val RE_PARTE = Regex("_p\\d{3}$")

        /** Lo que va junto en la fila: un momento solo, o todas las partes de una reunión
         *  ("reu_20261208_101500_p003.m4a" -> "reu_20261208_101500"). Igual que en la laptop. */
        fun grupoDe(nombre: String): String = RE_PARTE.replace(nombre.substringBeforeLast('.'), "")

        fun createChannels(context: Context) {
            val nm = context.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(
                NotificationChannel(CH_ACTIVE, "Eco activo", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "Aviso fijo mientras Eco tiene el micrófono abierto"
                    setShowBadge(false)
                }
            )
            nm.createNotificationChannel(
                NotificationChannel(CH_ALERTS, "Avisos de Eco", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Cuando Eco se detiene, se actualiza, tu reunión está lista o necesita que lo reactives"
                }
            )
            Emergencia.crearCanal(context)
        }
    }

    /** toqueS: en qué segundo del audio tocaste Guardar (a la IA le dice qué es lo tuyo y qué era fondo). */
    private class Clip(val pcm: ShortArray, val startMs: Long, val location: Location?, val toqueS: Double,
                       val frase: String? = null)

    private lateinit var prefs: Prefs
    private val main = Handler(Looper.getMainLooper())
    private val io: ExecutorService = Executors.newSingleThreadExecutor()

    // Búfer circular. Solo se toca con `lock` tomado.
    private val lock = Any()
    private var ring = ShortArray(0)
    private var total = 0L          // muestras escritas desde que se abrió el micrófono
    private var saveStart = -1L     // rango del momento pendiente [saveStart, saveEnd)
    private var saveEnd = -1L
    private var saveTap = -1L       // muestra en la que tocaste Guardar
    private var saveFinToque = -1L  // hasta dónde llega el momento por el toque (sin contar la orden de voz)
    private var saveFrase: String? = null   // "eco recuérdame": se guardó por voz
    private var esperandoFinOrden = false
    private var activeBefore = Prefs.DEFAULT_BEFORE
    private var activeAfter = Prefs.DEFAULT_AFTER

    @Volatile private var capturing = false
    private var recorder: AudioRecord? = null
    private var audioThread: Thread? = null
    private var wakeLock: PowerManager.WakeLock? = null
    @Volatile private var lastLocation: Location? = null
    private var tickCount = 0

    // Modo reunión
    private var grabadora: MediaRecorder? = null
    private var reunionClave = ""
    private var parteArchivo: File? = null
    private var parteInicioMs = 0L
    private var estabaEnPausa = false

    // Batería, actualizaciones, latido y botón de volumen
    private var bateriaRegistrada = false
    private var uploadRounds = 0
    private var volumen: VolumeKeys? = null
    private var voz: DetectorVoz? = null
    private var multimedia: Multimedia? = null
    private var ceder: CederMicrofono? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        createChannels(this)
        volumen = VolumeKeys(this) { requestSave() }
        voz = DetectorVoz(this, { frase, desde -> ordenDeVoz(frase, desde) }, { finDeOrden() })
        multimedia = Multimedia(this) { refreshNotification() }.also { it.iniciar() }
        ceder = CederMicrofono(this) { aplicarCeder() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action
        if (action == null) {
            // Android reinició el servicio después de cerrarlo. Desde segundo plano no se
            // puede reabrir el micrófono, así que avisamos y esperamos a que lo reactives.
            notifyStopped()
            stopSelf()
            return START_NOT_STICKY
        }
        if (action == ACTION_VOZ) {
            aplicarVoz()
            return if (EcoState.running) START_STICKY else START_NOT_STICKY
        }
        if (!EcoState.running && (action == ACTION_SAVE || action == ACTION_PAUSE)) {
            // Se tocó el widget o la notificación, pero Android ya había cerrado Eco.
            notifyStopped()
            EcoWidget.refresh(this)
            stopSelf()
            return START_NOT_STICKY
        }
        when (action) {
            ACTION_START -> startCapture()
            ACTION_SAVE -> requestSave()
            ACTION_PAUSE -> togglePause()
            ACTION_RELOAD -> reload()
            ACTION_UPLOAD -> uploadOnce()
            ACTION_REUNION_INICIAR -> startMeeting()
            ACTION_REUNION_TERMINAR -> stopMeeting()
            ACTION_STOP -> {
                shutdown()
                return START_NOT_STICKY
            }
        }
        if (!EcoState.running && action != ACTION_UPLOAD) stopSelf()
        return if (EcoState.running) START_STICKY else START_NOT_STICKY
    }

    override fun onDestroy() {
        if (EcoState.reunionInicioMs > 0) {
            main.removeCallbacks(rotarParte)
            closePart(final = true)
            EcoState.reunionInicioMs = 0
        }
        if (capturing) stopRecorder(flushSave = true)
        EcoState.running = false
        EcoState.paused = false
        EcoState.pausaBateria = false
        unregisterBattery()
        ceder?.detener()
        EcoState.cedido = null
        volumen?.cerrar()
        voz?.cerrar()
        multimedia?.detener()
        main.removeCallbacksAndMessages(null)
        io.shutdown()
        EcoWidget.refresh(this)
        super.onDestroy()
    }

    // ───────────────────────── Ciclo de vida ─────────────────────────

    private fun startCapture() {
        prefs.activo = true
        if (EcoState.running) {
            if (!EcoState.paused && !capturing && EcoState.reunionInicioMs == 0L) startRecorder()
            refreshNotification()
            return
        }
        if (!ensureForeground()) return
        startRecorder()
        refreshNotification()
    }

    /** Pone a Eco en primer plano (notificación fija) si todavía no lo está. */
    private fun ensureForeground(): Boolean {
        if (EcoState.running) return true
        if (!has(Manifest.permission.RECORD_AUDIO)) {
            EcoState.micError = "Falta el permiso del micrófono"
            return false
        }
        try {
            goForeground()
        } catch (e: Exception) {
            EcoState.micError = "Android no dejó iniciar Eco (${e.javaClass.simpleName})"
            return false
        }
        getSystemService(NotificationManager::class.java).cancel(NOTIF_STOPPED)
        EcoState.running = true
        EcoState.paused = false
        EcoState.pausaBateria = false
        EcoState.cedido = null
        registerBattery()
        ceder?.iniciar()
        main.removeCallbacks(tick)
        main.post(tick)
        main.removeCallbacks(uploadLoop)
        main.postDelayed(uploadLoop, 3_000)
        return true
    }

    private fun goForeground() {
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= 30) {
            var types = ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            if (hasLocationPermission()) types = types or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
            startForeground(NOTIF_ID, notification, types)
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    private fun togglePause() {
        if (!EcoState.running || EcoState.reunionInicioMs > 0) return
        if (EcoState.paused) {
            if (EcoState.pausaBateria) {
                // Reanudaste a mano con poca batería: respetamos tu decisión hasta que cargues.
                EcoState.pausaBateria = false
                EcoState.bateriaPermitida = true
            }
            EcoState.paused = false
            startRecorder()
        } else {
            stopRecorder(flushSave = true)
            EcoState.paused = true
            EcoState.pausaBateria = false
        }
        refreshNotification()
    }

    /** Aplica nuevos segundos de antes/después sin apagar Eco. */
    private fun reload() {
        if (!EcoState.running || EcoState.paused || EcoState.reunionInicioMs > 0) return
        stopRecorder(flushSave = true)
        startRecorder()
        refreshNotification()
    }

    private fun shutdown() {
        prefs.activo = false
        if (EcoState.reunionInicioMs > 0) stopMeeting()
        stopRecorder(flushSave = true)
        EcoState.running = false
        EcoState.paused = false
        EcoState.pausaBateria = false
        unregisterBattery()
        ceder?.detener()
        EcoState.cedido = null
        main.removeCallbacks(tick)
        main.removeCallbacks(uploadLoop)
        stopForeground(STOP_FOREGROUND_REMOVE)
        volumen?.actualizar(escuchando = false, habilitado = false)
        EcoWidget.refresh(this)
        runIo {
            uploadPending()
            latido("apagado")
        }
        stopSelf()
    }

    // ───────────────────────── Batería ─────────────────────────

    private val bateria = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = onBatteryIntent(intent)
    }

    private fun registerBattery() {
        if (bateriaRegistrada) return
        val filtro = IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(bateria, filtro, Context.RECEIVER_NOT_EXPORTED)
        else registerReceiver(bateria, filtro)
        bateriaRegistrada = true
    }

    private fun unregisterBattery() {
        if (!bateriaRegistrada) return
        try { unregisterReceiver(bateria) } catch (_: Exception) {}
        bateriaRegistrada = false
    }

    /** Lee la batería ahora mismo (el aviso de Android solo llega cuando cambia). */
    private fun checkBatteryNow() {
        val actual = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return
        onBatteryIntent(actual)
    }

    private fun onBatteryIntent(intent: Intent) {
        val nivel = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val escala = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        if (nivel < 0 || escala <= 0) return
        onBattery(nivel * 100 / escala, intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0)
    }

    private fun onBattery(pct: Int, cargando: Boolean) {
        val cambio = pct != EcoState.batteryPct || cargando != EcoState.charging
        EcoState.batteryPct = pct
        EcoState.charging = cargando
        if (!EcoState.running) return
        val recuperada = cargando || pct >= BATERIA_REANUDAR
        if (recuperada) EcoState.bateriaPermitida = false
        if (EcoState.pausaBateria) {
            if (recuperada) {
                EcoState.pausaBateria = false
                if (EcoState.paused && EcoState.reunionInicioMs == 0L) {
                    EcoState.paused = false
                    startRecorder()
                }
                refreshNotification()
            }
            return
        }
        val listening = !EcoState.paused && EcoState.reunionInicioMs == 0L
        if (listening && !cargando && pct <= BATERIA_PAUSA && !EcoState.bateriaPermitida) {
            stopRecorder(flushSave = true)  // si estabas guardando un momento, se guarda lo que había
            EcoState.paused = true
            EcoState.pausaBateria = true
            refreshNotification()
        } else if (cambio && EcoState.reunionInicioMs > 0) {
            refreshNotification()  // la reunión sigue; solo actualizamos el aviso de batería
        }
    }

    // ───────────────────────── Micrófono ─────────────────────────

    @SuppressLint("MissingPermission")
    private fun startRecorder() {
        if (capturing || EcoState.cedido != null) return   // otra app tiene el micrófono: vuelve solo al terminar
        activeBefore = prefs.beforeSec
        activeAfter = prefs.afterSec
        EcoState.beforeSec = activeBefore
        synchronized(lock) {
            // Espacio para "antes" + "después" (o lo que dura una orden de voz) + 5 s de margen.
            ring = ShortArray((activeBefore + max(activeAfter, DetectorVoz.ORDEN_MAX_S) + 5) * SAMPLE_RATE)
            total = 0
            saveStart = -1
            saveEnd = -1
        }
        val minBuf = AudioRecord.getMinBufferSize(
            SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT
        )
        val rec = try {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                max(minBuf, SAMPLE_RATE * 2)
            )
        } catch (e: Exception) {
            null
        }
        if (rec == null || rec.state != AudioRecord.STATE_INITIALIZED) {
            rec?.release()
            EcoState.micError = "No se pudo abrir el micrófono (¿otra app lo está usando?)"
            return
        }
        recorder = rec
        EcoState.micError = null
        capturing = true
        acquireWakeLock()
        rec.startRecording()
        audioThread = Thread({ audioLoop(rec) }, "eco-audio").apply {
            priority = Thread.MAX_PRIORITY
            start()
        }
        aplicarVoz()
    }

    /** «Eco, recuérdame…» escucha mientras el micrófono de momentos está abierto (y lo activaste). */
    private fun aplicarVoz() {
        val d = voz ?: return
        val quiere = prefs.vozActiva && capturing && EcoState.running && !EcoState.paused
        when {
            quiere && VozModelo.listo(this) -> d.iniciar()
            quiere -> { d.detener(); VozModelo.asegurar(this) }
            else -> d.detener()
        }
    }

    private fun stopRecorder(flushSave: Boolean) {
        if (flushSave) finishPendingSaveNow()
        voz?.detener()
        BordeVoz.ocultar()
        capturing = false
        audioThread?.join(1_500)
        audioThread = null
        recorder?.let {
            try { it.stop() } catch (_: Exception) {}
            it.release()
        }
        recorder = null
        synchronized(lock) {
            // Privacidad: al pausar o apagar, lo que había en memoria se descarta.
            ring = ShortArray(0)
            total = 0
            saveStart = -1
            saveEnd = -1
        }
        EcoState.bufferedSec = 0
        EcoState.savingRemainingSec = -1
        releaseWakeLock()
    }

    private fun audioLoop(rec: AudioRecord) {
        val chunk = ShortArray(SAMPLE_RATE / 10) // 100 ms
        while (capturing) {
            val n = rec.read(chunk, 0, chunk.size)
            if (n <= 0) {
                if (n < 0) {
                    EcoState.micError = "El micrófono dejó de responder ($n)"
                    SystemClock.sleep(200)
                }
                continue
            }
            // Suena un video o música del teléfono: el micrófono lo oiría por el altavoz. Se graba silencio.
            if (multimedia?.sonando == true && prefs.ignorarMultimedia) chunk.fill(0.toShort(), 0, n)
            var finished: Clip? = null
            var fin = -1L
            synchronized(lock) {
                if (ring.isNotEmpty()) {
                    writeToRingLocked(chunk, n)
                    fin = total
                    if (saveEnd in 0..total) finished = takeClipLocked()
                }
            }
            if (fin >= 0) voz?.alimentar(chunk, n, fin)
            val clip = finished
            if (clip != null) runIo { writeClip(clip) }
        }
    }

    private fun writeToRingLocked(chunk: ShortArray, n: Int) {
        val size = ring.size
        var pos = (total % size).toInt()
        var i = 0
        while (i < n) {
            val c = min(n - i, size - pos)
            System.arraycopy(chunk, i, ring, pos, c)
            i += c
            pos = (pos + c) % size
        }
        total += n
    }

    private fun takeClipLocked(): Clip {
        val size = ring.size
        val end = min(saveEnd, total)
        val start = max(saveStart, total - size)
        val len = (end - start).coerceAtLeast(0).toInt()
        val out = ShortArray(len)
        var src = (start % size).toInt()
        var o = 0
        while (o < len) {
            val c = min(len - o, size - src)
            System.arraycopy(ring, src, out, o, c)
            o += c
            src = (src + c) % size
        }
        val startMs = System.currentTimeMillis() - (total - start) * 1000L / SAMPLE_RATE
        val toqueS = if (saveTap >= start) (saveTap - start).toDouble() / SAMPLE_RATE else 0.0
        val frase = saveFrase
        saveStart = -1
        saveEnd = -1
        saveTap = -1
        saveFinToque = -1
        saveFrase = null
        esperandoFinOrden = false
        return Clip(out, startMs, lastLocation, toqueS, frase)
    }

    private fun finishPendingSaveNow() {
        var clip: Clip? = null
        synchronized(lock) {
            if (saveEnd >= 0 && ring.isNotEmpty()) {
                saveEnd = total
                clip = takeClipLocked()
            }
        }
        val c = clip
        if (c != null) runIo { writeClip(c) }
    }

    // ───────────────────────── Guardar momento ─────────────────────────

    private fun requestSave() {
        if (!EcoState.running || EcoState.paused || !capturing) return
        synchronized(lock) {
            if (ring.isEmpty()) return
            val maxLen = ring.size.toLong() - SAMPLE_RATE
            if (saveEnd < 0) {
                saveStart = max(0L, total - activeBefore.toLong() * SAMPLE_RATE)
                saveEnd = min(saveStart + maxLen, total + activeAfter.toLong() * SAMPLE_RATE)
                saveTap = total
            } else {
                // Tocar otra vez mientras se guarda = alargar el momento.
                saveEnd = min(saveStart + maxLen, max(saveEnd, total + activeAfter.toLong() * SAMPLE_RATE))
            }
            saveFinToque = saveEnd
        }
        EcoState.lastSaved = ""
        buzz()
        refreshLocation()
        updateLiveState()
        refreshNotification()
    }

    /**
     * Oyó "Eco, recuérdame…": guarda lo que ya escuchó y sigue grabando mientras dictas la orden
     * (hasta que te callas, máximo 30 s). Vibra dos veces para que sepas que te escuchó.
     */
    private fun ordenDeVoz(frase: String, desde: Long) {
        synchronized(lock) {
            if (ring.isEmpty() || !EcoState.running || EcoState.paused) return
            val maxLen = ring.size.toLong() - SAMPLE_RATE
            val tope = total + DetectorVoz.ORDEN_MAX_S.toLong() * SAMPLE_RATE
            if (saveEnd < 0) {
                saveStart = max(0L, total - activeBefore.toLong() * SAMPLE_RATE)
                saveEnd = min(saveStart + maxLen, tope)
                saveFinToque = -1
            } else {
                saveEnd = min(saveStart + maxLen, max(saveEnd, tope))
            }
            saveTap = max(saveStart, desde)  // ahí empieza la orden: la laptop la busca justo ahí
            saveFrase = frase
            esperandoFinOrden = true
        }
        BordeVoz.mostrar(this)
        main.post {
            EcoState.vozUltimaMs = System.currentTimeMillis()
            EcoState.vozFrase = frase
            EcoState.lastSaved = ""
            buzzVoz()
            refreshLocation()
            updateLiveState()
            refreshNotification()
        }
    }

    /** Te callaste después de la orden: el momento termina medio segundo después (o cuando pedía el toque). */
    private fun finDeOrden() {
        synchronized(lock) {
            if (!esperandoFinOrden || saveEnd < 0) return
            esperandoFinOrden = false
            saveEnd = max(saveFinToque, min(saveEnd, total + SAMPLE_RATE / 2))
        }
        BordeVoz.ocultar()
        main.post { updateLiveState() }
    }

    private fun writeClip(clip: Clip) {
        if (clip.pcm.size < SAMPLE_RATE) return // menos de 1 segundo: nada útil
        val dir = pendingDir(this)
        var name = "eco_" + SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date(clip.startMs))
        if (File(dir, "$name.wav").exists()) name += "_" + (System.currentTimeMillis() % 1000)

        val meta = JSONObject()
            .put("inicio_ms", clip.startMs)
            .put("duracion_s", clip.pcm.size.toDouble() / SAMPLE_RATE)
            .put("toque_s", clip.toqueS)
            .put("app", "eco-android-1")
        if (clip.frase != null) meta.put("orden", true).put("frase", clip.frase)
        meta.put("filtrar_multimedia", prefs.ignorarMultimedia)
        multimedia?.tramosEntre(clip.startMs, clip.startMs + clip.pcm.size * 1000L / SAMPLE_RATE)
            ?.let { if (it.length() > 0) meta.put("multimedia_ms", it) }
        clip.location?.let {
            meta.put("lat", it.latitude)
                .put("lon", it.longitude)
                .put("precision_m", it.accuracy.toDouble())
                .put("loc_ms", it.time)
        }
        File(dir, "$name.json").writeText(meta.toString())
        val part = File(dir, "$name.wav.part")
        Wav.write(part, clip.pcm, SAMPLE_RATE)
        part.renameTo(File(dir, "$name.wav"))

        val hora = SimpleDateFormat("HH:mm", Locale.US).format(Date())
        EcoState.lastSaved = "Guardado a las $hora · ${formatDuration(clip.pcm.size / SAMPLE_RATE)}"
        main.post {
            refreshNotification()
            vigilarAlertas()
        }
        uploadPending()
    }

    // ───────────────────────── Modo reunión ─────────────────────────

    private fun startMeeting() {
        if (EcoState.reunionInicioMs > 0) return
        estabaEnPausa = EcoState.paused
        if (!ensureForeground()) return
        // El búfer de momentos suelta el micrófono: la reunión lo graba todo.
        if (capturing) stopRecorder(flushSave = true)
        EcoState.paused = false
        val ahora = System.currentTimeMillis()
        reunionClave = "reu_" + SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date(ahora))
        EcoState.reunionParte = 0
        EcoState.reunionError = null
        refreshLocation()
        if (!openPart()) {
            EcoState.reunionInicioMs = 0
            if (!estabaEnPausa) startRecorder()
            refreshNotification()
            return
        }
        EcoState.reunionInicioMs = ahora
        buzz()
        main.postDelayed(rotarParte, REUNION_PARTE_MS)
        refreshNotification()
    }

    private fun stopMeeting() {
        if (EcoState.reunionInicioMs == 0L) return
        main.removeCallbacks(rotarParte)
        closePart(final = true)
        esperarReunion(reunionClave)
        EcoState.reunionInicioMs = 0
        buzz()
        Toast.makeText(this, "Reunión guardada. Te aviso cuando tu laptop la cuente.", Toast.LENGTH_SHORT).show()
        EcoState.paused = estabaEnPausa
        if (!EcoState.paused) startRecorder()
        checkBatteryNow()
        runIo { uploadPending() }
        refreshNotification()
    }

    /** Cada 10 minutos: cierra la parte actual (para subirla) y abre la siguiente. */
    private val rotarParte = object : Runnable {
        override fun run() {
            if (EcoState.reunionInicioMs == 0L) return
            if (System.currentTimeMillis() - EcoState.reunionInicioMs > REUNION_MAX_MS) {
                stopMeeting()  // tope de seguridad: 8 horas
                return
            }
            closePart(final = false)
            if (!openPart()) {
                // No se pudo seguir: lo grabado ya quedó guardado; cerramos la reunión con una marca final.
                finishMarker()
                esperarReunion(reunionClave)
                EcoState.reunionInicioMs = 0
                EcoState.paused = estabaEnPausa
                if (!EcoState.paused) startRecorder()
                refreshNotification()
                return
            }
            refreshNotification()
            runIo { uploadPending() }
            main.postDelayed(this, REUNION_PARTE_MS)
        }
    }

    @Suppress("DEPRECATION")
    private fun newRecorder(): MediaRecorder =
        if (Build.VERSION.SDK_INT >= 31) MediaRecorder(this) else MediaRecorder()

    private fun openPart(): Boolean {
        val n = EcoState.reunionParte + 1
        val file = File(meetingDir(this), "%s_p%03d.m4a".format(Locale.US, reunionClave, n))
        val mr = newRecorder()
        return try {
            mr.setAudioSource(MediaRecorder.AudioSource.MIC)
            mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            mr.setAudioChannels(1)
            mr.setAudioSamplingRate(SAMPLE_RATE)
            mr.setAudioEncodingBitRate(32_000)
            mr.setOutputFile(file.absolutePath)
            mr.setOnErrorListener { _, what, _ ->
                EcoState.reunionError = "El micrófono se detuvo ($what)"
                main.post { stopMeeting() }
            }
            mr.prepare()
            mr.start()
            grabadora = mr
            parteArchivo = file
            parteInicioMs = System.currentTimeMillis()
            EcoState.reunionParte = n
            acquireWakeLock()
            true
        } catch (e: Exception) {
            mr.release()
            file.delete()
            EcoState.reunionError = "No se pudo grabar la reunión (${e.javaClass.simpleName})"
            false
        }
    }

    private fun closePart(final: Boolean) {
        val mr = grabadora ?: return
        val file = parteArchivo
        grabadora = null
        parteArchivo = null
        val ok = try {
            mr.stop()
            true
        } catch (e: Exception) {
            false  // parte demasiado corta o micrófono interrumpido
        } finally {
            mr.release()
            if (EcoState.reunionInicioMs == 0L || final) releaseWakeLock()
        }
        val n = EcoState.reunionParte
        if (ok && file != null && file.length() > 0) {
            val destino = File(pendingDir(this), file.name)
            writePartMeta(destino.nameWithoutExtension, n, final, parteInicioMs, System.currentTimeMillis())
            if (!file.renameTo(destino)) {
                file.copyTo(destino, overwrite = true)
                file.delete()
            }
        } else {
            file?.delete()
            if (final) finishMarker()
        }
    }

    /** Si la última parte salió vacía, mandamos un pedacito de silencio marcado como final
     *  para que la laptop sepa que la reunión terminó. */
    private fun finishMarker() {
        val n = EcoState.reunionParte
        val nombre = "%s_p%03d".format(Locale.US, reunionClave, n)
        val ahora = System.currentTimeMillis()
        Wav.write(File(pendingDir(this), "$nombre.wav"), ShortArray(SAMPLE_RATE / 5), SAMPLE_RATE)
        writePartMeta(nombre, n, true, ahora, ahora)
    }

    private fun writePartMeta(nombre: String, n: Int, final: Boolean, inicio: Long, fin: Long) {
        val meta = JSONObject()
            .put("inicio_ms", inicio)
            .put("duracion_s", (fin - inicio) / 1000.0)
            .put("app", "eco-android-1")
            .put(
                "sesion", JSONObject()
                    .put("clave", reunionClave)
                    .put("tipo", "reunion")
                    .put("parte", n)
                    .put("final", final)
            )
        meta.put("filtrar_multimedia", prefs.ignorarMultimedia)
        multimedia?.tramosEntre(inicio, fin)?.let { if (it.length() > 0) meta.put("multimedia_ms", it) }
        lastLocation?.let {
            meta.put("lat", it.latitude).put("lon", it.longitude)
                .put("precision_m", it.accuracy.toDouble()).put("loc_ms", it.time)
        }
        File(pendingDir(this), "$nombre.json").writeText(meta.toString())
    }

    // ───────────────────────── Subida a la laptop ─────────────────────────

    private val uploadLoop = object : Runnable {
        override fun run() {
            if (!EcoState.running) return
            val ronda = uploadRounds++
            runIo {
                uploadPending()
                revisarAlerta()
                revisarReuniones()
                if (ronda % LATIDO_EVERY_ROUNDS == 0) latido(estadoTexto())
                if (ronda % UPDATE_EVERY_ROUNDS == 0) checkForUpdate()
                sincronizarFinanzas(ronda)
            }
            main.postDelayed(this, UPLOAD_EVERY_MS)
        }
    }

    // ───────────────────────── Tu reunión está lista ─────────────────────────
    // Al terminar una reunión la laptop tarda unos minutos en contártela (crónica). Apuntamos su clave y, en
    // cada vuelta de subida, preguntamos si ya está; cuando sí, una notificación lleva directo a leerla.

    private fun esperarReunion(clave: String) {
        if (clave.isBlank()) return
        val otras = prefs.reunionesEsperando.filterNot { it.substringBefore('|') == clave }
        prefs.reunionesEsperando = (otras + "$clave|${System.currentTimeMillis()}").toSet()
    }

    private fun dejarDeEsperarReunion(clave: String) {
        prefs.reunionesEsperando = prefs.reunionesEsperando.filterNot { it.substringBefore('|') == clave }.toSet()
    }

    private fun revisarReuniones() {
        if (prefs.server.isBlank()) return
        val ahora = System.currentTimeMillis()
        for (entrada in prefs.reunionesEsperando) {
            val clave = entrada.substringBefore('|')
            val desde = entrada.substringAfter('|', "").toLongOrNull() ?: 0L
            if (ahora - desde > REUNION_ESPERA_MAX_MS) {
                dejarDeEsperarReunion(clave)
                continue
            }
            // Sin conexión o la laptop todavía no recibe nada de esta reunión: se intenta en la siguiente vuelta.
            val r = Net.reunion(prefs.server, prefs.token, clave = clave) ?: continue
            val j = r.json ?: continue
            when (j.optString("estado")) {
                "lista" -> {
                    dejarDeEsperarReunion(clave)
                    val m = j.optJSONObject("reunion") ?: continue
                    val id = m.optLong("id", -1L)
                    if (id > 0) {
                        val titulo = m.optString("titulo").ifBlank { "Tu reunión" }
                        val conCronica = !m.isNull("cronica") && m.optString("cronica").isNotBlank()
                        main.post { avisarReunionLista(id, titulo, conCronica) }
                    }
                }
                "borrada" -> dejarDeEsperarReunion(clave)
            }
        }
    }

    private fun avisarReunionLista(id: Long, titulo: String, conCronica: Boolean) {
        val intent = Intent(this, ReunionesActivity::class.java)
            .putExtra(ReunionesActivity.EXTRA_ID, id)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val clave = (id % 1000).toInt()
        val abrir = PendingIntent.getActivity(
            this, NOTIF_REUNION + clave, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val texto = if (conCronica) "«$titulo». Toca para leer lo que pasó, contado paso a paso."
        else "«$titulo». Toca para ver el resumen."
        val n = Notification.Builder(this, CH_ALERTS)
            .setSmallIcon(R.drawable.ic_eco)
            .setColor(ACCENT)
            .setContentTitle("Tu reunión ya está lista")
            .setContentText(texto)
            .setStyle(Notification.BigTextStyle().bigText(texto))
            .setContentIntent(abrir)
            .setAutoCancel(true)
            .build()
        getSystemService(NotificationManager::class.java).notify(NOTIF_REUNION + clave, n)
    }

    // ───────────────────────── ¿Estás bien? ─────────────────────────
    // La laptop puede detectar que algo suena a peligro. Aquí solo se MUESTRA la pregunta: el mensaje a
    // tus contactos sale únicamente desde la pantalla de emergencia, manteniendo presionado el botón.

    private var vigilarHasta = 0L
    private val vigilar = object : Runnable {
        override fun run() {
            if (!EcoState.running || SystemClock.uptimeMillis() > vigilarHasta) return
            runIo { revisarAlerta() }
            main.postDelayed(this, ALERTA_RAPIDA_MS)
        }
    }

    /** Después de guardar un momento, pregunta seguido (cada 20 s) mientras la laptop lo analiza. */
    private fun vigilarAlertas() {
        if (!prefs.detectarPeligro) return
        vigilarHasta = SystemClock.uptimeMillis() + VIGILAR_MS
        main.removeCallbacks(vigilar)
        main.postDelayed(vigilar, ALERTA_RAPIDA_MS)
    }

    private fun revisarAlerta() {
        if (!prefs.detectarPeligro || prefs.server.isBlank()) return
        val r = Net.alerta(prefs.server, prefs.token) ?: return
        val nombre = r.optString("nombre").trim()
        if (prefs.nombre.isBlank() && nombre.isNotEmpty() && nombre != "el usuario") prefs.nombre = nombre
        val a = r.optJSONObject("alerta") ?: return
        val id = a.optLong("id", -1L)
        if (id <= prefs.alertaVista) return
        prefs.alertaVista = id
        fun texto(k: String) = if (a.isNull(k)) "" else a.optString(k)
        main.post { Emergencia.mostrarAviso(this, id, texto("que_paso"), texto("frase"), texto("hora")) }
    }

    private fun estadoTexto(): String = when {
        !EcoState.running -> "apagado"
        EcoState.reunionInicioMs > 0 -> "reunion"
        EcoState.pausaBateria -> "pausa_bateria"
        EcoState.paused -> "pausa"
        EcoState.cedido != null -> "pausa_cedida"
        else -> "escuchando"
    }

    /**
     * Otra app graba, hay una llamada o usas WhatsApp, la cámara…: Eco suelta el micrófono (y el silencio del
     * doble toque) para no estorbar, y lo vuelve a tomar solo unos segundos después de que termines.
     * Durante una reunión no cede: la grabaste a propósito.
     */
    private fun aplicarCeder() {
        val c = ceder ?: return
        if (!EcoState.running || EcoState.reunionInicioMs > 0) {
            if (EcoState.cedido != null) {
                EcoState.cedido = null
                refreshNotification()
            }
            return
        }
        val motivo = c.revisar(if (capturing) recorder?.audioSessionId ?: 0 else 0)
        if (motivo == EcoState.cedido) return
        EcoState.cedido = motivo
        if (motivo != null) {
            if (capturing) stopRecorder(flushSave = true)   // si estabas guardando un momento, se guarda lo que había
            volumen?.actualizar(escuchando = false, habilitado = prefs.dobleVolumen)
        } else if (!EcoState.paused) {
            startRecorder()
        }
        refreshNotification()
        EcoWidget.refresh(this)
    }

    /**
     * Finanzas sin abrir la pantalla: si anotaste algo sin conexión, se sube en la primera vuelta en que la
     * laptop responda (cada 2 min); y cada 10 min se baja lo que hayas anotado allá, para verlo luego sin conexión.
     */
    private fun sincronizarFinanzas(ronda: Int) {
        if (prefs.server.isBlank()) return
        val finanzas = getSharedPreferences(Fin.LOCAL, Context.MODE_PRIVATE)
        if (FinLocal.pendientes(finanzas) == 0 && ronda % LATIDO_EVERY_ROUNDS != 0) return
        val r = FinLocal.sincronizar(this, finanzas, prefs.server, prefs.token)
        if (r.cambio) FinWidget.refresh(this)   // si bajó algo nuevo (anotado en la laptop), el widget lo muestra
    }

    /** "Sigo vivo": si deja de llegar, la laptop te avisa por Telegram. */
    private fun latido(estado: String) {
        if (prefs.server.isBlank()) return
        val pendientes = pendingDir(this).listFiles()?.count { isUploadable(it) } ?: 0
        val json = JSONObject()
            .put("estado", estado)
            .put("bateria", EcoState.batteryPct)
            .put("cargando", EcoState.charging)
            .put("pendientes", pendientes)
            .put("version", try { Updater.installedName(this) } catch (_: Exception) { "" })
        Net.latido(prefs.server, prefs.token, json.toString())
    }

    /** ¿Hay una versión nueva de Eco (en internet o en tu laptop)? Te avisa con una notificación. */
    private fun checkForUpdate() {
        val info = Updater.refresh(this, prefs.server, prefs.token) ?: return
        Updater.avisar(this, info)
    }

    private fun uploadOnce() {
        runIo {
            uploadPending()
            main.post { if (!EcoState.running) stopSelf() }
        }
    }

    /**
     * Sube lo pendiente, en orden de grabación. Lo que elegiste subir primero (un momento o una reunión completa)
     * va antes que todo y le dice a la laptop que también lo procese primero.
     */
    private fun uploadPending() {
        val dir = pendingDir(this)
        if ((dir.listFiles() ?: emptyArray()).none { isUploadable(it) }) return
        if (prefs.server.isBlank()) {
            EcoState.lastUpload = "Falta la dirección de tu laptop"
            EcoState.lastUploadOk = false
            return
        }
        val intentados = HashSet<String>()
        while (true) {
            // Se vuelve a mirar en cada vuelta: si eliges otra cosa mientras sube, esa va enseguida.
            val primero = prefs.subirPrimero
            val wav = (dir.listFiles() ?: emptyArray())
                .filter { isUploadable(it) && it.name !in intentados }
                .minWithOrNull(compareBy<File>({ primero.isEmpty() || grupoDe(it.name) != primero }, { it.name }))
                ?: break
            intentados.add(wav.name)
            val meta = File(dir, wav.nameWithoutExtension + ".json")
            var metaTexto = if (meta.exists()) meta.readText() else null
            if (primero.isNotEmpty() && grupoDe(wav.name) == primero) {
                metaTexto = try {
                    JSONObject(metaTexto ?: "{}").put("primero", true).toString()
                } catch (_: Exception) {
                    metaTexto
                }
            }
            val result = Net.upload(prefs.server, prefs.token, wav, metaTexto)
            if (result.ok) {
                wav.delete()
                meta.delete()
                val hora = SimpleDateFormat("HH:mm", Locale.US).format(Date())
                EcoState.lastUpload = "Llegó a tu laptop a las $hora"
                EcoState.lastUploadOk = true
            } else {
                EcoState.lastUpload = result.message
                EcoState.lastUploadOk = false
                break
            }
        }
        // Ya subió todo lo que elegiste (y no es la reunión que sigue grabando): la fila vuelve a ir en orden.
        val primero = prefs.subirPrimero
        if (primero.isNotEmpty() && !(EcoState.reunionInicioMs > 0 && reunionClave == primero) &&
            (dir.listFiles() ?: emptyArray()).none { isUploadable(it) && grupoDe(it.name) == primero }
        ) {
            prefs.subirPrimero = ""
        }
    }

    private fun runIo(block: () -> Unit) {
        try {
            io.execute {
                try { block() } catch (_: Exception) {}
            }
        } catch (_: RejectedExecutionException) {
        }
    }

    // ───────────────────────── Estado y notificación ─────────────────────────

    private val tick = object : Runnable {
        override fun run() {
            if (!EcoState.running) return
            updateLiveState()
            aplicarCeder()
            val escuchando = !EcoState.paused && EcoState.reunionInicioMs == 0L && capturing
            volumen?.actualizar(escuchando, prefs.dobleVolumen)
            tickCount++
            if (EcoState.savingRemainingSec >= 0 && tickCount % 5 == 0) refreshNotification()
            main.postDelayed(this, 1_000)
        }
    }

    private fun updateLiveState() {
        synchronized(lock) {
            EcoState.bufferedSec = (min(total, activeBefore.toLong() * SAMPLE_RATE) / SAMPLE_RATE).toInt()
            EcoState.savingRemainingSec =
                if (saveEnd >= 0) ((saveEnd - total).coerceAtLeast(0) / SAMPLE_RATE).toInt() else -1
        }
    }

    private fun buildNotification(): Notification {
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), flags)
        val save = PendingIntent.getService(this, 1, Intent(this, EcoService::class.java).setAction(ACTION_SAVE), flags)
        val pause = PendingIntent.getService(this, 2, Intent(this, EcoService::class.java).setAction(ACTION_PAUSE), flags)
        val icon = Icon.createWithResource(this, R.drawable.ic_eco)

        val saving = EcoState.savingRemainingSec >= 0
        val enReunion = EcoState.reunionInicioMs > 0
        val title: String
        val text: String
        when {
            enReunion -> {
                title = "Grabando reunión"
                val pct = EcoState.batteryPct
                text = if (pct in 0..BATERIA_PAUSA && !EcoState.charging) {
                    "Batería en $pct %: la reunión sigue grabando. Conecta el cargador si puedes."
                } else if (EcoState.multimedia && prefs.ignorarMultimedia) {
                    "Suena un video o música del teléfono: Eco lo deja fuera de la reunión."
                } else {
                    "Parte ${EcoState.reunionParte} · cada 10 min se sube sola a tu laptop"
                }
            }
            EcoState.pausaBateria -> {
                title = "Eco en pausa: batería baja"
                text = "Tienes ${EcoState.batteryPct} %. Vuelve a escuchar solo cuando conectes el cargador."
            }
            EcoState.paused -> {
                title = "Eco en pausa"
                text = "Micrófono apagado. Nada se está escuchando."
            }
            EcoState.cedido != null -> {
                title = "Eco en pausa un momento"
                text = "${fraseCedido(EcoState.cedido ?: "")}. Vuelve a escuchar solo cuando termines."
            }
            EcoState.multimedia && prefs.ignorarMultimedia && !saving -> {
                title = "Eco escuchando"
                text = "Suena un video o música del teléfono: no se guarda lo que suena."
            }
            saving -> {
                title = "Guardando momento…"
                text = "Faltan ${formatDuration(EcoState.savingRemainingSec)} · toca Guardar otra vez para alargar"
            }
            EcoState.lastSaved.isNotEmpty() -> {
                title = "Eco escuchando"
                text = "✓ ${EcoState.lastSaved}"
            }
            else -> {
                title = "Eco escuchando"
                text = "Últimos ${formatDuration(activeBefore)} en memoria · se borran solos"
            }
        }

        val builder = Notification.Builder(this, CH_ACTIVE)
            .setSmallIcon(R.drawable.ic_eco)
            .setColor(ACCENT)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
        if (enReunion) {
            val terminar = PendingIntent.getService(
                this, 5, Intent(this, EcoService::class.java).setAction(ACTION_REUNION_TERMINAR), flags
            )
            builder.addAction(Notification.Action.Builder(icon, "Terminar reunión", terminar).build())
            builder.setUsesChronometer(true).setWhen(EcoState.reunionInicioMs).setShowWhen(true)
        } else {
            if (!EcoState.paused) {
                builder.addAction(Notification.Action.Builder(icon, if (saving) "Alargar" else "Guardar momento", save).build())
            }
            builder.addAction(Notification.Action.Builder(icon, if (EcoState.paused) "Reanudar" else "Pausar", pause).build())
        }
        if (Build.VERSION.SDK_INT >= 31) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        }
        return builder.build()
    }

    private fun refreshNotification() {
        EcoWidget.refresh(this)
        if (!EcoState.running) return
        getSystemService(NotificationManager::class.java).notify(NOTIF_ID, buildNotification())
    }

    private fun notifyStopped() {
        val intent = Intent(this, MainActivity::class.java)
            .putExtra(MainActivity.EXTRA_AUTOSTART, true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val open = PendingIntent.getActivity(
            this, 4, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n = Notification.Builder(this, CH_ALERTS)
            .setSmallIcon(R.drawable.ic_eco)
            .setColor(ACCENT)
            .setContentTitle("Eco se detuvo")
            .setContentText("Android lo cerró. Toca para volver a escuchar.")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        getSystemService(NotificationManager::class.java).notify(NOTIF_STOPPED, n)
    }

    // ───────────────────────── Utilidades ─────────────────────────

    private fun has(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun hasLocationPermission() =
        has(Manifest.permission.ACCESS_FINE_LOCATION) || has(Manifest.permission.ACCESS_COARSE_LOCATION)

    @SuppressLint("MissingPermission")
    private fun refreshLocation() {
        if (!hasLocationPermission()) return
        val lm = getSystemService(LocationManager::class.java) ?: return
        val providers = listOf(
            LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER
        )
        val known = providers.mapNotNull { p ->
            try { lm.getLastKnownLocation(p) } catch (_: Exception) { null }
        }.maxByOrNull { it.time }
        if (known != null) lastLocation = known
        if (Build.VERSION.SDK_INT >= 30) {
            val provider = when {
                lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER) -> LocationManager.NETWORK_PROVIDER
                lm.isProviderEnabled(LocationManager.GPS_PROVIDER) -> LocationManager.GPS_PROVIDER
                else -> return
            }
            try {
                lm.getCurrentLocation(provider, null, mainExecutor) { loc -> if (loc != null) lastLocation = loc }
            } catch (_: Exception) {
            }
        }
    }

    private fun buzz() {
        try {
            vibrator()?.vibrate(VibrationEffect.createOneShot(70, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (_: Exception) {
        }
    }

    /**
     * Dos toques firmes: "te escuché, sigue hablando". Distinto del toque de Guardar.
     * Va como alarma para que Android no lo calle aunque tengas apagada la vibración al tocar.
     */
    @Suppress("DEPRECATION")
    private fun buzzVoz() {
        val v = vibrator() ?: return
        val tiempos = longArrayOf(0, 110, 110, 110)
        val efecto = if (v.hasAmplitudeControl()) VibrationEffect.createWaveform(tiempos, intArrayOf(0, 255, 0, 255), -1)
        else VibrationEffect.createWaveform(tiempos, -1)
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                v.vibrate(efecto, VibrationAttributes.createForUsage(VibrationAttributes.USAGE_ALARM))
            } else {
                v.vibrate(efecto, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build())
            }
        } catch (_: Exception) {
            try { v.vibrate(efecto) } catch (_: Exception) {}
        }
    }

    @Suppress("DEPRECATION")
    private fun vibrator(): Vibrator? =
        if (Build.VERSION.SDK_INT >= 31) getSystemService(VibratorManager::class.java)?.defaultVibrator
        else getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator

    @SuppressLint("WakelockTimeout")
    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "eco:microfono")
            .apply { setReferenceCounted(false); acquire() }
    }

    private fun releaseWakeLock() {
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
    }
}
