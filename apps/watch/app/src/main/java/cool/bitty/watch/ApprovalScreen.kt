package cool.bitty.watch

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.ButtonDefaults
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.TextButton
import cool.bitty.watch.face.Face
import cool.bitty.watch.face.FaceView
import cool.bitty.watch.face.Mood
import cool.bitty.watch.hermes.RunEvent
import kotlinx.coroutines.delay

/**
 * The assistant (`assistant`, by its name) asks for an OK: Bitty's asking
 * face, what it wants to do, the command itself, and big buttons. "This
 * session" is behind one more tap, and "always" is never offered from a
 * wrist. While an answer is on its way, the buttons wait.
 */
@Composable
fun ApprovalScreen(approval: Approval, face: Face?, assistant: String, onAnswer: (RunEvent.Approval, String) -> Unit) {
    // a new question starts at the top; an answer is for the question shown
    val list = key(approval.request) { rememberTransformingLazyColumnState() }
    val answer = { choice: String -> onAnswer(approval.request, choice) }
    var more by remember(approval) { mutableStateOf(false) }
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    // a countdown only when the assistant says when it gives up (not every one does)
    LaunchedEffect(approval) {
        while (approval.deadline != null) {
            now = SystemClock.elapsedRealtime()
            delay(1_000)
        }
    }
    val choices = approval.choices.ifEmpty { listOf("once", "deny") }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            face?.let {
                item { FaceView(it, Mood.Asking, Modifier.size(96.dp)) }
            }
            item { ListHeader { Text(stringResource(R.string.ui_approval_title)) } }
            if (approval.description.isNotBlank()) {
                item { Text(stringResource(R.string.ui_approval_reason, approval.description), textAlign = TextAlign.Center) }
            }
            if (approval.command.isNotBlank()) {
                item {
                    Text(
                        approval.command,
                        Modifier
                            .fillMaxWidth()
                            .background(Panel, RoundedCornerShape(10.dp))
                            .padding(8.dp),
                        fontFamily = FontFamily.Monospace,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            approval.deadline?.let { deadline ->
                val left = ((deadline - now) / 1000).coerceAtLeast(0)
                item {
                    Text(
                        stringResource(R.string.ui_approval_timeout, assistant, left),
                        color = Faint,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
            if ("once" in choices) {
                item {
                    Button(
                        onClick = { answer("once") },
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !approval.sending,
                        label = { Text(stringResource(R.string.ui_allow_once)) },
                    )
                }
            }
            item {
                Button(
                    onClick = { answer("deny") },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = !approval.sending,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                        contentColor = MaterialTheme.colorScheme.onErrorContainer,
                    ),
                    label = { Text(stringResource(R.string.ui_deny)) },
                )
            }
            if ("session" in choices) {
                item {
                    if (more) {
                        FilledTonalButton(
                            onClick = { answer("session") },
                            modifier = Modifier.fillMaxWidth(),
                            enabled = !approval.sending,
                            label = { Text(stringResource(R.string.ui_allow_session)) },
                        )
                    } else {
                        TextButton(onClick = { more = true }, Modifier.fillMaxWidth()) { Text(stringResource(R.string.ui_more)) }
                    }
                }
            }
        }
    }
}
