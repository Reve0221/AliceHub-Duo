package io.github.kichikuou.xsystem4

import android.app.Activity
import android.app.AlertDialog
import android.app.Application
import android.app.Dialog
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

internal object WebDavSettingsDialog {
    private const val LAUNCH_SYNC_TIMEOUT_MS = 15_000L

    fun show(
        activity: Activity,
        scope: CoroutineScope,
        onConfigChanged: () -> Unit,
        onTrackDialog: (Dialog) -> Unit
    ) {
        if (activity.isFinishing || activity.isDestroyed) return
        activity.startActivity(Intent(activity, SaveSyncSettingsActivity::class.java))
    }

    fun formatSummary(activity: Activity, summary: WebDavSaveSync.Summary): String {
        if (summary.pulled == 0 && summary.pushed == 0 && summary.conflicts == 0) {
            return activity.getString(R.string.webdav_sync_up_to_date)
        }
        return if (summary.conflicts > 0) {
            activity.getString(
                R.string.webdav_sync_result_conflicts,
                summary.pulled,
                summary.pushed,
                summary.conflicts
            )
        } else {
            activity.getString(R.string.webdav_sync_result, summary.pulled, summary.pushed)
        }
    }

    /**
     * Runs a quick pre-launch two-way WebDAV sync for [saveDir] with a minimalist cancellable
     * progress dialog ("Skip" launches immediately). Never blocks offline play.
     */
    fun syncBeforeLaunch(
        activity: Activity,
        saveDir: File,
        onReady: () -> Unit
    ) {
        val config = WebDavSaveSync.loadConfigSummary(activity)
        if (!config.isAutoSyncActive || !config.shouldSyncGame(saveDir.name)) {
            if (!activity.isFinishing && !activity.isDestroyed) {
                onReady()
            }
            return
        }
        if (activity.isFinishing || activity.isDestroyed) {
            return
        }
        val cancelHandle = WebDavCancelHandle()
        val mainHandler = Handler(Looper.getMainLooper())
        var timeoutRunnable: Runnable? = null
        var launched = false
        var lifecycleCallbacks: Application.ActivityLifecycleCallbacks? = null
        val app = activity.application

        fun cancelTimeout() {
            val r = timeoutRunnable ?: return
            timeoutRunnable = null
            mainHandler.removeCallbacks(r)
        }

        fun unregisterLifecycle() {
            val cb = lifecycleCallbacks ?: return
            lifecycleCallbacks = null
            try {
                app?.unregisterActivityLifecycleCallbacks(cb)
            } catch (_: Throwable) {
            }
        }

        fun proceed() {
            if (launched) return
            launched = true
            cancelTimeout()
            unregisterLifecycle()
            if (activity.isFinishing || activity.isDestroyed) return
            onReady()
        }

        val dlg = AlertDialog.Builder(activity)
            .setMessage(R.string.webdav_syncing)
            .setNegativeButton(R.string.webdav_skip_launch_sync) { _, _ ->
                cancelHandle.cancel()
                proceed()
            }
            .setCancelable(true)
            .setOnCancelListener {
                cancelHandle.cancel()
                proceed()
            }
            .create()

        if (app != null) {
            val cb = object : Application.ActivityLifecycleCallbacks {
                override fun onActivityCreated(a: Activity, savedInstanceState: Bundle?) {}
                override fun onActivityStarted(a: Activity) {}
                override fun onActivityResumed(a: Activity) {}
                override fun onActivityPaused(a: Activity) {}
                override fun onActivityStopped(a: Activity) {}
                override fun onActivitySaveInstanceState(a: Activity, outState: Bundle) {}
                override fun onActivityDestroyed(a: Activity) {
                    if (a !== activity) return
                    launched = true
                    cancelTimeout()
                    cancelHandle.cancel()
                    unregisterLifecycle()
                    try {
                        if (dlg.isShowing) dlg.dismiss()
                    } catch (_: Throwable) {
                    }
                }
            }
            lifecycleCallbacks = cb
            app.registerActivityLifecycleCallbacks(cb)
        }

        dlg.show()
        UiKit.tintAlertDialog(dlg, UiKit.primaryColor(activity))
        CustomPalette.applyToDialog(dlg)

        val timeout = Runnable {
            if (launched) return@Runnable
            cancelHandle.cancel()
            if (!activity.isFinishing && !activity.isDestroyed && dlg.isShowing) {
                try {
                    dlg.dismiss()
                } catch (_: Throwable) {
                }
            }
            proceed()
        }
        timeoutRunnable = timeout
        mainHandler.postDelayed(timeout, LAUNCH_SYNC_TIMEOUT_MS)

        val appCtx = activity.applicationContext
        Thread({
            try {
                WebDavSaveSync.syncGame(
                    context = appCtx,
                    saveDir = saveDir,
                    mode = WebDavSaveSync.Mode.TWO_WAY,
                    cancelHandle = cancelHandle
                )
            } catch (_: Throwable) {
            } finally {
                activity.runOnUiThread {
                    if (!activity.isFinishing && !activity.isDestroyed && dlg.isShowing) {
                        try {
                            dlg.dismiss()
                        } catch (_: Throwable) {
                        }
                    }
                    proceed()
                }
            }
        }, "AliceHub-PreLaunchSync").start()
    }
}
