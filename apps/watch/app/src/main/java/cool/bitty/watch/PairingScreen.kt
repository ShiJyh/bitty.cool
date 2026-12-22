package cool.bitty.watch

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text


/**
 * Pairing with a Bitty server, until the watch is: its address typed on the
 * watch's keyboard, then the code to type in Bitty's console (Settings →
 * Watches), shown until it's typed there.
 */
@Composable
fun PairingScreen(step: PairingStep?, heldFor: String?, onPair: (String) -> Unit, onCancel: () -> Unit) {
    var typing by rememberSaveable { mutableStateOf(false) }
    var typed by rememberSaveable { mutableStateOf("") }
    if (typing) {
        TypeIn(
            stringResource(R.string.ui_pair_address),
            typed,
            done = {
                typing = false
                typed = it
                onPair(it)
            },
            cancel = { typing = false },
            address = true,
        )
        return
    }
    ScreenScaffold {
        Column(
            Modifier.fillMaxSize().padding(horizontal = 28.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            when (step) {
                is PairingStep.Code -> {
                    Text(stringResource(R.string.ui_pair_code), color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
                    Text(
                        step.code.chunked(3).joinToString(" "),
                        color = Cream,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 30.sp,
                        textAlign = TextAlign.Center,
                    )
                    FilledTonalButton(onClick = onCancel, label = { Text(stringResource(R.string.ui_cancel)) })
                }
                PairingStep.Asking -> Text(stringResource(R.string.ui_pair_asking), color = Faint, textAlign = TextAlign.Center)
                else -> {
                    Text(stringResource(R.string.ui_pair_title), color = Cream, textAlign = TextAlign.Center, style = MaterialTheme.typography.titleSmall)
                    Text(
                        (step as? PairingStep.Failed)?.why ?: stringResource(R.string.ui_pair_help),
                        color = Faint,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Button(onClick = { typing = true }, label = { Text(stringResource(R.string.ui_address_button)) })
                    if (heldFor != null) {
                        // the server forgot this watch: what it recorded waits for that server
                        Text(
                            stringResource(R.string.ui_held_recordings, heldFor.removePrefix("https://").trimEnd('/')),
                            color = Faint,
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}

/** Unpairing, asked first: the watch forgets its server and key. */
@Composable
fun UnpairScreen(home: String?, unpair: () -> Unit, cancel: () -> Unit) {
    ScreenScaffold {
        Column(
            Modifier.fillMaxSize().padding(horizontal = 28.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                stringResource(R.string.ui_confirm_unpair, home?.removePrefix("https://")?.trimEnd('/') ?: stringResource(R.string.ui_this_bitty)),
                color = Cream,
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodyMedium,
            )
            Text(
                stringResource(R.string.ui_recordings_deleted),
                color = Faint,
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodySmall,
            )
            Button(onClick = unpair, label = { Text(stringResource(R.string.ui_forget)) })
            FilledTonalButton(onClick = cancel, label = { Text(stringResource(R.string.ui_keep)) })
        }
    }
}
