package cool.bitty.watch

import android.speech.tts.Voice
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.RadioButton
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import cool.bitty.watch.voice.labels

/** The watch's voices in a language (`title` names it); picking one, Bitty
 * says hello in it. `current` is the one she speaks with. */
@Composable
fun VoicePicker(title: String, current: String?, load: suspend () -> List<Voice>, onPick: (String) -> Unit) {
    val list = rememberTransformingLazyColumnState()
    var voices by remember { mutableStateOf<List<Voice>?>(null) }
    // the title names the language: asked again when the console changes it
    LaunchedEffect(title) {
        voices = null
        voices = load()
    }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(title) } }
            val offered = voices
            when {
                offered == null -> item { Hint(stringResource(R.string.ui_starting_voices)) }
                offered.isEmpty() -> item { Hint(stringResource(R.string.ui_no_network_voices)) }
                else -> {
                    val named = labels(offered)
                    offered.forEachIndexed { index, voice ->
                        item(key = voice.name) {
                            RadioButton(
                                // none picked yet: she speaks with the first
                                selected = voice.name == current || (index == 0 && offered.none { it.name == current }),
                                onSelect = { onPick(voice.name) },
                                modifier = Modifier.fillMaxWidth(),
                                label = { Text(named.getValue(voice.name)) },
                            )
                        }
                    }
                }
            }
        }
    }
}

/** The worker's voices (id, name, about); picking one, Bitty says hello in it.
 * `current` is the one she speaks with, the first when none was picked. */
@Composable
fun WorkerVoicePicker(
    title: String,
    current: String?,
    load: suspend () -> List<Triple<String, String, String>>,
    onPick: (String) -> Unit,
) {
    val list = rememberTransformingLazyColumnState()
    var voices by remember { mutableStateOf<List<Triple<String, String, String>>?>(null) }
    // the title names the language: asked again when the console changes it
    LaunchedEffect(title) {
        voices = null
        voices = load()
    }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(title) } }
            val offered = voices
            when {
                offered == null -> item { Hint(stringResource(R.string.ui_asking_worker)) }
                offered.isEmpty() -> item { Hint(stringResource(R.string.ui_worker_voice_error)) }
                else -> offered.forEachIndexed { index, (id, name, about) ->
                    item(key = id) {
                        RadioButton(
                            selected = id == current || (index == 0 && offered.none { it.first == current }),
                            onSelect = { onPick(id) },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text(name) },
                            secondaryLabel = { Text(about) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun Hint(text: String) {
    Text(text, color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
}
