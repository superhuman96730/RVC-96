package com.rvc.injector.stream

import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

data class StreamStats(val inferMs: Double?, val droppedBlocks: Long?)

data class StreamConfig(
    val sampleRate: Int,
    val blockFrame: Int,
    val blockTime: Double,
)

class RvcStreamClient(
    private val host: String,
    private val port: Int = StreamProtocol.DEFAULT_PORT,
    private val startParams: Map<String, Any> = StreamProtocol.startParamsTelegram(),
) {
    private val client = OkHttpClient.Builder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private val socketRef = AtomicReference<WebSocket?>(null)
    private val configRef = AtomicReference<StreamConfig?>(null)

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected.asStateFlow()

    private val _stats = MutableStateFlow(StreamStats(null, null))
    val stats: StateFlow<StreamStats> = _stats.asStateFlow()

    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error.asStateFlow()

    /** Converted float32 blocks from server. */
    val outputBlocks = Channel<FloatArray>(Channel.BUFFERED)

    /** Pending mic blocks to send (filled by AudioCaptureEngine). */
    val inputBlocks = Channel<FloatArray>(Channel.BUFFERED)

    val config: StreamConfig?
        get() = configRef.get()

    fun connect() {
        val url = "ws://$host:$port/stream"
        val request = Request.Builder().url(url).build()
        client.newWebSocket(request, Listener())
    }

    fun disconnect() {
        socketRef.get()?.close(1000, "user stop")
        socketRef.set(null)
        _connected.value = false
    }

    fun requestStats() {
        socketRef.get()?.send(
            StreamProtocol.encodeMessage(StreamProtocol.MSG_STATS),
        )
    }

    private inner class Listener : WebSocketListener() {
        private var started = false

        override fun onOpen(webSocket: WebSocket, response: Response) {
            socketRef.set(webSocket)
            webSocket.send(
                StreamProtocol.encodeMessage(
                    StreamProtocol.MSG_HELLO,
                    mapOf("client" to "android-injector", "version" to StreamProtocol.PROTOCOL_VERSION),
                ),
            )
            webSocket.send(
                StreamProtocol.encodeMessage(StreamProtocol.MSG_START, startParams),
            )
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val msg = StreamProtocol.decodeMessage(text)
            when (msg.getString("type")) {
                StreamProtocol.MSG_CONFIG -> { /* informational until ready */ }
                StreamProtocol.MSG_READY -> {
                    val cfg = StreamConfig(
                        sampleRate = msg.getInt("sample_rate"),
                        blockFrame = msg.getInt("block_frame"),
                        blockTime = msg.optDouble("block_time", StreamProtocol.TELEGRAM_BLOCK_TIME),
                    )
                    configRef.set(cfg)
                    _connected.value = true
                    started = true
                }
                StreamProtocol.MSG_STATS -> {
                    _stats.value = StreamStats(
                        inferMs = if (msg.has("infer_ms")) msg.getDouble("infer_ms") else null,
                        droppedBlocks = if (msg.has("dropped_blocks")) msg.getLong("dropped_blocks") else null,
                    )
                }
                StreamProtocol.MSG_ERROR -> {
                    _error.value = msg.optString("message", "unknown error")
                }
            }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            val cfg = configRef.get() ?: return
            try {
                val block = StreamProtocol.decodeAudioFloat32(bytes.toByteArray(), cfg.blockFrame)
                outputBlocks.trySend(block)
            } catch (e: Exception) {
                _error.value = e.message
            }
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            _connected.value = false
            _error.value = t.message
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            _connected.value = false
        }
    }

    suspend fun runSenderLoop() {
        while (socketRef.get() == null && _connected.value == false) {
            kotlinx.coroutines.delay(50)
        }
        val ws = socketRef.get() ?: return
        for (block in inputBlocks) {
            ws.send(ByteString.of(*StreamProtocol.encodeAudioFloat32(block)))
        }
    }
}
