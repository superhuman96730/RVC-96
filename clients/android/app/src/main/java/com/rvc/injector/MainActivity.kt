package com.rvc.injector

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.rvc.injector.service.RvcInjectorService
import com.rvc.injector.service.SessionState
import com.rvc.injector.stream.StreamProtocol

class MainActivity : ComponentActivity() {
    private var service: RvcInjectorService? = null
    private val bound = mutableStateOf(false)

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            service = (binder as RvcInjectorService.LocalBinder).service()
            bound.value = true
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            service = null
            bound.value = false
        }
    }

    private val permLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ -> }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestPerms()
        val intent = Intent(this, RvcInjectorService::class.java)
        ContextCompat.startForegroundService(this, intent)
        bindService(intent, connection, Context.BIND_AUTO_CREATE)

        setContent {
            MaterialTheme {
                val isBound by bound
                val state = if (isBound) {
                    service?.state?.collectAsState()?.value ?: SessionState()
                } else {
                    SessionState()
                }
                InjectorScreen(
                    state = state,
                    onStart = { host, port, pitch, inject ->
                        service?.startSession(host, port, pitch, inject)
                    },
                    onStop = { service?.stopSession() },
                    onInjectToggle = { service?.setInjectEnabled(it) },
                )
            }
        }
    }

    override fun onDestroy() {
        unbindService(connection)
        super.onDestroy()
    }

    private fun requestPerms() {
        val perms = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) {
            perms.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        permLauncher.launch(perms.toTypedArray())
    }
}

@Composable
private fun InjectorScreen(
    state: SessionState,
    onStart: (host: String, port: Int, pitch: Int, inject: Boolean) -> Unit,
    onStop: () -> Unit,
    onInjectToggle: (Boolean) -> Unit,
) {
    var host by remember { mutableStateOf("192.168.0.10") }
    var port by remember { mutableStateOf(StreamProtocol.DEFAULT_PORT.toString()) }
    var pitch by remember { mutableStateOf("0") }
    var injectMode by remember { mutableStateOf(true) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("RVC Telegram Inject (experimental)", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Requires rooted device + LSPosed module. " +
                "Start GPU server with --profile telegram.",
            style = MaterialTheme.typography.bodySmall,
        )
        OutlinedTextField(
            value = host,
            onValueChange = { host = it },
            label = { Text("Server host") },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = port,
            onValueChange = { port = it },
            label = { Text("Port") },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = pitch,
            onValueChange = { pitch = it },
            label = { Text("Pitch") },
            modifier = Modifier.fillMaxWidth(),
        )
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Telegram inject mode")
            Switch(checked = injectMode, onCheckedChange = { injectMode = it })
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                onStart(host, port.toIntOrNull() ?: StreamProtocol.DEFAULT_PORT, pitch.toIntOrNull() ?: 0, injectMode)
            }) { Text("Start") }
            Button(onClick = onStop) { Text("Stop") }
        }
        if (state.connected) {
            Row {
                Text("Inject to Telegram")
                Switch(checked = state.injectEnabled, onCheckedChange = onInjectToggle)
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
        Text("Connected: ${state.connected}")
        Text("infer_ms: ${state.inferMs ?: "-"}")
        Text("dropped_blocks: ${state.droppedBlocks ?: "-"}")
        Text("inject underruns: ${state.underruns ?: "-"}")
        state.error?.let { Text("Error: $it", color = MaterialTheme.colorScheme.error) }
    }
}
