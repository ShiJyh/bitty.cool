package cool.bitty.watch

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.ButtonDefaults
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.OutlinedButton
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.SwitchButton
import androidx.wear.compose.material3.Text


/**
 * Bitty's own commands: a list, an off one outlined, each opened with a tap
 * (switch it on or off, what it runs, edit its phrases, delete it). Her proposals
 * come first, to approve or turn down. A proposal runs nothing until it's
 * approved. The command itself is changed on the console.
 */
@Composable
fun CommandsPage(known: Known, actions: CommandActions) {
    var opened by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { actions.refresh() }
    val proposal = known.proposals.firstOrNull { it.id == opened }
    val approved = known.approved.firstOrNull { it.id == opened }
    if (proposal != null || approved != null) {
        BackHandler { opened = null }
        CommandDetail(proposal ?: approved!!, isProposal = proposal != null, actions) { opened = null }
        return
    }
    val list = rememberTransformingLazyColumnState()
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(stringResource(R.string.ui_commands)) } }
            if (known.proposals.isEmpty() && known.approved.isEmpty()) {
                item {
                    Hint(
                        stringResource(R.string.ui_no_commands),
                    )
                }
            }
            if (known.proposals.isNotEmpty()) item { Section(stringResource(R.string.ui_to_approve)) }
            known.proposals.forEach { proposed ->
                item(key = "proposal ${proposed.id}") {
                    FilledTonalButton(
                        onClick = { opened = proposed.id },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(proposed.name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        secondaryLabel = { Text(stringResource(R.string.ui_bitty_proposal)) },
                    )
                }
            }
            if (known.approved.isNotEmpty() && known.proposals.isNotEmpty()) item { Section(stringResource(R.string.ui_bittys)) }
            known.approved.forEach { command ->
                item(key = "approved ${command.id}") {
                    val label: @Composable RowScope.() -> Unit = {
                        Text(command.name, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    val open = { opened = command.id }
                    if (command.enabled) {
                        FilledTonalButton(open, Modifier.fillMaxWidth(), label = label)
                    } else {
                        OutlinedButton(open, Modifier.fillMaxWidth(), label = label, secondaryLabel = { Text(stringResource(R.string.ui_off)) })
                    }
                }
            }
        }
    }
}

/** What a command is called on the watch: the first thing the user says for it. */
private val Proposed.name: String
    get() = saidAs.firstOrNull()?.replaceFirstChar { it.uppercase() } ?: description

/** What the page can do, all through Bitty. */
class CommandActions(
    val refresh: () -> Unit,
    val approve: (String) -> Unit,
    val remove: (String) -> Unit,
    val enable: (String, Boolean) -> Unit,
    val rephrase: (String, String) -> Unit,
)

@Composable
private fun CommandDetail(command: Proposed, isProposal: Boolean, actions: CommandActions, close: () -> Unit) {
    val list = rememberTransformingLazyColumnState()
    var deleting by remember { mutableStateOf(false) }
    var editing by rememberSaveable { mutableStateOf(false) }
    if (editing) {
        // what the editor opened with: a refresh meanwhile doesn't make it "changed"
        val shown = rememberSaveable { Commands.typed(command.saidAs) }
        TypeIn(
            stringResource(R.string.ui_edit_phrases),
            shown,
            done = {
                editing = false
                if (it != shown) actions.rephrase(command.id, it)
            },
            cancel = { editing = false },
        )
        return
    }
    // what an approved command runs, when asked for (a proposal always shows it)
    var showing by rememberSaveable { mutableStateOf(false) }
    val others = command.saidAs.drop(1)
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(command.name, textAlign = TextAlign.Center) } }
            item { Hint(command.description) }
            if (isProposal) {
                if (others.isNotEmpty()) item { Hint(stringResource(R.string.ui_also_phrases, others.joinToString(" · "))) }
                item { What(command.command) }
                item {
                    Button(onClick = { actions.approve(command.id); close() }, modifier = Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.ui_approve)) })
                }
                item {
                    FilledTonalButton(onClick = { actions.remove(command.id); close() }, modifier = Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.ui_no)) })
                }
            } else {
                item {
                    SwitchButton(
                        checked = command.enabled,
                        onCheckedChange = { actions.enable(command.id, it) },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(if (command.enabled) stringResource(R.string.ui_on) else stringResource(R.string.ui_off)) },
                    )
                }
                item {
                    FilledTonalButton(
                        onClick = { editing = true },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(stringResource(R.string.ui_phrases)) },
                        secondaryLabel = {
                            Text(command.saidAs.joinToString(" · "), maxLines = 2, overflow = TextOverflow.Ellipsis)
                        },
                    )
                }
                item {
                    FilledTonalButton(
                        onClick = { showing = !showing },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(if (showing) stringResource(R.string.ui_hide_command) else stringResource(R.string.ui_show_command)) },
                    )
                }
                if (showing) item { What(command.command) }
                item {
                    // two taps: the first asks, and only then is it red
                    FilledTonalButton(
                        onClick = {
                            if (deleting) {
                                actions.remove(command.id)
                                close()
                            } else {
                                deleting = true
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        colors = if (deleting) {
                            ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                        } else {
                            ButtonDefaults.filledTonalButtonColors(contentColor = MaterialTheme.colorScheme.error)
                        },
                        label = { Text(if (deleting) stringResource(R.string.ui_delete_again) else stringResource(R.string.ui_delete)) },
                    )
                }
                item { Hint(stringResource(R.string.ui_edit_on_console)) }
            }
        }
    }
}

/** The shell command itself, small, on a panel of its own. */
@Composable
private fun What(command: String) {
    Text(
        command,
        Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(16.dp))
            .padding(horizontal = 12.dp, vertical = 8.dp),
        color = Faint,
        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
    )
}

@Composable
private fun Section(name: String) {
    Text(name, Modifier.fillMaxWidth().padding(top = 8.dp), color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelSmall)
}

@Composable
private fun Hint(text: String) {
    Text(text, color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
}
