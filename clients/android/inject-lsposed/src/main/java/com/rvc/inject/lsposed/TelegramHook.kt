package com.rvc.inject.lsposed

import android.util.Log
import com.rvc.inject.common.InjectRingBuffer
import com.rvc.inject.common.SharedMemoryRing
import com.rvc.inject.common.UnixControlClient
import de.robv.android.xposed.IXposedHookLoadPackage
import de.robv.android.xposed.IXposedHookZygoteInit
import de.robv.android.xposed.XC_MethodHook
import de.robv.android.xposed.XposedBridge
import de.robv.android.xposed.XposedHelpers
import de.robv.android.xposed.callbacks.XC_LoadPackage
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer

/**
 * LSPosed module: hook AudioRecord.read() in Telegram (and scoped test apps).
 *
 * Scope in LSPosed: org.telegram.messenger (+ optional test recorder apps).
 */
class TelegramHook : IXposedHookLoadPackage, IXposedHookZygoteInit {

    override fun initZygote(startupParam: IXposedHookZygoteInit.StartupParam) {
        moduleApkPath = startupParam.modulePath
    }

    override fun handleLoadPackage(lpparam: XC_LoadPackage.LoadPackageParam) {
        val targetPkgs = setOf(
            "org.telegram.messenger",
            "org.telegram.messenger.web",
            "com.rvc.injector.testrecorder",
        )
        if (lpparam.packageName !in targetPkgs) return

        val hooksConfig = loadHooksConfig()
        XposedBridge.log("RVC Inject: loading for ${lpparam.packageName}, path=${hooksConfig.optString("capture_path")}")

        attachIpc()
        hookJavaAudioRecord(lpparam)

        if (hooksConfig.optString("capture_path") == "native_aaudio") {
            NativeHookBridge.install(hooksConfig)
        }
    }

    private fun attachIpc() {
        if (ringBuffer != null) return
        synchronized(IpcLock) {
            if (ringBuffer != null) return
            try {
                val socket = UnixControlClient.requestShmFd() ?: run {
                    XposedBridge.log("RVC Inject: app not running or SHM unavailable")
                    return
                }
                val fds = socket.ancillaryFileDescriptors
                socket.close()
                if (fds == null || fds.isEmpty()) {
                    XposedBridge.log("RVC Inject: no SHM fd from app")
                    return
                }
                val shmRing = SharedMemoryRing.openFromFd(fds[0].int)
                ringBuffer = InjectRingBuffer(shmRing)
                UnixControlClient.sendEnable("org.telegram.messenger")
                XposedBridge.log("RVC Inject: SHM attached")
            } catch (e: Throwable) {
                XposedBridge.log("RVC Inject IPC failed: ${e.message}")
            }
        }
    }

    private fun hookJavaAudioRecord(lpparam: XC_LoadPackage.LoadPackageParam) {
        val audioRecord = XposedHelpers.findClass("android.media.AudioRecord", lpparam.classLoader)

        XposedHelpers.findAndHookMethod(
            audioRecord,
            "read",
            ByteArray::class.java,
            Int::class.javaPrimitiveType,
            Int::class.javaPrimitiveType,
            object : XC_MethodHook() {
                override fun afterHookedMethod(param: MethodHookParam) {
                    val readBytes = param.result as Int
                    injectBytes(param.args[0] as ByteArray, param.args[1] as Int, readBytes)
                }
            },
        )

        XposedHelpers.findAndHookMethod(
            audioRecord,
            "read",
            ByteBuffer::class.java,
            Int::class.javaPrimitiveType,
            object : XC_MethodHook() {
                override fun afterHookedMethod(param: MethodHookParam) {
                    val bb = param.args[0] as ByteBuffer
                    val size = param.result as Int
                    if (size <= 0) return
                    val buf = ringBuffer ?: return
                    if (!buf.isEnabled()) return
                    val arr = ByteArray(size)
                    buf.readBytes(arr, 0, size)
                    bb.position(0)
                    bb.put(arr, 0, size)
                }
            },
        )

        XposedHelpers.findAndHookMethod(
            audioRecord,
            "read",
            ShortArray::class.java,
            Int::class.javaPrimitiveType,
            Int::class.javaPrimitiveType,
            object : XC_MethodHook() {
                override fun afterHookedMethod(param: MethodHookParam) {
                    val shorts = param.args[0] as ShortArray
                    val offset = param.args[1] as Int
                    val size = param.result as Int
                    if (size <= 0) return
                    val buf = ringBuffer ?: return
                    if (!buf.isEnabled()) return
                    val frame = buf.readFrame(size)
                    System.arraycopy(frame, 0, shorts, offset, size.coerceAtMost(frame.size))
                }
            },
        )
    }

    private fun injectBytes(dest: ByteArray, offset: Int, readBytes: Int) {
        if (readBytes <= 0) return
        val buf = ringBuffer ?: return
        if (!buf.isEnabled()) return
        buf.readBytes(dest, offset, readBytes)
    }

    private fun loadHooksConfig(): JSONObject {
        return try {
            val path = moduleApkPath ?: return defaultConfig()
            val file = File(path).let { apk ->
                // Assets inside APK: read via Zip or extract path assets/telegram_hooks.json
                java.util.zip.ZipFile(apk).use { zip ->
                    zip.getInputStream(zip.getEntry("assets/telegram_hooks.json"))
                        .bufferedReader().readText()
                }
            }
            val arr = JSONArray(file)
            arr.getJSONObject(arr.length() - 1)
        } catch (e: Throwable) {
            Log.e(TAG, "hooks config load failed", e)
            defaultConfig()
        }
    }

    private fun defaultConfig(): JSONObject =
        JSONObject().put("capture_path", "java_audiorecord")

    companion object {
        private const val TAG = "RvcInject"
        private val IpcLock = Any()
        @Volatile
        var moduleApkPath: String? = null
        @Volatile
        var ringBuffer: InjectRingBuffer? = null
    }
}
