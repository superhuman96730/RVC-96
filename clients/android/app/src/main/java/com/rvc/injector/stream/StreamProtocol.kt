package com.rvc.injector.stream

import org.json.JSONObject
import kotlin.math.roundToInt

/**
 * Mirror of [tools.stream_protocol] in Python.
 */
object StreamProtocol {
    const val PROTOCOL_VERSION = 1
    const val DEFAULT_PORT = 24375

    const val MSG_HELLO = "hello"
    const val MSG_CONFIG = "config"
    const val MSG_START = "start"
    const val MSG_READY = "ready"
    const val MSG_ERROR = "error"
    const val MSG_STATS = "stats"
    const val MSG_STOP = "stop"

    /** Telegram / inject low-latency defaults. */
    const val TELEGRAM_BLOCK_TIME = 0.2
    const val TELEGRAM_CROSSFADE_TIME = 0.06

    fun blockFrameFor(samplerate: Int, blockTime: Double): Int {
        val zc = samplerate / 100
        return (blockTime * samplerate / zc).roundToInt() * zc
    }

    fun encodeMessage(type: String, fields: Map<String, Any?> = emptyMap()): String {
        val o = JSONObject()
        o.put("type", type)
        for ((k, v) in fields) {
            if (v != null) o.put(k, v)
        }
        return o.toString()
    }

    fun decodeMessage(text: String): JSONObject = JSONObject(text)

    fun encodeAudioFloat32(samples: FloatArray): ByteArray {
        val bb = java.nio.ByteBuffer.allocate(samples.size * 4)
        bb.order(java.nio.ByteOrder.LITTLE_ENDIAN)
        for (s in samples) bb.putFloat(s)
        return bb.array()
    }

    fun decodeAudioFloat32(data: ByteArray, expectedSamples: Int? = null): FloatArray {
        require(data.size % 4 == 0) { "Audio frame not float32-aligned" }
        val bb = java.nio.ByteBuffer.wrap(data).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        val count = data.size / 4
        if (expectedSamples != null && count != expectedSamples) {
            throw IllegalArgumentException("Expected $expectedSamples samples, got $count")
        }
        return FloatArray(count) { bb.getFloat() }
    }

    fun startParamsTelegram(
        pitch: Int = 0,
        indexRate: Double = 0.4,
        f0method: String = "rmvpe",
    ): Map<String, Any> = mapOf(
        "pitch" to pitch,
        "index_rate" to indexRate,
        "block_time" to TELEGRAM_BLOCK_TIME,
        "crossfade_time" to TELEGRAM_CROSSFADE_TIME,
        "f0method" to f0method,
    )
}
