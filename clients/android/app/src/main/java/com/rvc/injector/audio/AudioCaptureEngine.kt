package com.rvc.injector.audio

import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import com.rvc.injector.stream.RvcStreamClient
import com.rvc.injector.stream.StreamConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.min

/**
 * Captures microphone at device native rate, resamples/accumulates to
 * server block_frame, and pushes into [RvcStreamClient.inputBlocks].
 */
class AudioCaptureEngine(
    private val scope: CoroutineScope,
    private val client: RvcStreamClient,
) {
    private var record: AudioRecord? = null
    private var job: Job? = null

    fun start(cfg: StreamConfig) {
        stop()
        val sampleRate = cfg.sampleRate
        val blockFrame = cfg.blockFrame
        val minBuf = AudioRecord.getMinBufferSize(
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_FLOAT,
        ).coerceAtLeast(blockFrame * 4)
        record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_FLOAT,
            minBuf,
        )
        record?.startRecording()
        val acc = FloatArray(blockFrame)
        var accPos = 0
        job = scope.launch(Dispatchers.IO) {
            val buf = FloatArray(minBuf / 4)
            while (isActive && record?.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                val n = record?.read(buf, 0, buf.size, AudioRecord.READ_BLOCKING) ?: break
                if (n <= 0) continue
                var i = 0
                while (i < n) {
                    val take = min(blockFrame - accPos, n - i)
                    System.arraycopy(buf, i, acc, accPos, take)
                    accPos += take
                    i += take
                    if (accPos >= blockFrame) {
                        client.inputBlocks.trySend(acc.copyOf())
                        accPos = 0
                    }
                }
            }
        }
    }

    fun stop() {
        job?.cancel()
        job = null
        record?.stop()
        record?.release()
        record = null
    }
}
