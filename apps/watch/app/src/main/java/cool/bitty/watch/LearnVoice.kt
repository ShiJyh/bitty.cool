package cool.bitty.watch

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import kotlinx.coroutines.launch

/**
 * Learning the user's voice: they read a few sentences to the watch, one at
 * a time, said as they speak to her (with her first name, and two mixed with
 * Hindi when that's their second language), and Bitty makes their voice print from
 * them, on the watch ([cool.bitty.watch.voice.OwnVoice]).
 */
@Composable
fun LearnVoice(talk: Talk, bitty: Bitty, onLearned: () -> Unit, onDone: () -> Unit) {
    // as the settings were when it opened: what's read doesn't change midway
    val sentences = remember { toRead(talk.wakeWords.firstOrNull() ?: DEFAULT_NAMES[0], talk.secondLanguage == "hi") }
    val list = rememberTransformingLazyColumnState()
    val scope = rememberCoroutineScope()
    val clips = remember { mutableStateListOf<ByteArray>() }
    var at by remember { mutableIntStateOf(0) }
    var step by remember { mutableStateOf(Step.Ready) }
    // the last try heard nothing: said, so the same sentence again isn't a puzzle
    var missed by remember { mutableStateOf(false) }
    // Pause, here or from the console, ends it (Bitty stops the sentence being
    // read, which comes back null): what was read so far is dropped, and it
    // starts over once she's back
    LaunchedEffect(talk.paused, step) {
        if (talk.paused && step == Step.Ready) {
            clips.clear()
            at = 0
            missed = false
        }
    }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text("Learn my voice") } }
            when (step) {
                Step.Learned -> {
                    item { Hint("Learned. With Only my voice on, she answers only you when called or overheard.") }
                    item { Button(onClick = onDone, modifier = Modifier.fillMaxWidth(), label = { Text("Done") }) }
                }
                Step.Failed -> {
                    item { Hint("That didn't work. Read them again, somewhere quiet.") }
                    item {
                        Button(
                            onClick = { clips.clear(); at = 0; step = Step.Ready },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text("Again") },
                        )
                    }
                }
                // the microphone stays closed while she's paused; learning
                // from what was already read needs none
                else -> if (talk.paused && step != Step.Learning) {
                    item { Hint("I'm paused. Turn Pause off to teach me your voice.") }
                } else {
                    item {
                        Hint(
                            if (missed) "I didn't hear that. Read it again, a little louder." else "${at + 1} of ${sentences.size}: read it aloud, as you'd talk to her.",
                        )
                    }
                    item { Text("“${sentences[at]}”", modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center) }
                    item {
                        Button(
                            enabled = step == Step.Ready,
                            onClick = {
                                step = Step.Listening
                                scope.launch {
                                    val clip = bitty.readAloud()
                                    missed = clip == null
                                    when {
                                        clip == null -> step = Step.Ready // nothing heard: the same sentence again
                                        at + 1 < sentences.size -> {
                                            clips += clip
                                            at++
                                            step = Step.Ready
                                        }
                                        else -> {
                                            clips += clip
                                            step = Step.Learning
                                            val learned = bitty.learnVoice(clips.toList())
                                            if (learned) onLearned()
                                            step = if (learned) Step.Learned else Step.Failed
                                        }
                                    }
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                            label = {
                                Text(
                                    when (step) {
                                        Step.Listening -> "Listening…"
                                        Step.Learning -> "Learning…"
                                        else -> "Read it"
                                    },
                                )
                            },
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

private enum class Step { Ready, Listening, Learning, Learned, Failed }

/** Five of a few seconds each, as the user speaks to her: `name` hers,
 * two mixed with Hindi when that's their second language (the others are
 * English: a voice print is the voice, whatever's said). */
private fun toRead(name: String, hindi: Boolean) = listOf(
    "$name, what's on my calendar for tomorrow morning?",
    "Turn off the bedroom light and remind me at nine.",
    if (hindi) "$name, kal subah ka weather kaisa rahega?" else "$name, what's the weather going to be like tomorrow?",
    "I was wondering if the server is up. Can you check?",
    if (hindi) "Mujhe yaad dilana ki shaam ko groceries leni hain." else "Remind me to pick up groceries this evening.",
)
