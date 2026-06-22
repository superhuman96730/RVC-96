package com.rvc.inject.common

import android.net.LocalSocket
import android.net.LocalSocketAddress
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.PrintWriter

/** LSPosed module side: connect to app control socket. */
object UnixControlClient {

    fun sendEnable(target: String = "org.telegram.messenger"): Boolean =
        sendCommand(IpcProtocol.encodeControl(IpcProtocol.CMD_ENABLE, target))

    fun sendDisable(): Boolean =
        sendCommand(IpcProtocol.encodeControl(IpcProtocol.CMD_DISABLE))

    fun requestStats(): String? {
        return sendCommandWithResponse(IpcProtocol.encodeControl(IpcProtocol.CMD_STATS))
    }

    fun requestShmFd(): LocalSocket? {
        return try {
            val socket = LocalSocket()
            socket.connect(
                LocalSocketAddress(
                    IpcProtocol.CONTROL_SOCKET_NAME,
                    LocalSocketAddress.Namespace.ABSTRACT,
                ),
            )
            val writer = PrintWriter(socket.outputStream, true)
            writer.println(IpcProtocol.encodeControl(IpcProtocol.CMD_SHM_READY))
            BufferedReader(InputStreamReader(socket.inputStream)).readLine()
            socket
        } catch (_: Exception) {
            null
        }
    }

    private fun sendCommand(json: String): Boolean {
        return sendCommandWithResponse(json)?.contains("\"ok\":true") == true
    }

    private fun sendCommandWithResponse(json: String): String? {
        return try {
            LocalSocket().use { socket ->
                socket.connect(
                    LocalSocketAddress(
                        IpcProtocol.CONTROL_SOCKET_NAME,
                        LocalSocketAddress.Namespace.ABSTRACT,
                    ),
                )
                val writer = PrintWriter(socket.outputStream, true)
                writer.println(json)
                BufferedReader(InputStreamReader(socket.inputStream)).readLine()
            }
        } catch (_: Exception) {
            null
        }
    }
}
