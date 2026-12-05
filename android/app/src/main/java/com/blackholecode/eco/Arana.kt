package com.blackholecode.eco

import android.animation.Animator
import android.animation.AnimatorListenerAdapter
import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.drawable.Drawable
import android.graphics.drawable.LayerDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Lo «arácnido» de Eco, todo dibujado a mano (sin imágenes ni librerías):
 * los símbolos de las categorías, las telarañas, la araña que cuelga de su hilo
 * y la telaraña que se dispara al tocar los botones rojos.
 */

/** Lee los trazos de los símbolos: un pedacito de SVG (M, L, H, V, Q, C, Z) o «O cx cy r» para un círculo. */
internal object Trazo {
    private val cache = HashMap<String, Path>()
    private val piezas = Regex("[MLHVQCZ]|-?\\d*\\.?\\d+")

    fun path(d: String): Path = cache.getOrPut(d) { leer(d) }

    private fun leer(d: String): Path {
        val p = Path()
        if (d.startsWith("O")) {
            val n = d.substring(1).trim().split(Regex("\\s+")).map { it.toFloat() }
            if (n.size >= 3) p.addCircle(n[0], n[1], n[2], Path.Direction.CW)
            return p
        }
        val t = piezas.findAll(d).map { it.value }.toList()
        var i = 0
        var cmd = 'M'
        var x = 0f
        var y = 0f
        var inicioX = 0f
        var inicioY = 0f
        fun num(): Float = if (i < t.size) t[i++].toFloat() else 0f
        while (i < t.size) {
            val pieza = t[i]
            if (pieza[0].isLetter()) {
                cmd = pieza[0]
                i++
                if (cmd == 'Z') {
                    p.close()
                    x = inicioX
                    y = inicioY
                    continue
                }
            }
            when (cmd) {
                'M' -> {
                    x = num(); y = num()
                    p.moveTo(x, y)
                    inicioX = x; inicioY = y
                    cmd = 'L'
                }
                'L' -> { x = num(); y = num(); p.lineTo(x, y) }
                'H' -> { x = num(); p.lineTo(x, y) }
                'V' -> { y = num(); p.lineTo(x, y) }
                'Q' -> {
                    val x1 = num(); val y1 = num()
                    x = num(); y = num()
                    p.quadTo(x1, y1, x, y)
                }
                'C' -> {
                    val x1 = num(); val y1 = num(); val x2 = num(); val y2 = num()
                    x = num(); y = num()
                    p.cubicTo(x1, y1, x2, y2, x, y)
                }
                else -> i++
            }
        }
        return p
    }
}

/** Los símbolos de cada categoría, dibujados por Eco en una cuadrícula de 24 × 24. */
internal object Simbolos {
    private val TRAZOS: Map<String, List<String>> = mapOf(
        "comida" to listOf("M2.8 4 L5.2 4 L7.6 14.2 L17.8 14.2 L20 7 L6.3 7", "M9.6 10.6 L16.6 10.6", "O9 18.4 1.5", "O16.4 18.4 1.5"),
        "restaurantes" to listOf("M6.5 3 L6.5 8.5 Q6.5 11 9 11 Q11.5 11 11.5 8.5 L11.5 3", "M9 3 L9 21", "M17.5 21 L17.5 3 Q14.2 5.8 14.2 10.4 Q14.2 13.4 17.5 13.4"),
        "transporte" to listOf("M5 5.5 Q5 3 7.5 3 L16.5 3 Q19 3 19 5.5 L19 16.5 L5 16.5 Z", "M5 10.5 L19 10.5", "M8 3 L8 10.5", "M7.5 16.5 L7.5 20", "M16.5 16.5 L16.5 20", "O8.4 13.6 0.8", "O15.6 13.6 0.8"),
        "educacion" to listOf("M2.5 9.2 L12 4.6 L21.5 9.2 L12 13.8 Z", "M6.4 11.2 L6.4 15.6 Q12 19.6 17.6 15.6 L17.6 11.2", "M21.5 9.2 L21.5 14.6"),
        "salud" to listOf("M12 20.2 Q3 14.4 3 8.8 Q3 4.8 6.8 4.8 Q9.8 4.8 12 7.8 Q14.2 4.8 17.2 4.8 Q21 4.8 21 8.8 Q21 14.4 12 20.2 Z", "M6.4 12 L9.2 12 L10.6 9.4 L13.2 15 L14.6 12 L17.6 12"),
        "trabajo" to listOf("M3.5 8 L20.5 8 L20.5 19.5 L3.5 19.5 Z", "M9 8 L9 5.6 Q9 4.5 10.1 4.5 L13.9 4.5 Q15 4.5 15 5.6 L15 8", "M3.5 13.2 L20.5 13.2", "M10.8 11.8 L13.2 11.8 L13.2 14.6 L10.8 14.6 Z"),
        "tecnologia" to listOf("M5 5 L19 5 L19 15.2 L5 15.2 Z", "M2.5 19 L21.5 19", "M5 15.2 L3 19", "M19 15.2 L21 19", "M10.2 8 L8.2 10.1 L10.2 12.2", "M13.8 8 L15.8 10.1 L13.8 12.2"),
        "suscripciones" to listOf("M2.8 4.8 L21.2 4.8 L21.2 16.2 L2.8 16.2 Z", "M10 7.8 L10 13.2 L14.6 10.5 Z", "M8 20 L16 20", "M12 16.2 L12 20"),
        "hogar" to listOf("M3 11.4 L12 4 L21 11.4", "M5.8 9.2 L5.8 20 L18.2 20 L18.2 9.2", "M10 20 L10 14.4 L14 14.4 L14 20"),
        "ropa" to listOf("M8.6 4 L4 6.6 L2.6 10.6 L6 11.6 L6 20 L18 20 L18 11.6 L21.4 10.6 L20 6.6 L15.4 4 Q12 7 8.6 4 Z", "M6 11.6 L6 8.6", "M18 11.6 L18 8.6"),
        "ocio" to listOf("M7.2 7.8 L16.8 7.8 Q21.6 7.8 21.6 13.6 Q21.6 18.2 18.6 18.2 Q16.6 18.2 15 15.6 L9 15.6 Q7.4 18.2 5.4 18.2 Q2.4 18.2 2.4 13.6 Q2.4 7.8 7.2 7.8 Z", "M7.4 10.6 L7.4 14.2", "M5.6 12.4 L9.2 12.4", "O15.4 11.4 0.8", "O17.6 13.4 0.8"),
        "regalos" to listOf("M3.8 8.6 L20.2 8.6 L20.2 12 L3.8 12 Z", "M5.4 12 L5.4 20.2 L18.6 20.2 L18.6 12", "M12 8.6 L12 20.2", "M12 8.6 Q8.2 8.8 7.4 6.8 Q6.8 4.6 8.8 4.4 Q11 4.4 12 8.6 Q13 4.4 15.2 4.4 Q17.2 4.6 16.6 6.8 Q15.8 8.8 12 8.6"),
        "recargas" to listOf("M8.6 2.6 L15.4 2.6 Q17 2.6 17 4.2 L17 19.8 Q17 21.4 15.4 21.4 L8.6 21.4 Q7 21.4 7 19.8 L7 4.2 Q7 2.6 8.6 2.6 Z", "M10.6 18.6 L13.4 18.6", "M12.9 6.4 L10.2 11.1 L12.7 11.1 L11.3 15.4 L14.2 10.3 L11.6 10.3 Z"),
        "deudas" to listOf("M2.5 5.8 L21.5 5.8 L21.5 18.2 L2.5 18.2 Z", "M2.5 9.8 L21.5 9.8", "M5.4 14.6 L9.6 14.6", "M15 14.6 L18.6 14.6"),
        "publicidad" to listOf("M3.4 9.6 L3.4 14.4 L7 14.4 L16 19 L16 5 L7 9.6 Z", "M7 14.4 L8.6 19.8 L11.2 19.8 L10.2 15.8", "M19 9.2 Q20.8 12 19 14.8"),
        "impuestos" to listOf("M5.8 3 L14.4 3 L18.4 7 L18.4 21 L5.8 21 Z", "M14.4 3 L14.4 7 L18.4 7", "M9 17.4 L15.2 10.6", "O9.6 11.4 1.1", "O14.6 16.6 1.1"),
        "otros" to listOf("M12.00 12.00 L12.00 3.00", "M12.00 12.00 L18.36 5.64", "M12.00 12.00 L21.00 12.00", "M12.00 12.00 L18.36 18.36", "M12.00 12.00 L12.00 21.00", "M12.00 12.00 L5.64 18.36", "M12.00 12.00 L3.00 12.00", "M12.00 12.00 L5.64 5.64", "M12.00 8.40 Q13.10 9.34 14.55 9.45 Q14.66 10.90 15.60 12.00 Q14.66 13.10 14.55 14.55 Q13.10 14.66 12.00 15.60 Q10.90 14.66 9.45 14.55 Q9.34 13.10 8.40 12.00 Q9.34 10.90 9.45 9.45 Q10.90 9.34 12.00 8.40", "M12.00 5.40 Q14.02 7.12 16.67 7.33 Q16.88 9.98 18.60 12.00 Q16.88 14.02 16.67 16.67 Q14.02 16.88 12.00 18.60 Q9.98 16.88 7.33 16.67 Q7.12 14.02 5.40 12.00 Q7.12 9.98 7.33 7.33 Q9.98 7.12 12.00 5.40"),
        "ahorro" to listOf("M4 4 L20 4 L20 18.6 L4 18.6 Z", "O12 11.3 3.6", "M12 7.7 L12 9.2", "M12 13.4 L12 14.9", "M8.4 11.3 L9.9 11.3", "M14.1 11.3 L15.6 11.3", "M6.6 18.6 L6.6 21", "M17.4 18.6 L17.4 21"),
        "clientes" to listOf("O9 7.8 3", "M3.4 20 Q3.4 13.8 9 13.8 Q14.6 13.8 14.6 20", "M15.4 4.9 Q18.4 5.3 18.4 7.9 Q18.4 10.6 15.5 10.9", "M17 13.9 Q20.6 14.8 20.6 20"),
        "sueldo" to listOf("M2.5 6.4 L21.5 6.4 L21.5 17.6 L2.5 17.6 Z", "O12 12 2.9", "O6 12 0.7", "O18 12 0.7"),
        "mesada" to listOf("O15.6 6.6 3", "M2.6 13.4 L6.4 13.4 Q8 12 10.4 12 L13.8 12 Q15.4 12 15.4 13.4 Q15.4 14.8 13.8 14.8 L10.4 14.8", "M6.4 19.6 L13.4 19.6 Q15.4 19.6 17.4 17.9 L20.9 14.7 Q20.5 13.1 18.9 13.7 L15.2 15.6", "M2.6 13.4 L2.6 19.6 L6.4 19.6 L6.4 13.4"),
        "ventas" to listOf("M5 8 L19 8 L18 21 L6 21 Z", "M9 10.6 L9 6.6 Q9 3.6 12 3.6 Q15 3.6 15 6.6 L15 10.6"),
        "reembolso" to listOf("M19 12 Q19 5 12 5 Q7.6 5 5.6 8.6", "M5 5.2 L5.6 8.6 L9 8", "M5 12 Q5 19 12 19 Q16.4 19 18.4 15.4", "M19 18.8 L18.4 15.4 L15 16"),
        "ajuste" to listOf("M4 7 L6.6 7", "M11.4 7 L20 7", "O9 7 2.4", "M4 17 L12.6 17", "M17.4 17 L20 17", "O15 17 2.4", "M4 12 L20 12"),
        "otros_ingresos" to listOf("M12 3 Q13 11 21 12 Q13 13 12 21 Q11 13 3 12 Q11 11 12 3 Z", "M18.6 3.4 L18.6 6.8", "M16.9 5.1 L20.3 5.1"),
        // El micrófono para dictar un gasto (no es categoría; lo usa el botón de voz de Finanzas).
        "microfono" to listOf("M9 5.5 Q9 2.5 12 2.5 Q15 2.5 15 5.5 L15 10.5 Q15 13.5 12 13.5 Q9 13.5 9 10.5 Z", "M5.5 10.5 Q5.5 17.2 12 17.2 Q18.5 17.2 18.5 10.5", "M12 17.2 L12 21", "M8.5 21 L15.5 21"),
    )
    val ARANA: List<String> = listOf("O12 7.3 1.5", "M12 9.5 Q14.3 10.3 14.3 13.6 Q14.3 17.7 12 19.8 Q9.7 17.7 9.7 13.6 Q9.7 10.3 12 9.5 Z", "M10.6 10.4 L6.9 6.3 L5.8 1.4", "M10.1 11.9 L4.6 9.5 L1.5 5.6", "M10 13.6 L4.4 14.7 L1.4 19.2", "M10.5 15.7 L7.1 19.5 L6.3 23.2", "M13.4 10.4 L17.1 6.3 L18.2 1.4", "M13.9 11.9 L19.4 9.5 L22.5 5.6", "M14 13.6 L19.6 14.7 L22.6 19.2", "M13.5 15.7 L16.9 19.5 L17.7 23.2", "M12 11.8 L13 13.6 L12 15.4 L11 13.6 Z")


    fun de(clave: String): List<String> =
        TRAZOS[if (clave == "regalo") "regalos" else clave] ?: TRAZOS["otros"] ?: emptyList()
}

/** Telarañas: rayos y anillos que se hunden un poco hacia el centro, como una de verdad. */
internal object Telarana {
    private const val GIRO = -PI / 2

    /** Rayos del centro hacia afuera, de [r0] a [r1]. */
    fun rayos(ruta: Path, cx: Float, cy: Float, r0: Float, r1: Float, n: Int, giro: Double = GIRO) {
        for (i in 0 until n) {
            val a = giro + 2 * PI * i / n
            val c = cos(a).toFloat()
            val s = sin(a).toFloat()
            ruta.moveTo(cx + r0 * c, cy + r0 * s)
            ruta.lineTo(cx + r1 * c, cy + r1 * s)
        }
    }

    /** Un anillo completo de radio [r] sobre [n] rayos. */
    fun anillo(ruta: Path, cx: Float, cy: Float, r: Float, n: Int, hundido: Float = 0.84f, giro: Double = GIRO) {
        for (i in 0..n) {
            val a = giro + 2 * PI * i / n
            val x = cx + r * cos(a).toFloat()
            val y = cy + r * sin(a).toFloat()
            if (i == 0) {
                ruta.moveTo(x, y)
            } else {
                val m = giro + 2 * PI * (i - 0.5) / n
                ruta.quadTo(cx + r * hundido * cos(m).toFloat(), cy + r * hundido * sin(m).toFloat(), x, y)
            }
        }
    }

    /** Una telaraña entera: rayos y un anillo por cada fracción del radio. */
    fun completa(ruta: Path, cx: Float, cy: Float, r: Float, n: Int = 12, anillos: FloatArray = floatArrayOf(0.3f, 0.58f, 0.86f), giro: Double = GIRO) {
        rayos(ruta, cx, cy, 0f, r, n, giro)
        for (f in anillos) anillo(ruta, cx, cy, r * f, n, giro = giro)
    }

    /** Un cuarto de telaraña que sale de la esquina de arriba a la derecha (para las tarjetas). */
    fun esquina(ruta: Path, cx: Float, cy: Float, r: Float) {
        val n = 5
        for (i in 0 until n) {
            val a = PI / 2 + (PI / 2) * i / (n - 1)
            ruta.moveTo(cx, cy)
            ruta.lineTo(cx + r * cos(a).toFloat(), cy + r * sin(a).toFloat())
        }
        for (f in floatArrayOf(0.28f, 0.52f, 0.76f, 0.98f)) {
            val rr = r * f
            for (i in 0 until n) {
                val a = PI / 2 + (PI / 2) * i / (n - 1)
                val x = cx + rr * cos(a).toFloat()
                val y = cy + rr * sin(a).toFloat()
                if (i == 0) {
                    ruta.moveTo(x, y)
                } else {
                    val m = PI / 2 + (PI / 2) * (i - 0.5) / (n - 1)
                    ruta.quadTo(cx + rr * 0.86f * cos(m).toFloat(), cy + rr * 0.86f * sin(m).toFloat(), x, y)
                }
            }
        }
    }

    /** Pone una telaraña tenue en la esquina de arriba a la derecha de un fondo de tarjeta. */
    fun enEsquina(c: Context, fondo: Drawable, lado: Int = 76): Drawable {
        val px = Fin.dp(c, lado)
        return LayerDrawable(arrayOf<Drawable>(fondo, EsquinaDrawable(Fin.dp(c, 3).toFloat(), c.resources.displayMetrics.density))).apply {
            setLayerGravity(1, Gravity.TOP or Gravity.END)
            setLayerSize(1, px, px)
        }
    }
}

/** Una telaraña redonda que llena su caja (va sobre el botón rojo o girando detrás de él). */
internal class TelaranaDrawable(color: Int, private val grosor: Float, private val n: Int = 12) : Drawable() {
    private val pincel = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        this.color = color
    }
    private val ruta = Path()

    override fun draw(canvas: Canvas) {
        val b = bounds
        val r = min(b.width(), b.height()) / 2f
        if (r <= 0f) return
        pincel.strokeWidth = grosor
        ruta.reset()
        Telarana.completa(ruta, b.exactCenterX(), b.exactCenterY(), r - grosor, n, floatArrayOf(0.22f, 0.42f, 0.62f, 0.82f, 0.99f))
        canvas.drawPath(ruta, pincel)
    }

    override fun setAlpha(alpha: Int) { pincel.alpha = alpha; invalidateSelf() }
    override fun setColorFilter(colorFilter: ColorFilter?) { pincel.colorFilter = colorFilter; invalidateSelf() }
    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}

/** El cuarto de telaraña de las tarjetas. */
private class EsquinaDrawable(private val margen: Float, private val densidad: Float) : Drawable() {
    private val pincel = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = 0x1AFFFFFF
    }
    private val ruta = Path()

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.width() <= 0) return
        pincel.strokeWidth = 0.9f * densidad
        ruta.reset()
        Telarana.esquina(ruta, b.right - margen, b.top + margen, b.width() - margen)
        canvas.drawPath(ruta, pincel)
    }

    override fun setAlpha(alpha: Int) { pincel.alpha = alpha; invalidateSelf() }
    override fun setColorFilter(colorFilter: ColorFilter?) { pincel.colorFilter = colorFilter; invalidateSelf() }
    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}

/** El círculo de una categoría: fondo negro con una telaraña tenue, un aro de su color y su símbolo. */
internal class SimboloDrawable(clave: String, color: Int) : Drawable() {
    private val trazos = Simbolos.de(clave)
    private val fondo = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = 0xFF131316.toInt() }
    private val aro = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        this.color = (color and 0x00FFFFFF) or 0xB3000000.toInt()
    }
    private val red = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        this.color = 0x1CFFFFFF
    }
    private val trazo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        this.color = Fin.aclarar(color, 0.3f)
    }
    private val ruta = Path()

    override fun draw(canvas: Canvas) {
        val b = bounds
        val lado = min(b.width(), b.height()).toFloat()
        if (lado <= 0f) return
        val cx = b.exactCenterX()
        val cy = b.exactCenterY()
        val r = lado / 2f
        aro.strokeWidth = max(1f, lado * 0.03f)
        canvas.drawCircle(cx, cy, r - aro.strokeWidth / 2f, fondo)
        red.strokeWidth = max(1f, lado * 0.012f)
        ruta.reset()
        Telarana.completa(ruta, cx, cy, r * 0.94f, 12, floatArrayOf(0.42f, 0.74f))
        canvas.drawPath(ruta, red)
        canvas.drawCircle(cx, cy, r - aro.strokeWidth / 2f, aro)
        val u = lado / 36f * 0.76f
        canvas.save()
        canvas.translate(cx - 12f * u, cy - 12f * u)
        canvas.scale(u, u)
        trazo.strokeWidth = 1.75f
        for (s in trazos) canvas.drawPath(Trazo.path(s), trazo)
        canvas.restore()
    }

    override fun setAlpha(alpha: Int) {
        fondo.alpha = alpha; aro.alpha = alpha; trazo.alpha = alpha
        invalidateSelf()
    }

    override fun setColorFilter(colorFilter: ColorFilter?) {
        trazo.colorFilter = colorFilter
        invalidateSelf()
    }

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}

/**
 * Una araña roja colgando de su hilo: se mece despacio y sube y baja un poquito.
 * No recibe toques (lo de atrás sigue funcionando). Con «quitar animaciones» del sistema se queda quieta.
 */
internal class AranaColgante(context: Context, private val largoDp: Float) : View(context) {
    private val d = resources.displayMetrics.density
    private val hilo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = 0x66FFFFFF
    }
    private val cuerpo = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Fin.C_ACCENT }
    private val patas = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = Fin.C_ACCENT
    }
    private val marca = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeJoin = Paint.Join.ROUND
        color = Fin.C_BG
    }
    private var t = 0f
    private var anim: ValueAnimator? = null

    init {
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (!ValueAnimator.areAnimatorsEnabled()) return
        anim = ValueAnimator.ofFloat(0f, (2 * PI).toFloat()).apply {
            duration = 6_400
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                t = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        anim?.cancel()
        anim = null
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val cx = width / 2f
        val largo = largoDp * d + 6f * d * sin(2f * t)
        canvas.save()
        canvas.rotate(7f * sin(t), cx, 0f)
        hilo.strokeWidth = d
        canvas.drawLine(cx, 0f, cx, largo, hilo)
        val u = 26f * d / 24f
        canvas.translate(cx - 12f * u, largo - 5.8f * u)
        canvas.scale(u, u)
        patas.strokeWidth = 1.3f
        marca.strokeWidth = 0.9f
        for ((i, s) in Simbolos.ARANA.withIndex()) {
            val p = Trazo.path(s)
            when {
                i < 2 -> { canvas.drawPath(p, cuerpo); canvas.drawPath(p, patas) }
                i == Simbolos.ARANA.size - 1 -> canvas.drawPath(p, marca)
                else -> canvas.drawPath(p, patas)
            }
        }
        canvas.restore()
    }
}

/** La telaraña que se dispara desde un punto y se desvanece: el «¡fiu!» de los botones rojos. */
internal class RafagaTelarana(context: Context, private val cx: Float, private val cy: Float, private val radio: Float, color: Int) : View(context) {
    private val pincel = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        this.color = color
        strokeWidth = 1.6f * resources.displayMetrics.density
    }
    private val ruta = Path()
    private var p = 0f

    init {
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    fun lanzar() {
        ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 520
            interpolator = DecelerateInterpolator(1.6f)
            addUpdateListener {
                p = it.animatedValue as Float
                invalidate()
            }
            addListener(object : AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: Animator) {
                    (parent as? ViewGroup)?.removeView(this@RafagaTelarana)
                }
            })
            start()
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val r = radio * (0.2f + 0.8f * p)
        pincel.alpha = ((1f - p) * 230).toInt().coerceIn(0, 255)
        ruta.reset()
        val giro = -PI / 2 + p * 0.35
        Telarana.rayos(ruta, cx, cy, r * 0.1f, r, 10, giro)
        for (f in floatArrayOf(0.34f, 0.64f, 0.94f)) Telarana.anillo(ruta, cx, cy, r * f, 10, 0.8f, giro)
        canvas.drawPath(ruta, pincel)
    }

    companion object {
        /** Lanza una telaraña desde ([cx], [cy]) dentro de [contenedor]. */
        fun lanzar(contenedor: ViewGroup, cx: Float, cy: Float, radio: Float, color: Int = Fin.C_ACCENT_SOFT) {
            if (!ValueAnimator.areAnimatorsEnabled()) return
            val v = RafagaTelarana(contenedor.context, cx, cy, radio, color)
            contenedor.addView(v, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
            v.lanzar()
        }
    }
}

/**
 * La telaraña de tu racha: un anillo por cada día seguido sin pasarte de lo que puedes gastar al día
 * (hasta 10; después se va haciendo más tupida). El anillo de hoy brilla en rojo. Al aparecer, la araña la teje:
 * primero los rayos y luego los anillos, uno por uno. Si hoy te pasaste, se pone roja entera.
 */
internal class TelaranaRacha(context: Context) : View(context) {
    private val d = resources.displayMetrics.density
    private val hilo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeWidth = 1.2f * d
    }
    private val nuevo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeWidth = 2f * d
    }
    private val cuerpo = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val patas = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeWidth = 1.3f * d
    }
    private val ruta = Path()
    private var dias = 0
    private var roja = false
    private var p = 1f
    private var animador: ValueAnimator? = null

    init {
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    fun poner(dias: Int, roja: Boolean) {
        this.dias = dias.coerceAtLeast(0)
        this.roja = roja
        val tono = if (roja) Fin.C_REC else Fin.C_ACCENT
        hilo.color = (tono and 0x00FFFFFF) or 0x66000000
        nuevo.color = tono
        cuerpo.color = tono
        patas.color = tono
        animador?.cancel()
        if (!ValueAnimator.areAnimatorsEnabled()) {
            p = 1f
            invalidate()
            return
        }
        p = 0f
        animador = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 900L + 90L * min(this@TelaranaRacha.dias, 10)
            startDelay = 250
            interpolator = LinearInterpolator()
            addUpdateListener {
                p = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        animador?.cancel()
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val lado = min(width - paddingLeft - paddingRight, height - paddingTop - paddingBottom).toFloat()
        if (lado <= 0f) return
        val cx = paddingLeft + (width - paddingLeft - paddingRight) / 2f
        val cy = paddingTop + (height - paddingTop - paddingBottom) / 2f
        val r = lado / 2f - nuevo.strokeWidth
        val n = 12
        // Los rayos crecen en el primer 30 % de la animación.
        val pr = (p / 0.3f).coerceIn(0f, 1f)
        ruta.reset()
        Telarana.rayos(ruta, cx, cy, 0f, r * pr, n)
        canvas.drawPath(ruta, hilo)
        // Los anillos, uno por día (máximo 10; si hay más, se reparten igual pero más juntos).
        val anillos = min(dias, 10)
        if (anillos > 0) {
            val pa = ((p - 0.3f) / 0.7f).coerceIn(0f, 1f) * anillos
            for (i in 1..anillos) {
                val f = (pa - (i - 1)).coerceIn(0f, 1f)
                if (f <= 0f) break
                ruta.reset()
                Telarana.anillo(ruta, cx, cy, r * (0.14f + 0.86f * i / anillos), n)
                val pincel = if (i == anillos) nuevo else hilo
                val alfa = pincel.alpha
                pincel.alpha = (alfa * f).toInt()
                canvas.drawPath(ruta, pincel)
                pincel.alpha = alfa
            }
        }
        // La araña, en el centro, tejiendo.
        val a = lado * 0.05f
        val s = 2.2f * a
        for (lado2 in intArrayOf(-1, 1)) {
            for (k in 0 until 4) {
                val y0 = cy - a * 0.6f + k * a * 0.45f
                ruta.reset()
                ruta.moveTo(cx, y0)
                ruta.quadTo(cx + lado2 * s * 0.7f, y0 - a * (1.1f - k * 0.5f), cx + lado2 * s, y0 + a * (k - 1.2f) * 0.6f)
                canvas.drawPath(ruta, patas)
            }
        }
        canvas.drawCircle(cx, cy + a * 0.5f, a * 0.95f, cuerpo)
        canvas.drawCircle(cx, cy - a * 0.75f, a * 0.55f, cuerpo)
    }
}

/**
 * El «sentido arácnido»: cuando te acercas a un tope (o te pasas), la pantalla tiembla en rojo un momento:
 * líneas en zigzag que salen de [cx], [cy], una telaraña roja que se abre y un brillo rojo en los bordes.
 */
internal class SentidoAracnido(context: Context, private val cx: Float, private val cy: Float) : View(context) {
    private val d = resources.displayMetrics.density
    private val zig = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        strokeWidth = 2.4f * d
        color = Fin.C_REC
    }
    private val red = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeWidth = 1.4f * d
        color = Fin.C_ACCENT
    }
    private val borde = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ruta = Path()
    private var p = 0f

    init {
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    fun lanzar() {
        ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1400
            interpolator = LinearInterpolator()
            addUpdateListener {
                p = it.animatedValue as Float
                invalidate()
            }
            addListener(object : AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: Animator) {
                    (parent as? ViewGroup)?.removeView(this@SentidoAracnido)
                }
            })
            start()
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        // Dos latidos: sube y baja dos veces.
        val latido = sin(PI * ((p * 2f) % 1f)).toFloat()
        val apaga = 1f - p * 0.45f
        val fuerza = (latido * apaga).coerceIn(0f, 1f)

        // Brillo rojo en los bordes de la pantalla.
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        borde.shader = android.graphics.RadialGradient(
            w / 2f, h / 2f, max(w, h) * 0.75f,
            intArrayOf(0x00000000, 0x00000000, (((0x70 * fuerza).toInt()) shl 24) or 0xE2343B),
            floatArrayOf(0f, 0.55f, 1f), android.graphics.Shader.TileMode.CLAMP
        )
        canvas.drawRect(0f, 0f, w, h, borde)

        // Zigzags que salen de la cabeza, como un cosquilleo.
        zig.alpha = (255 * fuerza).toInt()
        val r0 = 34f * d + 10f * d * p
        val largo = 26f * d
        for (i in 0 until 8) {
            val a = -PI / 2 + (i - 3.5) * (PI / 9)     // un abanico hacia arriba y a los lados
            val c = cos(a).toFloat()
            val s = sin(a).toFloat()
            val nx = -s
            val ny = c
            ruta.reset()
            for (k in 0..4) {
                val t = r0 + largo * k / 4f
                val lado = if (k % 2 == 0) 0f else (if ((k / 2) % 2 == 0) 1f else -1f) * 4f * d
                val x = cx + c * t + nx * lado
                val y = cy + s * t + ny * lado
                if (k == 0) ruta.moveTo(x, y) else ruta.lineTo(x, y)
            }
            canvas.drawPath(ruta, zig)
        }

        // Una telaraña roja que se abre detrás.
        red.alpha = (180 * (1f - p)).toInt().coerceIn(0, 255)
        ruta.reset()
        Telarana.completa(ruta, cx, cy, (60f + 160f * p) * d, 12, floatArrayOf(0.35f, 0.65f, 0.95f))
        canvas.drawPath(ruta, red)
    }

    companion object {
        /** Lanza el sentido arácnido dentro de [contenedor] (sin animaciones, no se dibuja: solo queda la vibración y el aviso). */
        fun lanzar(contenedor: ViewGroup, cx: Float, cy: Float) {
            if (!ValueAnimator.areAnimatorsEnabled()) return
            val v = SentidoAracnido(contenedor.context, cx, cy)
            contenedor.addView(v, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
            v.lanzar()
        }
    }
}
