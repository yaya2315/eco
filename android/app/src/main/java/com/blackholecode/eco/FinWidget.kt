package com.blackholecode.eco

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews

/**
 * Widget de Finanzas en la pantalla de inicio: cuánto te queda este mes, cuánto puedes gastar por día y tu racha.
 * El «+» abre directo la pantalla para anotar y el micrófono abre Finanzas ya escuchando.
 * Todo sale de lo guardado en el teléfono ([FinLocal]), así que funciona sin la laptop.
 * Se repinta al anotar, al sincronizar y cada media hora (para que el «por día» cambie al pasar la medianoche).
 */
class FinWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        manager.updateAppWidget(ids, build(context))
    }

    companion object {
        fun refresh(context: Context) {
            val c = context.applicationContext
            val manager = AppWidgetManager.getInstance(c) ?: return
            val ids = try {
                manager.getAppWidgetIds(ComponentName(c, FinWidget::class.java))
            } catch (_: Exception) {
                return
            }
            if (ids.isEmpty()) return
            try {
                manager.updateAppWidget(ids, build(c))
            } catch (_: Exception) {
                // Si el launcher no responde, no pasa nada: se repinta en la próxima vuelta.
            }
        }

        private fun build(c: Context): RemoteViews {
            val v = RemoteViews(c.packageName, R.layout.widget_finanzas)
            val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            val abrir = PendingIntent.getActivity(
                c, 30,
                Intent(c, FinanzasActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                flags
            )
            val anotar = PendingIntent.getActivity(
                c, 31,
                Intent(c, FinanzasAnadirActivity::class.java)
                    .putExtra(FinanzasAnadirActivity.EXTRA_TIPO, "gasto")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                flags
            )
            val dictar = PendingIntent.getActivity(
                c, 32,
                Intent(c, FinanzasActivity::class.java)
                    .putExtra(FinanzasActivity.EXTRA_DICTAR, true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                flags
            )
            v.setOnClickPendingIntent(R.id.fin_widget_raiz, abrir)
            v.setOnClickPendingIntent(R.id.fin_widget_mas, anotar)
            v.setOnClickPendingIntent(R.id.fin_widget_voz, dictar)

            val sp = c.getSharedPreferences(Fin.LOCAL, Context.MODE_PRIVATE)
            val d = try {
                FinLocal.vista(c, sp, sp.getLong("cuenta", 0L), "mes", null)
            } catch (_: Exception) {
                null
            }
            if (d == null) {
                v.setTextViewText(R.id.fin_widget_etiqueta, "FINANZAS")
                v.setTextViewText(R.id.fin_widget_queda, "—")
                v.setTextViewText(R.id.fin_widget_detalle, "Abre Finanzas una vez para empezar")
                return v
            }
            val moneda = d.optString("moneda", "$")
            fun dinero(x: Long) = Fin.dinero(x, moneda, false)
            val consejo = d.optJSONObject("consejo")
            val ingreso = d.optJSONObject("totales")?.optLong("ingreso") ?: 0L
            val racha = d.optJSONObject("racha")
            val diasRacha = racha?.optInt("dias") ?: 0
            val conRacha = if (diasRacha >= 2) " · racha de $diasRacha días" else ""

            val etiqueta: String
            val monto: Long
            val detalle: String
            if (consejo != null && ingreso > 0L) {
                // Con ingresos este mes: lo libre (ya sin los pagos fijos) y cuánto por día.
                monto = consejo.optLong("libre")
                val diario = consejo.optLong("diario")
                val dias = consejo.optInt("dias")
                etiqueta = "TE QUEDA ESTE MES"
                detalle = when {
                    monto < 0L -> "Vas por encima de lo que entró. Frena un poco."
                    racha?.optBoolean("pasado") == true -> "Hoy te pasaste de ${dinero(diario)} por día"
                    else -> "${dinero(diario)} por día · ${if (dias == 1) "último día" else "$dias días"}$conRacha"
                }
            } else {
                // Sin ingresos anotados este mes: el saldo de la cuenta.
                monto = d.optLong("saldo")
                etiqueta = "SALDO"
                detalle = "Anota lo que entra este mes y te digo cuánto gastar por día"
            }
            v.setTextViewText(R.id.fin_widget_etiqueta, etiqueta)
            v.setTextViewText(R.id.fin_widget_queda, if (monto < 0L) "−" + dinero(-monto) else dinero(monto))
            v.setTextColor(R.id.fin_widget_queda, if (monto < 0L) Fin.C_REC else Fin.C_TEXT)
            v.setTextViewText(R.id.fin_widget_detalle, detalle)
            v.setContentDescription(R.id.fin_widget_raiz, "Finanzas. ${etiqueta.lowercase()}: ${dinero(monto)}. $detalle")
            return v
        }
    }
}
