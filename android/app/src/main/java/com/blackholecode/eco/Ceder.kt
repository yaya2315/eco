package com.blackholecode.eco

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.AudioRecordingConfiguration
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.Process
import android.os.SystemClock
import android.provider.MediaStore

/**
 * Cuándo Eco suelta el micrófono para no estorbar, y lo vuelve a tomar solo:
 *  1. Otra app empieza a grabar (WhatsApp, la cámara, el dictado de Google…): Android lo avisa al instante.
 *  2. Estás en una llamada o videollamada (normal, WhatsApp, Meet…).
 *  3. Abriste una app que usa el micrófono o reproduce sonidos (WhatsApp, la cámara, Instagram, TikTok…).
 *     Algunas apps ni siquiera intentan grabar si ven el micrófono ocupado. Para saber qué app tienes en
 *     pantalla, Android pide el permiso «Acceso al uso»; sin él funcionan solo 1 y 2. (Los sonidos de los
 *     stickers no dependen de esto: VolumeKeys suelta su silencio en cuanto desbloqueas el teléfono.)
 * Cuando todo termina, espera unos segundos y Eco vuelve a escuchar. Mientras está cedido, nada se graba.
 */
class CederMicrofono(private val context: Context, private val alCambiar: () -> Unit) {

    companion object {
        /** Segundos de calma antes de volver a tomar el micrófono (para no saltar entre apps). */
        private const val SOLTAR_MS = 3_000L

        /** Android a veces anota con retraso qué app abriste: se vuelve a mirar un poco hacia atrás. */
        private const val TRASLAPE_MS = 5_000L

        /** MediaRecorder.AudioSource.HOTWORD (oculto en el SDK): el «Ok Google» que escucha de fondo. */
        private const val FUENTE_HOTWORD = 1999

        /** Apps que graban audio o video, o reproducen notas de voz y stickers con sonido. */
        private val APPS = mapOf(
            "com.whatsapp" to "WhatsApp",
            "com.whatsapp.w4b" to "WhatsApp Business",
            "org.telegram.messenger" to "Telegram",
            "org.telegram.messenger.web" to "Telegram",
            "org.thunderdog.challegram" to "Telegram",
            "com.instagram.android" to "Instagram",
            "com.instagram.barcelona" to "Threads",
            "com.facebook.orca" to "Messenger",
            "com.facebook.katana" to "Facebook",
            "com.facebook.lite" to "Facebook",
            "com.zhiliaoapp.musically" to "TikTok",
            "com.ss.android.ugc.trill" to "TikTok",
            "com.snapchat.android" to "Snapchat",
            "org.thoughtcrime.securesms" to "Signal",
            "com.discord" to "Discord",
            "us.zoom.videomeetings" to "Zoom",
            "com.google.android.apps.tachyon" to "Meet",
            "com.google.android.apps.meetings" to "Meet",
            "com.microsoft.teams" to "Teams",
            "com.skype.raider" to "Skype",
            "com.viber.voip" to "Viber",
            "jp.naver.line.android" to "LINE",
        )
    }

    private val main = Handler(Looper.getMainLooper())
    private val audio = context.getSystemService(AudioManager::class.java)
    private val power = context.getSystemService(PowerManager::class.java)
    private val usos = context.getSystemService(UsageStatsManager::class.java)
    private val prefs = Prefs(context)

    /** Cámaras y grabadoras instaladas (cada teléfono trae las suyas). */
    private val camaras: Set<String> by lazy {
        paquetesQueAbren(
            MediaStore.ACTION_IMAGE_CAPTURE, MediaStore.ACTION_VIDEO_CAPTURE,
            MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA, MediaStore.INTENT_ACTION_VIDEO_CAMERA,
        )
    }
    private val grabadoras: Set<String> by lazy { paquetesQueAbren(MediaStore.Audio.Media.RECORD_SOUND_ACTION) }

    private var escuchando = false
    private var appEnPantalla: String? = null
    private var eventosDesde = 0L
    private var motivoVisto: String? = null
    private var calmaDesde = 0L

    /** Por qué Eco tiene cedido el micrófono ahora («WhatsApp», «una llamada»…), o null si puede escuchar. */
    var motivo: String? = null
        private set

    private val alGrabar = object : AudioManager.AudioRecordingCallback() {
        override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) = alCambiar()
    }

    fun iniciar() {
        if (escuchando) return
        escuchando = true
        try { audio.registerAudioRecordingCallback(alGrabar, main) } catch (_: Exception) {}
    }

    fun detener() {
        if (!escuchando) return
        escuchando = false
        try { audio.unregisterAudioRecordingCallback(alGrabar) } catch (_: Exception) {}
        motivo = null
        motivoVisto = null
        appEnPantalla = null
    }

    /**
     * Se llama cada segundo y cada vez que alguien empieza o deja de grabar. [miSesion] = la sesión de audio del
     * micrófono de Eco (0 si ahora no lo tiene abierto). Devuelve el motivo para ceder, o null.
     */
    fun revisar(miSesion: Int): String? {
        val ahora = SystemClock.elapsedRealtime()
        val visto = if (prefs.cederMicrofono) buscarMotivo(miSesion) else null
        if (visto != null) {
            motivoVisto = visto
            motivo = visto
            calmaDesde = 0L
        } else if (motivo != null) {
            // Ya no hay nada: espera unos segundos de calma antes de devolver el micrófono.
            if (calmaDesde == 0L) calmaDesde = ahora
            if (ahora - calmaDesde >= SOLTAR_MS || !prefs.cederMicrofono) {
                motivo = null
                motivoVisto = null
                calmaDesde = 0L
            }
        }
        return motivo
    }

    private fun buscarMotivo(miSesion: Int): String? {
        // Llamada o videollamada (de cualquier app).
        val modo = try { audio.mode } catch (_: Exception) { AudioManager.MODE_NORMAL }
        if (modo == AudioManager.MODE_IN_CALL || modo == AudioManager.MODE_IN_COMMUNICATION || modo >= 4) {
            return "una llamada"
        }
        // Otra app está grabando (o Android le dio el micrófono a otra y a Eco le llega silencio).
        // El «Ok Google» que siempre escucha no cuenta: si no, Eco nunca volvería a escuchar.
        val grabaciones = try {
            audio.activeRecordingConfigurations.filter { it.clientAudioSource != FUENTE_HOTWORD }
        } catch (_: Exception) {
            emptyList()
        }
        val mia = if (miSesion != 0) grabaciones.firstOrNull { it.clientAudioSessionId == miSesion } else null
        if (mia != null && Build.VERSION.SDK_INT >= 29 && mia.isClientSilenced) return quienGraba()
        // Si Eco tiene el micrófono pero el teléfono no deja reconocer cuál es la suya, se cuenta una como de Eco.
        val otras = if (miSesion == 0) grabaciones.size else grabaciones.size - 1
        if (otras > 0) return quienGraba()
        // La app que tienes en pantalla (solo con la pantalla encendida y el permiso «Acceso al uso»).
        val app = appActual() ?: return null
        return if (estorba(app)) nombre(app) else null
    }

    private fun quienGraba(): String = appEnPantalla?.let { nombre(it) } ?: "otra app que usa el micrófono"

    private fun estorba(paquete: String): Boolean =
        paquete in APPS || paquete in camaras || paquete in grabadoras

    private fun nombre(paquete: String): String = APPS[paquete] ?: when (paquete) {
        in camaras -> "la cámara"
        in grabadoras -> "la grabadora"
        else -> "otra app que usa el micrófono"
    }

    /** La app que está en pantalla ahora, según los avisos de Android desde la última vez. */
    private fun appActual(): String? {
        if (!power.isInteractive || !tienePermisoDeUso(context)) {
            appEnPantalla = null
            eventosDesde = 0L
            return null
        }
        val ahora = System.currentTimeMillis()
        val desde = if (eventosDesde == 0L) ahora - 10 * 60_000L else eventosDesde - TRASLAPE_MS
        try {
            val eventos = usos.queryEvents(desde, ahora)
            val e = UsageEvents.Event()
            while (eventos.hasNextEvent()) {
                eventos.getNextEvent(e)
                @Suppress("DEPRECATION")
                if (e.eventType == UsageEvents.Event.MOVE_TO_FOREGROUND) appEnPantalla = e.packageName
            }
        } catch (_: Exception) {
            return appEnPantalla
        }
        eventosDesde = ahora
        return appEnPantalla
    }

    private fun paquetesQueAbren(vararg acciones: String): Set<String> {
        val pm = context.packageManager
        val propio = context.packageName
        val salida = HashSet<String>()
        for (a in acciones) {
            try {
                @Suppress("DEPRECATION")
                pm.queryIntentActivities(Intent(a), PackageManager.MATCH_DEFAULT_ONLY)
                    .mapNotNullTo(salida) { it.activityInfo?.packageName?.takeIf { p -> p != propio } }
            } catch (_: Exception) {
            }
        }
        return salida
    }
}

/** ¿Diste el permiso «Acceso al uso» (para saber qué app tienes en pantalla)? */
fun tienePermisoDeUso(context: Context): Boolean = try {
    val ops = context.getSystemService(AppOpsManager::class.java)
    val modo = if (Build.VERSION.SDK_INT >= 29) {
        ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    } else {
        @Suppress("DEPRECATION")
        ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    }
    modo == AppOpsManager.MODE_ALLOWED
} catch (_: Exception) {
    false
}

/** «Mientras usas WhatsApp», «Estás en una llamada»… para la notificación, la app y el widget. */
fun fraseCedido(motivo: String): String = when (motivo) {
    "una llamada" -> "Estás en una llamada"
    "otra app que usa el micrófono" -> "Otra app está usando el micrófono"
    else -> "Mientras usas $motivo"
}
