package cool.bitty.watch

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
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
    val chinese = androidx.compose.ui.platform.LocalConfiguration.current.locales[0].language == "zh" || talk.secondLanguage == "zh"
    val sentences = remember { toRead(talk.wakeWords.firstOrNull() ?: DEFAULT_NAMES[0], talk.secondLanguage == "hi", chinese) }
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
            item { ListHeader { Text(stringResource(R.string.ui_learn_voice)) } }
            when (step) {
                Step.Learned -> {
                    item { Hint(stringResource(R.string.ui_learned_hint)) }
                    item { Button(onClick = onDone, modifier = Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.ui_done)) }) }
                }
                Step.Failed -> {
                    item { Hint(stringResource(R.string.ui_learn_retry)) }
                    item {
                        Button(
                            onClick = { clips.clear(); at = 0; step = Step.Ready },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text(stringResource(R.string.ui_again)) },
                        )
                    }
                }
                // the microphone stays closed while she's paused; learning
                // from what was already read needs none
                else -> if (talk.paused && step != Step.Learning) {
                    item { Hint(stringResource(R.string.ui_paused_learn)) }
                } else {
                    item {
                        Hint(
                            if (missed) stringResource(R.string.ui_missed_read) else stringResource(R.string.ui_read_sentence, at + 1, sentences.size),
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
                                        Step.Listening -> stringResource(R.string.ui_recording)
                                        Step.Learning -> stringResource(R.string.ui_learning)
                                        else -> stringResource(R.string.ui_read_it)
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
private fun toRead(name: String, hindi: Boolean, chinese: Boolean) = if (chinese) listOf(
    "$name，明天早上我的日程有哪些？",
    "把卧室的灯关掉，九点提醒我。",
    "$name，明天的天气怎么样？",
    "帮我检查一下服务器是否正常运行。",
    "提醒我今天晚上去买东西。",
) else listOf(
    "$name, what's on my calendar for tomorrow morning?",
    "Turn off the bedroom light and remind me at nine.",
    if (hindi) "$name, kal subah ka weather kaisa rahega?" else "$name, what's the weather going to be like tomorrow?",
    "I was wondering if the server is up. Can you check?",
    if (hindi) "Mujhe yaad dilana ki shaam ko groceries leni hain." else "Remind me to pick up groceries this evening.",
)
