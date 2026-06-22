/**
 * Experimental native hooks for Telegram tgcalls (AAudio / OpenSLES).
 *
 * Production use requires ShadowHook/Dobby and version-specific offsets.
 * This PoC logs hook attempts and provides stub symbols for Frida validation.
 *
 * Build: part of inject-lsposed module via CMake.
 */

#include <android/log.h>
#include <jni.h>
#include <string.h>

#define LOG_TAG "RvcNativeHook"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)

static bool g_installed = false;

// Stub: real implementation would hook AAudioStream_read via PLT hook library.
static void hook_aaudio_stub() {
    LOGI("AAudioStream_read hook placeholder (use Frida to resolve symbols per Telegram version)");
}

static void hook_opensles_stub() {
    LOGI("OpenSLES Enqueue hook placeholder");
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_rvc_inject_lsposed_NativeHookBridge_nativeInstall(
        JNIEnv *env,
        jobject /* thiz */,
        jstring configJson) {
    const char *cfg = env->GetStringUTFChars(configJson, nullptr);
    LOGI("nativeInstall config=%s", cfg ? cfg : "(null)");
    if (cfg) env->ReleaseStringUTFChars(configJson, cfg);

    hook_aaudio_stub();
    hook_opensles_stub();
    g_installed = true;
    return JNI_TRUE;
}
