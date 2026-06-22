package com.rvc.injector.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.Binder
import android.os.IBinder
import androidx.core.app.NotificationCompat
import com.rvc.injector.R
import com.rvc.injector.audio.AudioCaptureEngine
import com.rvc.injector.inject.InjectController
import com.rvc.injector.stream.RvcStreamClient
import com.rvc.injector.stream.StreamProtocol
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class SessionState(
    val connected: Boolean = false,
    val injectEnabled: Boolean = false,
    val inferMs: Double? = null,
    val droppedBlocks: Long? = null,
    val underruns: Long? = null,
    val error: String? = null,
)

class RvcInjectorService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val binder = LocalBinder()

    private var client: RvcStreamClient? = null
    private var capture: AudioCaptureEngine? = null
    private var inject: InjectController? = null
    private var pipelineJob: Job? = null
    private var statsJob: Job? = null

    private val _state = MutableStateFlow(SessionState())
    val state: StateFlow<SessionState> = _state.asStateFlow()

    inner class LocalBinder : Binder() {
        fun service(): RvcInjectorService = this@RvcInjectorService
    }

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onCreate() {
        super.onCreate()
        createChannel()
        startForeground(NOTIFICATION_ID, buildNotification())
    }

    fun startSession(host: String, port: Int, pitch: Int, injectMode: Boolean) {
        stopSession()
        inject = InjectController(scope).also { it.start() }
        client = RvcStreamClient(
            host = host,
            port = port,
            startParams = StreamProtocol.startParamsTelegram(pitch = pitch),
        ).also { c ->
            c.connect()
            pipelineJob = scope.launch {
                launch { c.runSenderLoop() }
                launch {
                    for (block in c.outputBlocks) {
                        val sr = c.config?.sampleRate ?: 40_000
                        inject?.onConvertedBlock(block, sr)
                    }
                }
                launch {
                    c.connected.collect { ok ->
                        if (ok) {
                            val cfg = c.config
                            if (cfg != null) {
                                capture = AudioCaptureEngine(scope, c).also { it.start(cfg) }
                            }
                        }
                        refreshState()
                    }
                }
                launch {
                    c.stats.collect {
                        refreshState()
                    }
                }
                launch {
                    c.error.collect {
                        refreshState()
                    }
                }
            }
            statsJob = scope.launch {
                while (true) {
                    kotlinx.coroutines.delay(3000)
                    c.requestStats()
                    refreshState()
                }
            }
        }
        if (injectMode) {
            inject?.enableInject()
        }
        refreshState()
    }

    fun setInjectEnabled(enabled: Boolean) {
        if (enabled) inject?.enableInject() else inject?.disableInject()
        refreshState()
    }

    fun stopSession() {
        statsJob?.cancel()
        statsJob = null
        pipelineJob?.cancel()
        pipelineJob = null
        capture?.stop()
        capture = null
        client?.disconnect()
        client = null
        inject?.stop()
        inject = null
        _state.value = SessionState()
    }

    override fun onDestroy() {
        stopSession()
        scope.cancel()
        super.onDestroy()
    }

    private fun refreshState() {
        val c = client
        val inj = inject
        _state.value = SessionState(
            connected = c?.connected?.value == true,
            injectEnabled = inj?.isActive == true,
            inferMs = c?.stats?.value?.inferMs,
            droppedBlocks = c?.stats?.value?.droppedBlocks,
            underruns = inj?.stats()?.underruns,
            error = c?.error?.value,
        )
    }

    private fun createChannel() {
        val mgr = getSystemService(NotificationManager::class.java)
        mgr.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ID,
                getString(R.string.notification_channel),
                NotificationManager.IMPORTANCE_LOW,
            ),
        )
    }

    private fun buildNotification(): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(getString(R.string.notification_title))
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setOngoing(true)
            .build()

    companion object {
        private const val CHANNEL_ID = "rvc_stream"
        private const val NOTIFICATION_ID = 1
    }
}
