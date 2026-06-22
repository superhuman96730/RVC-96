package com.rvc.inject.common

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * IPC between [com.rvc.injector] app and LSPosed inject module.
 *
 * Audio PCM lives in a SharedMemory ring (see [SharedMemoryRing]).
 * Control commands use a Unix domain socket with JSON lines.
 */
object IpcProtocol {
    const val MAGIC = "RVCI"
    const val VERSION = 1

    /** Default inject output format for Telegram / WebRTC capture paths. */
    const val DEFAULT_SAMPLE_RATE = 48_000
    const val DEFAULT_CHANNELS = 1
    const val DEFAULT_FRAME_SAMPLES = 480 // 10 ms @ 48 kHz

    const val FORMAT_S16_LE = 1

    /** Abstract socket name (Android @AbstractUnixSocketAddress). */
    const val CONTROL_SOCKET_NAME = "rvc_inject_ctrl"

    /** SharedMemory region name passed via control socket. */
    const val SHM_NAME = "rvc_inject_pcm"

    /** Ring capacity in samples (mono S16). ~2 s @ 48 kHz. */
    const val RING_CAPACITY_SAMPLES = 96_000

    const val HEADER_SIZE_BYTES = 64

    // Header layout (little-endian), total HEADER_SIZE_BYTES
    const val OFF_MAGIC = 0       // 4 bytes ASCII
    const val OFF_VERSION = 4     // u32
    const val OFF_SAMPLE_RATE = 8 // u32
    const val OFF_CHANNELS = 12   // u16
    const val OFF_FORMAT = 14     // u16
    const val OFF_WRITE_IDX = 16  // u64 sample index
    const val OFF_READ_IDX = 24   // u64 sample index
    const val OFF_UNDERRUNS = 32  // u64
    const val OFF_ENABLED = 40    // u8 (1 = inject active)
    const val OFF_TARGET_PKG_LEN = 41 // u8 + 63 bytes pkg name

    const val CMD_ENABLE = "enable"
    const val CMD_DISABLE = "disable"
    const val CMD_STATS = "stats"
    const val CMD_SHM_READY = "shm_ready"

    fun writeHeader(
        buffer: ByteBuffer,
        sampleRate: Int,
        channels: Int,
        format: Int,
        writeIdx: Long,
        readIdx: Long,
        underruns: Long,
        enabled: Boolean,
        targetPackage: String,
    ) {
        buffer.order(ByteOrder.LITTLE_ENDIAN)
        buffer.position(0)
        buffer.put(MAGIC.toByteArray())
        buffer.putInt(VERSION)
        buffer.putInt(sampleRate)
        buffer.putShort(channels.toShort())
        buffer.putShort(format.toShort())
        buffer.putLong(writeIdx)
        buffer.putLong(readIdx)
        buffer.putLong(underruns)
        buffer.put(if (enabled) 1.toByte() else 0.toByte())
        val pkgBytes = targetPackage.toByteArray(Charsets.UTF_8)
        buffer.put(pkgBytes.size.coerceAtMost(63).toByte())
        val padded = ByteArray(63)
        System.arraycopy(pkgBytes, 0, padded, 0, pkgBytes.size.coerceAtMost(63))
        buffer.put(padded)
        while (buffer.position() < HEADER_SIZE_BYTES) {
            buffer.put(0)
        }
    }

    fun readHeader(buffer: ByteBuffer): HeaderState {
        buffer.order(ByteOrder.LITTLE_ENDIAN)
        buffer.position(0)
        val magic = ByteArray(4)
        buffer.get(magic)
        if (String(magic) != MAGIC) {
            throw IllegalStateException("Bad SHM magic: ${String(magic)}")
        }
        val version = buffer.int
        val sampleRate = buffer.int
        val channels = buffer.short.toInt() and 0xFFFF
        val format = buffer.short.toInt() and 0xFFFF
        val writeIdx = buffer.long
        val readIdx = buffer.long
        val underruns = buffer.long
        val enabled = buffer.get() != 0.toByte()
        val pkgLen = buffer.get().toInt() and 0xFF
        val pkgBytes = ByteArray(63)
        buffer.get(pkgBytes)
        val targetPackage = String(pkgBytes, 0, pkgLen.coerceAtMost(63), Charsets.UTF_8)
        return HeaderState(
            version = version,
            sampleRate = sampleRate,
            channels = channels,
            format = format,
            writeIdx = writeIdx,
            readIdx = readIdx,
            underruns = underruns,
            enabled = enabled,
            targetPackage = targetPackage,
        )
    }

    fun encodeControl(cmd: String, target: String? = null): String {
        val o = JSONObject()
        o.put("cmd", cmd)
        if (target != null) o.put("target", target)
        return o.toString()
    }

    fun decodeControl(json: String): ControlMessage {
        val o = JSONObject(json)
        return ControlMessage(
            cmd = o.getString("cmd"),
            target = o.optString("target", ""),
            fd = o.optInt("fd", -1),
        )
    }

    data class HeaderState(
        val version: Int,
        val sampleRate: Int,
        val channels: Int,
        val format: Int,
        val writeIdx: Long,
        val readIdx: Long,
        val underruns: Long,
        val enabled: Boolean,
        val targetPackage: String,
    )

    data class ControlMessage(val cmd: String, val target: String, val fd: Int)

    data class Stats(
        val underruns: Long,
        val bufferedSamples: Long,
        val enabled: Boolean,
        val sampleRate: Int,
    )
}
