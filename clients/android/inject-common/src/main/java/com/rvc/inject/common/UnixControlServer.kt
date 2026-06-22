package com.rvc.inject.common

import android.net.LocalServerSocket
import android.net.LocalSocket
import android.net.LocalSocketAddress
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.PrintWriter

/**
 * App-side control socket: receives enable/disable from inject module,
 * sends SHM fd and stats on request.
 */
class UnixControlServer(
    private val scope: CoroutineScope,
    private val onEnable: (target: String) -> Unit,
    private val onDisable: () -> Unit,
    private val onStatsRequest: () -> String,
    private val onShmRequest: (LocalSocket) -> Unit,
) {
    private var serverJob: Job? = null
    private var serverSocket: LocalServerSocket? = null

    fun start() {
        serverJob = scope.launch(Dispatchers.IO) {
            serverSocket = LocalServerSocket(IpcProtocol.CONTROL_SOCKET_NAME)
            while (isActive) {
                val client = serverSocket?.accept() ?: break
                launch { handleClient(client) }
            }
        }
    }

    private fun handleClient(socket: LocalSocket) {
        socket.use { s ->
            val reader = BufferedReader(InputStreamReader(s.inputStream))
            val writer = PrintWriter(s.outputStream, true)
            var line: String?
            while (reader.readLine().also { line = it } != null) {
                val msg = IpcProtocol.decodeControl(line!!)
                when (msg.cmd) {
                    IpcProtocol.CMD_ENABLE -> {
                        onEnable(msg.target.ifBlank { "org.telegram.messenger" })
                        writer.println("""{"ok":true}""")
                    }
                    IpcProtocol.CMD_DISABLE -> {
                        onDisable()
                        writer.println("""{"ok":true}""")
                    }
                    IpcProtocol.CMD_STATS -> {
                        writer.println(onStatsRequest())
                    }
                    IpcProtocol.CMD_SHM_READY -> {
                        onShmRequest(s)
                        writer.println("""{"ok":true}""")
                    }
                    else -> writer.println("""{"ok":false,"error":"unknown"}""")
                }
            }
        }
    }

    fun stop() {
        serverJob?.cancel()
        try {
            serverSocket?.close()
        } catch (_: Exception) {
        }
        serverSocket = null
    }
}
