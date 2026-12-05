package com.blackholecode.eco

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.util.TypedValue
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * Los dos gráficos de Finanzas, dibujados a mano (sin librerías) y animados:
 * la dona por categoría y las líneas de gastos e ingresos.
 */

/** La dona de gastos (o ingresos) por categoría: los arcos se dibujan girando, con una telaraña en el hueco. */
internal class DonaView(context: Context) : View(context) {
    private val d = resources.displayMetrics.density
    private val pincel = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val pista = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Fin.C_TRACK
    }
    private val red = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = 0x17FFFFFF
    }
    private val luz = Paint(Paint.ANTI_ALIAS_FLAG)
    private val caja = RectF()
    private val ruta = Path()
    private var colores = IntArray(0)
    private var partes = FloatArray(0)
    private var progreso = 1f
    private var anim: ValueAnimator? = null

    fun poner(colores: IntArray, partes: FloatArray) {
        this.colores = colores
        this.partes = partes
        anim?.cancel()
        if (Animar.activas()) {
            progreso = 0f
            anim = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = 1_100
                startDelay = 120
                interpolator = DecelerateInterpolator(1.6f)
                addUpdateListener {
                    progreso = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        } else {
            progreso = 1f
        }
        invalidate()
    }

    override fun onDetachedFromWindow() {
        anim?.cancel()
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val lado = minOf(width, height).toFloat()
        if (lado <= 0f || partes.isEmpty()) return
        val cx = width / 2f
        val cy = height / 2f
        val grosor = lado * 0.11f

        // Luz roja tenue detrás de la dona.
        luz.shader = RadialGradient(
            cx, cy, lado / 2f,
            intArrayOf(0x30E2343B, 0x14E2343B, 0x00E2343B), floatArrayOf(0f, 0.62f, 1f), Shader.TileMode.CLAMP
        )
        canvas.drawCircle(cx, cy, lado / 2f, luz)

        // Telaraña en el hueco, detrás del total.
        val hueco = lado / 2f - grosor - 8f * d
        if (hueco > 0f) {
            red.strokeWidth = d
            ruta.reset()
            Telarana.completa(ruta, cx, cy, hueco, 12, floatArrayOf(0.34f, 0.62f, 0.9f))
            canvas.drawPath(ruta, red)
        }

        pincel.strokeWidth = grosor
        pista.strokeWidth = grosor
        val margen = grosor / 2f + 1f
        val izquierda = (width - lado) / 2f
        val arriba = (height - lado) / 2f
        caja.set(izquierda + margen, arriba + margen, izquierda + lado - margen, arriba + lado - margen)
        canvas.drawArc(caja, 0f, 360f, false, pista)

        val hueco2 = if (partes.size > 1) 2.5f else 0f
        val limite = 360f * progreso
        var inicio = -90f
        for (i in partes.indices) {
            val barrido = partes[i] * 360f
            val visto = min(barrido, limite - (inicio + 90f))
            if (visto <= 0f) break
            pincel.color = if (i < colores.size) colores[i] else Color.GRAY
            canvas.drawArc(caja, inicio + hueco2 / 2f, max(0.5f, visto - hueco2), false, pincel)
            inicio += barrido
        }
    }
}

/**
 * Gastos e ingresos por día, semana o mes, en líneas curvas (no barras): el gasto en rojo con su brillo y su
 * relleno, lo que entró en una línea punteada gris, y un reflejo tenue abajo. La línea se dibuja de izquierda a
 * derecha al aparecer; el periodo de ahora late. Al tocar o deslizar el dedo se ven los montos de cada punto.
 */
internal class LineasView(context: Context) : View(context) {
    private val d = resources.displayMetrics.density
    private val letra = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 11f, resources.displayMetrics)
    }
    private val textoCaja = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.LEFT
        textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 12f, resources.displayMetrics)
    }
    private val gasto = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 2.4f * d
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = Fin.C_ACCENT
    }
    private val brillo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = Fin.C_ACCENT
    }
    private val ingreso = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 1.6f * d
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = 0xFFB4B4BC.toInt()
        pathEffect = DashPathEffect(floatArrayOf(5f * d, 4f * d), 0f)
    }
    private val relleno = Paint(Paint.ANTI_ALIAS_FLAG)
    private val reflejo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 1.2f * d
        color = 0x33FFFFFF
    }
    private val rejilla = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = d
        color = 0x12FFFFFF
    }
    private val base = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = d
        color = 0x26FFFFFF
    }
    private val guia = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = d
        color = 0x55FFFFFF
        pathEffect = DashPathEffect(floatArrayOf(3f * d, 3f * d), 0f)
    }
    private val punto = Paint(Paint.ANTI_ALIAS_FLAG)
    private val aro = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 1.8f * d
    }
    private val fondoCaja = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Fin.C_SURFACE_2 }
    private val bordeCaja = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = d
        color = 0xFF2C2C32.toInt()
    }

    private var etiquetas = arrayOf<String>()
    private var completas = arrayOf<String>()
    private var gastos = LongArray(0)
    private var ingresos = LongArray(0)
    private var actual = -1
    private var formato: (Long) -> String = { Fin.dineroCorto(it) }

    private var progreso = 1f
    private var pulso = 0f
    private var elegido = -1
    private var posX = FloatArray(0)
    private var entrada: ValueAnimator? = null
    private var latido: ValueAnimator? = null
    private val quitarEleccion = Runnable {
        elegido = -1
        invalidate()
    }

    private val rutaG = Path()
    private val rutaI = Path()
    private val area = Path()
    private val caja = RectF()

    /**
     * [etiquetas] van abajo (pueden ser cortas); [completas] salen al tocar un punto.
     * [formato] escribe un monto completo, con su moneda.
     */
    fun poner(
        etiquetas: Array<String>, completas: Array<String>, gastos: LongArray, ingresos: LongArray,
        actual: Int, formato: (Long) -> String,
    ) {
        this.etiquetas = etiquetas
        this.completas = completas
        this.gastos = gastos
        this.ingresos = ingresos
        this.actual = actual
        this.formato = formato
        elegido = -1
        entrada?.cancel()
        if (Animar.activas()) {
            progreso = 0f
            entrada = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = 1_300
                startDelay = 200
                interpolator = DecelerateInterpolator(1.3f)
                addUpdateListener {
                    progreso = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        } else {
            progreso = 1f
        }
        invalidate()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (!Animar.activas()) return
        latido = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1_800
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                pulso = it.animatedValue as Float
                if (progreso >= 1f) invalidate()
            }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        entrada?.cancel()
        latido?.cancel()
        latido = null
        removeCallbacks(quitarEleccion)
        super.onDetachedFromWindow()
    }

    /** Una curva suave que pasa por todos los puntos y no se sale del dibujo (ni por arriba ni bajo cero). */
    private fun curva(ruta: Path, xs: FloatArray, ys: FloatArray, techo: Float, piso: Float) {
        ruta.reset()
        val n = xs.size
        ruta.moveTo(xs[0], ys[0])
        if (n == 1) {
            ruta.lineTo(xs[0] + 0.1f, ys[0])
            return
        }
        for (i in 0 until n - 1) {
            val a = max(i - 1, 0)
            val z = min(i + 2, n - 1)
            val c1x = xs[i] + (xs[i + 1] - xs[a]) / 6f
            val c1y = (ys[i] + (ys[i + 1] - ys[a]) / 6f).coerceIn(techo, piso)
            val c2x = xs[i + 1] - (xs[z] - xs[i]) / 6f
            val c2y = (ys[i + 1] - (ys[z] - ys[i]) / 6f).coerceIn(techo, piso)
            ruta.cubicTo(c1x, c1y, c2x, c2y, xs[i + 1], ys[i + 1])
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val n = gastos.size
        if (n == 0 || width <= 0 || height <= 0) return
        val renglon = letra.textSize * 1.8f
        val alturaReflejo = 20f * d
        val techo = 34f * d
        val piso = height - renglon - alturaReflejo
        val izq = 18f * d
        val der = width - 18f * d
        var maximo = 1L
        for (v in gastos) if (v > maximo) maximo = v
        for (v in ingresos) if (v > maximo) maximo = v
        val xs = FloatArray(n) { if (n == 1) width / 2f else izq + (der - izq) * it / (n - 1) }
        posX = xs
        val alto = piso - techo
        val yg = FloatArray(n) { piso - alto * (gastos[it].toFloat() / maximo) }
        val yi = FloatArray(n) { piso - alto * ((if (it < ingresos.size) ingresos[it] else 0L).toFloat() / maximo) }
        val hayIngresos = ingresos.any { it > 0L }

        // Rejilla tenue y la línea de base
        for (k in 1..3) {
            val y = piso - alto * k / 3f
            canvas.drawLine(izq, y, der, y, rejilla)
        }
        canvas.drawLine(izq, piso, der, piso, base)

        curva(rutaG, xs, yg, techo, piso)
        curva(rutaI, xs, yi, techo, piso)
        val corte = izq - 10f * d + (der - izq + 20f * d) * progreso

        canvas.save()
        canvas.clipRect(0f, 0f, corte, height.toFloat())
        // Relleno rojo que se desvanece hacia abajo
        area.set(rutaG)
        area.lineTo(xs[n - 1], piso)
        area.lineTo(xs[0], piso)
        area.close()
        relleno.shader = LinearGradient(0f, techo, 0f, piso, 0x50E2343B, 0x00E2343B, Shader.TileMode.CLAMP)
        canvas.drawPath(area, relleno)
        if (hayIngresos) canvas.drawPath(rutaI, ingreso)
        // La línea de gastos con su brillo
        brillo.strokeWidth = 10f * d
        brillo.alpha = 0x16
        canvas.drawPath(rutaG, brillo)
        brillo.strokeWidth = 5f * d
        brillo.alpha = 0x30
        canvas.drawPath(rutaG, brillo)
        canvas.drawPath(rutaG, gasto)
        // Reflejo abajo, aplastado y tenue
        canvas.save()
        canvas.translate(0f, piso)
        canvas.scale(1f, -alturaReflejo / alto)
        canvas.translate(0f, -piso)
        canvas.drawPath(rutaG, reflejo)
        canvas.restore()
        canvas.restore()

        // Puntos
        for (i in 0 until n) {
            if (xs[i] > corte) continue
            if (i == actual) {
                if (Animar.activas()) {
                    punto.color = Fin.C_ACCENT
                    punto.alpha = ((1f - pulso) * 0.45f * 255).toInt().coerceIn(0, 255)
                    canvas.drawCircle(xs[i], yg[i], (5f + 13f * pulso) * d, punto)
                }
                punto.color = Fin.C_ACCENT
                punto.alpha = 255
                canvas.drawCircle(xs[i], yg[i], 5f * d, punto)
                punto.color = Fin.C_SURFACE
                canvas.drawCircle(xs[i], yg[i], 2f * d, punto)
            } else if (n <= 12) {
                punto.color = Fin.C_SURFACE
                punto.alpha = 255
                canvas.drawCircle(xs[i], yg[i], 3f * d, punto)
                aro.color = Fin.C_ACCENT
                canvas.drawCircle(xs[i], yg[i], 3f * d, aro)
            }
        }

        // Etiquetas de abajo
        for (i in 0 until n) {
            if (i >= etiquetas.size) break
            letra.color = if (i == actual || i == elegido) Fin.C_TEXT else Fin.C_FAINT
            letra.isFakeBoldText = i == actual
            canvas.drawText(etiquetas[i], xs[i], height - renglon * 0.3f, letra)
        }
        letra.isFakeBoldText = false

        // El monto del periodo de ahora, encima de su punto
        if (actual in 0 until n && elegido < 0 && progreso >= 1f && gastos[actual] > 0L) {
            letra.color = Fin.C_TEXT
            letra.isFakeBoldText = true
            val y = max(letra.textSize, yg[actual] - 12f * d)
            canvas.drawText(Fin.dineroCorto(gastos[actual]), xs[actual], y, letra)
            letra.isFakeBoldText = false
        }

        // Lo que tocaste: guía, puntos y una cajita con los montos
        val e = elegido
        if (e in 0 until n) {
            val x = xs[e]
            canvas.drawLine(x, techo - 4f * d, x, piso, guia)
            if (hayIngresos) {
                punto.color = 0xFFB4B4BC.toInt()
                punto.alpha = 255
                canvas.drawCircle(x, yi[e], 3.5f * d, punto)
            }
            punto.color = Fin.C_ACCENT
            punto.alpha = 255
            canvas.drawCircle(x, yg[e], 4.5f * d, punto)

            val titulo = if (e < completas.size) completas[e] else ""
            val renglon1 = "Salió ${formato(gastos[e])}"
            val renglon2 = if (hayIngresos) "Entró ${formato(if (e < ingresos.size) ingresos[e] else 0L)}" else ""
            textoCaja.isFakeBoldText = true
            val ancho = max(textoCaja.measureText(titulo), max(textoCaja.measureText(renglon1), textoCaja.measureText(renglon2)))
            textoCaja.isFakeBoldText = false
            val alturaRenglon = textoCaja.textSize * 1.35f
            val renglones = if (renglon2.isEmpty()) 2 else 3
            val w = ancho + 20f * d
            val h = alturaRenglon * renglones + 12f * d
            val izqCaja = (x - w / 2f).coerceIn(0f, max(0f, width - w))
            caja.set(izqCaja, 0f, izqCaja + w, h)
            canvas.drawRoundRect(caja, 10f * d, 10f * d, fondoCaja)
            canvas.drawRoundRect(caja, 10f * d, 10f * d, bordeCaja)
            var y = 6f * d + textoCaja.textSize
            textoCaja.color = Fin.C_TEXT
            textoCaja.isFakeBoldText = true
            canvas.drawText(titulo, izqCaja + 10f * d, y, textoCaja)
            textoCaja.isFakeBoldText = false
            y += alturaRenglon
            textoCaja.color = Fin.C_ACCENT_SOFT
            canvas.drawText(renglon1, izqCaja + 10f * d, y, textoCaja)
            if (renglon2.isNotEmpty()) {
                y += alturaRenglon
                textoCaja.color = Fin.C_MUTED
                canvas.drawText(renglon2, izqCaja + 10f * d, y, textoCaja)
            }
        }
    }

    private fun masCercano(x: Float): Int {
        var mejor = -1
        var distancia = Float.MAX_VALUE
        for (i in posX.indices) {
            val dd = abs(posX[i] - x)
            if (dd < distancia) {
                distancia = dd
                mejor = i
            }
        }
        return mejor
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (gastos.isEmpty() || posX.isEmpty()) return super.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE -> {
                val i = masCercano(event.x)
                if (i != elegido) {
                    elegido = i
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    invalidate()
                }
                removeCallbacks(quitarEleccion)
                return true
            }
            MotionEvent.ACTION_UP -> {
                postDelayed(quitarEleccion, 2_800)
                performClick()
                return true
            }
            MotionEvent.ACTION_CANCEL -> {
                postDelayed(quitarEleccion, 2_800)
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }
}
