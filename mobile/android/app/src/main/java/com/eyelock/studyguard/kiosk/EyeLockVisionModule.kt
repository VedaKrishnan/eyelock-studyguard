package com.eyelock.studyguard.kiosk

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Matrix
import android.net.Uri
import android.os.SystemClock
import android.util.Log
import androidx.exifinterface.media.ExifInterface
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.WritableMap
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.facelandmarker.FaceLandmarker
import java.io.File
import java.util.concurrent.Executors
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToLong

class EyeLockVisionModule(private val reactContext: ReactApplicationContext) :
    ReactContextBaseJavaModule(reactContext) {

    private val executor = Executors.newSingleThreadExecutor()
    private val lock = Any()
    private var landmarker: FaceLandmarker? = null
    private var initError: String? = null

    override fun getName(): String = "EyeLockVision"

    private fun getOrCreateLandmarker(): FaceLandmarker {
        synchronized(lock) {
            landmarker?.let { return it }
            try {
                val baseOptions = BaseOptions.builder()
                    .setModelAssetPath("face_landmarker.task")
                    .build()
                val options = FaceLandmarker.FaceLandmarkerOptions.builder()
                    .setBaseOptions(baseOptions)
                    .setRunningMode(RunningMode.IMAGE)
                    .setNumFaces(2)
                    .setMinFaceDetectionConfidence(0.45f)
                    .setMinFacePresenceConfidence(0.45f)
                    .setMinTrackingConfidence(0.45f)
                    .setOutputFacialTransformationMatrixes(true)
                    .build()
                val created = FaceLandmarker.createFromOptions(reactContext, options)
                landmarker = created
                initError = null
                Log.i("EyeLockVision", "Initialized Android MediaPipe FaceLandmarker cleanly")
                return created
            } catch (e: Exception) {
                initError = e.message ?: "Failed to initialize FaceLandmarker"
                Log.e("EyeLockVision", "FaceLandmarker init error: $initError", e)
                throw e
            }
        }
    }

    override fun invalidate() {
        releaseInternal()
        executor.shutdownNow()
        super.invalidate()
    }

    private fun releaseInternal() {
        synchronized(lock) {
            try {
                landmarker?.close()
            } catch (_: Exception) {
            }
            landmarker = null
        }
    }

    @ReactMethod
    fun getVisionStatus(promise: Promise) {
        executor.execute {
            try {
                val exists = reactContext.assets.list("")?.contains("face_landmarker.task") == true
                if (!exists) {
                    promise.resolve(Arguments.createMap().apply {
                        putBoolean("available", false)
                        putString("backend", "unavailable")
                        putString("error", "Missing face_landmarker.task in Android assets")
                    })
                    return@execute
                }
                getOrCreateLandmarker()
                promise.resolve(Arguments.createMap().apply {
                    putBoolean("available", true)
                    putString("backend", "android_mediapipe_face_landmarker")
                    putNull("error")
                })
            } catch (e: Exception) {
                promise.resolve(Arguments.createMap().apply {
                    putBoolean("available", false)
                    putString("backend", "error")
                    putString("error", e.message ?: "MediaPipe init failed")
                })
            }
        }
    }

    @ReactMethod
    fun releaseVision(promise: Promise) {
        executor.execute {
            releaseInternal()
            promise.resolve(null)
        }
    }

    @ReactMethod
    fun analyzeImageUri(uriString: String, isFrontCamera: Boolean, promise: Promise) {
        executor.execute {
            val t0 = SystemClock.elapsedRealtime()
            var tempFile: File? = null
            var workBitmap: Bitmap? = null
            try {
                val path = Uri.parse(uriString).path ?: uriString.removePrefix("file://")
                val file = File(path)
                if (!file.exists()) {
                    promise.reject("FILE_NOT_FOUND", "Captured image file does not exist")
                    return@execute
                }
                if (file.absolutePath.startsWith(reactContext.cacheDir.absolutePath)) {
                    tempFile = file
                }

                // Decode with sampling if huge, then rotate per EXIF & downscale to <= 480px max dim
                val boundsOpts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(file.absolutePath, boundsOpts)
                val maxRaw = max(boundsOpts.outWidth, boundsOpts.outHeight)
                var sampleSize = 1
                while (maxRaw / sampleSize > 960) {
                    sampleSize *= 2
                }
                val decodeOpts = BitmapFactory.Options().apply { inSampleSize = sampleSize }
                val rawBmp = BitmapFactory.decodeFile(file.absolutePath, decodeOpts)
                    ?: throw IllegalStateException("Could not decode captured JPEG image")

                val exif = ExifInterface(file.absolutePath)
                val orientation = exif.getAttributeInt(
                    ExifInterface.TAG_ORIENTATION,
                    ExifInterface.ORIENTATION_NORMAL
                )
                val matrix = Matrix()
                when (orientation) {
                    ExifInterface.ORIENTATION_ROTATE_90 -> matrix.postRotate(90f)
                    ExifInterface.ORIENTATION_ROTATE_180 -> matrix.postRotate(180f)
                    ExifInterface.ORIENTATION_ROTATE_270 -> matrix.postRotate(270f)
                    ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.postScale(-1f, 1f)
                    ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.postScale(1f, -1f)
                    ExifInterface.ORIENTATION_TRANSPOSE -> {
                        matrix.postRotate(90f)
                        matrix.postScale(-1f, 1f)
                    }
                    ExifInterface.ORIENTATION_TRANSVERSE -> {
                        matrix.postRotate(270f)
                        matrix.postScale(-1f, 1f)
                    }
                }
                // Match mirrored front-camera natural user-direction convention (left looks left)
                if (isFrontCamera) {
                    matrix.postScale(-1f, 1f)
                }

                val transformed = Bitmap.createBitmap(
                    rawBmp, 0, 0, rawBmp.width, rawBmp.height, matrix, true
                )
                if (transformed !== rawBmp) {
                    rawBmp.recycle()
                }
                workBitmap = downscaleIfNeeded(transformed, 480)
                if (workBitmap !== transformed) {
                    transformed.recycle()
                }

                val bmp = workBitmap!!
                val brightnessNorm = estimateBrightness(bmp)
                val detector = getOrCreateLandmarker()
                val mpImage = BitmapImageBuilder(bmp).build()
                val result = detector.detect(mpImage)
                val faces = result.faceLandmarks()
                val faceCount = faces.size
                val elapsedMs = (SystemClock.elapsedRealtime() - t0).toDouble()

                if (faceCount == 0) {
                    val out = Arguments.createMap().apply {
                        putInt("faceCount", 0)
                        putDouble("faceConfidence", 0.0)
                        putDouble("earLeft", 0.0)
                        putDouble("earRight", 0.0)
                        putDouble("earAverage", 0.0)
                        putDouble("yawDeg", 0.0)
                        putDouble("pitchDeg", 0.0)
                        putDouble("rollDeg", 0.0)
                        putDouble("gazeX", 0.0)
                        putDouble("gazeY", 0.0)
                        putString("gazeDirection", "not_visible")
                        putDouble("gazeOffset", 1.0)
                        putDouble("centerOffset", 1.0)
                        putDouble("faceWidth", 0.0)
                        putDouble("faceHeight", 0.0)
                        putDouble("brightnessNorm", brightnessNorm)
                        putDouble("inferenceMs", elapsedMs)
                        putString("visionBackend", "android_mediapipe_face_landmarker")
                    }
                    Log.i("EyeLockVision", "faces=0 brightness=${round4(brightnessNorm)} ms=${round2(elapsedMs)}")
                    promise.resolve(out)
                    return@execute
                }

                val lm = faces[0]
                val earLeft = computeEar(lm, intArrayOf(33, 160, 158, 133, 153, 144))
                val earRight = computeEar(lm, intArrayOf(362, 385, 387, 263, 373, 380))
                val earAvg = ((earLeft + earRight) / 2.0)

                val matrixOpt = result.facialTransformationMatrixes()
                val poseMatrix = if (matrixOpt.isPresent && matrixOpt.get().isNotEmpty()) {
                    matrixOpt.get()[0]
                } else {
                    null
                }
                val (yawDeg, pitchDeg, rollDeg) = extractEulerAngles(poseMatrix, lm)

                var minX = 1.0
                var maxX = 0.0
                var minY = 1.0
                var maxY = 0.0
                for (p in lm) {
                    val px = p.x().toDouble()
                    val py = p.y().toDouble()
                    if (px < minX) minX = px
                    if (px > maxX) maxX = px
                    if (py < minY) minY = py
                    if (py > maxY) maxY = py
                }
                val faceWidth = (maxX - minX).coerceIn(0.0, 1.0)
                val faceHeight = (maxY - minY).coerceIn(0.0, 1.0)
                val cx = (minX + maxX) / 2.0
                val cy = (minY + maxY) / 2.0
                val normDx = (cx - 0.5) * 2.0
                val normDy = (cy - 0.5) * 2.0
                val centerOffset = min(1.0, hypot(normDx, normDy))

                var gazeX = (yawDeg / 35.0).coerceIn(-1.0, 1.0)
                var gazeY = (pitchDeg / 30.0).coerceIn(-1.0, 1.0)
                var leftIrisMap: WritableMap? = null
                var rightIrisMap: WritableMap? = null

                if (lm.size >= 478) {
                    val li = lm[468]
                    val ri = lm[473]
                    leftIrisMap = Arguments.createMap().apply {
                        putDouble("x", round4(li.x().toDouble()))
                        putDouble("y", round4(li.y().toDouble()))
                    }
                    rightIrisMap = Arguments.createMap().apply {
                        putDouble("x", round4(ri.x().toDouble()))
                        putDouble("y", round4(ri.y().toDouble()))
                    }

                    val xRatios = mutableListOf<Double>()
                    val yRatios = mutableListOf<Double>()

                    // Left iris relative to left eye corners [33, 133] and blended lid/corner Y anchor
                    val lSpan = max(abs(lm[133].x().toDouble() - lm[33].x().toDouble()), 1e-4)
                    val lMinX = min(lm[33].x().toDouble(), lm[133].x().toDouble())
                    xRatios.add(((li.x().toDouble() - lMinX) / lSpan - 0.5) * 2.0)
                    val lCornerY = (lm[33].y().toDouble() + lm[133].y().toDouble()) / 2.0
                    val lLidY = (lm[159].y().toDouble() + lm[145].y().toDouble()) / 2.0
                    val lMidY = lCornerY * 0.65 + lLidY * 0.35
                    yRatios.add((li.y().toDouble() - lMidY) / max(lSpan * 0.38, 1e-4))

                    // Right iris relative to right eye corners [362, 263] and blended lid/corner Y anchor
                    val rSpan = max(abs(lm[263].x().toDouble() - lm[362].x().toDouble()), 1e-4)
                    val rMinX = min(lm[362].x().toDouble(), lm[263].x().toDouble())
                    xRatios.add(((ri.x().toDouble() - rMinX) / rSpan - 0.5) * 2.0)
                    val rCornerY = (lm[362].y().toDouble() + lm[263].y().toDouble()) / 2.0
                    val rLidY = (lm[386].y().toDouble() + lm[374].y().toDouble()) / 2.0
                    val rMidY = rCornerY * 0.65 + rLidY * 0.35
                    yRatios.add((ri.y().toDouble() - rMidY) / max(rSpan * 0.38, 1e-4))

                    val irisX = xRatios.average()
                    val irisY = yRatios.average()
                    gazeX = (irisX * 0.65 + gazeX * 0.35).coerceIn(-1.0, 1.0)
                    gazeY = (irisY * 0.55 + gazeY * 0.45).coerceIn(-1.0, 1.0)
                }

                val gazeOffset = min(1.0, hypot(gazeX, gazeY))
                val gazeDir = when {
                    yawDeg <= -16.0 || gazeX <= -0.30 -> "left"
                    yawDeg >= 16.0 || gazeX >= 0.30 -> "right"
                    pitchDeg >= 15.0 || gazeY >= 0.30 -> "down"
                    pitchDeg <= -16.0 || gazeY <= -0.30 -> "up"
                    else -> "center"
                }

                // Estimate detection confidence cleanly from face size + landmark spread + lighting
                var faceConf = 0.88
                if (faceWidth < 0.12 || faceHeight < 0.12) {
                    faceConf -= 0.25
                }
                if (brightnessNorm < 0.12) {
                    faceConf -= 0.25
                }
                if (faceCount > 1) {
                    faceConf = min(faceConf, 0.78)
                }
                faceConf = faceConf.coerceIn(0.20, 0.98)

                val out = Arguments.createMap().apply {
                    putInt("faceCount", faceCount)
                    putDouble("faceConfidence", round4(faceConf))
                    putDouble("earLeft", round4(earLeft))
                    putDouble("earRight", round4(earRight))
                    putDouble("earAverage", round4(earAvg))
                    putDouble("yawDeg", round2(yawDeg))
                    putDouble("pitchDeg", round2(pitchDeg))
                    putDouble("rollDeg", round2(rollDeg))
                    putDouble("gazeX", round4(gazeX))
                    putDouble("gazeY", round4(gazeY))
                    putString("gazeDirection", gazeDir)
                    putDouble("gazeOffset", round4(gazeOffset))
                    putDouble("centerOffset", round4(centerOffset))
                    putDouble("faceWidth", round4(faceWidth))
                    putDouble("faceHeight", round4(faceHeight))
                    putDouble("brightnessNorm", round4(brightnessNorm))
                    putDouble("inferenceMs", elapsedMs)
                    putString("visionBackend", "android_mediapipe_face_landmarker")
                    if (leftIrisMap != null) putMap("leftIris", leftIrisMap)
                    if (rightIrisMap != null) putMap("rightIris", rightIrisMap)
                }
                Log.i("EyeLockVision", "faces=$faceCount yaw=${round2(yawDeg)} pitch=${round2(pitchDeg)} gx=${round4(gazeX)} gy=${round4(gazeY)} ear=${round4(earAvg)} ms=${round2(elapsedMs)}")
                promise.resolve(out)
            } catch (e: Exception) {
                promise.reject("VISION_ANALYSIS_ERROR", e.message ?: "Android MediaPipe analysis failed", e)
            } finally {
                try {
                    workBitmap?.recycle()
                } catch (_: Exception) {
                }
                try {
                    if (tempFile != null && tempFile.exists()) {
                        tempFile.delete()
                    }
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun downscaleIfNeeded(bmp: Bitmap, maxDim: Int): Bitmap {
        val w = bmp.width
        val h = bmp.height
        val curMax = max(w, h)
        if (curMax <= maxDim) return bmp
        val scale = maxDim.toFloat() / curMax.toFloat()
        val newW = max(1, (w * scale).toInt())
        val newH = max(1, (h * scale).toInt())
        return Bitmap.createScaledBitmap(bmp, newW, newH, true)
    }

    private fun estimateBrightness(bmp: Bitmap): Double {
        val w = bmp.width
        val h = bmp.height
        if (w <= 0 || h <= 0) return 0.5
        val stepX = max(1, w / 20)
        val stepY = max(1, h / 20)
        var sum = 0.0
        var count = 0
        var y = 0
        while (y < h) {
            var x = 0
            while (x < w) {
                val px = bmp.getPixel(x, y)
                val lum = (0.299 * Color.red(px) + 0.587 * Color.green(px) + 0.114 * Color.blue(px)) / 255.0
                sum += lum
                count++
                x += stepX
            }
            y += stepY
        }
        return if (count > 0) (sum / count).coerceIn(0.0, 1.0) else 0.5
    }

    private fun computeEar(lm: List<NormalizedLandmark>, idx: IntArray): Double {
        if (idx.any { it >= lm.size }) return 0.28
        val p1 = lm[idx[0]]
        val p2 = lm[idx[1]]
        val p3 = lm[idx[2]]
        val p4 = lm[idx[3]]
        val p5 = lm[idx[4]]
        val p6 = lm[idx[5]]
        val horiz = hypot((p1.x() - p4.x()).toDouble(), (p1.y() - p4.y()).toDouble())
        if (horiz < 1e-5) return 0.0
        val v1 = hypot((p2.x() - p6.x()).toDouble(), (p2.y() - p6.y()).toDouble())
        val v2 = hypot((p3.x() - p5.x()).toDouble(), (p3.y() - p5.y()).toDouble())
        return ((v1 + v2) / (2.0 * horiz)).coerceIn(0.0, 0.7)
    }

    private fun extractEulerAngles(
        matrix: FloatArray?,
        lm: List<NormalizedLandmark>
    ): Triple<Double, Double, Double> {
        if (matrix != null && matrix.size >= 16) {
            val r00 = matrix[0].toDouble()
            val r10 = matrix[1].toDouble()
            val r20 = matrix[2].toDouble()
            val r21 = matrix[6].toDouble()
            val r22 = matrix[10].toDouble()
            val sy = hypot(r00, r10)
            // r20 tracks Y-axis rotation (yaw left/right); (r21, r22) track X-axis rotation (pitch up/down)
            val yaw = (atan2(-r20, sy) * (180.0 / PI)).coerceIn(-70.0, 70.0)
            val pitch = (atan2(r21, r22) * (180.0 / PI)).coerceIn(-70.0, 70.0)
            val roll = (atan2(r10, r00) * (180.0 / PI)).coerceIn(-70.0, 70.0)
            return Triple(yaw, pitch, roll)
        }
        if (lm.size > 263) {
            val midX = (lm[33].x().toDouble() + lm[263].x().toDouble()) / 2.0
            val midY = (lm[33].y().toDouble() + lm[263].y().toDouble()) / 2.0
            val yaw = ((lm[1].x().toDouble() - midX) * 140.0).coerceIn(-70.0, 70.0)
            val pitch = ((lm[1].y().toDouble() - midY - 0.07) * 140.0).coerceIn(-70.0, 70.0)
            val roll = (atan2(
                (lm[263].y() - lm[33].y()).toDouble(),
                (lm[263].x() - lm[33].x()).toDouble()
            ) * (180.0 / PI)).coerceIn(-70.0, 70.0)
            return Triple(yaw, pitch, roll)
        }
        return Triple(0.0, 0.0, 0.0)
    }

    private fun round4(v: Double): Double = (v * 10000.0).roundToLong() / 10000.0
    private fun round2(v: Double): Double = (v * 100.0).roundToLong() / 100.0
}
