package com.rvc.inject.common

import android.os.ParcelFileDescriptor
import android.os.SharedMemory
import android.system.ErrnoException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Mono S16 PCM ring buffer in SharedMemory for cross-process inject.
 *
 * Producer: RvcInjector app ([writeSamples]).
 * Consumer: LSPosed module ([readInto]).
 */
class SharedMemoryRing private constructor(
    val sharedMemory: SharedMemory,
    private val map: ByteBuffer,
) {
    private val capacitySamples = IpcProtocol.RING_CAPACITY_SAMPLES
    private val pcmBytes = capacitySamples * 2 // S16 mono

    val totalSize: Int = IpcProtocol.HEADER_SIZE_BYTES + pcmBytes

    fun fileDescriptor() = sharedMemory.fileDescriptor

    fun close() {
        SharedMemory.unmap(map)
        sharedMemory.close()
    }

    fun header(): IpcProtocol.HeaderState = IpcProtocol.readHeader(map)

    fun setEnabled(enabled: Boolean, targetPackage: String) {
        synchronized(map) {
            val h = IpcProtocol.readHeader(map)
            IpcProtocol.writeHeader(
                map,
                h.sampleRate,
                h.channels,
                h.format,
                h.writeIdx,
                h.readIdx,
                h.underruns,
                enabled,
                targetPackage,
            )
        }
    }

    /** Write float32 mono samples; converts to S16_LE and appends to ring. */
    fun writeSamplesFloat(samples: FloatArray, sourceSampleRate: Int, targetSampleRate: Int) {
        val s16 = resampleToS16(samples, sourceSampleRate, targetSampleRate)
        writeSamplesS16(s16)
    }

    fun writeSamplesS16(samples: ShortArray) {
        synchronized(map) {
            val h = IpcProtocol.readHeader(map)
            var writeIdx = h.writeIdx
            for (s in samples) {
                val pos = sampleOffset(writeIdx)
                map.order(ByteOrder.LITTLE_ENDIAN)
                map.putShort(IpcProtocol.HEADER_SIZE_BYTES + pos * 2, s)
                writeIdx++
            }
            IpcProtocol.writeHeader(
                map,
                h.sampleRate,
                h.channels,
                h.format,
                writeIdx,
                h.readIdx,
                h.underruns,
                h.enabled,
                h.targetPackage,
            )
        }
    }

    /**
     * Read up to [maxSamples] into [dest] (S16). Returns samples copied.
     * Zero-pads remainder; increments underrun counter when starved.
     */
    fun readInto(dest: ShortArray, maxSamples: Int): Int {
        synchronized(map) {
            val h = IpcProtocol.readHeader(map)
            if (!h.enabled) {
                dest.fill(0, 0, maxSamples.coerceAtMost(dest.size))
                return 0
            }
            var readIdx = h.readIdx
            var underruns = h.underruns
            val available = (h.writeIdx - readIdx).coerceAtLeast(0)
            val toRead = minOf(maxSamples, dest.size, available.toInt())
            if (toRead < maxSamples && available < maxSamples) {
                underruns++
            }
            map.order(ByteOrder.LITTLE_ENDIAN)
            for (i in 0 until toRead) {
                val pos = sampleOffset(readIdx)
                dest[i] = map.getShort(IpcProtocol.HEADER_SIZE_BYTES + pos * 2)
                readIdx++
            }
            for (i in toRead until maxSamples.coerceAtMost(dest.size)) {
                dest[i] = 0
            }
            IpcProtocol.writeHeader(
                map,
                h.sampleRate,
                h.channels,
                h.format,
                h.writeIdx,
                readIdx,
                underruns,
                h.enabled,
                h.targetPackage,
            )
            return toRead
        }
    }

    fun stats(): IpcProtocol.Stats {
        val h = IpcProtocol.readHeader(map)
        val buffered = (h.writeIdx - h.readIdx).coerceAtLeast(0)
        return IpcProtocol.Stats(
            underruns = h.underruns,
            bufferedSamples = buffered,
            enabled = h.enabled,
            sampleRate = h.sampleRate,
        )
    }

    fun reset() {
        synchronized(map) {
            IpcProtocol.writeHeader(
                map,
                IpcProtocol.DEFAULT_SAMPLE_RATE,
                IpcProtocol.DEFAULT_CHANNELS,
                IpcProtocol.FORMAT_S16_LE,
                0L,
                0L,
                0L,
                false,
                "",
            )
        }
    }

    private fun sampleOffset(idx: Long): Int {
        return (idx % capacitySamples).toInt()
    }

    companion object {
        @Throws(ErrnoException::class)
        fun create(): SharedMemoryRing {
            val pcmBytes = IpcProtocol.RING_CAPACITY_SAMPLES * 2
            val total = IpcProtocol.HEADER_SIZE_BYTES + pcmBytes
            val shm = SharedMemory.create(IpcProtocol.SHM_NAME, total)
            val map = shm.mapReadWrite()
            val ring = SharedMemoryRing(shm, map)
            ring.reset()
            return ring
        }

        @Throws(ErrnoException::class)
        fun openFromFd(fd: Int): SharedMemoryRing {
            val pfd = ParcelFileDescriptor.adoptFd(fd)
            val shm = SharedMemory.fromFileDescriptor(pfd)
            val map = shm.mapReadWrite()
            return SharedMemoryRing(shm, map)
        }

        /** Simple linear resample float32 -> S16. */
        fun resampleToS16(
            input: FloatArray,
            sourceRate: Int,
            targetRate: Int,
        ): ShortArray {
            if (sourceRate == targetRate) {
                return ShortArray(input.size) { i ->
                    (input[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                }
            }
            val ratio = targetRate.toDouble() / sourceRate
            val outLen = (input.size * ratio).toInt().coerceAtLeast(1)
            val out = ShortArray(outLen)
            for (i in 0 until outLen) {
                val srcPos = i / ratio
                val i0 = srcPos.toInt().coerceIn(0, input.lastIndex)
                val i1 = (i0 + 1).coerceAtMost(input.lastIndex)
                val frac = srcPos - i0
                val sample = input[i0] * (1 - frac) + input[i1] * frac
                out[i] = (sample.coerceIn(-1f, 1f) * 32767f).toInt().toShort()
            }
            return out
        }
    }
}
