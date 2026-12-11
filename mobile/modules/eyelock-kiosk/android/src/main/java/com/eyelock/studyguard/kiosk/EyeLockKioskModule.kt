package com.eyelock.studyguard.kiosk

import android.app.ActivityManager
import android.app.admin.DevicePolicyManager
import android.content.Context
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.WritableMap

class EyeLockKioskModule(private val reactContext: ReactApplicationContext) :
    ReactContextBaseJavaModule(reactContext) {

    private val mainHandler = Handler(Looper.getMainLooper())
    private var activeToneGenerator: ToneGenerator? = null
    private var releaseToneRunnable: Runnable? = null

    override fun getName(): String = "EyeLockKiosk"

    private fun releaseActiveTone() {
        releaseToneRunnable?.let { mainHandler.removeCallbacks(it) }
        releaseToneRunnable = null
        try {
            activeToneGenerator?.stopTone()
        } catch (_: Exception) {
        }
        try {
            activeToneGenerator?.release()
        } catch (_: Exception) {
        }
        activeToneGenerator = null
    }

    override fun invalidate() {
        releaseActiveTone()
        super.invalidate()
    }

    private fun buildLockStateMap(): WritableMap {
        val am = reactContext.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        val dpm = reactContext.getSystemService(Context.DEVICE_POLICY_SERVICE) as? DevicePolicyManager
        val isDeviceOwner = dpm?.isDeviceOwnerApp(reactContext.packageName) == true
        val lockPermitted = dpm?.isLockTaskPermitted(reactContext.packageName) == true

        val stateInt = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && am != null) {
            am.lockTaskModeState
        } else {
            ActivityManager.LOCK_TASK_MODE_NONE
        }

        val (mode, note) = when (stateInt) {
            ActivityManager.LOCK_TASK_MODE_LOCKED ->
                "locked" to "Managed Kiosk LockTask mode active (Device Owner / LockTask permitted)."
            ActivityManager.LOCK_TASK_MODE_PINNED ->
                "pinned" to "Android Screen Pinning active. Note: screen pinning is user-dismissible and is not full device lockdown."
            else ->
                "none" to if (lockPermitted) {
                    "LockTask permitted, currently inactive."
                } else {
                    "Screen pinning ready; full kiosk lockdown requires Device Owner provisioning."
                }
        }

        return Arguments.createMap().apply {
            putString("mode", mode)
            putBoolean("isDeviceOwner", isDeviceOwner)
            putBoolean("isLockTaskPermitted", lockPermitted)
            putString("note", note)
        }
    }

    @ReactMethod
    fun startScreenPinning(promise: Promise) {
        val activity = currentActivity
        if (activity == null) {
            promise.reject("NO_ACTIVITY", "Current Android activity is unavailable")
            return
        }
        activity.runOnUiThread {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    activity.startLockTask()
                }
                // Wait briefly for Android system lock state transition before reading state
                Handler(Looper.getMainLooper()).postDelayed({
                    promise.resolve(buildLockStateMap())
                }, 250)
            } catch (e: Exception) {
                promise.reject("PINNING_START_ERROR", e.message ?: "Failed to start screen pinning", e)
            }
        }
    }

    @ReactMethod
    fun stopScreenPinning(promise: Promise) {
        val activity = currentActivity
        if (activity == null) {
            promise.resolve(buildLockStateMap())
            return
        }
        activity.runOnUiThread {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    activity.stopLockTask()
                }
            } catch (_: IllegalStateException) {
                // Screen pinning was already released or not active
            } catch (_: SecurityException) {
                // Safe fallback if system dismissed pinning externally
            }
            Handler(Looper.getMainLooper()).postDelayed({
                promise.resolve(buildLockStateMap())
            }, 150)
        }
    }

    @ReactMethod
    fun getLockTaskState(promise: Promise) {
        promise.resolve(buildLockStateMap())
    }

    @ReactMethod
    fun playAlertBeep(durationMs: Int, level: Int, volumeScale: Double, promise: Promise) {
        mainHandler.post {
            try {
                val am = reactContext.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
                if (am != null && am.ringerMode == AudioManager.RINGER_MODE_SILENT) {
                    Log.i("EyeLockKiosk", "Skipped alert beep: device ringer is silent")
                    promise.resolve(false)
                    return@post
                }

                val clampedScale = volumeScale.coerceIn(0.0, 1.0)
                if (clampedScale <= 0.02) {
                    promise.resolve(false)
                    return@post
                }

                var streamType = AudioManager.STREAM_ALARM
                var volPct = (85.0 * clampedScale).toInt().coerceIn(20, 95)
                if (am != null) {
                    val alarmVol = am.getStreamVolume(AudioManager.STREAM_ALARM)
                    val alarmMax = am.getStreamMaxVolume(AudioManager.STREAM_ALARM).coerceAtLeast(1)
                    val musicVol = am.getStreamVolume(AudioManager.STREAM_MUSIC)
                    val musicMax = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
                    if (alarmVol > 0) {
                        streamType = AudioManager.STREAM_ALARM
                        volPct = ((alarmVol.toFloat() / alarmMax.toFloat()) * 95f * clampedScale.toFloat())
                            .toInt()
                            .coerceIn(20, 95)
                    } else if (musicVol > 0) {
                        streamType = AudioManager.STREAM_MUSIC
                        volPct = ((musicVol.toFloat() / musicMax.toFloat()) * 95f * clampedScale.toFloat())
                            .toInt()
                            .coerceIn(20, 95)
                    } else {
                        Log.i("EyeLockKiosk", "Skipped alert beep: audio streams muted")
                        promise.resolve(false)
                        return@post
                    }
                }

                releaseActiveTone()
                val clamped = durationMs.coerceIn(180, 1200)
                val toneType = when {
                    level >= 3 -> ToneGenerator.TONE_SUP_PIP
                    level == 2 -> ToneGenerator.TONE_PROP_BEEP2
                    else -> ToneGenerator.TONE_PROP_BEEP
                }

                val toneGen = ToneGenerator(streamType, volPct)
                activeToneGenerator = toneGen
                toneGen.startTone(toneType, clamped)
                Log.i(
                    "EyeLockKiosk",
                    "Played ToneGenerator alert level=$level durationMs=$clamped stream=$streamType volPct=$volPct"
                )

                val cleanup = Runnable {
                    if (activeToneGenerator === toneGen) {
                        releaseActiveTone()
                    }
                }
                releaseToneRunnable = cleanup
                mainHandler.postDelayed(cleanup, (clamped + 120).toLong())
                promise.resolve(true)
            } catch (e: Exception) {
                releaseActiveTone()
                promise.reject("BEEP_ERROR", e.message ?: "Failed to play alert tone", e)
            }
        }
    }

    @ReactMethod
    fun stopAlertBeep(promise: Promise) {
        mainHandler.post {
            releaseActiveTone()
            Log.i("EyeLockKiosk", "Released ToneGenerator audio resources")
            promise.resolve(null)
        }
    }
}
