package com.rvc.inject.common

/**
 * High-level API used by the inject module to pull PCM from SharedMemory.
 */
class InjectRingBuffer(private val ring: SharedMemoryRing) {

    private val scratch = ShortArray(IpcProtocol.DEFAULT_FRAME_SAMPLES * 2)

    fun readFrame(frameSamples: Int = IpcProtocol.DEFAULT_FRAME_SAMPLES): ShortArray {
        val out = ShortArray(frameSamples)
        ring.readInto(out, frameSamples)
        return out
    }

    /** Fill [dest] at [offset] with S16 bytes for AudioRecord.read() hooks. */
    fun readBytes(dest: ByteArray, offset: Int, sizeBytes: Int): Int {
        val samplesNeeded = sizeBytes / 2
        val read = ring.readInto(scratch, samplesNeeded)
        var bi = offset
        for (i in 0 until samplesNeeded) {
            val s = scratch[i]
            dest[bi++] = (s.toInt() and 0xFF).toByte()
            dest[bi++] = ((s.toInt() shr 8) and 0xFF).toByte()
        }
        return samplesNeeded * 2
    }

    fun stats(): IpcProtocol.Stats = ring.stats()

    fun isEnabled(): Boolean = ring.header().enabled
}
