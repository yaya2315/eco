package com.blackholecode.eco

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context

/**
 * Revisa cada 15 minutos si hay una versión nueva de Eco, aunque no lo tengas escuchando
 * (Android lo corre cuando hay internet, también después de reiniciar el teléfono).
 * Si la hay, te deja la notificación «Hay una versión nueva de Eco».
 */
class ActualizacionJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            try {
                val p = Prefs(this)
                Updater.refresh(this, p.server, p.token)?.let { Updater.avisar(this, it) }
            } catch (_: Exception) {
                // Sin internet o la laptop no responde: se intenta en la próxima vuelta.
            }
            jobFinished(params, false)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    companion object {
        private const val ID = 4201

        /** Lo deja programado (si ya lo estaba, no hace nada). */
        fun programar(ctx: Context) {
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            if (js.getPendingJob(ID) != null) return
            val job = JobInfo.Builder(ID, ComponentName(ctx, ActualizacionJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(15 * 60_000L)
                .setPersisted(true)
                .build()
            try {
                js.schedule(job)
            } catch (_: Exception) {
                // Si Android no deja programarlo, igual se revisa al abrir Eco y mientras escucha.
            }
        }
    }
}
