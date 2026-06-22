package com.rvc.inject.lsposed

import de.robv.android.xposed.XposedBridge
import org.json.JSONObject

/**
 * JNI bridge for native AAudio/OpenSLES hooks (see native_hook.cpp).
 */
object NativeHookBridge {

    init {
        try {
            System.loadLibrary("rvc_native_hook")
        } catch (e: UnsatisfiedLinkError) {
            XposedBridge.log("RVC Inject: native_hook not loaded: ${e.message}")
        }
    }

    external fun nativeInstall(configJson: String): Boolean

    fun install(config: JSONObject) {
        val ok = try {
            nativeInstall(config.toString())
        } catch (e: Throwable) {
            XposedBridge.log("RVC Inject native install failed: ${e.message}")
            false
        }
        XposedBridge.log("RVC Inject native hooks installed=$ok path=${config.optString("capture_path")}")
    }
}
