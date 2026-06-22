package com.rvc.injector.audio

import com.rvc.inject.common.IpcProtocol
import com.rvc.inject.common.SharedMemoryRing

/**
 * Accumulates converted float32 blocks, resamples to 48 kHz S16,
 * and writes into SharedMemory for the inject module.
 */
class ConvertedRingBuffer(
    private val ring: SharedMemoryRing,
    private val targetSampleRate: Int = IpcProtocol.DEFAULT_SAMPLE_RATE,
) {
    private var sourceSampleRate: Int = 40_000
    private var prebufferBlocks = 0
    private val minPrebuffer = 3

    fun setSourceSampleRate(rate: Int) {
        sourceSampleRate = rate
    }

    fun onConvertedBlock(block: FloatArray) {
        if (prebufferBlocks < minPrebuffer) {
            prebufferBlocks++
            if (prebufferBlocks < minPrebuffer) return
        }
        ring.writeSamplesFloat(block, sourceSampleRate, targetSampleRate)
    }

    fun resetPrebuffer() {
        prebufferBlocks = 0
    }

    fun stats() = ring.stats()
}
