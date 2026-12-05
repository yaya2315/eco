package com.blackholecode.eco

import android.app.Activity
import android.app.AlertDialog
import android.app.DatePickerDialog
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognizerIntent
import android.text.InputType
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.util.Calendar
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Tus finanzas, en el teléfono. Arriba, la cuenta y su saldo, con las pestañas Gastos e Ingresos; en el
 * centro, la dona del periodo (día, semana, mes o año) y debajo cada categoría. El botón «+» abre la
 * pantalla para anotar ([FinanzasAnadirActivity]) y el menú lateral lleva a Movimientos, Gráficos,
 * Presupuestos, Metas de ahorro, Pagos de cada mes y Cuentas.
 * No depende de la laptop: todo se pinta con la copia guardada en el teléfono ([FinLocal]) y lo que anotas
 * aquí se ve al instante. En segundo plano, cuando la laptop está al alcance, se sube lo de aquí y se baja
 * lo que anotaste allá (panel, Telegram o voz). Se construye en código.
 */
class FinanzasActivity : Activity() {

    companion object {
        /** Abre Finanzas ya escuchando para dictar un gasto (lo usa el micrófono del widget). */
        const val EXTRA_DICTAR = "dictar"

        private const val C_BG = Fin.C_BG
        private const val C_SURFACE = Fin.C_SURFACE
        private const val C_SURFACE_2 = Fin.C_SURFACE_2
        private const val C_BORDER = Fin.C_BORDER
        private const val C_TEXT = Fin.C_TEXT
        private const val C_MUTED = Fin.C_MUTED
        private const val C_FAINT = Fin.C_FAINT
        private const val C_ACCENT = Fin.C_ACCENT
        private const val C_ACCENT_SOFT = Fin.C_ACCENT_SOFT
        private const val C_WARN = Fin.C_WARN
        private const val C_REC = Fin.C_REC
        private const val C_LIVE = Fin.C_LIVE

        private const val MOVS_CORTOS = 30

        /** El pedido al reconocedor de voz del teléfono (para dictar un gasto). */
        private const val DICTAR = 41

        /** Cada cuánto se habla con la laptop mientras la pantalla está abierta. */
        private const val CADA_MS = 30_000L

        private const val INICIO = "inicio"
        private const val MOVIMIENTOS = "movimientos"
        private const val GRAFICOS = "graficos"
        private const val PRESUPUESTOS = "presupuestos"
        private const val METAS = "metas"
        private const val FIJOS = "fijos"
        private const val CUENTAS = "cuentas"

        /** Las secciones del menú lateral, en orden. */
        private val SECCIONES = listOf(
            INICIO to "Inicio", MOVIMIENTOS to "Movimientos", GRAFICOS to "Gráficos", PRESUPUESTOS to "Presupuestos",
            METAS to "Metas de ahorro", FIJOS to "Pagos de cada mes", CUENTAS to "Cuentas",
        )
        private val PERIODOS = listOf("dia" to "Día", "semana" to "Semana", "mes" to "Mes", "anio" to "Año")
        private val DE = mapOf("dia" to "del día", "semana" to "de la semana", "mes" to "del mes", "anio" to "del año")
        private val ANTES = mapOf(
            "dia" to "el día anterior", "semana" to "la semana anterior",
            "mes" to "el mes anterior", "anio" to "el año anterior"
        )
        private val SERIE = mapOf(
            "dia" to "ÚLTIMOS 7 DÍAS", "semana" to "ÚLTIMAS 6 SEMANAS",
            "mes" to "ÚLTIMOS 6 MESES", "anio" to "MES POR MES"
        )
    }

    private lateinit var prefs: Prefs
    private lateinit var local: SharedPreferences
    private val ui = Handler(Looper.getMainLooper())
    private val io: ExecutorService = Executors.newSingleThreadExecutor()

    private lateinit var cabecera: LinearLayout     // cuenta, saldo y pestañas Gastos / Ingresos
    private lateinit var linea: TextView            // si lo de aquí ya está en la laptop, o qué espera para subir
    private lateinit var cuerpo: LinearLayout       // la sección que estás viendo
    private lateinit var mas: TextView              // el botón «+»
    private lateinit var voz: View                  // el botón del micrófono: dictar un gasto
    private lateinit var velo: View                 // oscurece la pantalla detrás del menú
    private lateinit var menu: LinearLayout         // el menú lateral

    private var datos: JSONObject? = null
    private var categorias: JSONObject? = null
    private var cuentas: JSONArray = JSONArray()
    private var moneda = "$"
    private var cuenta = 0L
    private var periodo = "mes"
    private var ref: String? = null              // un día del periodo que estás viendo (null = hoy)
    private var pestana = "gasto"                // Gastos o Ingresos
    private var seccion = INICIO
    private var verTodos = false
    private var menuAbierto = false
    private var estado = -1                      // cómo terminó la última sincronización (FinLocal.AL_DIA…); -1 = aún no se intenta
    private var sincronizando = false
    private var otraVez = false                  // pidieron sincronizar mientras ya había una en curso
    private var cuentaQuerida = 0L               // la cuenta recién creada: se abre en cuanto baja de la laptop
    private var saldoVisto: Long? = null         // el saldo que ya se mostró: si cambia, el número cuenta hasta el nuevo
    private var ultimoSentido = 0L               // cuándo saltó el sentido arácnido (para no repetir lo mismo en un aviso)

    /** Mientras la pantalla está abierta, cada medio minuto se sube lo de aquí y se baja lo nuevo de la laptop. */
    private val pulso = object : Runnable {
        override fun run() {
            sincronizar()
            ui.postDelayed(this, CADA_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        local = getSharedPreferences(Fin.LOCAL, Context.MODE_PRIVATE)
        cuenta = local.getLong("cuenta", 0L)
        periodo = local.getString("periodo", "mes") ?: "mes"
        if (PERIODOS.none { it.first == periodo }) periodo = "mes"
        setContentView(construir())
        if (savedInstanceState == null) pedidoDeDictar(intent)
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        setIntent(intent)
        pedidoDeDictar(intent)
    }

    /** Si vienes del micrófono del widget, se abre el reconocedor de voz enseguida (una sola vez). */
    private fun pedidoDeDictar(i: Intent?) {
        if (i == null || !i.getBooleanExtra(EXTRA_DICTAR, false)) return
        i.removeExtra(EXTRA_DICTAR)
        pestana = "gasto"
        ui.postDelayed({ if (!isFinishing) dictar() }, 350)
    }

    override fun onResume() {
        super.onResume()
        refrescar()                  // lo guardado en el teléfono se ve al instante (también lo recién anotado)
        ui.removeCallbacks(pulso)
        pulso.run()                  // y, sin estorbar, se habla con la laptop ahora y cada medio minuto
    }

    override fun onPause() {
        ui.removeCallbacks(pulso)
        super.onPause()
    }

    override fun onDestroy() {
        ui.removeCallbacksAndMessages(null)
        io.shutdownNow()
        super.onDestroy()
    }

    @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
    override fun onBackPressed() {
        when {
            menuAbierto -> cerrarMenu()
            seccion != INICIO -> irA(INICIO)
            else -> {
                super.onBackPressed()
                overridePendingTransition(0, 0)
            }
        }
    }

    // ───────────────────────── Estructura fija ─────────────────────────

    private fun construir(): View {
        val raiz = FrameLayout(this).apply { setBackgroundResource(R.drawable.fondo_eco) }
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            clipToPadding = false
        }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(104))   // abajo queda lugar para el botón «+»
        }
        val frame = FrameLayout(this)
        val wide = resources.configuration.screenWidthDp > 600
        frame.addView(
            col,
            FrameLayout.LayoutParams(if (wide) dp(560) else MATCH_PARENT, WRAP_CONTENT, Gravity.CENTER_HORIZONTAL)
        )
        scroll.addView(frame, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        raiz.addView(scroll, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        // Una araña colgando de su hilo, arriba a la derecha (se va al bajar).
        frame.addView(AranaColgante(this, 40f), FrameLayout.LayoutParams(dp(64), dp(96), Gravity.TOP or Gravity.END).apply { marginEnd = dp(28) })

        // Igual que en el panel de la laptop: arriba eliges Eco o Finanzas.
        col.addView(Fin.selector(this, enFinanzas = true) { salir() }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))

        cabecera = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = Telarana.enEsquina(this@FinanzasActivity, GradientDrawable(
                GradientDrawable.Orientation.TL_BR, intArrayOf(0xFF2A0D10.toInt(), C_SURFACE)
            ).apply {
                cornerRadius = dp(24).toFloat()
                setStroke(dp(1), 0xFF3A1A1D.toInt())
            }, 110)
            setPadding(dp(8), dp(8), dp(8), 0)
        }
        col.addView(cabecera, lp(top = 16))

        linea = label("", 12f, C_FAINT).apply {
            gravity = Gravity.CENTER
            setLineSpacing(0f, 1.2f)
            setPadding(dp(8), 0, dp(8), 0)
            visibility = View.GONE
        }
        col.addView(linea, lp(top = 8))

        cuerpo = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(cuerpo, lp(top = 12))

        // El botón «+»: anotar un gasto o un ingreso.
        mas = label("+", 32f, Fin.BLANCO).apply {
            gravity = Gravity.CENTER
            includeFontPadding = false
            background = Fin.ripple(this@FinanzasActivity, android.graphics.drawable.LayerDrawable(arrayOf<Drawable>(
                GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(C_ACCENT, 0xFF8E141B.toInt())).apply { shape = GradientDrawable.OVAL },
                TelaranaDrawable(0x38FFFFFF, dp(1).toFloat(), 10),
            )), 32)
            elevation = dp(10).toFloat()
            if (Build.VERSION.SDK_INT >= 28) {
                outlineSpotShadowColor = C_ACCENT
                outlineAmbientShadowColor = C_ACCENT
            }
            isClickable = true
            isFocusable = true
            setOnClickListener { abrirAnadir() }
        }
        raiz.addView(mas, FrameLayout.LayoutParams(dp(64), dp(64), Gravity.BOTTOM or Gravity.END).apply {
            marginEnd = dp(20)
            bottomMargin = dp(24)
        })

        // Junto al «+», el micrófono: dices «gasté 3 dólares en pupusas» y queda listo para guardar.
        voz = View(this).apply {
            background = Fin.ripple(this@FinanzasActivity, SimboloDrawable("microfono", C_ACCENT), 26)
            elevation = dp(6).toFloat()
            isClickable = true
            isFocusable = true
            contentDescription = "Dictar un gasto con la voz"
            setOnClickListener { dictar() }
        }
        Animar.presionable(voz, 0.92f)
        raiz.addView(voz, FrameLayout.LayoutParams(dp(52), dp(52), Gravity.BOTTOM or Gravity.END).apply {
            marginEnd = dp(96)
            bottomMargin = dp(30)
        })

        // Menú lateral con su velo
        velo = View(this).apply {
            setBackgroundColor(0xB3000000.toInt())
            visibility = View.GONE
            alpha = 0f
            contentDescription = "Cerrar el menú"
            setOnClickListener { cerrarMenu() }
        }
        raiz.addView(velo, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        menu = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(C_SURFACE)
            setPadding(0, dp(40), 0, dp(24))
            elevation = dp(16).toFloat()
            visibility = View.GONE
            isClickable = true   // que los toques no pasen a lo de atrás
        }
        raiz.addView(menu, FrameLayout.LayoutParams(dp(296), MATCH_PARENT, Gravity.START))
        return raiz
    }

    /** Volver a Eco sin animación, para que se sienta como cambiar de pestaña. */
    @Suppress("DEPRECATION")
    private fun salir() {
        finish()
        overridePendingTransition(0, 0)
    }

    private fun abrirAnadir() {
        val raiz = mas.parent as? android.view.ViewGroup
        if (raiz != null && Animar.activas()) {
            RafagaTelarana.lanzar(raiz, mas.x + mas.width / 2f, mas.y + mas.height / 2f, dp(170).toFloat())
            mas.postDelayed({ if (!isFinishing) abrirAnadirYa() }, 230)
        } else {
            abrirAnadirYa()
        }
    }

    private fun abrirAnadirYa() {
        startActivity(Intent(this, FinanzasAnadirActivity::class.java).putExtra(FinanzasAnadirActivity.EXTRA_TIPO, pestana))
    }

    // ───────────────────────── Dictar con la voz ─────────────────────────

    /** Abre el reconocedor de voz del teléfono (el de Google o el que tengas). */
    @Suppress("DEPRECATION")
    private fun dictar() {
        val ejemplo = if (pestana == "ingreso") "«me pagaron 40 dólares del cliente»" else "«gasté 3 dólares en pupusas»"
        val pedir = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (Locale.getDefault().language == "es") Locale.getDefault().toLanguageTag() else "es-419")
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "Dilo así: $ejemplo")
        try {
            startActivityForResult(pedir, DICTAR)
        } catch (_: ActivityNotFoundException) {
            avisar("Este teléfono no tiene reconocedor de voz. Instala «Google» o usa el botón «+».")
        }
    }

    @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != DICTAR || resultCode != RESULT_OK) return
        val frase = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim().orEmpty()
        if (frase.isEmpty()) return
        entenderFrase(frase)
    }

    /**
     * Le pide a la laptop que entienda la frase (lo hace mejor: conoce tus categorías y tus palabras).
     * Si no responde en un momento, la entiende el teléfono solo ([VozFinanzas]).
     */
    private fun entenderFrase(frase: String) {
        if (io.isShutdown) return
        val servidor = prefs.server
        val token = prefs.token
        val tipoPestana = pestana
        io.execute {
            var e: VozFinanzas.Entendido? = null
            if (servidor.isNotBlank()) {
                val r = try {
                    Net.finanzasCambio(servidor, token, "interpretar", JSONObject().put("texto", frase).put("tipo", tipoPestana))
                } catch (_: Exception) {
                    null
                }
                val j = r?.json
                if (r?.codigo == 200 && j != null && j.optBoolean("entendido")) {
                    val monto = j.optLong("monto")
                    if (monto > 0L) e = VozFinanzas.Entendido(
                        j.optString("tipo", tipoPestana), monto, j.optString("categoria", "otros"),
                        j.optString("nota", ""), j.optString("fecha", "").ifBlank { java.time.LocalDate.now().toString() }
                    )
                }
            }
            if (e == null) e = VozFinanzas.entender(frase, tipoPestana)
            val listo = e
            ui.post {
                if (isFinishing || isDestroyed) return@post
                if (listo == null) {
                    AlertDialog.Builder(this)
                        .setTitle("No encontré el monto")
                        .setMessage("Escuché: «$frase».\n\nDi también cuánto fue, por ejemplo «gasté 3 dólares en pupusas».")
                        .setPositiveButton("Otra vez") { _, _ -> dictar() }
                        .setNegativeButton("Cancelar", null)
                        .show()
                } else {
                    confirmarDictado(frase, listo)
                }
            }
        }
    }

    /** «Gasto: $3.00 · Comer fuera · Pupusas». Guardar lo anota ya; Corregir abre la pantalla de añadir ya llena. */
    private fun confirmarDictado(frase: String, e: VozFinanzas.Entendido) {
        val esIngreso = e.tipo == "ingreso"
        val hoy = java.time.LocalDate.now()
        val cuando = when (e.fecha) {
            hoy.toString() -> "hoy"
            hoy.minusDays(1).toString() -> "ayer"
            else -> e.fecha
        }
        val lineas = buildString {
            append(if (esIngreso) "Ingreso: " else "Gasto: ").append(dinero(e.monto)).append('\n')
            append("Categoría: ").append(FinLocal.nombreCategoria(e.categoria)).append('\n')
            if (e.nota.isNotBlank()) append("Nota: ").append(e.nota).append('\n')
            append("Fecha: ").append(cuando).append("\n\n")
            append("Escuché: «").append(frase).append("»")
        }
        AlertDialog.Builder(this)
            .setTitle(if (esIngreso) "¿Anoto este ingreso?" else "¿Anoto este gasto?")
            .setMessage(lineas)
            .setPositiveButton("Guardar") { _, _ ->
                FinLocal.anotar(local, e.tipo, e.monto, e.categoria, e.nota, e.fecha, FinLocal.cuentaReal(this, cuenta))
                (voz.parent as? android.view.ViewGroup)?.let { raiz ->
                    if (Animar.activas()) RafagaTelarana.lanzar(raiz, voz.x + voz.width / 2f, voz.y + voz.height / 2f, dp(150).toFloat())
                }
                avisar(if (esIngreso) "Ingreso anotado" else "Gasto anotado")
                refrescar()
                sincronizar()
            }
            .setNeutralButton("Corregir") { _, _ ->
                startActivity(FinanzasAnadirActivity.intentLleno(this, e.tipo, e.monto, e.categoria, e.nota, e.fecha))
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun irA(destino: String) {
        seccion = destino
        verTodos = false
        if (menuAbierto) cerrarMenu()
        pintar()
    }

    // ───────────────────────── Menú lateral ─────────────────────────

    private fun abrirMenu() {
        pintarMenu()
        menuAbierto = true
        velo.visibility = View.VISIBLE
        menu.visibility = View.VISIBLE
        menu.translationX = -dp(296).toFloat()
        menu.animate().translationX(0f).setDuration(180).start()
        velo.animate().alpha(1f).setDuration(180).start()
    }

    private fun cerrarMenu() {
        menuAbierto = false
        menu.animate().translationX(-dp(296).toFloat()).setDuration(160).withEndAction {
            if (!menuAbierto) menu.visibility = View.GONE
        }.start()
        velo.animate().alpha(0f).setDuration(160).withEndAction {
            if (!menuAbierto) velo.visibility = View.GONE
        }.start()
    }

    private fun pintarMenu() {
        menu.removeAllViews()
        val cabeza = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), 0, dp(24), dp(16))
        }
        cabeza.addView(label("FINANZAS", 11f, C_MUTED, medium = true).apply { letterSpacing = 0.18f })
        cabeza.addView(label(nombreCuenta(), 22f, C_TEXT, medium = true).apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }, lp(top = 4))
        val saldo = datos?.optLong("saldo")
        if (saldo != null) cabeza.addView(label("Saldo: ${dinero(saldo)}", 15f, C_MUTED), lp(top = 2))
        menu.addView(cabeza)
        menu.addView(View(this).apply { setBackgroundColor(C_BORDER) }, LinearLayout.LayoutParams(MATCH_PARENT, dp(1)))

        for ((clave, nombre) in SECCIONES) {
            val activa = clave == seccion
            val fila = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(52)
                background = Fin.ripple(this@FinanzasActivity, rounded(if (activa) C_SURFACE_2 else C_SURFACE, 0), 0)
                isClickable = true
                isFocusable = true
                contentDescription = nombre + if (activa) ", estás aquí" else ""
                setOnClickListener { irA(clave) }
            }
            fila.addView(View(this).apply { setBackgroundColor(if (activa) C_ACCENT else 0) }, LinearLayout.LayoutParams(dp(4), dp(28)))
            fila.addView(
                label(nombre, 16f, if (activa) C_TEXT else C_MUTED, medium = activa),
                LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(20) }
            )
            menu.addView(fila, lp(top = if (clave == INICIO) 8 else 0))
        }
        menu.addView(View(this).apply { setBackgroundColor(C_BORDER) }, LinearLayout.LayoutParams(MATCH_PARENT, dp(1)).apply { topMargin = dp(8) })
        menu.addView(label("Volver a Eco", 16f, C_ACCENT_SOFT, medium = true).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(52)
            setPadding(dp(24), 0, dp(24), 0)
            isClickable = true
            isFocusable = true
            setOnClickListener { salir() }
        }, lp(top = 4))

        menu.addView(View(this), LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        val (pie, tono) = estadoTexto()
        menu.addView(label(pie, 13f, tono).apply {
            setPadding(dp(24), 0, dp(24), 0)
            setLineSpacing(0f, 1.2f)
        })
    }

    // ───────────────────────── Lo guardado aquí y la laptop ─────────────────────────

    /** Pinta con lo que hay guardado en el teléfono. No espera a la laptop, así que nunca se queda «cargando». */
    private fun refrescar() {
        val d = FinLocal.vista(this, local, cuenta, periodo, ref)
        datos = d
        cuenta = d.optLong("cuenta", cuenta)
        moneda = d.optString("moneda", "$")
        categorias = d.optJSONObject("categorias") ?: categorias
        cuentas = d.optJSONArray("cuentas") ?: cuentas
        local.edit().putLong("cuenta", cuenta).putString("periodo", periodo).putString("moneda", moneda).apply()
        pintar()
        revisarSentido(d)
        FinWidget.refresh(this)
    }

    /**
     * Habla con la laptop en segundo plano: sube lo anotado aquí y baja lo nuevo de allá. Si no responde no
     * pasa nada: la pantalla sigue con lo guardado y se vuelve a intentar sola.
     */
    private fun sincronizar() {
        if (sincronizando) {
            otraVez = true
            return
        }
        if (io.isShutdown) return
        sincronizando = true
        val servidor = prefs.server
        val token = prefs.token
        val contexto = applicationContext
        io.execute {
            val r = try {
                FinLocal.sincronizar(contexto, local, servidor, token)
            } catch (_: Exception) {
                FinLocal.Sync(FinLocal.SIN_CONEXION, false, emptyList())
            }
            ui.post {
                sincronizando = false
                if (isFinishing || isDestroyed) return@post
                var repintar = r.cambio || r.estado != estado
                estado = r.estado
                if (cuentaQuerida > 0L && r.estado == FinLocal.AL_DIA) {
                    cuenta = cuentaQuerida
                    cuentaQuerida = 0L
                    repintar = true
                }
                // Lo que la laptop tenga que decir de lo que subió (ej. «ya usaste el 80 % del presupuesto»).
                // Si el sentido arácnido acaba de avisar, no se repite lo mismo en otro aviso.
                if (r.avisos.isNotEmpty() && System.currentTimeMillis() - ultimoSentido > 20_000L) {
                    Toast.makeText(this, r.avisos[0], Toast.LENGTH_LONG).show()
                }
                if (repintar) refrescar() else pintarLinea()
                if (otraVez) {
                    otraVez = false
                    sincronizar()
                }
            }
        }
    }

    /** Cuándo fue la última vez que el teléfono quedó igual que la laptop: "hoy a las 8:42" o "el 12 de nov". */
    private fun ultimaVez(): String {
        val ms = local.getLong("sincronizado", 0L)
        if (ms <= 0L) return ""
        val c = Calendar.getInstance()
        val hoy = c.get(Calendar.YEAR) * 1000 + c.get(Calendar.DAY_OF_YEAR)
        c.timeInMillis = ms
        val hora = String.format(Locale.US, "%d:%02d", c.get(Calendar.HOUR_OF_DAY), c.get(Calendar.MINUTE))
        return if (c.get(Calendar.YEAR) * 1000 + c.get(Calendar.DAY_OF_YEAR) == hoy) "hoy a las $hora"
        else "el ${c.get(Calendar.DAY_OF_MONTH)} de ${Fin.MESES[c.get(Calendar.MONTH).coerceIn(0, 11)]}"
    }

    /** Una línea que dice si lo de aquí ya está en la laptop o qué falta por subir, y de qué color va. */
    private fun estadoTexto(): Pair<String, Int> {
        val n = FinLocal.pendientes(local)
        val espera = if (n == 1) "1 cambio guardado en este teléfono" else "$n cambios guardados en este teléfono"
        val problema = when (estado) {
            FinLocal.TOKEN -> "La laptop respondió, pero el token no coincide: vuelve a conectarla en Eco («Tu laptop»)."
            FinLocal.VIEJA -> "Tu laptop tiene un Eco anterior: actualízalo allá (git pull) y reinícialo."
            FinLocal.APAGADO -> "Las finanzas están apagadas en tu laptop (config.toml → [finanzas] activo)."
            else -> ""
        }
        val u = ultimaVez()
        return when {
            problema.isNotEmpty() -> (if (n > 0) "$problema Mientras tanto: $espera." else problema) to C_WARN
            n > 0 && estado == FinLocal.SIN_LAPTOP -> "$espera. Suben cuando conectes tu laptop en Eco («Tu laptop»)." to C_WARN
            n > 0 -> "$espera: suben solos cuando tu laptop esté al alcance." to C_WARN
            estado == FinLocal.SIN_LAPTOP -> "Todo se guarda en este teléfono. Conecta tu laptop en Eco para verlo también allá." to C_FAINT
            estado == FinLocal.AL_DIA -> "Al día con tu laptop" to C_FAINT
            estado == FinLocal.SIN_CONEXION ->
                ("Sin conexión con tu laptop. Ves lo guardado aquí" + (if (u.isEmpty()) "." else ", al día hasta $u.")) to C_FAINT
            else -> (if (u.isEmpty()) "" else "Al día con tu laptop hasta $u") to C_FAINT
        }
    }

    private fun pintarLinea() {
        val (texto, tono) = estadoTexto()
        linea.text = texto
        linea.setTextColor(tono)
        linea.visibility = if (texto.isEmpty()) View.GONE else View.VISIBLE
    }

    // ───────────────────────── Pintar ─────────────────────────

    private fun pintar() {
        pintarCabecera()
        mas.visibility = if (seccion == INICIO || seccion == MOVIMIENTOS) View.VISIBLE else View.GONE
        voz.visibility = mas.visibility
        voz.contentDescription = if (pestana == "ingreso") "Dictar un ingreso con la voz" else "Dictar un gasto con la voz"
        mas.contentDescription = if (pestana == "ingreso") "Añadir un ingreso" else "Añadir un gasto"
        pintarLinea()
        cuerpo.removeAllViews()
        val d = datos ?: return
        if (seccion != INICIO) cuerpo.addView(tituloSeccion())
        when (seccion) {
            MOVIMIENTOS -> {
                cuerpo.addView(tarjetaPeriodo(d), lp(top = 8))
                pintarMovimientos(d)
            }
            GRAFICOS -> {
                cuerpo.addView(tarjetaPeriodo(d), lp(top = 8))
                pintarNumeros(d)
                pintarLineas(d)
                pintarConsejo(d)
            }
            PRESUPUESTOS -> pintarPresupuestos(d)
            METAS -> pintarMetas(d)
            FIJOS -> pintarFijos(d)
            CUENTAS -> pintarCuentas()
            else -> pintarInicio(d)
        }
        Animar.entrar(cuerpo)
    }

    /** Arriba: menú, la cuenta con su saldo, la lista de movimientos y las pestañas Gastos / Ingresos. */
    private fun pintarCabecera() {
        cabecera.removeAllViews()
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fila.addView(iconoLineas(conPuntos = false, descripcion = "Abrir el menú de Finanzas") { abrirMenu() })

        val centro = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = Fin.ripple(this@FinanzasActivity, rounded(0, 14), 14)
            setPadding(dp(8), dp(6), dp(8), dp(6))
            isClickable = true
            isFocusable = true
            setOnClickListener { elegirCuenta() }
        }
        val saldo = datos?.optLong("saldo")
        centro.addView(label(nombreCuenta() + "  ▾", 16f, C_MUTED, medium = true).apply {
            gravity = Gravity.CENTER
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        })
        centro.addView(label(if (saldo == null) "—" else dinero(saldo), 30f, if (saldo != null && saldo < 0) C_REC else C_TEXT, medium = true).apply {
            gravity = Gravity.CENTER
            maxLines = 1
            if (saldo != null) {
                Animar.contar(this, saldoVisto ?: 0L, saldo, { dinero(it) }, 900)
                saldoVisto = saldo
            }
        })
        centro.contentDescription = "Cuenta ${nombreCuenta()}" + (if (saldo != null) ", saldo ${dinero(saldo)}" else "") + ". Toca para cambiar de cuenta."
        fila.addView(centro, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))

        fila.addView(iconoLineas(conPuntos = true, descripcion = "Ver los movimientos") { irA(MOVIMIENTOS) })
        cabecera.addView(fila)

        // Gastos | Ingresos
        val pestanas = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((clave, nombre) in listOf("gasto" to "GASTOS", "ingreso" to "INGRESOS")) {
            val activa = clave == pestana
            val caja = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                minimumHeight = dp(48)
                isClickable = true
                isFocusable = true
                contentDescription = nombre.lowercase(Locale.ROOT).replaceFirstChar { it.uppercase() } + if (activa) ", seleccionado" else ""
                setOnClickListener {
                    if (pestana != clave) {
                        pestana = clave
                        verTodos = false
                        if (seccion != INICIO && seccion != MOVIMIENTOS) seccion = INICIO
                        pintar()
                    }
                }
            }
            caja.addView(label(nombre, 14f, if (activa) C_TEXT else C_FAINT, medium = true).apply {
                gravity = Gravity.CENTER
                letterSpacing = 0.08f
                minimumHeight = dp(44)
            })
            caja.addView(
                View(this).apply {
                    background = rounded(if (activa) C_ACCENT else 0, 2)
                    if (activa) Animar.abrir(this)
                },
                LinearLayout.LayoutParams(dp(72), dp(3))
            )
            pestanas.addView(caja, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        }
        cabecera.addView(pestanas, lp(top = 4))
    }

    /** Un ícono hecho con rayitas: el menú (tres rayas) o la lista de movimientos (punto y raya). */
    private fun iconoLineas(conPuntos: Boolean, descripcion: String, onClick: () -> Unit): View {
        val caja = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = Fin.ripple(this@FinanzasActivity, rounded(0, 24), 24)
            isClickable = true
            isFocusable = true
            contentDescription = descripcion
            setOnClickListener { onClick() }
        }
        for (i in 0 until 3) {
            val raya = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            if (conPuntos) {
                raya.addView(View(this).apply { background = rounded(C_TEXT, 2) }, LinearLayout.LayoutParams(dp(3), dp(3)))
            }
            raya.addView(
                View(this).apply { background = rounded(C_TEXT, 1) },
                LinearLayout.LayoutParams(dp(if (conPuntos) 14 else 20), dp(2)).apply { marginStart = if (conPuntos) dp(3) else 0 }
            )
            caja.addView(raya, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = if (i == 0) 0 else dp(4) })
        }
        return FrameLayout(this).apply {
            addView(caja, FrameLayout.LayoutParams(dp(48), dp(48), Gravity.CENTER))
        }
    }

    private fun nombreCuenta(): String {
        for (i in 0 until cuentas.length()) {
            val c = cuentas.optJSONObject(i) ?: continue
            if (c.optLong("id") == cuenta) return c.optString("nombre")
        }
        return cuentas.optJSONObject(0)?.optString("nombre") ?: "Finanzas"
    }

    private fun elegirCuenta() {
        if (cuentas.length() == 0) return
        val nombres = ArrayList<String>()
        val ids = ArrayList<Long>()
        for (i in 0 until cuentas.length()) {
            val c = cuentas.optJSONObject(i) ?: continue
            ids.add(c.optLong("id"))
            nombres.add(c.optString("nombre") + if (c.optLong("id") == cuenta) "  ✓" else "")
        }
        nombres.add("Ajustar el saldo de ${nombreCuenta()}…")
        nombres.add("Administrar cuentas…")
        AlertDialog.Builder(this)
            .setTitle("¿Qué cuenta quieres ver?")
            .setItems(nombres.toTypedArray()) { _, i ->
                when {
                    i < ids.size -> cambiarCuenta(ids[i])
                    i == ids.size -> ajustarSaldo(cuenta, nombreCuenta())
                    else -> irA(CUENTAS)
                }
            }
            .show()
    }

    /**
     * «En realidad tengo $X»: el saldo queda igual a lo que tienes de verdad. La diferencia se guarda como un
     * ajuste (no es gasto ni ingreso) y tus movimientos no cambian. Funciona sin conexión.
     */
    private fun ajustarSaldo(id: Long, nombre: String) {
        val actual = FinLocal.saldo(this, local, id)
        val campo = campoDialogo("Lo que tienes de verdad, ej. 50.25", Fin.plano(actual), dinero = true).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
            setSelectAllOnFocus(true)
        }
        AlertDialog.Builder(this)
            .setTitle("Ajustar el saldo de $nombre")
            .setMessage(
                "Eco dice que tienes ${dinero(actual)}. Escribe cuánto tienes de verdad: guardo la diferencia " +
                    "como un ajuste y tus movimientos se quedan como están."
            )
            .setView(cajaDialogo(campo))
            .setPositiveButton("Ajustar") { _, _ ->
                val v = campo.text.toString().trim().replace(',', '.').replace('\u2212', '-').toDoubleOrNull()
                if (v == null || abs(v) > 100_000_000.0) {
                    avisar("Escribe cuánto tienes, ej. 50.25")
                    return@setPositiveButton
                }
                val objetivo = Math.round(v * 100.0)
                val diferencia = FinLocal.ajustar(this, local, id, objetivo)
                if (diferencia == 0L) {
                    avisar("Ya cuadraba: tienes ${dinero(objetivo)}.")
                } else {
                    Toast.makeText(this, "Listo: ajusté ${dinero(diferencia, signo = true)}. Ahora tienes ${dinero(objetivo)}.", Toast.LENGTH_LONG).show()
                    if (id != cuenta) cuenta = id
                    refrescar()
                    sincronizar()
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun cambiarCuenta(id: Long) {
        if (id == cuenta) return
        cuenta = id
        verTodos = false
        refrescar()
    }

    /** En las secciones del menú: «‹ Inicio» y el nombre de la sección. */
    private fun tituloSeccion(): View {
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fila.addView(label("‹  Inicio", 15f, C_ACCENT_SOFT, medium = true).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(48)
            setPadding(dp(4), 0, dp(12), 0)
            isClickable = true
            isFocusable = true
            contentDescription = "Volver al inicio de Finanzas"
            setOnClickListener { irA(INICIO) }
        })
        val nombre = SECCIONES.firstOrNull { it.first == seccion }?.second ?: ""
        fila.addView(label(nombre, 20f, C_TEXT, medium = true).apply {
            gravity = Gravity.END
            marcarTitulo(this)
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        return fila
    }

    /** Día, semana, mes o año, y las flechas para ir a otro periodo. Se añade dentro de [tarjeta]. */
    private fun ponerPeriodo(tarjeta: LinearLayout, d: JSONObject) {
        val tabs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((clave, nombre) in PERIODOS) {
            val activo = clave == periodo
            val caja = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                isClickable = true
                isFocusable = true
                contentDescription = "Ver por $nombre" + if (activo) ", seleccionado" else ""
                setOnClickListener {
                    if (periodo != clave) {
                        periodo = clave
                        ref = null
                        verTodos = false
                        refrescar()
                    }
                }
            }
            caja.addView(label(nombre, 15f, if (activo) C_ACCENT_SOFT else C_MUTED, medium = activo).apply {
                gravity = Gravity.CENTER
                minimumHeight = dp(44)
            })
            caja.addView(
                View(this).apply {
                    background = rounded(if (activo) C_ACCENT else 0, 2)
                    if (activo) Animar.abrir(this)
                },
                LinearLayout.LayoutParams(dp(44), dp(3))
            )
            tabs.addView(caja, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        }
        tarjeta.addView(tabs)

        val p = d.optJSONObject("periodo") ?: return
        val esActual = p.optBoolean("es_actual", true)
        val hoy = d.optString("hoy")
        val nav = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        nav.addView(flecha("‹", "Periodo anterior", true) {
            ref = p.optString("anterior")
            verTodos = false
            refrescar()
        })
        val titulo = if (p.optString("tipo") == "dia" && p.optString("ref") == hoy) "Hoy" else p.optString("titulo")
        nav.addView(label(titulo, 16f, C_TEXT, medium = true).apply {
            gravity = Gravity.CENTER
            marcarTitulo(this)
            if (!esActual) {
                isClickable = true
                isFocusable = true
                contentDescription = "$titulo. Toca para volver a hoy."
                setOnClickListener {
                    ref = null
                    verTodos = false
                    refrescar()
                }
            }
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        nav.addView(flecha("›", "Periodo siguiente", !esActual) {
            ref = p.optString("siguiente")
            verTodos = false
            refrescar()
        })
        tarjeta.addView(nav, lp(top = 8))
        if (!esActual) {
            tarjeta.addView(label("Toca la fecha para volver a hoy", 12f, C_FAINT).apply { gravity = Gravity.CENTER })
        }
    }

    private fun tarjetaPeriodo(d: JSONObject): View {
        val t = tarjeta()
        ponerPeriodo(t, d)
        return t
    }

    private fun flecha(simbolo: String, descripcion: String, activa: Boolean, onClick: () -> Unit) =
        label(simbolo, 26f, if (activa) C_TEXT else C_BORDER).apply {
            gravity = Gravity.CENTER
            minimumWidth = dp(48)
            minimumHeight = dp(48)
            contentDescription = descripcion
            if (activa) {
                background = Fin.ripple(this@FinanzasActivity, rounded(0, 24), 24)
                isClickable = true
                isFocusable = true
                setOnClickListener { onClick() }
            } else {
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }
        }

    // ───────────────────────── Inicio: la dona y sus categorías ─────────────────────────

    /** Lo gastado (o lo que entró) por categoría: lo manda la laptop; si es una versión vieja, se suma aquí. */
    private fun porCategoria(d: JSONObject): JSONArray {
        if (pestana == "gasto") return d.optJSONArray("por_categoria") ?: JSONArray()
        d.optJSONArray("por_categoria_ingreso")?.let { return it }
        val movs = d.optJSONArray("movimientos") ?: JSONArray()
        val sumas = LinkedHashMap<String, JSONObject>()
        var total = 0L
        for (i in 0 until movs.length()) {
            val m = movs.optJSONObject(i) ?: continue
            if (m.optString("tipo") != "ingreso") continue
            val clave = m.optString("categoria")
            val suma = sumas.getOrPut(clave) {
                JSONObject().put("clave", clave).put("nombre", m.optString("nombre")).put("color", m.optString("color")).put("total", 0L)
            }
            suma.put("total", suma.optLong("total") + m.optLong("monto"))
            total += m.optLong("monto")
        }
        val salida = JSONArray()
        for (x in sumas.values.sortedByDescending { it.optLong("total") }) {
            x.put("pct", if (total > 0) (x.optLong("total") * 100.0 / total).roundToInt() else 0)
            salida.put(x)
        }
        return salida
    }

    private fun pintarInicio(d: JSONObject) {
        val esGasto = pestana == "gasto"
        val tarjeta = tarjeta()
        ponerPeriodo(tarjeta, d)

        val cats = porCategoria(d)
        val total = d.optJSONObject("totales")?.optLong(if (esGasto) "gasto" else "ingreso") ?: 0L
        val vacio = total <= 0L || cats.length() == 0

        // La dona: hasta 6 categorías; el resto, juntas en «Otras».
        val colores = ArrayList<Int>()
        val montos = ArrayList<Long>()
        var resto = 0L
        for (i in 0 until cats.length()) {
            val c = cats.optJSONObject(i) ?: continue
            if (i < 6 || cats.length() == 7) {
                colores.add(Fin.color(c.optString("color")))
                montos.add(c.optLong("total"))
            } else {
                resto += c.optLong("total")
            }
        }
        if (resto > 0L) {
            colores.add(Fin.C_OTRAS)
            montos.add(resto)
        }
        val descripcion = StringBuilder(if (esGasto) "Gastos por categoría: " else "Ingresos por categoría: ")
        for (i in 0 until cats.length()) {
            val c = cats.optJSONObject(i) ?: continue
            if (i > 0) descripcion.append(", ")
            descripcion.append(c.optString("nombre")).append(" ").append(c.optInt("pct")).append(" %")
        }
        val grafico = FrameLayout(this)
        grafico.addView(DonaView(this).apply {
            if (vacio) poner(intArrayOf(Fin.C_TRACK), floatArrayOf(1f))
            else poner(colores.toIntArray(), FloatArray(montos.size) { montos[it].toFloat() / total.toFloat() })
            contentDescription = if (vacio) (if (esGasto) "Sin gastos ${DE[periodo]}" else "Sin ingresos ${DE[periodo]}") else descripcion.toString()
        }, FrameLayout.LayoutParams(dp(224), dp(224), Gravity.CENTER))
        val centro = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        }
        if (vacio) {
            centro.addView(label(if (esGasto) "Sin gastos" else "Sin ingresos", 17f, C_TEXT, medium = true).apply { gravity = Gravity.CENTER })
            centro.addView(label(DE[periodo] ?: "", 13f, C_FAINT).apply { gravity = Gravity.CENTER })
        } else {
            centro.addView(label(dinero(total), 22f, C_TEXT, medium = true).apply {
                gravity = Gravity.CENTER
                Animar.contar(this, 0L, total, { dinero(it) }, 1_000)
            })
            centro.addView(label(if (esGasto) "gastado" else "entró", 13f, C_FAINT).apply { gravity = Gravity.CENTER })
        }
        grafico.addView(centro, FrameLayout.LayoutParams(dp(132), WRAP_CONTENT, Gravity.CENTER))
        tarjeta.addView(grafico, LinearLayout.LayoutParams(MATCH_PARENT, dp(224)).apply { topMargin = dp(12) })

        if (vacio) {
            tarjeta.addView(
                label("Toca «+» para anotar ${if (esGasto) "un gasto" else "un ingreso"}.", 14f, C_MUTED).apply { gravity = Gravity.CENTER },
                lp(top = 12)
            )
        } else if (esGasto) {
            // Cómo vas contra el periodo anterior
            val antes = d.optJSONObject("antes")?.optLong("gasto") ?: 0L
            if (antes > 0L) {
                val pct = ((total - antes) * 100.0 / antes).roundToInt()
                val texto = if (pct == 0) "Igual que ${ANTES[periodo]}" else "${abs(pct)} % ${if (pct < 0) "menos" else "más"} que ${ANTES[periodo]}"
                tarjeta.addView(label(texto, 13f, if (pct < 0) C_LIVE else C_FAINT).apply { gravity = Gravity.CENTER }, lp(top = 10))
            }
        }
        cuerpo.addView(tarjeta)
        if (esGasto && ref == null) pintarRacha(d)

        // Cada categoría, con su ícono, su parte y su monto
        for (i in 0 until cats.length()) {
            val c = cats.optJSONObject(i) ?: continue
            val nombre = c.optString("nombre")
            val fila = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = rounded(C_SURFACE, 16, C_BORDER)
                setPadding(dp(12), dp(10), dp(14), dp(10))
                isFocusable = true
                contentDescription = "$nombre: ${dinero(c.optLong("total"))}, ${c.optInt("pct")} por ciento"
            }
            fila.addView(Fin.circulo(this, c.optString("clave"), Fin.color(c.optString("color")), 40), LinearLayout.LayoutParams(dp(40), dp(40)))
            fila.addView(label(nombre, 15f, C_TEXT, medium = true).apply {
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) })
            fila.addView(label("${c.optInt("pct")} %", 13f, C_FAINT), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(8) })
            fila.addView(
                label(dinero(c.optLong("total")), 15f, C_TEXT, medium = true).apply {
                    gravity = Gravity.END
                    minimumWidth = dp(84)
                },
                LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(8) }
            )
            cuerpo.addView(fila, lp(top = 8))
        }

        if (esGasto) pintarConsejo(d)
    }

    private fun pintarConsejo(d: JSONObject) {
        val c = d.optJSONObject("consejo") ?: return
        val textos = c.optJSONArray("textos") ?: JSONArray()
        val diario = c.optLong("diario")
        if (textos.length() == 0 && diario <= 0) return
        val tarjeta = tarjeta()
        tarjeta.addView(sobre("PARA AHORRAR ESTE MES"))
        if (c.optLong("libre") > 0 && diario > 0) {
            tarjeta.addView(label("${dinero(diario)} por día", 22f, C_TEXT, medium = true), lp(top = 8))
            val dias = c.optInt("dias")
            tarjeta.addView(
                label("es lo que puedes gastar para llegar a fin de mes (${if (dias == 1) "1 día" else "$dias días"}).", 13f, C_FAINT)
                    .apply { setLineSpacing(0f, 1.2f) },
                lp(top = 2)
            )
        }
        for (i in 0 until textos.length()) {
            tarjeta.addView(label("•  " + textos.optString(i), 14f, C_MUTED).apply { setLineSpacing(0f, 1.25f) }, lp(top = 8))
        }
        cuerpo.addView(tarjeta, lp(top = 16))
    }

    // ───────────────────────── Gráficos ─────────────────────────

    private fun pintarNumeros(d: JSONObject) {
        val t = d.optJSONObject("totales") ?: JSONObject()
        val ingreso = t.optLong("ingreso")
        val gasto = t.optLong("gasto")
        val ahorro = t.optLong("ahorro")
        val queda = t.optLong("queda")
        val de = DE[periodo] ?: ""
        val fila1 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fila1.addView(numero("INGRESOS", dinero(ingreso), "lo que entró $de", C_TEXT, centavos = ingreso), LinearLayout.LayoutParams(0, MATCH_PARENT, 1f))
        fila1.addView(
            numero("GASTOS", dinero(gasto), "lo que salió $de", C_TEXT, centavos = gasto),
            LinearLayout.LayoutParams(0, MATCH_PARENT, 1f).apply { marginStart = dp(8) }
        )
        cuerpo.addView(fila1, lp(top = 8))
        val fila2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fila2.addView(
            numero("AHORRADO", dinero(ahorro), if (ingreso > 0 && ahorro > 0) "${ahorro * 100 / ingreso} % de lo que entró" else "para tus metas", C_TEXT, centavos = ahorro),
            LinearLayout.LayoutParams(0, MATCH_PARENT, 1f)
        )
        fila2.addView(
            numero(
                if (queda < 0) "TE PASASTE" else "TE QUEDA", dinero(abs(queda)),
                "ingresos menos gastos y ahorro", if (queda < 0) C_REC else C_ACCENT_SOFT, destacado = true, centavos = abs(queda)
            ),
            LinearLayout.LayoutParams(0, MATCH_PARENT, 1f).apply { marginStart = dp(8) }
        )
        cuerpo.addView(fila2, lp(top = 8))
    }

    private fun numero(titulo: String, valor: String, pie: String, color: Int, destacado: Boolean = false, centavos: Long? = null): View =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = if (destacado) {
                GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(0xFF241012.toInt(), C_SURFACE)).apply {
                    cornerRadius = dp(16).toFloat()
                    setStroke(dp(1), color)
                }
            } else {
                rounded(C_SURFACE, 16, C_BORDER)
            }
            setPadding(dp(14), dp(12), dp(14), dp(12))
            isFocusable = true
            contentDescription = "$titulo: $valor. $pie"
            addView(label(titulo, 11f, C_MUTED, medium = true).apply { letterSpacing = 0.1f })
            addView(label(valor, 21f, color, medium = true).apply {
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
                if (centavos != null) Animar.contar(this, 0L, centavos, { dinero(it) })
            }, lp(top = 2))
            addView(label(pie, 12f, C_FAINT).apply { setLineSpacing(0f, 1.15f) }, lp(top = 2))
        }

    /** Gastos (línea roja) e ingresos (línea punteada gris) de los últimos periodos. */
    private fun pintarLineas(d: JSONObject) {
        val serie = d.optJSONArray("serie") ?: return
        val n = serie.length()
        if (n == 0) return
        val tarjeta = tarjeta()
        tarjeta.addView(sobre(SERIE[periodo] ?: "ÚLTIMOS PERIODOS"))
        val etiquetas = Array(n) { "" }
        val completas = Array(n) { "" }
        val gastos = LongArray(n)
        val ingresos = LongArray(n)
        var actual = -1
        var entro = 0L
        var salio = 0L
        for (i in 0 until n) {
            val s = serie.optJSONObject(i) ?: continue
            gastos[i] = s.optLong("gasto")
            ingresos[i] = s.optLong("ingreso")
            entro += ingresos[i]
            salio += gastos[i]
            if (s.optBoolean("actual", false)) actual = i
            val e = s.optString("etiqueta")
            completas[i] = e
            etiquetas[i] = if (n > 8) e.take(1).uppercase(Locale.ROOT) else e
        }
        val descripcion = StringBuilder("Gastos e ingresos: ")
        for (i in 0 until n) {
            if (i > 0) descripcion.append("; ")
            descripcion.append(completas[i]).append(": salió ").append(dinero(gastos[i])).append(", entró ").append(dinero(ingresos[i]))
        }

        // Leyenda: qué es cada línea (no solo el color: una es continua y la otra punteada)
        val leyenda = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        }
        leyenda.addView(View(this).apply { background = rounded(C_ACCENT, 2) }, LinearLayout.LayoutParams(dp(16), dp(3)))
        leyenda.addView(label("Gastos", 12f, C_MUTED), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(6) })
        leyenda.addView(View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.LINE
                setStroke(dp(2), 0xFFB4B4BC.toInt(), dp(4).toFloat(), dp(3).toFloat())
            }
        }, LinearLayout.LayoutParams(dp(18), dp(6)).apply { marginStart = dp(16) })
        leyenda.addView(label("Ingresos", 12f, C_MUTED), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(6) })
        tarjeta.addView(leyenda, lp(top = 8))

        tarjeta.addView(LineasView(this).apply {
            poner(etiquetas, completas, gastos, ingresos, actual) { dinero(it) }
            contentDescription = descripcion.toString()
        }, LinearLayout.LayoutParams(MATCH_PARENT, dp(220)).apply { topMargin = dp(4) })
        tarjeta.addView(
            label("En total: entró ${dinero(entro)} y salió ${dinero(salio)}. Toca la línea para ver cada punto.", 13f, C_FAINT)
                .apply { setLineSpacing(0f, 1.2f) },
            lp(top = 8)
        )
        cuerpo.addView(tarjeta, lp(top = 16))
    }

    /** Tu racha de días sin pasarte de lo que puedes gastar al día, con su telaraña que crece. */
    private fun pintarRacha(d: JSONObject) {
        val r = d.optJSONObject("racha") ?: return
        val diario = r.optLong("diario")
        if (diario <= 0L) return
        val dias = r.optInt("dias")
        val hoy = r.optLong("hoy")
        val pasado = r.optBoolean("pasado")
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Telarana.enEsquina(this@FinanzasActivity, rounded(C_SURFACE, 20, if (pasado) 0xFF5A1E22.toInt() else C_BORDER), 64)
            setPadding(dp(12), dp(12), dp(16), dp(12))
            isFocusable = true
        }
        fila.addView(TelaranaRacha(this).apply { poner(dias, pasado) }, LinearLayout.LayoutParams(dp(84), dp(84)))
        val textos = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        textos.addView(label("TU RACHA", 11f, if (pasado) C_REC else C_ACCENT_SOFT, medium = true).apply { letterSpacing = 0.16f })
        val titulo = when {
            pasado -> "Hoy te pasaste"
            dias == 1 -> "1 día"
            else -> "$dias días seguidos"
        }
        textos.addView(label(titulo, 20f, C_TEXT, medium = true), lp(top = 2))
        val pie = when {
            pasado -> "Llevas ${dinero(hoy)} de ${dinero(diario)}. Mañana empiezas a tejer otra."
            hoy > 0L -> "Sin pasarte de ${dinero(diario)} al día. Hoy llevas ${dinero(hoy)}; te quedan ${dinero(diario - hoy)}."
            else -> "Sin pasarte de ${dinero(diario)} al día. Cada día suma un anillo a tu telaraña."
        }
        textos.addView(label(pie, 13f, C_MUTED).apply { setLineSpacing(0f, 1.2f) }, lp(top = 4))
        fila.addView(textos, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(14) })
        fila.contentDescription = "Tu racha: $titulo. $pie"
        cuerpo.addView(fila, lp(top = 12))
    }

    // ───────────────────────── Sentido arácnido ─────────────────────────

    /**
     * Revisa si algo merece el sentido arácnido: un presupuesto al 80 % o pasado, o haber gastado hoy más de lo
     * que puedes por día. Cada aviso suena una sola vez (se recuerda en el teléfono) y se muestra el más fuerte.
     */
    private fun revisarSentido(d: JSONObject) {
        if (ref != null) return
        val hoy = d.optString("hoy").ifBlank { java.time.LocalDate.now().toString() }
        val mes = hoy.take(7)
        val vistos = HashSet<String>()
        val guardados = try { JSONArray(local.getString("sentido", "[]")) } catch (_: Exception) { JSONArray() }
        for (i in 0 until guardados.length()) {
            val k = guardados.optString(i)
            if (k.startsWith(mes)) vistos.add(k)          // lo de meses pasados ya no importa
        }
        var mensaje: String? = null
        var fuerza = 0
        val nuevos = ArrayList<String>()
        val lista = d.optJSONArray("presupuestos") ?: JSONArray()
        for (i in 0 until lista.length()) {
            val p = lista.optJSONObject(i) ?: continue
            val limite = p.optLong("limite")
            if (limite <= 0L) continue
            val gastado = p.optLong("gastado")
            val pct = (gastado * 100 / limite).toInt()
            val nivel = if (gastado > limite) 100 else if (pct >= 80) 80 else continue
            val clave = "$mes|${p.optString("categoria")}|$nivel"
            if (clave in vistos) continue
            nuevos.add(clave)
            if (nivel == 100) vistos.add("$mes|${p.optString("categoria")}|80")   // si ya te pasaste, el de 80 sobra
            val texto = if (nivel == 100) "Te pasaste del tope de ${p.optString("nombre")}: ${dinero(gastado)} de ${dinero(limite)}."
            else "Ya usaste el $pct % de ${p.optString("nombre")}: ${dinero(gastado)} de ${dinero(limite)}."
            val f = if (nivel == 100) 3 else 2
            if (f > fuerza) { fuerza = f; mensaje = texto }
        }
        val r = d.optJSONObject("racha")
        if (r != null && r.optBoolean("pasado")) {
            val clave = "$hoy|dia"
            if (clave !in vistos) {
                nuevos.add(clave)
                if (fuerza < 1) {
                    fuerza = 1
                    mensaje = "Hoy ya gastaste ${dinero(r.optLong("hoy"))} y lo que puedes al día es ${dinero(r.optLong("diario"))}."
                }
            }
        }
        if (nuevos.isEmpty()) return
        val todos = JSONArray()
        for (k in vistos) todos.put(k)
        for (k in nuevos) todos.put(k)
        local.edit().putString("sentido", todos.toString()).apply()
        val texto = mensaje ?: return
        sentidoAracnido(texto, irAPresupuestos = fuerza >= 2)
    }

    /** Vibra con su patrón (tic, tic, tiiic), tiembla la pantalla en rojo y aparece el aviso arriba. */
    private fun sentidoAracnido(texto: String, irAPresupuestos: Boolean) {
        ultimoSentido = System.currentTimeMillis()
        vibrarSentido()
        val raiz = mas.parent as? FrameLayout ?: return
        raiz.post { if (!isFinishing) SentidoAracnido.lanzar(raiz, raiz.width / 2f, dp(150).toFloat()) }
        val aviso = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = Telarana.enEsquina(this@FinanzasActivity, GradientDrawable(
                GradientDrawable.Orientation.TL_BR, intArrayOf(0xFF3A0E12.toInt(), C_SURFACE)
            ).apply {
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), C_REC)
            }, 56)
            setPadding(dp(16), dp(12), dp(16), dp(14))
            elevation = dp(12).toFloat()
            isClickable = true
            isFocusable = true
            contentDescription = "Sentido arácnido. $texto"
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE
        }
        aviso.addView(label("SENTIDO ARÁCNIDO", 11f, C_REC, medium = true).apply { letterSpacing = 0.18f })
        aviso.addView(label(texto, 15f, C_TEXT).apply { setLineSpacing(0f, 1.2f) }, lp(top = 4))
        if (irAPresupuestos) aviso.addView(label("Toca para ver tus presupuestos", 12f, C_MUTED), lp(top = 6))
        raiz.addView(aviso, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.TOP).apply {
            leftMargin = dp(16)
            rightMargin = dp(16)
            topMargin = dp(16)
        })
        val quitar = Runnable {
            if (aviso.parent == null) return@Runnable
            aviso.animate().alpha(0f).translationY(-dp(24).toFloat()).setDuration(220)
                .withEndAction { (aviso.parent as? FrameLayout)?.removeView(aviso) }.start()
        }
        aviso.setOnClickListener {
            quitar.run()
            if (irAPresupuestos) irA(PRESUPUESTOS)
        }
        if (Animar.activas()) {
            aviso.translationY = -dp(80).toFloat()
            aviso.alpha = 0f
            aviso.animate().translationY(0f).alpha(1f).setStartDelay(150).setDuration(420)
                .setInterpolator(android.view.animation.OvershootInterpolator(1.4f)).start()
        }
        ui.postDelayed(quitar, 6_000)
    }

    @Suppress("DEPRECATION")
    private fun vibrarSentido() {
        val v = if (Build.VERSION.SDK_INT >= 31) getSystemService(android.os.VibratorManager::class.java)?.defaultVibrator
        else getSystemService(Context.VIBRATOR_SERVICE) as? android.os.Vibrator
        if (v == null || !v.hasVibrator()) return
        val tiempos = longArrayOf(0, 45, 70, 45, 70, 200)
        val fuerzas = intArrayOf(0, 140, 0, 140, 0, 255)
        try {
            if (v.hasAmplitudeControl()) v.vibrate(android.os.VibrationEffect.createWaveform(tiempos, fuerzas, -1))
            else v.vibrate(android.os.VibrationEffect.createWaveform(tiempos, -1))
        } catch (_: Exception) {
        }
    }

    // ───────────────────────── Presupuestos, metas y pagos fijos ─────────────────────────

    private fun pintarPresupuestos(d: JSONObject) {
        val lista = d.optJSONArray("presupuestos") ?: JSONArray()
        cuerpo.addView(
            label("Un tope por mes para una categoría. Eco te avisa al llegar al 80 % y si te pasas.", 14f, C_MUTED)
                .apply { setLineSpacing(0f, 1.25f) },
            lp(top = 4)
        )
        for (i in 0 until lista.length()) {
            val p = lista.optJSONObject(i) ?: continue
            val nombre = p.optString("nombre")
            val limite = p.optLong("limite")
            val gastado = p.optLong("gastado")
            val resta = p.optLong("resta")
            val pct = if (limite > 0) (gastado * 100 / limite).toInt() else 0
            val tono = if (resta < 0) C_REC else if (pct >= 80) C_WARN else C_ACCENT_SOFT
            val pie = if (resta < 0) "te pasaste ${dinero(-resta)}" else "quedan ${dinero(resta)}"
            val fila = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = Fin.ripple(this@FinanzasActivity, rounded(C_SURFACE, 16, C_BORDER), 16)
                setPadding(dp(12), dp(12), dp(14), dp(12))
                isClickable = true
                isFocusable = true
                contentDescription = "$nombre: ${dinero(gastado)} de ${dinero(limite)}, $pie. Toca para cambiar el tope."
                setOnClickListener { pedirTope(p.optString("categoria"), nombre, limite) }
            }
            // Al 80 % la telaraña del símbolo se pone roja: el sentido arácnido se activa.
            val colorSimbolo = if (pct >= 80) C_REC else Fin.color(p.optString("color"))
            fila.addView(Fin.circulo(this, p.optString("categoria"), colorSimbolo, 40), LinearLayout.LayoutParams(dp(40), dp(40)))
            val textos = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            textos.addView(filaDoble(nombre, "${dinero(gastado)} / ${dinero(limite)}"))
            textos.addView(progreso(pct, tono), lp(top = 6))
            textos.addView(label(pie, 12f, if (resta < 0) C_REC else if (pct >= 80) C_WARN else C_FAINT), lp(top = 4))
            fila.addView(textos, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) })
            cuerpo.addView(fila, lp(top = 8))
        }
        cuerpo.addView(boton("+ Presupuesto", principal = true) { nuevoPresupuesto() }, lp(top = 16))
    }

    private fun pintarMetas(d: JSONObject) {
        val lista = d.optJSONArray("metas") ?: JSONArray()
        cuerpo.addView(
            label("Dime para qué quieres ahorrar y cuánto. Eco calcula cuánto apartar cada semana.", 14f, C_MUTED)
                .apply { setLineSpacing(0f, 1.25f) },
            lp(top = 4)
        )
        for (i in 0 until lista.length()) {
            val m = lista.optJSONObject(i) ?: continue
            val id = m.optLong("id")
            val nombre = m.optString("nombre")
            val falta = m.optLong("falta")
            val porSemana = if (m.isNull("por_semana")) 0L else m.optLong("por_semana")
            val dias = if (m.isNull("dias")) null else m.optInt("dias")
            val pie = when {
                falta <= 0L -> "¡Meta cumplida!"
                porSemana > 0L -> "aparta ${dinero(porSemana)} por semana" +
                    (if (dias != null) " · " + (if (dias == 0) "es hoy" else if (dias == 1) "falta 1 día" else "faltan $dias días") else "")
                dias != null && dias < 0 -> "la fecha ya pasó · te faltan ${dinero(falta)}"
                else -> "te faltan ${dinero(falta)}"
            }
            val tarjeta = tarjeta()
            tarjeta.isFocusable = true
            tarjeta.contentDescription = "$nombre: ${dinero(m.optLong("ahorrado"))} de ${dinero(m.optLong("objetivo"))}, $pie"
            tarjeta.addView(filaDoble(nombre, "${dinero(m.optLong("ahorrado"))} / ${dinero(m.optLong("objetivo"))}"))
            tarjeta.addView(progreso(m.optInt("pct"), if (falta <= 0L) C_LIVE else C_ACCENT_SOFT), lp(top = 8))
            tarjeta.addView(label(pie, 13f, if (falta <= 0L) C_LIVE else C_FAINT), lp(top = 6))
            if (falta > 0L) tarjeta.addView(boton("Apartar dinero") { apartar(id, nombre, falta, porSemana) }, lp(top = 10))
            cuerpo.addView(tarjeta, lp(top = 8))
        }
        cuerpo.addView(boton("+ Meta", principal = true) { nuevaMeta() }, lp(top = 16))
    }

    private fun pintarFijos(d: JSONObject) {
        val lista = d.optJSONArray("fijos") ?: JSONArray()
        cuerpo.addView(
            label("Internet, colegiatura, suscripciones… Eco te avisa un día antes y los anota con un toque.", 14f, C_MUTED)
                .apply { setLineSpacing(0f, 1.25f) },
            lp(top = 4)
        )
        for (i in 0 until lista.length()) {
            val f = lista.optJSONObject(i) ?: continue
            val id = f.optLong("id")
            val nota = f.optString("nota")
            val esIngreso = f.optString("tipo") == "ingreso"
            val listo = f.optBoolean("listo", false)
            val enDias = f.optInt("en_dias")
            val cuando = when {
                listo -> "anotado este mes"
                enDias > 1 -> "en $enDias días"
                enDias == 1 -> "mañana"
                enDias == 0 -> "es hoy"
                else -> "ya tocaba"
            }
            val tarjeta = tarjeta()
            tarjeta.isFocusable = true
            tarjeta.contentDescription = "$nota, ${dinero(f.optLong("monto"))}, día ${f.optInt("dia")}, $cuando"
            tarjeta.addView(filaDoble(nota, dinero(f.optLong("monto"), signo = esIngreso)))
            tarjeta.addView(
                label("día ${f.optInt("dia")} · ${f.optString("nombre")} · $cuando", 13f, if (listo) C_LIVE else if (enDias <= 0) C_WARN else C_FAINT),
                lp(top = 4)
            )
            if (!listo) {
                tarjeta.addView(boton(if (esIngreso) "Ya me pagaron" else "Ya lo pagué") {
                    cambiar("fijo", JSONObject().put("id", id).put("registrar", true).put("origen", "app"), "Anotado en tus finanzas")
                }, lp(top = 10))
            }
            cuerpo.addView(tarjeta, lp(top = 8))
        }
        cuerpo.addView(boton("+ Pago fijo", principal = true) { nuevoFijo() }, lp(top = 16))
    }

    // ───────────────────────── Movimientos ─────────────────────────

    private fun pintarMovimientos(d: JSONObject) {
        val todos = d.optJSONArray("movimientos") ?: JSONArray()
        val hoy = d.optString("hoy")
        // En la pestaña Gastos se ven los gastos y lo apartado; en Ingresos, los ingresos.
        val lista = ArrayList<JSONObject>()
        for (i in 0 until todos.length()) {
            val m = todos.optJSONObject(i) ?: continue
            val esIngreso = m.optString("tipo") == "ingreso"
            if (esIngreso == (pestana == "ingreso")) lista.add(m)
        }
        if (lista.isEmpty()) {
            cuerpo.addView(
                avisoCard("Nada anotado ${DE[periodo]}. Toca «+», o escríbele a Eco por Telegram: «gasté 3.50 en almuerzo»."),
                lp(top = 8)
            )
            return
        }
        val limite = if (verTodos) lista.size else minOf(lista.size, MOVS_CORTOS)
        for (i in 0 until limite) cuerpo.addView(filaMovimiento(lista[i], hoy), lp(top = 8))
        if (limite < lista.size) {
            cuerpo.addView(boton("Ver los ${lista.size} movimientos") {
                verTodos = true
                pintar()
            }, lp(top = 12))
        }
    }

    /** Un movimiento: tocarlo ofrece editarlo (si te equivocaste al anotarlo) o borrarlo. */
    private fun filaMovimiento(m: JSONObject, hoy: String): View {
        val id = m.optLong("id")
        val uid = m.optString("uid")
        val tipoMov = m.optString("tipo")
        val pendiente = m.optBoolean("pendiente", false)   // anotado aquí y todavía sin subir a la laptop
        val sinSubir = m.optBoolean("sin_subir", pendiente) // …o corregido aquí y la corrección aún no sube
        val editable = tipoMov == "gasto" || tipoMov == "ingreso"   // lo apartado para una meta solo se borra
        val nombre = m.optString("nombre")
        val nota = m.optString("nota")
        val monto = m.optLong("monto")
        val de = when (m.optString("origen")) {
            "telegram" -> "por Telegram"
            "voz" -> "por voz"
            "fijo" -> "pago fijo"
            else -> ""
        }
        val detalle = listOf(Fin.fechaCorta(m.optString("fecha"), hoy), nota, de, if (sinSubir) "sin subir" else "")
            .filter { it.isNotEmpty() }.joinToString(" · ")
        val texto = when (tipoMov) {
            "ingreso", "ajuste" -> dinero(monto, signo = true)
            "gasto" -> dinero(-monto)
            else -> dinero(monto)
        }
        val fila = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Fin.ripple(this@FinanzasActivity, rounded(C_SURFACE, 16, C_BORDER), 16)
            setPadding(dp(12), dp(10), dp(14), dp(10))
            minimumHeight = dp(60)
            isClickable = true
            isFocusable = true
            contentDescription = "$nombre, $texto, $detalle. " + if (editable) "Toca para editar o borrar." else "Toca para borrar."
        }
        fila.addView(Fin.circulo(this, m.optString("categoria"), Fin.color(m.optString("color")), 40), LinearLayout.LayoutParams(dp(40), dp(40)))
        val textos = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        textos.addView(label(nombre, 15f, C_TEXT, medium = true).apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        })
        textos.addView(label(detalle, 13f, C_FAINT).apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }, lp(top = 1))
        fila.addView(textos, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(12) })
        fila.addView(
            label(texto, 15f, if (tipoMov == "ingreso") C_LIVE else if (tipoMov == "ahorro") C_ACCENT_SOFT else C_TEXT, medium = true),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(8) }
        )
        fila.setOnClickListener {
            val borrar = {
                FinLocal.borrar(this, local, id, uid, pendiente)
                avisar("Movimiento borrado")
                refrescar()
                sincronizar()
            }
            val dialogo = AlertDialog.Builder(this)
                .setTitle("$nombre · $texto")
                .setMessage(
                    (if (detalle.isNotEmpty()) "$detalle\n\n" else "") +
                        when {
                            editable -> "¿Te equivocaste? Edítalo: cambia el monto, la categoría, la fecha o la cuenta."
                            tipoMov == "ajuste" -> "Un ajuste de saldo no es gasto ni ingreso: solo hace que el saldo cuadre con lo que tienes. Si lo borras, el saldo vuelve a como estaba."
                            else -> "Lo apartado para una meta no se edita: bórralo y apártalo otra vez."
                        }
                )
                .setNegativeButton("Cancelar", null)
            if (editable) {
                dialogo.setPositiveButton("Editar") { _, _ ->
                    startActivity(FinanzasAnadirActivity.intentEditar(this, m))
                }
                dialogo.setNeutralButton("Borrar") { _, _ -> borrar() }
            } else {
                dialogo.setPositiveButton("Borrar") { _, _ -> borrar() }
            }
            dialogo.show()
        }
        return fila
    }

    // ───────────────────────── Cuentas ─────────────────────────

    private fun pintarCuentas() {
        cuerpo.addView(
            label("Una cuenta solo separa lo que anotas (lo tuyo y lo de tu negocio). No se conecta a ningún banco.", 14f, C_MUTED)
                .apply { setLineSpacing(0f, 1.25f) },
            lp(top = 4)
        )
        for (i in 0 until cuentas.length()) {
            val c = cuentas.optJSONObject(i) ?: continue
            val id = c.optLong("id")
            val nombre = c.optString("nombre")
            val esEmpresa = c.optString("tipo") == "empresa"
            val actual = id == cuenta
            val fila = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = Fin.ripple(this@FinanzasActivity, rounded(C_SURFACE, 16, if (actual) C_ACCENT else C_BORDER), 16)
                setPadding(dp(16), dp(12), dp(8), dp(12))
                minimumHeight = dp(64)
                isClickable = true
                isFocusable = true
                contentDescription = "Cuenta $nombre" + (if (actual) ", la estás viendo" else ". Toca para verla.")
                setOnClickListener {
                    if (actual) irA(INICIO) else {
                        seccion = INICIO
                        cambiarCuenta(id)
                    }
                }
            }
            val textos = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            textos.addView(label(nombre, 16f, C_TEXT, medium = true).apply {
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            textos.addView(
                label((if (esEmpresa) "Empresa o negocio" else "Personal") + if (actual) " · la estás viendo" else "", 13f, if (actual) C_ACCENT_SOFT else C_FAINT),
                lp(top = 1)
            )
            fila.addView(textos, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            fila.addView(label("Ajustar", 14f, C_ACCENT_SOFT, medium = true).apply {
                gravity = Gravity.CENTER
                minimumHeight = dp(48)
                setPadding(dp(12), 0, dp(4), 0)
                isClickable = true
                isFocusable = true
                contentDescription = "Ajustar el saldo de la cuenta $nombre"
                setOnClickListener { ajustarSaldo(id, nombre) }
            })
            fila.addView(label("Editar", 14f, C_ACCENT_SOFT, medium = true).apply {
                gravity = Gravity.CENTER
                minimumHeight = dp(48)
                setPadding(dp(12), 0, dp(12), 0)
                isClickable = true
                isFocusable = true
                contentDescription = "Cambiar el nombre de la cuenta $nombre"
                setOnClickListener { editarCuenta(id, nombre) }
            })
            cuerpo.addView(fila, lp(top = 8))
        }
        cuerpo.addView(boton("+ Cuenta", principal = true) { editarCuenta(0L, "") }, lp(top = 16))
    }

    /** Crear una cuenta (id 0) o cambiarle el nombre a una que ya existe. */
    private fun editarCuenta(id: Long, nombreActual: String) {
        val nombre = campoDialogo("Nombre, ej. Black Hole Code", nombreActual, dinero = false)
        fun guardar(tipoCuenta: String) {
            val n = nombre.text.toString().trim()
            if (n.isEmpty()) {
                avisar("Ponle un nombre a la cuenta.")
                return
            }
            if (prefs.server.isBlank()) {
                avisar("Las cuentas se crean con tu laptop conectada (en Eco, «Tu laptop»).")
                return
            }
            val d = JSONObject().put("nombre", n).put("tipo", tipoCuenta)
            if (id > 0L) d.put("id", id)
            io.execute {
                val r = Net.finanzasCambio(prefs.server, prefs.token, "cuenta", d)
                ui.post {
                    if (isFinishing) return@post
                    val nueva = r?.json?.optLong("cuenta", 0L) ?: 0L
                    if (r?.codigo == 200 && nueva > 0L) {
                        avisar(if (id > 0L) "Cuenta guardada" else "Cuenta creada")
                        if (id == 0L) {
                            cuentaQuerida = nueva
                            seccion = INICIO
                        }
                        sincronizar()
                    } else {
                        avisar(if (r == null) "Las cuentas se cambian con tu laptop al alcance, y ahora no la encuentro." else "No se pudo guardar la cuenta.")
                    }
                }
            }
        }
        AlertDialog.Builder(this)
            .setTitle(if (id > 0L) "Editar cuenta" else "Nueva cuenta")
            .setMessage("¿De qué es esta cuenta?")
            .setView(cajaDialogo(nombre))
            .setPositiveButton("Personal") { _, _ -> guardar("personal") }
            .setNeutralButton("Empresa") { _, _ -> guardar("empresa") }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    // ───────────────────────── Cambios: presupuestos, metas y pagos fijos ─────────────────────────

    /**
     * Presupuestos, metas nuevas y pagos fijos se guardan directo en la laptop (necesitan que esté al alcance);
     * si se guardó, se baja la copia nueva. Anotar gastos, ingresos y ahorros NO pasa por aquí: eso va por [FinLocal].
     */
    private fun cambiar(accion: String, d: JSONObject, exito: String) {
        if (prefs.server.isBlank()) {
            avisar("Esto se guarda en tu laptop: conéctala primero (en Eco, «Tu laptop»).")
            return
        }
        io.execute {
            val r = Net.finanzasCambio(prefs.server, prefs.token, accion, d)
            ui.post {
                if (isFinishing) return@post
                when {
                    r == null -> Toast.makeText(
                        this, "Esto se guarda en tu laptop y ahora no la encuentro. Tus gastos e ingresos sí puedes anotarlos sin ella.",
                        Toast.LENGTH_LONG
                    ).show()
                    r.codigo == 200 -> {
                        val aviso = r.json?.optJSONArray("avisos")?.optString(0) ?: ""
                        Toast.makeText(this, if (aviso.isBlank()) exito else aviso, Toast.LENGTH_LONG).show()
                        sincronizar()
                    }
                    else -> avisar("No se pudo guardar. Revisa los datos e inténtalo otra vez.")
                }
            }
        }
    }

    private fun nuevoPresupuesto() {
        val lista = categorias?.optJSONArray("gasto") ?: return
        val claves = ArrayList<String>()
        val nombres = ArrayList<String>()
        for (i in 0 until lista.length()) {
            val c = lista.optJSONObject(i) ?: continue
            claves.add(c.optString("clave"))
            nombres.add(c.optString("nombre"))
        }
        AlertDialog.Builder(this)
            .setTitle("¿De qué categoría?")
            .setItems(nombres.toTypedArray()) { _, i ->
                pedirTope(claves[i], lista.optJSONObject(i)?.optString("nombre") ?: "", 0L)
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun pedirTope(clave: String, nombre: String, actual: Long) {
        val monto = campoDialogo("Tope por mes, ej. 60", if (actual > 0) Fin.plano(actual) else "", dinero = true)
        val b = AlertDialog.Builder(this)
            .setTitle("Tope de $nombre")
            .setMessage("Lo más que quieres gastar por mes. Eco te avisa al llegar al 80 % y si te pasas.")
            .setView(cajaDialogo(monto))
            .setPositiveButton("Guardar") { _, _ ->
                val texto = monto.text.toString().trim().replace(',', '.')
                val v = texto.toDoubleOrNull()
                if (v == null || v <= 0.0) avisar("Escribe un tope mayor que cero.")
                else cambiar("presupuesto", JSONObject().put("cuenta", cuenta).put("categoria", clave).put("monto", texto), "Presupuesto guardado")
            }
            .setNegativeButton("Cancelar", null)
        if (actual > 0) {
            b.setNeutralButton("Quitar tope") { _, _ ->
                cambiar("presupuesto", JSONObject().put("cuenta", cuenta).put("categoria", clave).put("monto", ""), "Tope quitado")
            }
        }
        b.show()
    }

    private fun nuevaMeta() {
        val nombre = campoDialogo("¿Para qué ahorras? ej. Laptop nueva", "", dinero = false)
        val objetivo = campoDialogo("¿Cuánto quieres juntar? ej. 800", "", dinero = true)
        var limite: String? = null
        val chipLimite = label("+ Fecha límite (opcional)", 14f, C_ACCENT_SOFT, medium = true).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(44)
            isClickable = true
            isFocusable = true
        }
        chipLimite.setOnClickListener {
            if (limite != null) {
                limite = null
                chipLimite.text = "+ Fecha límite (opcional)"
            } else {
                val c = Calendar.getInstance()
                DatePickerDialog(this, { _, a, m, d ->
                    val elegida = String.format(Locale.US, "%04d-%02d-%02d", a, m + 1, d)
                    limite = elegida
                    chipLimite.text = "Para el ${elegida.substring(8, 10)}/${elegida.substring(5, 7)}/${elegida.substring(0, 4)}  ✕"
                }, c.get(Calendar.YEAR), c.get(Calendar.MONTH), c.get(Calendar.DAY_OF_MONTH)).show()
            }
        }
        AlertDialog.Builder(this)
            .setTitle("Nueva meta de ahorro")
            .setMessage("Con fecha, Eco calcula cuánto apartar cada semana.")
            .setView(cajaDialogo(nombre, objetivo, chipLimite))
            .setPositiveButton("Guardar") { _, _ ->
                val n = nombre.text.toString().trim()
                val texto = objetivo.text.toString().trim().replace(',', '.')
                val v = texto.toDoubleOrNull()
                if (n.isEmpty() || v == null || v <= 0.0) {
                    avisar("Ponle nombre y cuánto quieres juntar.")
                } else {
                    val d = JSONObject().put("cuenta", cuenta).put("nombre", n).put("objetivo", texto)
                    val f = limite
                    if (f != null) d.put("fecha", f)
                    cambiar("meta", d, "Meta guardada")
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun apartar(id: Long, nombre: String, falta: Long, porSemana: Long) {
        val sugerido = if (porSemana > 0L) minOf(porSemana, falta) else 0L
        val monto = campoDialogo("¿Cuánto apartas? ej. 10", if (sugerido > 0L) Fin.plano(sugerido) else "", dinero = true)
        AlertDialog.Builder(this)
            .setTitle("Apartar para «$nombre»")
            .setMessage("Se descuenta de «Te queda» y se suma a la meta. Te faltan ${dinero(falta)}.")
            .setView(cajaDialogo(monto))
            .setPositiveButton("Apartar") { _, _ ->
                val v = monto.text.toString().trim().replace(',', '.').toDoubleOrNull()
                val centavos = if (v == null) 0L else Math.round(v * 100.0)
                if (!FinLocal.montoValido(centavos)) {
                    avisar("Escribe cuánto vas a apartar.")
                } else {
                    FinLocal.apartar(local, id, nombre, cuenta, centavos)   // queda guardado aquí; sube solo
                    avisar("Ahorro anotado")
                    refrescar()
                    sincronizar()
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun nuevoFijo() {
        val nombre = campoDialogo("¿Qué es? ej. Internet", "", dinero = false)
        val monto = campoDialogo("¿Cuánto? ej. 25", "", dinero = true)
        val dia = campoDialogo("Día del mes (1 a 31)", "", dinero = false).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
        }
        AlertDialog.Builder(this)
            .setTitle("Nuevo pago de cada mes")
            .setMessage("Eco te avisa por Telegram un día antes y el mismo día.")
            .setView(cajaDialogo(nombre, monto, dia))
            .setPositiveButton("Guardar") { _, _ ->
                val n = nombre.text.toString().trim()
                val texto = monto.text.toString().trim().replace(',', '.')
                val v = texto.toDoubleOrNull()
                val elDia = dia.text.toString().trim().toIntOrNull()
                if (n.isEmpty() || v == null || v <= 0.0 || elDia == null || elDia < 1 || elDia > 31) {
                    avisar("Ponle nombre, monto y el día del mes (1 a 31).")
                } else {
                    cambiar(
                        "fijo",
                        JSONObject().put("cuenta", cuenta).put("nota", n).put("monto", texto).put("dia", elDia).put("tipo", "gasto"),
                        "Pago fijo guardado"
                    )
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    // ───────────────────────── Piezas ─────────────────────────

    private fun dinero(c: Long, signo: Boolean = false): String = Fin.dinero(c, moneda, signo)

    private fun sobre(texto: String) = label(texto, 11f, C_MUTED, medium = true).apply {
        letterSpacing = 0.12f
        marcarTitulo(this)
    }

    private fun filaDoble(izquierda: String, derecha: String): View = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        addView(label(izquierda, 15f, C_TEXT, medium = true).apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        addView(label(derecha, 13f, C_MUTED), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(8) })
    }

    private fun progreso(pct: Int, tono: Int): View {
        val p = pct.coerceIn(0, 100)
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = rounded(Fin.C_TRACK, 3)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
            if (p > 0) addView(View(this@FinanzasActivity).apply {
                background = rounded(tono, 3)
                Animar.llenar(this, 350)
            }, LinearLayout.LayoutParams(0, dp(6), p.toFloat()))
            addView(View(this@FinanzasActivity), LinearLayout.LayoutParams(0, dp(6), (100 - p).toFloat().coerceAtLeast(0.01f)))
        }
    }

    private fun campoDialogo(pista: String, valor: String, dinero: Boolean) = EditText(this).apply {
        hint = pista
        setHintTextColor(C_FAINT)
        setTextColor(C_TEXT)
        textSize = 16f
        setSingleLine(true)
        inputType = if (dinero) InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        background = rounded(C_SURFACE_2, 14, C_BORDER)
        minimumHeight = dp(48)
        setPadding(dp(14), dp(10), dp(14), dp(10))
        setText(valor)
    }

    private fun cajaDialogo(vararg vistas: View): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(24), dp(8), dp(24), 0)
        for (v in vistas) addView(v, lp(top = 8))
    }

    private fun avisar(texto: String) = Toast.makeText(this, texto, Toast.LENGTH_SHORT).show()

    private fun marcarTitulo(v: TextView) {
        if (Build.VERSION.SDK_INT >= 28) v.isAccessibilityHeading = true
    }

    private fun avisoCard(texto: String): View = tarjeta().apply {
        addView(label(texto, 15f, C_TEXT).apply { setLineSpacing(0f, 1.25f) })
    }

    private fun tarjeta() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = Telarana.enEsquina(this@FinanzasActivity, rounded(C_SURFACE, 20, C_BORDER))
        setPadding(dp(16), dp(12), dp(16), dp(16))
    }

    private fun dp(v: Int): Int = Fin.dp(this, v)

    private fun lp(top: Int = 0): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(top) }

    private fun label(text: String, size: Float, color: Int, medium: Boolean = false) = Fin.label(this, text, size, color, medium)

    private fun rounded(fill: Int, radius: Int, stroke: Int? = null): Drawable = Fin.rounded(this, fill, radius, stroke)

    private fun boton(texto: String, principal: Boolean = false, onClick: () -> Unit) = Button(this).apply {
        this.text = texto
        isAllCaps = false
        textSize = 15f
        typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
        minHeight = dp(48)
        minimumHeight = dp(48)
        stateListAnimator = null
        setPadding(dp(16), dp(12), dp(16), dp(12))
        background = Fin.ripple(this@FinanzasActivity, if (principal) rounded(0xFFECECEE.toInt(), 14) else rounded(C_SURFACE_2, 14, C_BORDER), 14)
        setTextColor(if (principal) 0xFF0A0A0B.toInt() else C_TEXT)
        setOnClickListener { onClick() }
        Animar.presionable(this)
    }
}
