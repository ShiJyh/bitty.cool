package cool.bitty.watch

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import kotlinx.coroutines.launch

/** Manual, RAM-only recognition. No text goes to the assistant until Send. */
@Composable
internal fun VoiceDraftScreen(bitty: Bitty, talk: Talk, onCancel: () -> Unit, onSend: (VoiceDraft.Review) -> Unit, onAutoListen: () -> Unit) {
    val scope = rememberCoroutineScope()
    val now by rememberUpdatedState(talk)
    var hold by remember { mutableStateOf<VoiceHold?>(null) }
    var recognizing by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<VoiceDraft?>(null) }
    fun start(): VoiceHold? {
        if (hold != null || now.paused || now.busy || now.approval != null || !bitty.shown) return null
        val started = VoiceHold()
        hold = started
        result = null
        scope.launch {
            try {
                result = bitty.voiceDraft(started) { recognizing = true }
            } finally {
                hold = null
                recognizing = false
            }
        }
        return started
    }
    fun cancel() {
        hold?.cancel()
        bitty.cancelVoiceCapture()
        onCancel()
    }
    BackHandler(onBack = ::cancel)
    DisposableEffect(Unit) {
        onDispose {
            hold?.cancel()
            bitty.cancelVoiceCapture()
        }
    }
    val list = rememberTransformingLazyColumnState()
    val review = result as? VoiceDraft.Review
    val error = when (result) {
        VoiceDraft.NoSpeech -> R.string.ptt_no_speech
        VoiceDraft.NoMicrophone -> R.string.ptt_no_mic
        VoiceDraft.NoWorker -> R.string.ptt_no_worker
        VoiceDraft.RecognitionFailed -> R.string.ptt_failed
        VoiceDraft.Cancelled -> R.string.ptt_cancelled
        else -> null
    }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list, modifier = Modifier.fillMaxSize(), contentPadding = padding,
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(stringResource(R.string.ptt_title)) } }
            if (review != null) {
                item { Text(review.text, modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp), color = Cream, textAlign = TextAlign.Center) }
                item {
                    Button(
                        onClick = { if (!now.paused && !now.busy && bitty.shown && now.approval == null) onSend(review) },
                        enabled = !talk.paused && !talk.busy && talk.approval == null,
                        label = { Text(stringResource(R.string.ptt_send)) },
                    )
                }
                item {
                    FilledTonalButton(onClick = { result = null }, label = { Text(stringResource(R.string.ptt_retry)) })
                }
            } else {
                item {
                    Text(
                        stringResource(
                            when {
                                recognizing -> R.string.ptt_recognizing
                                hold != null -> R.string.ptt_recording
                                talk.paused -> R.string.ptt_paused
                                else -> error ?: R.string.ptt_helper
                            }
                        ),
                        textAlign = TextAlign.Center,
                        color = Faint,
                        modifier = Modifier.padding(horizontal = 8.dp),
                    )
                }
                if (!recognizing) item {
                    // A touch press starts, release finalises; a cancelled
                    // gesture (scroll/swipe away) throws away the capture.
                    // TalkBack has an alternative start/stop action.
                    val label = stringResource(if (hold != null) R.string.ptt_release else R.string.ptt_hold)
                    val enabled = !talk.paused && (hold != null || !talk.busy)
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .heightIn(min = 54.dp)
                            .background(
                                if (hold != null) MaterialTheme.colorScheme.tertiary
                                else if (enabled) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.surfaceContainer,
                                RoundedCornerShape(26.dp),
                            )
                            .semantics {
                                role = Role.Button
                                onClick {
                                    val active = hold
                                    if (active != null) active.release() else start()
                                    enabled
                                }
                            }
                            .pointerInput(Unit) {
                                detectTapGestures(onPress = {
                                    val active = start()
                                    if (active != null) {
                                        try {
                                            if (tryAwaitRelease()) active.release()
                                            else {
                                                active.cancel()
                                                bitty.cancelVoiceCapture()
                                            }
                                        } catch (e: kotlinx.coroutines.CancellationException) {
                                            active.cancel()
                                            bitty.cancelVoiceCapture()
                                            throw e
                                        }
                                    }
                                })
                            }
                            .padding(horizontal = 8.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(label, color = if (hold != null) MaterialTheme.colorScheme.onTertiary else if (enabled) MaterialTheme.colorScheme.onPrimary else Faint)
                    }
                }
                if (hold == null) item {
                    FilledTonalButton(
                        onClick = onAutoListen,
                        enabled = !talk.paused && !talk.busy,
                        label = { Text(stringResource(R.string.ptt_auto)) },
                    )
                }
            }
            item {
                FilledTonalButton(onClick = ::cancel, label = { Text(stringResource(R.string.ptt_cancel)) })
            }
        }
    }
}
