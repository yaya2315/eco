package com.blackholecode.eco

import android.content.Context

/** Ajustes guardados en el teléfono. */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("eco", Context.MODE_PRIVATE)

    /** IP y puerto de la laptop, por ejemplo 192.168.1.50:8765 */
    var server: String
        get() = sp.getString(K_SERVER, "") ?: ""
        set(value) = sp.edit().putString(K_SERVER, value.trim()).apply()

    /** Clave compartida con el servidor (la misma que pusiste en config.toml). */
    var token: String
        get() = sp.getString(K_TOKEN, "") ?: ""
        set(value) = sp.edit().putString(K_TOKEN, value.trim()).apply()

    /** Cuántos segundos hacia atrás se guardan al tocar "Guardar momento". */
    var beforeSec: Int
        get() = sp.getInt(K_BEFORE, DEFAULT_BEFORE)
        set(value) = sp.edit().putInt(K_BEFORE, value.coerceIn(MIN_BEFORE, MAX_SECONDS)).apply()

    /** Cuántos segundos se siguen grabando después de tocarlo. */
    var afterSec: Int
        get() = sp.getInt(K_AFTER, DEFAULT_AFTER)
        set(value) = sp.edit().putInt(K_AFTER, value.coerceIn(0, MAX_SECONDS)).apply()

    /** Eco estaba encendido (para ofrecer volver a encenderlo después de una actualización). */
    var activo: Boolean
        get() = sp.getBoolean(K_ACTIVO, false)
        set(value) = sp.edit().putBoolean(K_ACTIVO, value).apply()

    /** Doble toque a "subir volumen" guarda un momento. */
    var dobleVolumen: Boolean
        get() = sp.getBoolean(K_DOBLE_VOLUMEN, true)
        set(value) = sp.edit().putBoolean(K_DOBLE_VOLUMEN, value).apply()

    /** Pasos de volumen multimedia que Eco bajó para ver el doble toque (se devuelven al sonar música). */
    var volumenPrestado: Int
        get() = sp.getInt(K_PRESTADO, 0)
        set(value) = sp.edit().putInt(K_PRESTADO, value.coerceAtLeast(0)).apply()

    /** «Eco, recuérdame…»: activar Eco con la voz (el modelo se baja una vez desde la laptop). */
    var vozActiva: Boolean
        get() = sp.getBoolean(K_VOZ, false)
        set(value) = sp.edit().putBoolean(K_VOZ, value).apply()

    /** No guardar lo que suena en videos, música o juegos del teléfono (el micrófono oye el altavoz). */
    var ignorarMultimedia: Boolean
        get() = sp.getBoolean(K_MULTIMEDIA, true)
        set(value) = sp.edit().putBoolean(K_MULTIMEDIA, value).apply()

    /** Contactos de emergencia (nombre y número), en JSON. Solo viven en el teléfono. */
    var contactosJson: String
        get() = sp.getString(K_CONTACTOS, "[]") ?: "[]"
        set(value) = sp.edit().putString(K_CONTACTOS, value).apply()

    /** Preguntarte "¿estás bien?" cuando la laptop escucha algo que suena a peligro. */
    var detectarPeligro: Boolean
        get() = sp.getBoolean(K_PELIGRO, true)
        set(value) = sp.edit().putBoolean(K_PELIGRO, value).apply()

    /** Avisar también por WhatsApp (abre cada chat con el mensaje listo; tú tocas Enviar). */
    var usarWhatsapp: Boolean
        get() = sp.getBoolean(K_WHATSAPP, true)
        set(value) = sp.edit().putBoolean(K_WHATSAPP, value).apply()

    /** Mandar SMS aunque haya internet (llegan sin tocar nada más). Sin internet, siempre hay SMS. */
    var smsSiempre: Boolean
        get() = sp.getBoolean(K_SMS_SIEMPRE, true)
        set(value) = sp.edit().putBoolean(K_SMS_SIEMPRE, value).apply()

    /** La última pregunta de la laptop que ya te mostramos (para no repetirla). */
    var alertaVista: Long
        get() = sp.getLong(K_ALERTA_VISTA, 0L)
        set(value) = sp.edit().putLong(K_ALERTA_VISTA, value).apply()

    /** Tu nombre en el mensaje de emergencia. */
    var nombre: String
        get() = sp.getString(K_NOMBRE, "") ?: ""
        set(value) = sp.edit().putString(K_NOMBRE, value.trim().take(40)).apply()

    /** Última versión nueva de la que ya avisamos (para no repetir el aviso). */
    var avisoVersion: Long
        get() = sp.getLong(K_AVISO, 0L)
        set(value) = sp.edit().putLong(K_AVISO, value).apply()

    /** Soltar el micrófono solo mientras otra app graba, hay una llamada o usas WhatsApp, la cámara y apps así. */
    var cederMicrofono: Boolean
        get() = sp.getBoolean(K_CEDER, true)
        set(value) = sp.edit().putBoolean(K_CEDER, value).apply()

    /** Lo que elegiste subir primero: un momento ("eco_20261208_101500") o una reunión completa ("reu_…"). "" = en orden. */
    var subirPrimero: String
        get() = sp.getString(K_SUBIR_PRIMERO, "") ?: ""
        set(value) = sp.edit().putString(K_SUBIR_PRIMERO, value).apply()

    /** Quién responde las preguntas a una reunión: "gemini" (rápida y corta), "gemini_detalle" (Gemini a fondo)
     *  u "ollama" (larga y ordenada). "" = lo que diga la laptop. */
    var motorChat: String
        get() = sp.getString(K_MOTOR_CHAT, "") ?: ""
        set(value) = sp.edit().putString(K_MOTOR_CHAT, value).apply()

    /** Cuándo fue ese último aviso (para recordártelo si no la instalas). */
    var avisoVersionMs: Long
        get() = sp.getLong(K_AVISO_MS, 0L)
        set(value) = sp.edit().putLong(K_AVISO_MS, value).apply()

    /** Reuniones que terminaste de grabar y que la laptop todavía puede estar contando ("clave|desde_ms"). */
    var reunionesEsperando: Set<String>
        get() = sp.getStringSet(K_REUNIONES, emptySet()) ?: emptySet()
        set(value) = sp.edit().putStringSet(K_REUNIONES, HashSet(value)).apply()

    companion object {
        const val DEFAULT_BEFORE = 180
        const val DEFAULT_AFTER = 60
        const val MIN_BEFORE = 15
        const val MAX_SECONDS = 300

        private const val K_SERVER = "server"
        private const val K_TOKEN = "token"
        private const val K_BEFORE = "before_sec"
        private const val K_AFTER = "after_sec"
        private const val K_ACTIVO = "activo"
        private const val K_AVISO = "aviso_version"
        private const val K_AVISO_MS = "aviso_version_ms"
        private const val K_MOTOR_CHAT = "motor_chat"
        private const val K_SUBIR_PRIMERO = "subir_primero"
        private const val K_CEDER = "ceder_microfono"
        private const val K_DOBLE_VOLUMEN = "doble_volumen"
        private const val K_PRESTADO = "volumen_prestado"
        private const val K_CONTACTOS = "contactos_emergencia"
        private const val K_PELIGRO = "detectar_peligro"
        private const val K_ALERTA_VISTA = "alerta_vista"
        private const val K_NOMBRE = "nombre"
        private const val K_WHATSAPP = "usar_whatsapp"
        private const val K_SMS_SIEMPRE = "sms_siempre"
        private const val K_VOZ = "voz_activa"
        private const val K_REUNIONES = "reuniones_esperando"
        private const val K_MULTIMEDIA = "ignorar_multimedia"
    }
}
