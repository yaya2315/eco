package com.blackholecode.eco

import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.TextView

/**
 * Las animaciones de la app, en un solo lugar para que todas se sientan iguales.
 * Si en el teléfono están apagadas las animaciones («quitar animaciones»), nada se mueve.
 */
internal object Animar {
    fun activas(): Boolean = ValueAnimator.areAnimatorsEnabled()

    /** Los hijos de [grupo] aparecen uno tras otro, subiendo un poquito. */
    fun entrar(grupo: ViewGroup, desde: Int = 0, retraso: Long = 0L) {
        if (!activas()) return
        val d = grupo.resources.displayMetrics.density
        var k = 0
        for (i in desde until grupo.childCount) {
            val v = grupo.getChildAt(i)
            if (v.visibility != View.VISIBLE) continue
            v.animate().cancel()
            v.alpha = 0f
            v.translationY = 20f * d
            v.animate()
                .alpha(1f)
                .translationY(0f)
                .setStartDelay(retraso + 55L * minOf(k, 9))
                .setDuration(420)
                .setInterpolator(DecelerateInterpolator(1.8f))
                .start()
            k++
        }
    }

    /** Un número que cuenta de [desde] a [hasta] (en centavos), escrito con [formato]. */
    fun contar(tv: TextView, desde: Long, hasta: Long, formato: (Long) -> String, duracion: Long = 800) {
        if (!activas() || desde == hasta) {
            tv.text = formato(hasta)
            return
        }
        tv.text = formato(desde)
        ValueAnimator.ofFloat(0f, 1f).apply {
            this.duration = duracion
            startDelay = 120
            interpolator = DecelerateInterpolator(2f)
            addUpdateListener {
                val f = it.animatedValue as Float
                tv.text = formato(desde + ((hasta - desde) * f).toLong())
            }
            start()
        }
    }

    /** Una barra que se llena desde la izquierda. */
    fun llenar(v: View, retraso: Long = 200L) {
        if (!activas()) return
        v.pivotX = 0f
        v.scaleX = 0f
        v.animate().scaleX(1f).setStartDelay(retraso).setDuration(700).setInterpolator(DecelerateInterpolator(1.6f)).start()
    }

    /** Una rayita que se abre desde el centro hacia los lados (la de la pestaña elegida). */
    fun abrir(v: View) {
        if (!activas()) return
        v.scaleX = 0f
        v.animate().scaleX(1f).setStartDelay(80).setDuration(450).setInterpolator(DecelerateInterpolator(2f)).start()
    }

    /** Algo que aparece creciendo desde el centro, con un rebotito. */
    fun brotar(v: View, retraso: Long = 0L) {
        if (!activas()) return
        v.scaleX = 0.6f
        v.scaleY = 0.6f
        v.alpha = 0f
        v.animate().scaleX(1f).scaleY(1f).alpha(1f).setStartDelay(retraso).setDuration(380)
            .setInterpolator(OvershootInterpolator(2.2f)).start()
    }

    /** Al tocarlo se hunde un poquito y al soltarlo regresa (no cambia lo que hace al tocar). */
    @SuppressLint("ClickableViewAccessibility")
    fun presionable(v: View, hundir: Float = 0.97f) {
        v.setOnTouchListener { vista, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> if (activas()) vista.animate().scaleX(hundir).scaleY(hundir).setStartDelay(0).setDuration(90).start()
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL ->
                    if (activas()) vista.animate().scaleX(1f).scaleY(1f).setStartDelay(0).setDuration(180).setInterpolator(OvershootInterpolator(2f)).start()
            }
            false
        }
    }

    /** Gira sin parar (una vuelta cada [vuelta] ms). Se detiene sola cuando la vista sale de la pantalla. */
    fun girar(v: View, vuelta: Long) {
        if (!activas()) return
        val a = ObjectAnimator.ofFloat(v, View.ROTATION, 0f, 360f).apply {
            duration = vuelta
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
        }
        alVivir(v, a)
    }

    /** Respira: la transparencia sube y baja sin parar entre [min] y [max]. */
    fun respirar(v: View, min: Float, max: Float, periodo: Long) {
        if (!activas()) return
        val a = ObjectAnimator.ofFloat(v, View.ALPHA, min, max).apply {
            duration = periodo
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
        }
        alVivir(v, a)
    }

    /** Corre [a] mientras [v] está en pantalla, y lo detiene al salir (para no gastar batería ni memoria). */
    private fun alVivir(v: View, a: ValueAnimator) {
        v.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(view: View) {
                if (!a.isStarted) a.start()
            }

            override fun onViewDetachedFromWindow(view: View) {
                a.cancel()
            }
        })
        if (v.isAttachedToWindow) a.start()
    }
}
