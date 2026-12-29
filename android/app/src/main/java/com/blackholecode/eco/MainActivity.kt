package com.blackholecode.eco

import android.Manifest
import android.animation.AnimatorSet
import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Rect
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.accessibility.AccessibilityNodeInfo
import android.view.animation.DecelerateInterpolator
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import java.io.File
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Pantalla principal. Se construye en código (sin XML ni librerías) para que la app
 * sea liviana. Estética: espacio profundo, un solo acento violeta, todo pegado a su contenido.
 */
class MainActivity : Activity() {

    companion object {
        const val EXTRA_AUTOSTART = "autostart"
        const val EXTRA_ACTUALIZAR = "actualizar"
        const val EXTRA_SECCION = "seccion"
        private const val REQ_PERMS = 10
        private const val REQ_CONTACTO = 11
        private const val REQ_SMS = 12

        // Paleta (contrastes verificados contra el fondo: texto 17:1, secundario 8:1).
        private const val C_BG = 0xFF070708.toInt()
        private const val C_SURFACE = 0xFF0E0E10.toInt()
        private const val C_SURFACE_2 = 0xFF151518.toInt()
        private const val C_BORDER = 0xFF212126.toInt()
        private const val C_TEXT = 0xFFEDEDEF.toInt()
        private const val C_MUTED = 0xFFA1A1A8.toInt()
        private const val C_ACCENT = 0xFFE2343B.toInt()
        private const val C_ACCENT_DEEP = 0xFF8E141B.toInt()
        private const val C_ACCENT_SOFT = 0xFFF2797D.toInt()
        private const val C_LIVE = 0xFF3DDC97.toInt()
        private const val C_REC = 0xFFFF5A5F.toInt()
        private const val C_WARN = 0xFFFFB547.toInt()

        // Secciones de abajo: botones con ícono que despliegan su panel (una a la vez).
        private const val S_LAPTOP = 0
        private const val S_MOMENTO = 1
        private const val S_PERMISOS = 2
        private const val S_BATERIA = 3
        private const val S_EMERGENCIA = 4
        private val SECCIONES = arrayOf("Tu laptop", "Duración del momento", "Permisos", "Batería", "Emergencia")

        /** "Antes" va de 15 s a 5 min y "después" de 0 a 5 min, de 15 en 15 segundos. */
        private const val PASO_SEG = 15
    }

    /** Una fila de estado: punto de color, nombre y "Listo"/"Falta". */
    private class Fila(val fila: View, val punto: View, val nombre: String, val estado: TextView)

    private lateinit var prefs: Prefs
    private val ui = Handler(Looper.getMainLooper())
    private var autostartPending = false

    private lateinit var statusDot: View
    private lateinit var statusTitle: TextView
    private lateinit var statusDetail: TextView
    private lateinit var statPending: TextView
    private lateinit var statUpload: TextView
    private lateinit var halo: View
    private lateinit var saveButton: TextView
    private lateinit var saveCaption: TextView
    private lateinit var meetingButton: Button
    private lateinit var pauseButton: Button
    private lateinit var powerButton: Button
    private lateinit var serverInput: EditText
    private lateinit var tokenInput: EditText
    private lateinit var connResult: TextView
    private lateinit var updateCard: View
    private lateinit var updateTitle: TextView
    private lateinit var updateStatus: TextView
    private lateinit var updateButton: Button

    private lateinit var scroll: ScrollView
    private val seccionBotones = ArrayList<View>()
    private val seccionIconos = ArrayList<ImageView>()
    private val seccionAvisos = ArrayList<View>()
    private val seccionPaneles = ArrayList<View>()
    private var seccionAbierta = -1
    private var seccionPintada = -2

    // Duración del momento
    private lateinit var antesSeek: SeekBar
    private lateinit var despuesSeek: SeekBar
    private lateinit var antesValor: TextView
    private lateinit var despuesValor: TextView
    private lateinit var barraAntes: View
    private lateinit var barraDespues: View
    private lateinit var volumenEstado: TextView
    private lateinit var cederPermiso: Button
    private lateinit var vozSwitch: Switch
    private lateinit var vozEstadoTexto: TextView
    private lateinit var bordeBoton: Button
    private lateinit var probarBordeBoton: Button
    private lateinit var bordeNotaTexto: TextView
    private lateinit var filaBorde: Fila

    // Permisos y batería
    private lateinit var filaMic: Fila
    private lateinit var filaNotif: Fila
    private lateinit var filaUbicacion: Fila
    private lateinit var permsButton: Button
    private lateinit var filaSinLimite: Fila
    private lateinit var filaCarga: Fila
    private lateinit var batteryButton: Button

    // Emergencia
    private lateinit var contactosLista: LinearLayout
    private lateinit var contactosTitulo: TextView
    private lateinit var agregarContacto: Button
    private lateinit var filaSms: Fila
    private lateinit var smsButton: Button
    private lateinit var notaWhatsapp: TextView
    private lateinit var filaAuto: Fila
    private lateinit var autoButton: Button

    private var haloAnim: AnimatorSet? = null
    private var haloColor = 0
    private var lastUpdateCheck = 0L
    private var installWhenAllowed = false
    private var installWhenFound = false

    // ───────────────────────── Ciclo de vida ─────────────────────────

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        setContentView(buildUi())
        // Primera vez: abre "Tu laptop", que es lo único que hay que configurar.
        if (savedInstanceState == null && prefs.server.isBlank()) seccionAbierta = S_LAPTOP
        if (intent?.getStringExtra(EXTRA_SECCION) == "emergencia") seccionAbierta = S_EMERGENCIA
        paintSections()
        autostartPending = intent?.getBooleanExtra(EXTRA_AUTOSTART, false) == true
        installWhenFound = intent?.getBooleanExtra(EXTRA_ACTUALIZAR, false) == true
        ensurePermissions()
        ActualizacionJob.programar(this)   // revisa versiones nuevas cada 15 min, aunque Eco no esté escuchando
        // Solo la primera vez: si Android recrea la pantalla (al girarla), no volvemos a preguntar.
        if (savedInstanceState == null) intent?.data?.let { applyPairing(it.toString(), fromScanner = false) }
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        intent?.data?.let { applyPairing(it.toString(), fromScanner = false) }
        if (intent?.getBooleanExtra(EXTRA_AUTOSTART, false) == true) {
            autostartPending = true
            tryAutostart()
        }
        if (intent?.getStringExtra(EXTRA_SECCION) == "emergencia") openSection(S_EMERGENCIA)
        if (intent?.getBooleanExtra(EXTRA_ACTUALIZAR, false) == true) {
            installWhenFound = true
            lastUpdateCheck = 0L
            checkUpdate()
        }
    }

    override fun onResume() {
        super.onResume()
        EcoState.enPantalla = true
        refreshPerms()
        ui.post(tick)
        if (installWhenAllowed && canInstall()) {
            installWhenAllowed = false
            startUpdate()
        }
        checkUpdate()
    }

    override fun onPause() {
        EcoState.enPantalla = false
        ui.removeCallbacks(tick)
        // Si moviste la duración y te fuiste antes de que se aplicara, se aplica ya.
        if (aplicarPendiente) {
            ui.removeCallbacks(aplicarMomento)
            applyMomentSettings()
        }
        super.onPause()
    }

    private val tick = object : Runnable {
        override fun run() {
            render()
            ui.postDelayed(this, 1_000)
        }
    }

    // ───────────────────────── Permisos ─────────────────────────

    private fun has(p: String) = checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED
    private fun hasMic() = has(Manifest.permission.RECORD_AUDIO)
    private fun hasLocation() =
        has(Manifest.permission.ACCESS_FINE_LOCATION) || has(Manifest.permission.ACCESS_COARSE_LOCATION)
    private fun hasNotifications() =
        Build.VERSION.SDK_INT < 33 || has(Manifest.permission.POST_NOTIFICATIONS)

    private fun missingPerms(): List<String> {
        val wanted = mutableListOf(
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION,
        )
        if (Build.VERSION.SDK_INT >= 33) wanted += Manifest.permission.POST_NOTIFICATIONS
        return wanted.filter { !has(it) }
    }

    private fun ensurePermissions() {
        val missing = missingPerms()
        if (missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), REQ_PERMS) else tryAutostart()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_SMS) {
            refreshPerms()
            if (grantResults.firstOrNull() != PackageManager.PERMISSION_GRANTED) {
                toast("Sin ese permiso, la alerta se manda por WhatsApp u otra app (tú eliges a quién)")
            }
            return
        }
        refreshPerms()
        if (!hasMic()) toast("Sin el micrófono Eco no puede escuchar")
        tryAutostart()
    }

    private fun tryAutostart() {
        if (autostartPending && hasMic()) {
            autostartPending = false
            startEco()
        }
    }

    private fun startEco() {
        if (!hasMic()) {
            autostartPending = true
            ensurePermissions()
            return
        }
        EcoService.send(this, EcoService.ACTION_START)
        ui.postDelayed({ render() }, 300)
    }

    private fun sinLimiteDeBateria() = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

    private fun refreshPerms() {
        if (!::filaMic.isInitialized) return
        paintRow(filaMic, hasMic())
        paintRow(filaNotif, hasNotifications())
        paintRow(filaUbicacion, hasLocation(), opcional = true)
        paintRow(filaBorde, Settings.canDrawOverlays(this), opcional = !prefs.vozActiva, noTexto = if (prefs.vozActiva) "Falta" else "Opcional")
        permsButton.visibility = if (missingPerms().isEmpty()) View.GONE else View.VISIBLE
        permsButton.text = if (hasMic() && hasNotifications()) "Activar ubicación" else "Dar permisos"
        val sinLimite = sinLimiteDeBateria()
        paintRow(filaSinLimite, sinLimite)
        batteryButton.visibility = if (sinLimite) View.GONE else View.VISIBLE
        if (::cederPermiso.isInitialized) {
            // Sin este permiso Eco igual cede en llamadas y cuando otra app graba, pero no sabe que abriste WhatsApp.
            cederPermiso.visibility = if (prefs.cederMicrofono && !tienePermisoDeUso(this)) View.VISIBLE else View.GONE
        }
        pintarContactos()
        paintSections()
    }

    private fun openBatterySettings() {
        val pm = getSystemService(PowerManager::class.java)
        if (pm.isIgnoringBatteryOptimizations(packageName)) {
            toast("Listo: Android ya no limita a Eco")
            return
        }
        try {
            startActivity(
                Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))
            )
        } catch (_: Exception) {
            try {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            } catch (_: Exception) {
                toast("Ábrelo en Ajustes › Batería")
            }
        }
    }

    private fun openAppSettings() {
        startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
    }

    // ───────────────────────── Render del estado ─────────────────────────

    private fun render() {
        val s = EcoState
        val error = s.micError
        val title: String
        val detail: String
        val color: Int
        val enReunion = s.reunionInicioMs > 0
        when {
            enReunion -> {
                title = "Grabando reunión"
                val seg = ((System.currentTimeMillis() - s.reunionInicioMs) / 1000).toInt()
                detail = "Llevas ${formatHms(seg)} · parte ${s.reunionParte}. Todo se guarda hasta que la termines."
                color = C_REC
            }
            !s.running -> {
                title = "Eco está apagado"
                detail = if (error != null) error else "Enciéndelo para empezar a guardar momentos."
                color = C_MUTED
            }
            s.paused && s.pausaBateria -> {
                title = "En pausa por batería"
                detail = "Tu batería está en ${s.batteryPct} %. Eco vuelve a escuchar solo cuando conectes el cargador. " +
                    "Si lo necesitas ya, toca Reanudar."
                color = C_WARN
            }
            s.paused -> {
                title = "En pausa"
                detail = "Micrófono apagado. Nada se está escuchando."
                color = C_WARN
            }
            s.cedido != null -> {
                title = "En pausa un momento"
                detail = "${fraseCedido(s.cedido ?: "")}: Eco soltó el micrófono para no estorbar. Vuelve a escuchar solo cuando termines."
                color = C_WARN
            }
            error != null -> {
                title = "Problema con el micrófono"
                detail = error
                color = C_REC
            }
            s.savingRemainingSec >= 0 -> {
                title = "Guardando momento"
                detail = "Sigo grabando ${formatDuration(s.savingRemainingSec)} más. Toca otra vez para alargar."
                color = C_REC
            }
            else -> {
                title = "Escuchando"
                val mem = formatDuration(min(s.bufferedSec, s.beforeSec))
                detail = if (s.lastSaved.isNotEmpty()) "✓ ${s.lastSaved}" else "$mem en memoria. Se borra solo cada pocos minutos."
                color = C_LIVE
            }
        }
        statusTitle.text = title
        statusDetail.text = detail
        (statusDot.background as GradientDrawable).setColor(color)

        val pending = File(filesDir, "pendientes").listFiles()?.count { EcoService.isUploadable(it) } ?: 0
        statPending.text = if (pending == 0) "Nada pendiente" else "$pending por subir"
        statUpload.text = s.lastUpload
        statUpload.setTextColor(if (s.lastUploadOk) C_TEXT else C_WARN)

        val listening = s.running && !s.paused
        saveButton.isEnabled = listening || enReunion
        saveButton.alpha = if (listening || enReunion) 1f else 0.4f
        saveButton.text = if (enReunion) "Terminar\nreunión" else "Guardar\nmomento"
        saveButton.contentDescription = if (enReunion) "Terminar reunión" else "Guardar momento"
        saveCaption.text = when {
            enReunion -> "Cada 10 minutos se sube una parte a tu laptop (unos 15 MB por hora)." +
                (s.reunionError?.let { "\n$it" } ?: "")
            !s.running -> "Enciende Eco para usar el botón."
            s.paused -> "Reanuda para volver a guardar momentos."
            else -> "Guarda los últimos ${formatDuration(s.beforeSec)} y lo que sigue. " +
                (if (prefs.dobleVolumen) "También con el widget, la notificación o, con el teléfono bloqueado, dos toques a subir volumen."
                else "También desde el widget, la notificación o el botón rápido.") +
                (if (prefs.vozActiva && s.vozEstado == "escuchando") " O di «Eco, recuérdame…»." else "")
        }
        setHalo(listening || enReunion, if (s.savingRemainingSec >= 0 || enReunion) C_REC else C_ACCENT)
        meetingButton.visibility = if (enReunion) View.GONE else View.VISIBLE

        pauseButton.visibility = if (s.running && !enReunion) View.VISIBLE else View.GONE
        pauseButton.text = if (s.paused) "Reanudar" else "Pausar"
        powerButton.text = if (s.running) "Apagar Eco" else "Encender Eco"
        styleButton(powerButton, primary = !s.running)
        renderUpdate()
        renderVolumen()
        renderVoz()
        renderCarga()
        paintSections()
    }

    /** Debajo del interruptor: si el doble toque está listo, en pausa, o qué vio en la prueba. */
    private fun renderVolumen() {
        val s = EcoState
        val ahora = System.currentTimeMillis()
        val (texto, color) = when {
            !prefs.dobleVolumen -> "Apagado." to C_MUTED
            !s.running || s.paused || s.volumenEstado == "espera" -> "Se activa cuando Eco está escuchando." to C_MUTED
            s.volumenEstado == "llamada" -> "En pausa durante la llamada." to C_MUTED
            s.volumenEstado == "en_uso" -> "Funciona con el teléfono bloqueado o aquí, dentro de Eco." to C_MUTED
            s.volumenEstado == "musica" -> "En pausa mientras suena música o un video." to C_MUTED
            s.volumenEstado == "sin_audio" -> "Este teléfono no dejó preparar el audio en silencio." to C_WARN
            ahora - s.volumenDobleMs < 60_000 ->
                "✓ Funcionó: momento guardado a las ${SimpleDateFormat("HH:mm", Locale.US).format(Date(s.volumenDobleMs))}." to C_LIVE
            ahora - s.volumenToqueMs < 6_000 -> when (s.volumenToques) {
                1 -> "Vi 1 toque. Para guardar son 2 seguidos."
                2 -> "Vi 2 toques, pero separados. Hazlos un poco más rápido."
                else -> "Vi ${s.volumenToques} toques: eso es subir el volumen. Para guardar son solo 2."
            } to C_WARN
            else -> ("Listo. Funciona con el teléfono bloqueado o la pantalla apagada; mientras usas otras apps se " +
                "pausa para no callar sus sonidos. Pruébalo aquí: dos toques rápidos.") to C_MUTED
        }
        volumenEstado.text = texto
        volumenEstado.setTextColor(color)
    }

    /** Debajo de «Activar con la voz»: si está bajando el modelo, listo, o qué escuchó la última vez. */
    private fun renderVoz() {
        if (!::vozEstadoTexto.isInitialized) return
        val s = EcoState
        val ahora = System.currentTimeMillis()
        val (texto, color) = when {
            !prefs.vozActiva -> "Apagado. Al activarlo, el teléfono baja de tu laptop un modelo de voz (40 MB, una vez)." to C_MUTED
            s.vozDescarga >= 0 && s.vozError == null -> "Bajando el modelo de voz de tu laptop… ${s.vozDescarga} %" to C_MUTED
            s.vozError != null -> s.vozError!! to C_WARN
            !VozModelo.listo(this) -> "Preparando el modelo de voz…" to C_MUTED
            !s.running || s.paused -> "Se activa cuando Eco está escuchando." to C_MUTED
            s.vozEstado == "cargando" -> "Cargando el modelo de voz…" to C_MUTED
            ahora - s.vozUltimaMs < 60_000 ->
                "✓ Te escuché («${s.vozFrase}») a las ${SimpleDateFormat("HH:mm", Locale.US).format(Date(s.vozUltimaMs))}. " +
                    "Tu laptop lo anota en un par de minutos." to C_LIVE
            s.vozEstado == "escuchando" && ahora - s.vozOyendoMs < 2_000 ->
                "Oigo voz… Di «Eco, recuérdame…» y lo que quieres." to C_ACCENT_SOFT
            s.vozEstado == "escuchando" ->
                "Listo. Di «Eco, recuérdame…», «Eco, anota…» o «Eco, haz…» y lo que quieres. " +
                    "Cuando te escucha, vibra dos veces y la pantalla se ilumina con un borde azul." to C_MUTED
            else -> "Se activa cuando Eco está escuchando." to C_MUTED
        }
        vozEstadoTexto.text = texto
        vozEstadoTexto.setTextColor(color)
        val sinBorde = !BordeVoz.disponible(this)
        bordeBoton.visibility = if (prefs.vozActiva && sinBorde) View.VISIBLE else View.GONE
        probarBordeBoton.visibility = if (prefs.vozActiva && !sinBorde) View.VISIBLE else View.GONE
        val nota = if (ahora - s.bordeNotaMs < 5 * 60_000L) when {
            s.bordeNota == "bloqueada" ->
                "El borde no se ve con la pantalla bloqueada (Android lo esconde). Para verlo también ahí, activa " +
                    "«Eco: alerta por WhatsApp» en Ajustes › Accesibilidad."
            s.bordeNota == "sin_permiso" -> "No hay permiso para dibujar el borde."
            s.bordeNota.startsWith("error:") ->
                "Android no dejó dibujar el borde (${s.bordeNota.removePrefix("error:")}). Quita y vuelve a dar " +
                    "«Mostrar sobre otras apps» a Eco y reinicia la app."
            else -> ""
        } else ""
        bordeNotaTexto.text = nota
        bordeNotaTexto.visibility = if (prefs.vozActiva && nota.isNotEmpty()) View.VISIBLE else View.GONE
        if (vozSwitch.isChecked != prefs.vozActiva) vozSwitch.isChecked = prefs.vozActiva
    }

    /** «Mostrar sobre otras apps»: Android lo da desde Ajustes, no con un cuadro de permiso. */
    private fun pedirBorde() {
        AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
            .setTitle("Borde azul al escucharte")
            .setMessage("Para que la pantalla se ilumine cuando dices «Eco, …», Android pide el permiso " +
                "«Mostrar sobre otras apps». En la pantalla que se abre, busca Eco y actívalo. " +
                "El borde no tapa nada ni bloquea tus toques.")
            .setPositiveButton("Abrir ajustes") { _, _ ->
                try {
                    startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
                } catch (_: Exception) {
                    openAppSettings()
                }
            }
            .setNegativeButton("Ahora no", null)
            .show()
    }

    private fun renderCarga() {
        val bm = getSystemService(BatteryManager::class.java)
        val pct = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val cargando = bm.isCharging
        if (pct !in 0..100) {
            paintRow(filaCarga, true, siTexto = "—")
            return
        }
        paintRow(filaCarga, cargando || pct > 20, siTexto = "$pct %" + if (cargando) " · cargando" else "", noTexto = "$pct %")
    }

    // ───────────────────────── Actualización desde la laptop ─────────────────────────

    private fun renderUpdate() {
        val info = EcoState.update
        val status = EcoState.updateStatus
        updateCard.visibility = if (info != null || (EcoState.updating && status != null)) View.VISIBLE else View.GONE
        if (info != null) updateTitle.text = "Eco ${info.versionName} está lista"
        updateStatus.text = status ?: "La bajas ${info?.origen ?: "de tu laptop"} y se instala encima: no pierdes tus ajustes ni lo pendiente."
        updateButton.isEnabled = !EcoState.updating
        updateButton.alpha = if (EcoState.updating) 0.5f else 1f
        updateButton.text = if (EcoState.updating) "Actualizando…" else "Actualizar"
    }

    /** Pregunta a internet y a la laptop (como mucho una vez por minuto) si hay una versión nueva. */
    private fun checkUpdate() {
        val now = System.currentTimeMillis()
        if (now - lastUpdateCheck < 60_000 || EcoState.updating) return
        lastUpdateCheck = now
        val server = prefs.server
        val token = prefs.token
        Thread {
            val info = Updater.refresh(this, server, token)
            runOnUiThread {
                render()
                if (info != null && installWhenFound) {
                    installWhenFound = false
                    onUpdateTapped()
                }
            }
        }.start()
    }

    private fun canInstall() = packageManager.canRequestPackageInstalls()

    private fun onUpdateTapped() {
        if (EcoState.update == null || EcoState.updating) return
        if (!canInstall()) {
            AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("Permite que Eco se actualice")
                .setMessage("Android pide permiso una sola vez para que Eco instale su versión nueva. " +
                    "En la siguiente pantalla activa \"Permitir de esta fuente\" y vuelve con la flecha de atrás.")
                .setPositiveButton("Ir al permiso") { _, _ ->
                    installWhenAllowed = true
                    try {
                        startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
                    } catch (_: Exception) {
                        openAppSettings()
                    }
                }
                .setNegativeButton("Ahora no", null)
                .show()
            return
        }
        startUpdate()
    }

    private fun startUpdate() {
        val info = EcoState.update ?: return
        EcoState.updating = true
        EcoState.updateStatus = "Bajando la versión ${info.versionName} ${info.origen}…"
        render()
        val server = prefs.server
        val token = prefs.token
        Thread {
            try {
                val apk = Updater.download(this, server, token, info) { pct ->
                    if (pct >= 0) EcoState.updateStatus = "Bajando ${info.origen}… $pct %"
                }
                EcoState.updateStatus = "Abriendo el instalador…"
                Updater.install(this, apk)
            } catch (e: Exception) {
                EcoState.updating = false
                EcoState.updateStatus = "No se pudo: ${e.message ?: "revisa tu internet"}"
            }
            runOnUiThread { render() }
        }.start()
    }

    private fun setHalo(active: Boolean, color: Int) {
        if (color != haloColor) {
            (halo.background as GradientDrawable).setColor(color)
            haloColor = color
        }
        if (active && haloAnim == null) {
            if (!ValueAnimator.areAnimatorsEnabled()) {
                halo.alpha = 0.25f // movimiento reducido: halo fijo
                return
            }
            val sx = ObjectAnimator.ofFloat(halo, View.SCALE_X, 1f, 1.22f)
            val sy = ObjectAnimator.ofFloat(halo, View.SCALE_Y, 1f, 1.22f)
            val a = ObjectAnimator.ofFloat(halo, View.ALPHA, 0.45f, 0f)
            listOf(sx, sy, a).forEach {
                it.repeatCount = ValueAnimator.INFINITE
                it.duration = 2_400
                it.interpolator = DecelerateInterpolator()
            }
            haloAnim = AnimatorSet().apply { playTogether(sx, sy, a); start() }
        } else if (!active) {
            haloAnim?.cancel()
            haloAnim = null
            halo.alpha = 0f
        }
    }

    // ───────────────────────── Acciones ─────────────────────────

    private fun onSaveTapped(v: View) {
        if (EcoState.reunionInicioMs > 0) {
            confirmStopMeeting()
            return
        }
        if (!(EcoState.running && !EcoState.paused)) return
        val feedback = if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.VIRTUAL_KEY
        v.performHapticFeedback(feedback)
        v.animate().scaleX(0.94f).scaleY(0.94f).setDuration(90).withEndAction {
            v.animate().scaleX(1f).scaleY(1f).setDuration(160).start()
        }.start()
        // ¡Fiu! Una telaraña sale disparada del botón.
        (v.parent as? android.view.ViewGroup)?.let { RafagaTelarana.lanzar(it, v.x + v.width / 2f, v.y + v.height / 2f, it.width / 2f) }
        EcoService.send(this, EcoService.ACTION_SAVE)
        ui.postDelayed({ render() }, 150)
    }

    private fun startMeeting() {
        if (!hasMic()) {
            ensurePermissions()
            return
        }
        EcoService.send(this, EcoService.ACTION_REUNION_INICIAR)
        ui.postDelayed({ render() }, 400)
    }

    private fun confirmStopMeeting() {
        AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
            .setTitle("¿Terminar la reunión?")
            .setMessage("Se deja de grabar y la última parte se sube a tu laptop para analizarla.")
            .setPositiveButton("Terminar") { _, _ ->
                EcoService.send(this, EcoService.ACTION_REUNION_TERMINAR)
                ui.postDelayed({ render() }, 400)
            }
            .setNegativeButton("Seguir grabando", null)
            .show()
    }

    private fun formatHms(totalSec: Int): String {
        val s = totalSec.coerceAtLeast(0)
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else formatDuration(s)
    }

    private fun saveConnection() {
        prefs.server = serverInput.text.toString()
        prefs.token = tokenInput.text.toString()
    }

    private fun testConnection(onOk: (() -> Unit)? = null) {
        saveConnection()
        connResult.setTextColor(C_MUTED)
        connResult.text = "Buscando tu laptop…"
        val server = prefs.server
        val token = prefs.token
        Thread {
            val r = Net.ping(server, token)
            runOnUiThread {
                connResult.setTextColor(if (r.ok) C_LIVE else C_WARN)
                connResult.text = (if (r.ok) "✓  " else "✕  ") + r.message
                if (r.ok) onOk?.invoke()
            }
        }.start()
    }

    // ───────────────────────── Conectar con código QR ─────────────────────────

    /** Abre el escáner de Google (no pide permiso de cámara: lo maneja Play Services). */
    private fun scanQr() {
        val opciones = GmsBarcodeScannerOptions.Builder()
            .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
            .enableAutoZoom()
            .build()
        GmsBarcodeScanning.getClient(this, opciones).startScan()
            .addOnSuccessListener { codigo -> applyPairing(codigo.rawValue, fromScanner = true) }
            .addOnFailureListener { e ->
                connResult.setTextColor(C_WARN)
                connResult.text = "✕  No se pudo abrir el escáner (${e.message ?: "sin detalles"}). " +
                    "Revisa tu internet la primera vez, o escribe la dirección a mano."
            }
    }

    /**
     * El QR del panel trae: eco://conectar?d=DIRECCIÓN&w=DIRECCIÓN_WIFI&t=TOKEN
     * Si llega desde otra app o una página (no desde nuestro escáner), se pide confirmación,
     * para que nadie pueda cambiar a escondidas a dónde se suben tus audios.
     */
    private fun applyPairing(raw: String?, fromScanner: Boolean) {
        val datos = Net.parsePairing(raw)
        openSection(S_LAPTOP)
        if (datos == null) {
            connResult.setTextColor(C_WARN)
            connResult.text = "✕  Ese código no es de Eco. Ábrelo desde el panel de tu laptop."
            return
        }
        val aplicar = {
            serverInput.setText(datos.server)
            tokenInput.setText(datos.token)
            saveConnection()
            testConnection {
                toast("Conectado con tu laptop")
                if ((File(filesDir, "pendientes").listFiles()?.count { EcoService.isUploadable(it) } ?: 0) > 0) uploadNow()
            }
        }
        if (fromScanner) {
            aplicar()
        } else {
            AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("¿Conectar Eco con esta laptop?")
                .setMessage("Tus audios se van a subir a ${datos.server}. Acepta solo si este código o enlace salió del panel de Eco en la laptop.")
                .setPositiveButton("Conectar") { _, _ -> aplicar() }
                .setNegativeButton("Cancelar", null)
                .show()
        }
    }

    private fun uploadNow() {
        saveConnection()
        EcoService.send(this, EcoService.ACTION_UPLOAD)
        connResult.setTextColor(C_MUTED)
        connResult.text = "Subiendo lo pendiente…"
    }

    // ───────────────────────── La fila: qué va primero ─────────────────────────

    /** Algo que espera: un momento, o una reunión completa con todas sus partes. */
    private class EnFila(val grupo: String, val texto: String, val detalle: String)

    /** Lo que espera aquí y en la laptop. Tocas «Primero» en uno y va antes que lo demás. */
    private fun mostrarFila() {
        Thread {
            val aqui = filaLocal()
            val laptop = if (prefs.server.isBlank()) null else Net.fila(prefs.server, prefs.token)
            runOnUiThread { if (!isFinishing && !isDestroyed) dialogoFila(aqui, laptop) }
        }.start()
    }

    private fun filaLocal(): List<EnFila> {
        val archivos = (File(filesDir, "pendientes").listFiles() ?: emptyArray())
            .filter { EcoService.isUploadable(it) }.sortedBy { it.name }
        val primero = prefs.subirPrimero
        val grupos = LinkedHashMap<String, MutableList<File>>()
        for (f in archivos) grupos.getOrPut(EcoService.grupoDe(f.name)) { mutableListOf() }.add(f)
        return grupos.keys.sortedBy { it != primero }.map { g ->
            val partes = grupos.getValue(g)
            var segundos = 0.0
            for (p in partes) {
                segundos += try {
                    org.json.JSONObject(File(p.parentFile, p.nameWithoutExtension + ".json").readText()).optDouble("duracion_s", 0.0)
                } catch (_: Exception) {
                    0.0
                }
            }
            val tipo = if (g.startsWith("reu_")) "Reunión" else "Momento"
            val detalle = listOfNotNull(
                if (partes.size > 1) "${partes.size} partes" else null,
                if (segundos >= 1) duracionCorta(segundos) else null,
                if (g == primero) "elegido" else null,
            ).joinToString(" · ")
            EnFila(g, tipo + cuandoDe(g), detalle)
        }
    }

    /** " de las 10:15", " de las 10:15, ayer" o " de las 10:15, 8 dic", sacado del nombre del archivo. */
    private fun cuandoDe(grupo: String): String {
        val m = Regex("(\\d{8})_(\\d{4})").find(grupo) ?: return ""
        val fecha = try {
            SimpleDateFormat("yyyyMMddHHmm", Locale.US).parse(m.groupValues[1] + m.groupValues[2]) ?: return ""
        } catch (_: Exception) {
            return ""
        }
        val dia = SimpleDateFormat("yyyyMMdd", Locale.US)
        val hoy = Date()
        val ayer = Date(hoy.time - 86_400_000L)
        val cuando = when (dia.format(fecha)) {
            dia.format(hoy) -> ""
            dia.format(ayer) -> ", ayer"
            else -> ", " + SimpleDateFormat("d MMM", Locale.forLanguageTag("es")).format(fecha).trimEnd('.')
        }
        return " de las " + SimpleDateFormat("HH:mm", Locale.US).format(fecha) + cuando
    }

    private fun duracionCorta(seg: Double): String {
        val s = seg.roundToInt()
        return when {
            s < 60 -> "$s s"
            s < 3600 -> "${(s + 30) / 60} min"
            else -> "${s / 3600} h ${(s % 3600) / 60} min".replace(" 0 min", "")
        }
    }

    private fun dialogoFila(aqui: List<EnFila>, laptop: Net.Respuesta?) {
        val caja = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(4), dp(20), dp(8))
        }
        val dialogo = AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
            .setTitle("Qué va primero")
            .setView(ScrollView(this).apply { addView(caja) })
            .setPositiveButton("Cerrar", null)
            .create()

        caja.addView(label("Va en orden de grabación. Toca «Primero» en lo que necesites ya. En una reunión pasan " +
            "adelante todas sus partes.", 13f, C_MUTED).apply { setLineSpacing(0f, 1.2f) })

        caja.addView(overline("EN EL TELÉFONO · POR SUBIR"), lp(top = 18))
        if (aqui.isEmpty()) {
            caja.addView(label("Nada por subir: todo llegó a tu laptop.", 14f, C_MUTED), lp(top = 8))
        }
        aqui.forEachIndexed { i, x ->
            val subirYa = {
                prefs.subirPrimero = x.grupo
                EcoService.send(this, EcoService.ACTION_UPLOAD)
                toast("Se sube primero: ${x.texto}")
                dialogo.dismiss()
            }
            caja.addView(filaVista(x.texto, x.detalle, if (i == 0) "Sigue" else "Primero", if (i == 0) null else subirYa), lp(top = 8))
        }

        caja.addView(overline("EN LA LAPTOP · POR PROCESAR"), lp(top = 22))
        val datos = laptop?.json
        when {
            laptop == null ->
                caja.addView(label("No pude ver la laptop. ¿Está encendida y conectada?", 14f, C_MUTED), lp(top = 8))
            datos == null ->
                caja.addView(label("Actualiza Eco en la laptop para ver su fila desde aquí.", 14f, C_MUTED), lp(top = 8))
            else -> {
                datos.optJSONObject("procesando")?.let { p ->
                    val detalle = listOf("procesando ahora", p.optString("detalle")).filter { it.isNotBlank() }.joinToString(" · ")
                    caja.addView(filaVista(p.optString("texto"), detalle, null, null), lp(top = 8))
                }
                val lista = datos.optJSONArray("fila")
                val n = lista?.length() ?: 0
                if (n == 0) {
                    caja.addView(label(if (datos.has("procesando") && !datos.isNull("procesando"))
                        "Nada más en espera." else "No hay nada en espera.", 14f, C_MUTED), lp(top = 8))
                }
                for (i in 0 until n) {
                    val x = lista!!.getJSONObject(i)
                    val texto = x.optString("texto")
                    val elegido = x.optBoolean("primero")
                    val detalle = listOf(x.optString("detalle"), if (elegido) "elegido" else "").filter { it.isNotBlank() }.joinToString(" · ")
                    val grupo = x.optString("grupo")
                    val adelantar = {
                        dialogo.dismiss()
                        Thread {
                            val ok = Net.filaPrimero(prefs.server, prefs.token, grupo)
                            runOnUiThread { toast(if (ok) "En la laptop va primero: $texto" else "No pude cambiar el orden en la laptop") }
                        }.start()
                    }
                    caja.addView(filaVista(texto, detalle, if (i == 0) "Sigue" else "Primero", if (i == 0) null else adelantar), lp(top = 8))
                }
            }
        }
        dialogo.show()
    }

    /** Una fila de la lista: qué es, el detalle y, a la derecha, «Primero» (o «Sigue» si ya es lo próximo). */
    private fun filaVista(texto: String, detalle: String, marca: String?, alTocar: (() -> Unit)?): View {
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(10), dp(10), dp(10))
            background = rounded(C_SURFACE_2, 14, C_BORDER)
        }
        val info = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        info.addView(label(texto, 15f, C_TEXT, medium = true))
        if (detalle.isNotBlank()) info.addView(label(detalle, 12f, C_MUTED), lp(top = 2))
        fila.addView(info, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        if (marca != null) {
            fila.addView(label(marca, 13f, if (alTocar != null) C_TEXT else C_ACCENT_SOFT, medium = true).apply {
                gravity = Gravity.CENTER
                setPadding(dp(14), 0, dp(14), 0)
                if (alTocar != null) {
                    background = ripple(rounded(C_BG, 20, 0xFF3E3E46.toInt()), 20)
                    isClickable = true
                    isFocusable = true
                    contentDescription = "Poner primero: $texto"
                    setOnClickListener { alTocar() }
                }
            }, LinearLayout.LayoutParams(WRAP_CONTENT, dp(44)).apply { marginStart = dp(8) })
        }
        return fila
    }

    private var aplicarPendiente = false
    private val aplicarMomento = Runnable { applyMomentSettings() }

    /** Se aplica un momento después de que sueltas el control, no en cada movimiento. */
    private fun scheduleMomentSettings() {
        aplicarPendiente = true
        ui.removeCallbacks(aplicarMomento)
        ui.postDelayed(aplicarMomento, 900)
    }

    private fun applyMomentSettings() {
        aplicarPendiente = false
        val before = Prefs.MIN_BEFORE + antesSeek.progress * PASO_SEG
        val after = despuesSeek.progress * PASO_SEG
        if (before == prefs.beforeSec && after == prefs.afterSec) return
        prefs.beforeSec = before
        prefs.afterSec = after
        // Reinicia la escucha con el tamaño nuevo (lo que había en memoria empieza de cero).
        if (EcoState.running && !EcoState.paused && EcoState.reunionInicioMs == 0L) EcoService.send(this, EcoService.ACTION_RELOAD)
        toast("Listo: ${humano(prefs.beforeSec)} antes y ${humano(prefs.afterSec)} después")
    }

    /** 45 -> "45 s", 180 -> "3 min", 90 -> "1 min 30 s" */
    private fun humano(seg: Int): String = when {
        seg < 60 -> "$seg s"
        seg % 60 == 0 -> "${seg / 60} min"
        else -> "${seg / 60} min ${seg % 60} s"
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    // ───────────────────────── Construcción de la interfaz ─────────────────────────

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).roundToInt()

    private fun buildUi(): View {
        scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundResource(R.drawable.fondo_eco)
            clipToPadding = false
        }
        val frame = FrameLayout(this)
        scroll.addView(frame, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))

        // En tablets la columna no pasa de 560dp; en teléfono usa todo el ancho.
        val wide = resources.configuration.screenWidthDp > 600
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(32))
        }
        frame.addView(
            col,
            FrameLayout.LayoutParams(if (wide) dp(560) else MATCH_PARENT, WRAP_CONTENT, Gravity.CENTER_HORIZONTAL)
        )
        // Una araña colgando de su hilo, arriba a la derecha (se va al bajar).
        frame.addView(AranaColgante(this, 70f), FrameLayout.LayoutParams(dp(64), dp(128), Gravity.TOP or Gravity.END).apply { marginEnd = dp(36) })

        // Igual que en el panel de la laptop: arriba eliges Eco o Finanzas.
        col.addView(
            Fin.selector(this, enFinanzas = false) { abrirFinanzas() },
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { bottomMargin = dp(20) }
        )

        // Encabezado
        col.addView(label("BLACK HOLE CODE", 11f, C_MUTED, medium = true).apply { letterSpacing = 0.18f })
        col.addView(label("Eco", 34f, C_TEXT, medium = true), lp(top = 4))
        col.addView(label("Tu memoria de bolsillo.", 15f, C_MUTED), lp(top = 2))

        col.addView(buildUpdateCard(), lp(top = 20))
        col.addView(buildStatusCard(), lp(top = 12))
        col.addView(buildSaveArea(), lp(top = 8))

        // Controles
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        powerButton = button("Encender Eco", primary = true) {
            if (EcoState.running) EcoService.send(this, EcoService.ACTION_STOP) else startEco()
            ui.postDelayed({ render() }, 300)
        }
        pauseButton = button("Pausar", primary = false) {
            EcoService.send(this, EcoService.ACTION_PAUSE)
            ui.postDelayed({ render() }, 300)
        }
        row.addView(powerButton, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        row.addView(pauseButton, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) })
        col.addView(row, lp(top = 4))

        col.addView(buildSections(), lp(top = 24))
        Animar.entrar(col)
        return scroll
    }

    // ───────────────────────── Secciones con ícono ─────────────────────────

    /** Fila de cuatro íconos; cada uno abre su panel justo debajo (solo uno a la vez). */
    private fun buildSections(): View {
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val dock = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = rounded(C_SURFACE, 20, C_BORDER)
            setPadding(dp(6), dp(6), dp(6), dp(6))
        }
        val iconos = intArrayOf(
            R.drawable.ic_seccion_laptop, R.drawable.ic_seccion_momento,
            R.drawable.ic_seccion_permisos, R.drawable.ic_seccion_bateria, R.drawable.ic_seccion_emergencia,
        )
        for (i in SECCIONES.indices) {
            dock.addView(sectionButton(i, iconos[i]), LinearLayout.LayoutParams(0, dp(56), 1f).apply {
                if (i > 0) marginStart = dp(6)
            })
        }
        wrap.addView(dock)
        listOf(buildConnectionCard(), buildMomentCard(), buildPermsCard(), buildBatteryCard(), buildEmergencyCard()).forEach {
            it.visibility = View.GONE
            seccionPaneles += it
            wrap.addView(it, lp(top = 10))
        }
        refreshPerms()
        return wrap
    }

    private fun sectionButton(i: Int, icono: Int): View {
        val boton = FrameLayout(this).apply {
            isClickable = true
            isFocusable = true
            if (Build.VERSION.SDK_INT >= 26) tooltipText = SECCIONES[i]
            setOnClickListener { v ->
                v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                v.animate().scaleX(0.92f).scaleY(0.92f).setDuration(70).withEndAction {
                    v.animate().scaleX(1f).scaleY(1f).setDuration(140).start()
                }.start()
                toggleSection(i)
            }
            // Para TalkBack: es un botón que despliega o recoge su sección.
            accessibilityDelegate = object : View.AccessibilityDelegate() {
                override fun onInitializeAccessibilityNodeInfo(host: View, info: AccessibilityNodeInfo) {
                    super.onInitializeAccessibilityNodeInfo(host, info)
                    info.className = Button::class.java.name
                    info.addAction(
                        if (seccionAbierta == i) AccessibilityNodeInfo.AccessibilityAction.ACTION_COLLAPSE
                        else AccessibilityNodeInfo.AccessibilityAction.ACTION_EXPAND
                    )
                }

                override fun performAccessibilityAction(host: View, action: Int, args: Bundle?): Boolean {
                    if (action == AccessibilityNodeInfo.ACTION_EXPAND || action == AccessibilityNodeInfo.ACTION_COLLAPSE) {
                        toggleSection(i)
                        return true
                    }
                    return super.performAccessibilityAction(host, action, args)
                }
            }
        }
        val img = ImageView(this).apply {
            setImageResource(icono)
            imageTintList = ColorStateList.valueOf(C_MUTED)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        boton.addView(img, FrameLayout.LayoutParams(dp(24), dp(24), Gravity.CENTER))
        // Puntito ámbar arriba a la derecha del ícono: "aquí falta algo".
        val aviso = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(C_WARN)
                setStroke(dp(2), C_SURFACE)
            }
            visibility = View.GONE
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        boton.addView(aviso, FrameLayout.LayoutParams(dp(10), dp(10), Gravity.CENTER).apply {
            leftMargin = dp(12)
            bottomMargin = dp(12)
        })
        seccionBotones += boton
        seccionIconos += img
        seccionAvisos += aviso
        return boton
    }

    private fun toggleSection(i: Int) {
        seccionAbierta = if (seccionAbierta == i) -1 else i
        paintSections()
        if (seccionAbierta >= 0) bringIntoView(seccionPaneles[seccionAbierta])
    }

    private fun openSection(i: Int) {
        if (seccionAbierta == i) return
        seccionAbierta = i
        paintSections()
        bringIntoView(seccionPaneles[i])
    }

    /** Pinta qué sección está abierta y qué íconos llevan aviso. Se llama cada segundo: solo cambia lo necesario. */
    private fun paintSections() {
        if (seccionBotones.isEmpty()) return
        val avisos = booleanArrayOf(
            prefs.server.isBlank() || !EcoState.lastUploadOk,
            prefs.dobleVolumen && EcoState.volumenEstado == "sin_audio",
            !hasMic() || !hasNotifications(),
            !sinLimiteDeBateria(),
            emergenciaIncompleta(),
        )
        val cambio = seccionPintada != seccionAbierta
        for (i in seccionBotones.indices) {
            val abierta = i == seccionAbierta
            val boton = seccionBotones[i]
            seccionAvisos[i].visibility = if (avisos[i]) View.VISIBLE else View.GONE
            val descripcion = SECCIONES[i] + if (avisos[i]) ", revisa esto" else ""
            if (boton.contentDescription != descripcion) boton.contentDescription = descripcion
            if (!cambio) continue
            boton.background = ripple(
                if (abierta) rounded(C_SURFACE_2, 14, 0xFF2C2C32.toInt()) else rounded(0x00000000, 14), 14
            )
            seccionIconos[i].imageTintList = ColorStateList.valueOf(if (abierta) C_TEXT else C_MUTED)
            if (Build.VERSION.SDK_INT >= 30) boton.stateDescription = if (abierta) "Abierta" else "Cerrada"
            val panel = seccionPaneles[i]
            if (abierta && panel.visibility != View.VISIBLE) {
                panel.alpha = 0f
                panel.translationY = -dp(8).toFloat()
                panel.visibility = View.VISIBLE
                panel.animate().alpha(1f).translationY(0f).setDuration(200).setInterpolator(DecelerateInterpolator()).start()
            } else if (!abierta && panel.visibility != View.GONE) {
                panel.animate().cancel()
                panel.visibility = View.GONE
            }
        }
        seccionPintada = seccionAbierta
    }

    /** Si el panel recién abierto queda fuera de la pantalla, baja lo justo para verlo. */
    private fun bringIntoView(panel: View) {
        panel.post {
            val r = Rect(0, 0, panel.width, panel.height)
            scroll.offsetDescendantRectToMyCoords(panel, r)
            var destino = r.bottom - scroll.height + dp(24)
            val conIconos = r.top - dp(88) // que se sigan viendo los íconos
            if (destino > conIconos) destino = conIconos
            if (destino > scroll.scrollY) scroll.smoothScrollTo(0, destino)
        }
    }

    private fun buildUpdateCard(): View {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, intArrayOf(0xFF141416.toInt(), C_SURFACE)).apply {
                cornerRadius = dp(20).toFloat()
                setStroke(dp(1), C_BORDER)
            }
            setPadding(dp(18), dp(16), dp(18), dp(18))
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        card.addView(label("Actualización", 12f, C_MUTED, medium = true))
        updateTitle = label("Hay una versión nueva", 17f, C_TEXT, medium = true)
        card.addView(updateTitle, lp(top = 4))
        updateStatus = label("", 13f, C_MUTED).apply { setLineSpacing(0f, 1.2f) }
        card.addView(updateStatus, lp(top = 4))
        updateButton = button("Actualizar", primary = true) { onUpdateTapped() }
        card.addView(updateButton, lp(top = 14))
        updateCard = card
        return card
    }

    private fun buildStatusCard(): View {
        val card = card()
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        statusDot = View(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(C_MUTED) }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        head.addView(statusDot, LinearLayout.LayoutParams(dp(10), dp(10)).apply { marginEnd = dp(10) })
        statusTitle = label("Eco está apagado", 17f, C_TEXT, medium = true).apply {
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        head.addView(statusTitle)
        card.addView(head)
        statusDetail = label("", 14f, C_MUTED).apply { setLineSpacing(0f, 1.2f) }
        card.addView(statusDetail, lp(top = 6))

        card.addView(View(this).apply { setBackgroundColor(C_BORDER) }, LinearLayout.LayoutParams(MATCH_PARENT, 1).apply {
            topMargin = dp(14); bottomMargin = dp(14)
        })

        val stats = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val left = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        left.addView(overline("PENDIENTE"))
        statPending = label("Nada pendiente", 14f, C_TEXT)
        left.addView(statPending, lp(top = 4))
        val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        right.addView(overline("LAPTOP"))
        statUpload = label("", 14f, C_TEXT)
        right.addView(statUpload, lp(top = 4))
        stats.addView(left, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        stats.addView(right, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1.4f).apply { marginStart = dp(12) })
        stats.setOnClickListener { mostrarFila() }
        card.addView(stats)
        // Lo que espera (aquí por subir y en la laptop por procesar): tocas uno y va primero.
        card.addView(label("Ver la fila y elegir qué va primero ›", 13f, C_ACCENT_SOFT, medium = true).apply {
            gravity = Gravity.CENTER_VERTICAL
            minHeight = dp(44)
            isClickable = true
            isFocusable = true
            setOnClickListener { mostrarFila() }
        }, lp(top = 6))
        return card
    }

    private fun buildSaveArea(): View {
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        // Humo rojo detrás del botón: luz que sale de atrás, sin brillo en el botón mismo.
        val stage = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                gradientType = GradientDrawable.RADIAL_GRADIENT
                gradientRadius = dp(120).toFloat()
                colors = intArrayOf(0x55E2343B, 0x228E141B, 0x00070708)
            }
        }
        val size = dp(184)
        // Una telaraña grande que gira muy despacio detrás del botón, y el humo que respira.
        val humo = View(this).apply {
            background = GradientDrawable().apply {
                gradientType = GradientDrawable.RADIAL_GRADIENT
                gradientRadius = dp(118).toFloat()
                colors = intArrayOf(0x40E2343B, 0x148E141B, 0x00070708)
            }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        stage.addView(humo, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        Animar.respirar(humo, 0.35f, 1f, 2_600)
        val red = View(this).apply {
            background = TelaranaDrawable(0x24FFFFFF, dp(1).toFloat(), 12)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        stage.addView(red, FrameLayout.LayoutParams(dp(236), dp(236), Gravity.CENTER))
        Animar.girar(red, 90_000)
        halo = View(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(C_ACCENT) }
            alpha = 0f
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        stage.addView(halo, FrameLayout.LayoutParams(size, size, Gravity.CENTER))

        val face = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(C_ACCENT, C_ACCENT_DEEP)).apply {
            shape = GradientDrawable.OVAL
            setStroke(dp(1), 0x26FFFFFF)
        }
        val mask = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(0xFFFFFFFF.toInt()) }
        saveButton = TextView(this).apply {
            text = "Guardar\nmomento"
            gravity = Gravity.CENTER
            textSize = 20f
            setTextColor(0xFFFFFFFF.toInt())
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            // La cara del botón lleva su propia telaraña, como un traje.
            background = RippleDrawable(
                ColorStateList.valueOf(0x40FFFFFF),
                android.graphics.drawable.LayerDrawable(arrayOf<Drawable>(face, TelaranaDrawable(0x2EFFFFFF, dp(1).toFloat(), 12))),
                mask
            )
            elevation = dp(12).toFloat()
            if (Build.VERSION.SDK_INT >= 28) {
                outlineSpotShadowColor = C_ACCENT
                outlineAmbientShadowColor = C_ACCENT
            }
            isClickable = true
            isFocusable = true
            contentDescription = "Guardar momento"
            setOnClickListener { onSaveTapped(it) }
        }
        stage.addView(saveButton, FrameLayout.LayoutParams(size, size, Gravity.CENTER))
        wrap.addView(stage, LinearLayout.LayoutParams(dp(240), dp(240)))

        saveCaption = label("", 13f, C_MUTED).apply {
            gravity = Gravity.CENTER
            setLineSpacing(0f, 1.2f)
        }
        wrap.addView(saveCaption, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
            bottomMargin = dp(12)
        })
        wrap.addView(buildMas(), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
            bottomMargin = dp(16)
        })
        return wrap
    }

    /**
     * «Reuniones y pendientes»: una sola fila que se despliega, para que la pantalla no sea una
     * columna de botones. Recuerda si la dejaste abierta. (Finanzas está arriba, junto a Eco.)
     */
    private fun buildMas(): View {
        val guardado = getSharedPreferences("eco_ui", MODE_PRIVATE)
        val caja = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(C_SURFACE, 16, C_BORDER)
        }
        val contenido = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(8), 0, dp(8), dp(8))
        }
        val flecha = label("▾", 18f, C_MUTED).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO }
        val cabeza = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(52)
            setPadding(dp(16), 0, dp(16), 0)
            background = ripple(rounded(0, 16), 16)
            isClickable = true
            isFocusable = true
        }
        cabeza.addView(
            label("Reuniones y pendientes", 15f, C_TEXT, medium = true),
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f)
        )
        cabeza.addView(flecha)

        fun reflejar(abierto: Boolean) {
            contenido.visibility = if (abierto) View.VISIBLE else View.GONE
            flecha.text = if (abierto) "▴" else "▾"
            cabeza.contentDescription = "Reuniones y pendientes, " +
                if (abierto) "abierto. Toca para ocultar." else "cerrado. Toca para ver las opciones."
        }
        cabeza.setOnClickListener {
            val abierto = contenido.visibility != View.VISIBLE
            guardado.edit().putBoolean("mas_abierto", abierto).apply()
            reflejar(abierto)
        }

        meetingButton = opcion("Iniciar modo reunión") { startMeeting() }
        contenido.addView(meetingButton, lp())
        // Las reuniones ya grabadas: la lista y la crónica de cada una (la laptop las cuenta como una charla).
        contenido.addView(opcion("Mis reuniones y clases") {
            startActivity(Intent(this, ReunionesActivity::class.java))
        }, lp(top = 6))
        // Tus pendientes (los mismos del panel de la laptop): verlos, marcarlos y agregar uno.
        contenido.addView(opcion("Ver mis pendientes") {
            startActivity(Intent(this, PendientesActivity::class.java))
        }, lp(top = 6))

        caja.addView(cabeza)
        caja.addView(contenido)
        reflejar(guardado.getBoolean("mas_abierto", false))
        return caja
    }

    /** Una opción dentro de una fila desplegable: como un botón, pero plano y alineado a la izquierda. */
    private fun opcion(text: String, onClick: () -> Unit) = Button(this).apply {
        this.text = text
        isAllCaps = false
        textSize = 15f
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        gravity = Gravity.START or Gravity.CENTER_VERTICAL
        minHeight = dp(48)
        minimumHeight = dp(48)
        stateListAnimator = null
        setPadding(dp(14), dp(10), dp(14), dp(10))
        background = ripple(rounded(C_SURFACE_2, 12), 12)
        setTextColor(C_TEXT)
        setOnClickListener { onClick() }
    }

    /** Finanzas se abre sin animación, para que se sienta como cambiar de pestaña. */
    @Suppress("DEPRECATION")
    private fun abrirFinanzas() {
        startActivity(Intent(this, FinanzasActivity::class.java))
        overridePendingTransition(0, 0)
    }

    private fun buildConnectionCard(): View {
        val card = panelCard(S_LAPTOP)
        card.addView(
            label("Escanea el QR del panel de tu laptop, o escribe los datos a mano.", 13f, C_MUTED)
                .apply { setLineSpacing(0f, 1.2f) },
            lp(top = 6)
        )
        card.addView(button("Escanear código QR", primary = true) { scanQr() }, lp(top = 14))
        card.addView(overline("DIRECCIÓN"), lp(top = 16))
        serverInput = input("192.168.1.50:8765", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI).apply {
            setText(prefs.server)
        }
        card.addView(serverInput, lp(top = 6))
        card.addView(overline("TOKEN"), lp(top = 12))
        tokenInput = input("La clave de config.toml", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD).apply {
            setText(prefs.token)
        }
        card.addView(tokenInput, lp(top = 6))

        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(button("Probar", primary = false) { testConnection() }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        row.addView(
            button("Subir ahora", primary = false) { uploadNow() },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) }
        )
        card.addView(row, lp(top = 14))
        connResult = label("", 13f, C_MUTED).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        card.addView(connResult, lp(top = 10))
        return card
    }

    /**
     * Cuánto audio entra en un momento. Eco siempre tiene en memoria lo último que escuchó
     * ("antes"); al guardar, se queda con eso y sigue grabando "después".
     */
    private fun buildMomentCard(): View {
        val card = panelCard(S_MOMENTO)

        // Línea de tiempo: lo que ya escuchó | el toque | lo que sigue.
        val r = dp(4).toFloat()
        val linea = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        }
        barraAntes = View(this).apply {
            background = GradientDrawable().apply {
                setColor(0xFFF2797D.toInt())
                cornerRadii = floatArrayOf(r, r, 0f, 0f, 0f, 0f, r, r)
            }
        }
        val toque = View(this).apply { background = rounded(0xFFFFFFFF.toInt(), 2) }
        barraDespues = View(this).apply {
            background = GradientDrawable().apply {
                setColor(C_ACCENT)
                cornerRadii = floatArrayOf(0f, 0f, r, r, r, r, 0f, 0f)
            }
        }
        linea.addView(barraAntes, LinearLayout.LayoutParams(0, dp(8), 1f))
        linea.addView(toque, LinearLayout.LayoutParams(dp(3), dp(22)).apply { marginStart = dp(3); marginEnd = dp(3) })
        linea.addView(barraDespues, LinearLayout.LayoutParams(0, dp(8), 1f))
        card.addView(linea, lp(top = 16))
        card.addView(
            label("Al guardar, Eco se queda con lo que ya escuchó y sigue grabando un poco más.", 13f, C_MUTED)
                .apply { setLineSpacing(0f, 1.2f) },
            lp(top = 12)
        )

        val pasosAntes = (Prefs.MAX_SECONDS - Prefs.MIN_BEFORE) / PASO_SEG
        val pasosDespues = Prefs.MAX_SECONDS / PASO_SEG
        antesValor = label("", 15f, C_TEXT, medium = true)
        antesSeek = slider("Lo que ya escuchó", pasosAntes, ((prefs.beforeSec - Prefs.MIN_BEFORE) / PASO_SEG.toFloat()).roundToInt())
        card.addView(sliderHead("ANTES", antesValor), lp(top = 18))
        card.addView(antesSeek, lp(top = 2))
        despuesValor = label("", 15f, C_TEXT, medium = true)
        despuesSeek = slider("Lo que sigue", pasosDespues, (prefs.afterSec / PASO_SEG.toFloat()).roundToInt())
        card.addView(sliderHead("DESPUÉS", despuesValor), lp(top = 10))
        card.addView(despuesSeek, lp(top = 2))
        paintMomentLine()

        card.addView(View(this).apply { setBackgroundColor(C_BORDER) }, LinearLayout.LayoutParams(MATCH_PARENT, 1).apply {
            topMargin = dp(16); bottomMargin = dp(10)
        })
        val estados = arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf())
        val dobleVolumen = Switch(this).apply {
            text = "Doble toque a subir volumen"
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = prefs.dobleVolumen
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo ->
                prefs.dobleVolumen = activo
                render()
            }
        }
        card.addView(dobleVolumen, lp())
        volumenEstado = label("", 13f, C_MUTED).apply {
            setLineSpacing(0f, 1.2f)
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        card.addView(volumenEstado, lp(top = 2))

        val ignorarMultimedia = Switch(this).apply {
            text = "No grabar videos ni música del teléfono"
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = prefs.ignorarMultimedia
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo -> prefs.ignorarMultimedia = activo }
        }
        card.addView(ignorarMultimedia, lp(top = 8))
        card.addView(
            label(
                "Cuando YouTube, TikTok, música o un juego suenan por el altavoz, Eco no guarda ese audio ni lo manda a tu laptop. Con audífonos no hace falta.",
                13f, C_MUTED
            ).apply { setLineSpacing(0f, 1.2f) },
            lp(top = 2)
        )

        val ceder = Switch(this).apply {
            text = "Pausar solo para no estorbar a otras apps"
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = prefs.cederMicrofono
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo ->
                prefs.cederMicrofono = activo
                refreshPerms()
            }
        }
        card.addView(ceder, lp(top = 8))
        card.addView(
            label(
                "Eco suelta el micrófono mientras otra app graba (notas de voz, videos, dictado), en llamadas y videollamadas, " +
                    "y mientras usas WhatsApp, la cámara, Instagram, TikTok y apps así. " +
                    "Vuelve a escuchar solo unos segundos después. Mientras tanto no se guarda nada.",
                13f, C_MUTED
            ).apply { setLineSpacing(0f, 1.2f) },
            lp(top = 2)
        )
        cederPermiso = button("Dar «Acceso al uso» para WhatsApp y la cámara", primary = false) {
            try {
                startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS, Uri.parse("package:$packageName")))
            } catch (_: Exception) {
                try { startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)) } catch (_: Exception) { openAppSettings() }
            }
        }
        card.addView(cederPermiso, lp(top = 8))

        vozSwitch = Switch(this).apply {
            text = "Activar con la voz: «Eco, …»"
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = prefs.vozActiva
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo ->
                if (activo == prefs.vozActiva) return@setOnCheckedChangeListener
                prefs.vozActiva = activo
                EcoState.vozError = null
                DetectorVoz.aplicar(this@MainActivity)
                render()
            }
        }
        card.addView(vozSwitch, lp(top = 8))
        vozEstadoTexto = label("", 13f, C_MUTED).apply {
            setLineSpacing(0f, 1.2f)
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        card.addView(vozEstadoTexto, lp(top = 2))
        bordeBoton = button("Permitir el borde azul", primary = false) { pedirBorde() }
        card.addView(bordeBoton, lp(top = 10))
        probarBordeBoton = button("Probar el borde azul", primary = false) {
            BordeVoz.probar(this)
            ui.postDelayed({ render() }, 400)
        }
        card.addView(probarBordeBoton, lp(top = 10))
        bordeNotaTexto = label("", 13f, C_WARN).apply {
            setLineSpacing(0f, 1.2f)
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        card.addView(bordeNotaTexto, lp(top = 6))
        card.addView(
            label("Escucha solo «Eco» + una orden, dentro del teléfono y sin internet. Guarda lo que ya estaba " +
                "escuchando más lo que le dices, hasta que te callas.", 13f, C_MUTED).apply { setLineSpacing(0f, 1.2f) },
            lp(top = 6)
        )
        return card
    }

    private fun sliderHead(nombre: String, valor: TextView): View {
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fila.addView(overline(nombre), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        fila.addView(valor)
        return fila
    }

    private fun slider(descripcion: String, pasos: Int, valor: Int) = SeekBar(this).apply {
        max = pasos
        progress = valor.coerceIn(0, pasos)
        contentDescription = descripcion
        progressTintList = ColorStateList.valueOf(C_ACCENT)
        progressBackgroundTintList = ColorStateList.valueOf(C_BORDER)
        thumbTintList = ColorStateList.valueOf(C_ACCENT_SOFT)
        minimumHeight = dp(44)
        setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) {
                paintMomentLine()
                if (fromUser) scheduleMomentSettings()
            }

            override fun onStartTrackingTouch(s: SeekBar) {}
            override fun onStopTrackingTouch(s: SeekBar) {}
        })
    }

    private fun paintMomentLine() {
        if (!::despuesSeek.isInitialized) return
        val antes = Prefs.MIN_BEFORE + antesSeek.progress * PASO_SEG
        val despues = despuesSeek.progress * PASO_SEG
        antesValor.text = humano(antes)
        despuesValor.text = humano(despues)
        if (Build.VERSION.SDK_INT >= 30) {
            antesSeek.stateDescription = humano(antes)
            despuesSeek.stateDescription = humano(despues)
        }
        (barraAntes.layoutParams as LinearLayout.LayoutParams).weight = antes.toFloat()
        (barraDespues.layoutParams as LinearLayout.LayoutParams).weight = despues.toFloat()
        barraDespues.visibility = if (despues == 0) View.GONE else View.VISIBLE
        barraAntes.requestLayout()
    }

    private fun buildPermsCard(): View {
        val card = panelCard(S_PERMISOS)
        filaMic = statusRow(card, "Micrófono", top = 8)
        filaNotif = statusRow(card, "Notificaciones")
        filaUbicacion = statusRow(card, "Ubicación")
        filaBorde = statusRow(card, "Mostrar sobre otras apps")
        card.addView(
            label("La ubicación es opcional: sirve para saber dónde pasó cada momento. «Mostrar sobre otras " +
                "apps» es para el borde azul que aparece cuando dices «Eco, …».", 13f, C_MUTED)
                .apply { setLineSpacing(0f, 1.2f) },
            lp(top = 6)
        )
        permsButton = button("Dar permisos", primary = true) {
            if (missingPerms().isEmpty()) toast("Ya tiene todos los permisos")
            else if (missingPerms().any { shouldShowRequestPermissionRationale(it) }) ensurePermissions()
            else openAppSettings()
        }
        card.addView(permsButton, lp(top = 14))
        return card
    }

    private fun buildBatteryCard(): View {
        val card = panelCard(S_BATERIA)
        filaSinLimite = statusRow(card, "Sin límite de Android", top = 8)
        filaCarga = statusRow(card, "Batería ahora")
        batteryButton = button("Quitar el límite", primary = true) { openBatterySettings() }
        card.addView(batteryButton, lp(top = 12))
        card.addView(
            label(
                "En tu Honor, además: Ajustes › Batería › Inicio de aplicaciones › Eco → apaga " +
                    "«Gestionar automáticamente» y deja las tres opciones activas.",
                13f, C_MUTED
            ).apply { setLineSpacing(0f, 1.25f) },
            lp(top = 14)
        )
        card.addView(
            label("Con 20 % o menos y sin cargador, Eco se pausa solo y vuelve al conectarlo.", 13f, C_MUTED)
                .apply { setLineSpacing(0f, 1.25f) },
            lp(top = 8)
        )
        return card
    }

    // ───────────────────────── Emergencia ─────────────────────────

    private fun hasSms() = has(Manifest.permission.SEND_SMS)

    /** Puntito ámbar: activaste la pregunta pero no hay a quién avisar, o falta el permiso de SMS. */
    private fun emergenciaIncompleta(): Boolean {
        val n = Emergencia.contactos(prefs).size
        return (prefs.detectarPeligro && n == 0) || (n > 0 && !hasSms()) || (n > 0 && faltaWhatsappAutomatico())
    }

    private fun faltaWhatsappAutomatico() =
        prefs.usarWhatsapp && Emergencia.paqueteWhatsapp(this) != null && !EnvioWhatsapp.activo(this)

    /** Lleva a Ajustes › Accesibilidad para activar "Eco: alerta por WhatsApp". */
    private fun activarWhatsappAutomatico() {
        AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
            .setTitle("WhatsApp sin tocar nada")
            .setMessage("En la siguiente pantalla busca «Eco: alerta por WhatsApp» (puede estar dentro de " +
                "«Apps descargadas» o «Servicios instalados») y actívalo.\n\nSolo actúa cuando mantienes el botón rojo " +
                "para avisar a tus contactos: toca Enviar en WhatsApp por ti. No lee tus chats ni hace nada más.\n\n" +
                "Si Android dice que es un «ajuste restringido»: Ajustes › Apps › Eco › ⋮ (arriba a la derecha) › " +
                "Permitir ajustes restringidos, y vuelve a intentarlo.")
            .setPositiveButton("Ir a Accesibilidad") { _, _ ->
                try {
                    startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                } catch (_: Exception) {
                    openAppSettings()
                }
            }
            .setNegativeButton("Ahora no", null)
            .show()
    }

    private fun buildEmergencyCard(): View {
        val card = panelCard(S_EMERGENCIA)
        card.addView(
            label("Si algo que guardas suena a peligro, Eco te pregunta «¿Estás bien?». Tus contactos solo reciben " +
                "un SMS con tu ubicación si tú mantienes presionado el botón.", 13f, C_MUTED).apply { setLineSpacing(0f, 1.2f) },
            lp(top = 6)
        )
        val estados = arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf())
        card.addView(Switch(this).apply {
            text = "Preguntarme si estoy en peligro"
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = prefs.detectarPeligro
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo ->
                prefs.detectarPeligro = activo
                paintSections()
            }
        }, lp(top = 8))

        card.addView(overline("TU NOMBRE EN EL MENSAJE"), lp(top = 12))
        card.addView(input("Tu nombre", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS).apply {
            setText(prefs.nombre)
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: android.text.Editable?) { prefs.nombre = s?.toString().orEmpty() }
            })
        }, lp(top = 6))

        contactosTitulo = overline("CONTACTOS")
        card.addView(contactosTitulo, lp(top = 16))
        contactosLista = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        card.addView(contactosLista, lp(top = 4))
        agregarContacto = button("Agregar contacto", primary = false) { elegirContacto() }
        card.addView(agregarContacto, lp(top = 8))
        card.addView(overline("CÓMO AVISAR"), lp(top = 16))
        card.addView(interruptor("Por WhatsApp", prefs.usarWhatsapp) { prefs.usarWhatsapp = it; pintarContactos() }, lp(top = 2))
        notaWhatsapp = label("", 12f, C_MUTED).apply { setLineSpacing(0f, 1.2f) }
        card.addView(notaWhatsapp, lp())
        filaAuto = statusRow(card, "WhatsApp sin tocar nada", top = 4)
        autoButton = button("Activar envío automático", primary = true) { activarWhatsappAutomatico() }
        card.addView(autoButton, lp(top = 4))
        card.addView(interruptor("SMS también con internet", prefs.smsSiempre) { prefs.smsSiempre = it }, lp(top = 6))
        card.addView(label("El SMS llega sin que toques nada más. Sin internet, Eco siempre usa SMS (y reintenta si no hay señal).",
            12f, C_MUTED).apply { setLineSpacing(0f, 1.2f) }, lp())
        filaSms = statusRow(card, "Permiso para mandar SMS", top = 8)
        smsButton = button("Dar permiso de SMS", primary = false) { requestPermissions(arrayOf(Manifest.permission.SEND_SMS), REQ_SMS) }
        card.addView(smsButton, lp(top = 4))

        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(button("Enviar prueba", primary = false) { abrirEmergencia(Emergencia.MODO_PRUEBA) },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        row.addView(Button(this).apply {
            text = "Avisar ahora"
            isAllCaps = false
            textSize = 15f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            minHeight = dp(48)
            minimumHeight = dp(48)
            stateListAnimator = null
            setPadding(dp(16), dp(12), dp(16), dp(12))
            setTextColor(0xFF1A0A0F.toInt())
            background = ripple(rounded(C_REC, 14), 14)
            setOnClickListener { abrirEmergencia(Emergencia.MODO_MANUAL) }
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) })
        card.addView(row, lp(top = 16))
        card.addView(
            label("«Avisar ahora» abre la pantalla de emergencia: ahí también hay que mantener el botón. " +
                "Cada SMS lo cobra tu plan como un mensaje normal.", 12f, C_MUTED).apply { setLineSpacing(0f, 1.2f) },
            lp(top = 10)
        )
        return card
    }

    private fun interruptor(texto: String, valor: Boolean, alCambiar: (Boolean) -> Unit): Switch {
        val estados = arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf())
        return Switch(this).apply {
            text = texto
            textSize = 15f
            setTextColor(C_TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            isChecked = valor
            minHeight = dp(48)
            thumbTintList = ColorStateList(estados, intArrayOf(0xFFFFFFFF.toInt(), C_MUTED))
            trackTintList = ColorStateList(estados, intArrayOf(C_ACCENT, C_BORDER))
            setOnCheckedChangeListener { _, activo -> alCambiar(activo) }
        }
    }

    private fun abrirEmergencia(modo: String) {
        startActivity(Intent(this, EmergenciaActivity::class.java).putExtra(Emergencia.EXTRA_MODO, modo))
    }

    private fun pintarContactos() {
        if (!::contactosLista.isInitialized || !::notaWhatsapp.isInitialized || !::filaSms.isInitialized) return
        val lista = Emergencia.contactos(prefs)
        contactosTitulo.text = if (lista.isEmpty()) "CONTACTOS" else "CONTACTOS · ${lista.size} DE ${Emergencia.MAX_CONTACTOS}"
        contactosLista.removeAllViews()
        if (lista.isEmpty()) {
            contactosLista.addView(label("Todavía nadie. Agrega a quien quieres que le llegue tu ubicación si algo pasa.",
                13f, C_WARN).apply { setLineSpacing(0f, 1.2f) }, lp(top = 4))
        }
        lista.forEachIndexed { i, c ->
            val fila = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(52)
            }
            val textos = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            textos.addView(label(c.nombre, 15f, C_TEXT))
            textos.addView(label(c.numero, 13f, C_MUTED))
            fila.addView(textos, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            fila.addView(TextView(this).apply {
                text = "✕"
                textSize = 16f
                gravity = Gravity.CENTER
                setTextColor(C_MUTED)
                contentDescription = "Quitar a ${c.nombre}"
                background = ripple(rounded(0x00000000, 24), 24)
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    Emergencia.guardarContactos(prefs, lista.filterIndexed { j, _ -> j != i })
                    pintarContactos()
                    paintSections()
                    toast("Quitaste a ${c.nombre}")
                }
            }, LinearLayout.LayoutParams(dp(48), dp(48)))
            contactosLista.addView(fila)
        }
        agregarContacto.visibility = if (lista.size >= Emergencia.MAX_CONTACTOS) View.GONE else View.VISIBLE
        val tieneWhatsapp = Emergencia.paqueteWhatsapp(this) != null
        val auto = EnvioWhatsapp.activo(this)
        notaWhatsapp.text = when {
            !tieneWhatsapp -> "No encontré WhatsApp en este teléfono: se avisa por SMS."
            !prefs.usarWhatsapp -> "Apagado: solo SMS."
            auto -> "Al confirmar una alerta, Eco abre el chat de cada contacto y toca Enviar por ti. " +
                "Si el teléfono tiene PIN, te lo pide una vez. Sin internet, WhatsApp lo manda cuando vuelve la conexión."
            else -> "WhatsApp no deja que una app mande mensajes sola. Activa el envío automático para que Eco " +
                "toque Enviar por ti; si no, te abre cada chat y tú lo tocas."
        }
        val mostrarAuto = tieneWhatsapp && prefs.usarWhatsapp
        filaAuto.fila.visibility = if (mostrarAuto) View.VISIBLE else View.GONE
        paintRow(filaAuto, auto, siTexto = "Activado", noTexto = "Falta activar")
        autoButton.visibility = if (mostrarAuto && !auto) View.VISIBLE else View.GONE
        notaWhatsapp.setTextColor(if (tieneWhatsapp) C_MUTED else C_WARN)
        val conSms = hasSms()
        filaSms.fila.visibility = if (lista.isEmpty()) View.GONE else View.VISIBLE
        paintRow(filaSms, conSms)
        smsButton.visibility = if (lista.isNotEmpty() && !conSms) View.VISIBLE else View.GONE
    }

    /** Abre tus contactos para elegir uno (Eco no lee tu agenda: solo el que tú tocas). */
    private fun elegirContacto() {
        try {
            startActivityForResult(
                Intent(Intent.ACTION_PICK, android.provider.ContactsContract.CommonDataKinds.Phone.CONTENT_URI),
                REQ_CONTACTO
            )
        } catch (_: Exception) {
            contactoAMano()
        }
    }

    private fun contactoAMano() {
        val caja = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(8), dp(20), 0)
        }
        val nombre = input("Nombre", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS)
        val numero = input("Número, p. ej. 7123 4567", InputType.TYPE_CLASS_PHONE)
        caja.addView(nombre)
        caja.addView(numero, lp(top = 8))
        AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
            .setTitle("Agregar contacto")
            .setView(caja)
            .setPositiveButton("Agregar") { _, _ -> agregar(nombre.text.toString(), numero.text.toString()) }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun agregar(nombre: String, numeroCrudo: String) {
        val numero = Emergencia.limpiarNumero(numeroCrudo)
        if (numero.count { it.isDigit() } < 7) {
            toast("Ese número no parece completo")
            return
        }
        val lista = Emergencia.contactos(prefs)
        if (lista.any { it.numero == numero }) {
            toast("Ya está en tu lista")
            return
        }
        Emergencia.guardarContactos(prefs, lista + Emergencia.Contacto(nombre.trim().ifEmpty { numero }, numero))
        pintarContactos()
        paintSections()
        toast("Agregaste a ${nombre.trim().ifEmpty { numero }}")
        if (!hasSms()) requestPermissions(arrayOf(Manifest.permission.SEND_SMS), REQ_SMS)
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_CONTACTO || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        try {
            contentResolver.query(
                uri,
                arrayOf(
                    android.provider.ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                    android.provider.ContactsContract.CommonDataKinds.Phone.NUMBER,
                ),
                null, null, null
            )?.use { c ->
                if (c.moveToFirst()) agregar(c.getString(0) ?: "", c.getString(1) ?: "")
            }
        } catch (_: Exception) {
            toast("No pude leer ese contacto; escríbelo a mano")
            contactoAMano()
        }
    }

    /** Panel de una sección: tarjeta con su nombre arriba, en pequeño. */
    private fun panelCard(seccion: Int) = card().apply {
        addView(overline(SECCIONES[seccion].uppercase(Locale.ROOT)).apply { setTextColor(C_ACCENT_SOFT) })
    }

    private fun statusRow(parent: LinearLayout, nombre: String, top: Int = 0): Fila {
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(44)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
            isFocusable = true
        }
        val punto = View(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(C_MUTED) }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        fila.addView(punto, LinearLayout.LayoutParams(dp(8), dp(8)).apply { marginEnd = dp(12) })
        fila.addView(
            label(nombre, 15f, C_TEXT).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f)
        )
        val estado = label("", 13f, C_MUTED, medium = true).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO }
        fila.addView(estado)
        parent.addView(fila, lp(top))
        return Fila(fila, punto, nombre, estado)
    }

    private fun paintRow(f: Fila, ok: Boolean, opcional: Boolean = false, siTexto: String = "Listo", noTexto: String? = null) {
        val texto = if (ok) siTexto else noTexto ?: if (opcional) "Opcional" else "Falta"
        val color = when {
            ok -> C_LIVE
            opcional -> C_MUTED
            else -> C_WARN
        }
        (f.punto.background as GradientDrawable).setColor(color)
        if (f.estado.text.toString() != texto) f.estado.text = texto
        f.estado.setTextColor(if (ok || opcional) C_MUTED else C_WARN)
        f.fila.contentDescription = "${f.nombre}: $texto"
    }

    // ───────────────────────── Piezas reutilizables ─────────────────────────

    private fun lp(top: Int = 0): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(top) }

    private fun label(text: String, size: Float, color: Int, medium: Boolean = false) = TextView(this).apply {
        this.text = text
        textSize = size
        setTextColor(color)
        if (medium) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    private fun overline(text: String) = label(text, 11f, C_MUTED, medium = true).apply { letterSpacing = 0.12f }

    private fun rounded(fill: Int, radius: Int, stroke: Int? = null): GradientDrawable = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(radius).toFloat()
        if (stroke != null) setStroke(dp(1), stroke)
    }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(C_SURFACE, 20, C_BORDER)
        setPadding(dp(18), dp(18), dp(18), dp(18))
    }

    private fun ripple(content: Drawable, radius: Int): RippleDrawable =
        RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), content, rounded(0xFFFFFFFF.toInt(), radius))

    private fun styleButton(b: Button, primary: Boolean) {
        // Los botones principales van claros con letra negra: el rojo queda para «Guardar momento» y el peligro.
        val bg = if (primary) rounded(0xFFECECEE.toInt(), 14) else rounded(C_SURFACE_2, 14, C_BORDER)
        b.background = ripple(bg, 14)
        b.setTextColor(if (primary) 0xFF0A0A0B.toInt() else C_TEXT)
        Animar.presionable(b)
    }

    private fun button(text: String, primary: Boolean, onClick: () -> Unit) = Button(this).apply {
        this.text = text
        isAllCaps = false
        textSize = 15f
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        minHeight = dp(48)
        minimumHeight = dp(48)
        stateListAnimator = null
        setPadding(dp(16), dp(12), dp(16), dp(12))
        styleButton(this, primary)
        setOnClickListener { onClick() }
    }

    private fun input(hint: String, type: Int) = EditText(this).apply {
        this.hint = hint
        inputType = type
        textSize = 15f
        setTextColor(C_TEXT)
        setHintTextColor(0xFF8A8A93.toInt())
        background = rounded(C_SURFACE_2, 12, C_BORDER)
        setPadding(dp(14), dp(12), dp(14), dp(12))
        minHeight = dp(48)
        isSingleLine = true
    }
}
