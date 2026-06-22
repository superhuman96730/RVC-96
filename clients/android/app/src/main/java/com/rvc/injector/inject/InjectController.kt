package com.rvc.injector.inject

import android.net.LocalSocket
import com.rvc.inject.common.IpcProtocol
import com.rvc.inject.common.SharedMemoryRing
import com.rvc.inject.common.UnixControlServer
import com.rvc.injector.audio.ConvertedRingBuffer
import kotlinx.coroutines.CoroutineScope
import org.json.JSONObject

/**
 * Manages SharedMemory ring + Unix control socket for LSPosed inject module.
 */
class InjectController(
    private val scope: CoroutineScope,
    private val targetPackage: String = "org.telegram.messenger",
) {
    private var ring: SharedMemoryRing? = null
    private var converted: ConvertedRingBuffer? = null
    private var controlServer: UnixControlServer? = null

    val isActive: Boolean
        get() = ring?.header()?.enabled == true

    fun start() {
        if (ring != null) return
        ring = SharedMemoryRing.create()
        converted = ConvertedRingBuffer(ring!!)
        controlServer = UnixControlServer(
            scope = scope,
            onEnable = { target ->
                ring?.setEnabled(true, target.ifBlank { targetPackage })
            },
            onDisable = {
                ring?.setEnabled(false, "")
                converted?.resetPrebuffer()
            },
            onStatsRequest = {
                val s = ring?.stats()
                JSONObject()
                    .put("underruns", s?.underruns ?: 0)
                    .put("buffered_samples", s?.bufferedSamples ?: 0)
                    .put("enabled", s?.enabled ?: false)
                    .put("sample_rate", s?.sampleRate ?: IpcProtocol.DEFAULT_SAMPLE_RATE)
                    .toString()
            },
            onShmRequest = { socket ->
                sendShmFd(socket)
            },
        ).also { it.start() }
    }

    fun stop() {
        controlServer?.stop()
        controlServer = null
        ring?.close()
        ring = null
        converted = null
    }

    fun onConvertedBlock(block: FloatArray, sourceSampleRate: Int) {
        converted?.setSourceSampleRate(sourceSampleRate)
        converted?.onConvertedBlock(block)
    }

    fun enableInject() {
        ring?.setEnabled(true, targetPackage)
    }

    fun disableInject() {
        ring?.setEnabled(false, "")
        converted?.resetPrebuffer()
    }

    fun stats(): IpcProtocol.Stats? = ring?.stats()

    private fun sendShmFd(socket: LocalSocket) {
        val r = ring ?: return
        try {
            socket.setFileDescriptorsForSend(arrayOf(r.fileDescriptor()))
        } catch (_: Exception) {
        }
    }
}
