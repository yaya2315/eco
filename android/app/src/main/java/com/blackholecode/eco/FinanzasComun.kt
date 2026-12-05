package com.blackholecode.eco

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.TextView
import java.util.Calendar
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Lo que comparten las pantallas de Finanzas (y el selector «Eco | Finanzas» de la pantalla principal):
 * colores, el símbolo de cada categoría, cómo se escribe el dinero y los dos gráficos, que se dibujan a mano
 * (sin librerías). Los datos (la copia guardada en el teléfono y lo que espera para subir) están en [FinLocal].
 */
internal object Fin {
    const val C_BG = 0xFF070708.toInt()
    const val C_SURFACE = 0xFF0E0E10.toInt()
    const val C_SURFACE_2 = 0xFF151518.toInt()
    const val C_BORDER = 0xFF212126.toInt()
    const val C_TRACK = 0xFF232328.toInt()
    const val C_TEXT = 0xFFEDEDEF.toInt()
    const val C_MUTED = 0xFFA1A1A8.toInt()
    const val C_FAINT = 0xFF8A8A93.toInt()
    const val C_ACCENT = 0xFFE2343B.toInt()
    const val C_ACCENT_SOFT = 0xFFF2797D.toInt()
    const val C_WARN = 0xFFFFB547.toInt()
    const val C_REC = 0xFFFF5A5F.toInt()
    const val C_LIVE = 0xFF3DDC97.toInt()
    const val C_BARRA = 0xFF26262B.toInt()
    const val C_OTRAS = 0xFF5A5A62.toInt()
    const val BLANCO = 0xFFFFFFFF.toInt()

    /** Preferencias de Finanzas: la cuenta y el periodo que estabas viendo, y la cola de lo que falta subir. */
    const val LOCAL = "eco_finanzas"

    val MESES = arrayOf("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

    /** Centavos → "$1,486.00" (con signo: "+$450.00" o "−$38.40"). */
    fun dinero(c: Long, moneda: String, signo: Boolean = false): String {
        val n = String.format(Locale.US, "%,.2f", abs(c) / 100.0)
        return (if (c < 0) "−" else if (signo && c > 0) "+" else "") + moneda + n
    }

    /** Para encima de la línea: 30800 → "308", 131538 → "1.3k". */
    fun dineroCorto(c: Long): String {
        val n = c / 100.0
        return when {
            n >= 10000 -> "${(n / 1000).roundToInt()}k"
            n >= 1000 -> String.format(Locale.US, "%.1fk", n / 1000).replace(".0k", "k")
            n >= 100 || c % 100 == 0L -> n.roundToInt().toString()
            else -> String.format(Locale.US, "%.2f", n)
        }
    }

    /** Centavos como se escriben en un campo: 2500 → "25.00". */
    fun plano(c: Long): String = String.format(Locale.US, "%.2f", c / 100.0)

    /** El color de una categoría, apagado un 35 % hacia el gris (igual que en el panel) para que conviva con los negros. */
    fun color(hex: String): Int = tono(try { Color.parseColor(hex) } catch (_: Exception) { C_FAINT })

    fun tono(c: Int): Int = mezclar(c, 110, 110, 118, 0.35f)

    /** El mismo color, más claro (para el símbolo dentro de su círculo). */
    fun aclarar(c: Int, f: Float): Int = mezclar(c, 255, 255, 255, f)

    private fun mezclar(c: Int, r: Int, g: Int, b: Int, f: Float): Int = Color.argb(
        Color.alpha(c),
        (Color.red(c) * (1 - f) + r * f).roundToInt(),
        (Color.green(c) * (1 - f) + g * f).roundToInt(),
        (Color.blue(c) * (1 - f) + b * f).roundToInt(),
    )

    /** La fecha de hoy menos esos días, como "2026-11-13". */
    fun isoHace(dias: Int): String {
        val c = Calendar.getInstance()
        c.add(Calendar.DAY_OF_YEAR, -dias)
        return String.format(Locale.US, "%04d-%02d-%02d", c.get(Calendar.YEAR), c.get(Calendar.MONTH) + 1, c.get(Calendar.DAY_OF_MONTH))
    }

    /** "2026-11-13" → "13 nov" (o "hoy"; con el año si no es el de hoy). */
    fun fechaCorta(iso: String, hoy: String): String {
        if (iso.length < 10) return ""
        if (iso == hoy) return "hoy"
        val mes = iso.substring(5, 7).toIntOrNull() ?: return iso
        val dia = iso.substring(8, 10).toIntOrNull() ?: return iso
        val base = "$dia ${MESES[(mes - 1).coerceIn(0, 11)]}"
        return if (hoy.length >= 4 && iso.substring(0, 4) != hoy.substring(0, 4)) "$base ${iso.substring(0, 4)}" else base
    }

    // ── Piezas de interfaz que usan varias pantallas ──

    fun dp(c: Context, v: Int): Int = (v * c.resources.displayMetrics.density).roundToInt()

    fun rounded(c: Context, fill: Int, radius: Int, stroke: Int? = null): GradientDrawable = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(c, radius).toFloat()
        if (stroke != null) setStroke(dp(c, 1), stroke)
    }

    fun ripple(c: Context, content: Drawable, radius: Int): RippleDrawable =
        RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), content, rounded(c, BLANCO, radius))

    fun label(c: Context, text: String, size: Float, color: Int, medium: Boolean = false) = TextView(c).apply {
        this.text = text
        textSize = size
        setTextColor(color)
        if (medium) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    /** El círculo de una categoría con su símbolo (dibujado por Eco; el nombre siempre va escrito al lado). */
    fun circulo(c: Context, clave: String, color: Int, lado: Int): View = View(c).apply {
        background = SimboloDrawable(clave, color)
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    /**
     * El selector de arriba, igual que en el panel de la laptop: «Eco | Finanzas».
     * [enFinanzas] dice cuál está elegido; al tocar el otro se llama a [alCambiar].
     */
    fun selector(c: Context, enFinanzas: Boolean, alCambiar: () -> Unit): View {
        val caja = LinearLayout(c).apply {
            orientation = LinearLayout.HORIZONTAL
            background = rounded(c, C_SURFACE, 24, C_BORDER)
            setPadding(dp(c, 4), dp(c, 4), dp(c, 4), dp(c, 4))
        }
        for ((nombre, esFinanzas) in listOf("Eco" to false, "Finanzas" to true)) {
            val activo = esFinanzas == enFinanzas
            val v = label(c, nombre, 15f, if (activo) C_TEXT else C_MUTED, medium = true).apply {
                gravity = Gravity.CENTER
                minimumHeight = dp(c, 44)
                setPadding(dp(c, 24), 0, dp(c, 24), 0)
                background = ripple(c, rounded(c, if (activo) C_SURFACE_2 else C_SURFACE, 20, if (activo) C_BORDER else null), 20)
                isClickable = true
                isFocusable = true
                contentDescription = if (activo) "$nombre, seleccionado" else "Ir a $nombre"
                if (!activo) setOnClickListener { alCambiar() }
            }
            caja.addView(v, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        return caja
    }
}

