package cool.bitty.watch

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.ButtonDefaults
import androidx.wear.compose.material3.CheckboxButton
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.OutlinedButton
import androidx.wear.compose.material3.RadioButton
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import kotlinx.coroutines.delay
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive


/** What the Agents screens ask of Bitty. */
class ChamberActions(
    val refresh: () -> Unit,
    /** Opens item `ref` (null: the list). */
    val open: (ref: String?) -> Unit,
    /** The user's answers so far to item `ref`. */
    val draft: (ref: String) -> SnapshotStateMap<String, JsonElement>,
    /** Answers an item; `after` gets what was done ("allowed", "sent"), or
     * null and why it wasn't. */
    val answer: (
        item: ChamberItem, action: String, values: Map<String, JsonElement>, after: (done: String?, failed: String?) -> Unit,
    ) -> Unit,
)

/**
 * What the coding agents (OpenChamber, Claude Code, Codex) wait on the user
 * for: the page after the chat, a stack, each opened with a tap and gone once
 * answered. A notification opens its item straight away. `leave` once the
 * last is answered.
 */
@Composable
fun ChamberPage(waiting: Waiting, opened: String?, actions: ChamberActions, leave: () -> Unit) {
    var done by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { actions.refresh() }
    done?.let { what ->
        Done(what)
        LaunchedEffect(what) {
            delay(DONE_MS)
            done = null
            // back where the user was, unless something else waits
            if (waiting.items.isEmpty()) leave()
        }
        return
    }
    // by ref: a card never opens a newer item that got the same number
    val item = waiting.items.firstOrNull { it.ref == opened }
    // a notification's item answered meanwhile: once the server has said so, said
    // for a moment, then the list
    if (opened != null && item == null && waiting.fetched) {
        LaunchedEffect(opened) {
            delay(GONE_MS)
            actions.open(null)
        }
    }
    if (item != null) {
        BackHandler { actions.open(null) }
        ChamberCard(item, actions) { what ->
            actions.open(null)
            done = what
        }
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
            item { ListHeader { Text(stringResource(R.string.ui_agents)) } }
            if (waiting.reachable == false) {
                item { Hint(stringResource(R.string.ui_openchamber_unreachable)) }
            }
            if (opened != null && !waiting.fetched) {
                item { Hint(stringResource(R.string.ui_asking_home)) }
            } else if (opened != null) {
                item { Hint(stringResource(R.string.ui_already_answered)) }
            } else if (waiting.items.isEmpty()) {
                item { Hint(stringResource(R.string.ui_nothing_waiting)) }
            }
            waiting.items.forEach { waits ->
                item(key = waits.id) {
                    FilledTonalButton(
                        onClick = { actions.open(waits.ref) },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("#${waits.id} ${waits.heading}", maxLines = 2, overflow = TextOverflow.Ellipsis) },
                        secondaryLabel = {
                            Text(listOf(waits.origin, waits.project, waits.session).filter { it.isNotBlank() }.joinToString(" · "),
                                maxLines = 1, overflow = TextOverflow.Ellipsis)
                        },
                    )
                }
            }
        }
    }
}

/**
 * One item: who asks and what, its fields, and its buttons. A lone choice is
 * answered by tapping it; anything typed goes through the keyboard (its mic
 * key for speech). While the answer is on its way, the buttons wait.
 */
@Composable
private fun ChamberCard(item: ChamberItem, actions: ChamberActions, answered: (String) -> Unit) {
    val values = remember(item.ref) { actions.draft(item.ref) }
    var typing by remember(item.ref) { mutableStateOf<ChamberField?>(null) }
    var sending by remember(item.ref) { mutableStateOf(false) }
    var problem by remember(item.ref) { mutableStateOf<String?>(null) }
    // a button that needs words first (Reply) waits for them, then sends
    var then by remember(item.ref) { mutableStateOf<String?>(null) }

    fun send(action: String) {
        sending = true
        problem = null
        actions.answer(item, action, values.toMap()) { done, failed ->
            sending = false
            if (done != null) answered(done) else problem = failed
        }
    }

    // a secret still to type before Run (or Send) can go
    fun missingSecret() = item.fields.firstOrNull {
        it.type == "secret" && (values[it.key] as? JsonPrimitive)?.content.isNullOrEmpty()
    }

    typing?.let { field ->
        val secret = field.type == "secret"
        key(item.ref, field.key) {
            TypeIn(
                field.label,
                // a secret starts empty: what was typed is never shown back
                if (secret) "" else (values[field.key] as? JsonPrimitive)?.content.orEmpty(),
                done = { typed ->
                    values[field.key] = JsonPrimitive(typed)
                    typing = null
                    then?.let { action ->
                        val next = missingSecret()
                        if (next != null) typing = next else { then = null; send(action) }
                    }
                },
                cancel = { typing = null; then = null },
                secret = secret,
            )
        }
        return
    }

    // each item opens at its top
    val list = key(item.ref) { rememberTransformingLazyColumnState() }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            // who asks and where first: the same card means another thing from
            // Claude Code on another computer than from OpenChamber
            item {
                Text(
                    listOf("#${item.id}", item.origin).filter { it.isNotBlank() }.joinToString(" · "),
                    Modifier.fillMaxWidth(0.8f),
                    color = Faint,
                    textAlign = TextAlign.Center,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.labelSmall,
                )
            }
            val where = listOf(item.project, item.session).filter { it.isNotBlank() }.joinToString(" · ")
            if (where.isNotBlank()) {
                item {
                    Text(
                        where,
                        Modifier.fillMaxWidth(0.8f),
                        color = Faint,
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
            item { ListHeader { Text(item.heading, textAlign = TextAlign.Center) } }
            if (item.text.isNotBlank()) {
                item {
                    Text(
                        item.text,
                        Modifier.fillMaxWidth().background(Panel, RoundedCornerShape(10.dp)).padding(8.dp),
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            item.fields.filter { it.key != "reply" }.forEach { field ->
                val labelled = field.label != item.heading
                val onType = {
                    typing = field
                    if (item.oneTap) then = "send"
                }
                fieldItems(field, values, labelled, enabled = !sending, oneTap = item.oneTap, onType = onType) {
                    send("send")
                }
            }
            if (item.fields.any { it.key == "reply" }) {
                (values["reply"] as? JsonPrimitive)?.content?.let { reply ->
                    item { Text("“$reply”", color = Faint, textAlign = TextAlign.Center) }
                }
            }
            problem?.let { item { Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center) } }
            item.actions.forEach { action ->
                if (item.oneTap && action.id == "send") return@forEach
                item(key = "action ${action.id}") {
                    val onClick = {
                        val secret = if (action.refuses) null else missingSecret()
                        when {
                            action.id == "reply" && values["reply"] == null -> {
                                then = "reply"
                                typing = item.fields.first { it.key == "reply" }
                            }
                            secret != null -> {
                                then = action.id
                                typing = secret
                            }
                            else -> send(action.id)
                        }
                    }
                    when {
                        action.refuses -> Button(
                            onClick = onClick,
                            modifier = Modifier.fillMaxWidth(),
                            enabled = !sending,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MaterialTheme.colorScheme.errorContainer,
                                contentColor = MaterialTheme.colorScheme.onErrorContainer,
                            ),
                            label = { Text(localizedActionLabel(action)) },
                        )
                        action.neutral -> OutlinedButton(
                            onClick = onClick,
                            modifier = Modifier.fillMaxWidth(),
                            enabled = !sending,
                            label = { Text(localizedActionLabel(action)) },
                        )
                        else -> Button(
                            onClick = onClick,
                            modifier = Modifier.fillMaxWidth(),
                            enabled = !sending,
                            label = { Text(if (sending) stringResource(R.string.ui_sending) else localizedActionLabel(action)) },
                        )
                    }
                }
            }
        }
    }
}

/** A field's rows: its label, then its options (or what was typed). */
private fun TransformingLazyColumnScope.fieldItems(
    field: ChamberField,
    values: MutableMap<String, JsonElement>,
    labelled: Boolean,
    enabled: Boolean,
    oneTap: Boolean,
    onType: () -> Unit,
    answer: () -> Unit,
) {
    if (labelled) {
        item(key = "label ${field.key}") {
            Text(field.label, Modifier.padding(top = 6.dp), textAlign = TextAlign.Center, style = MaterialTheme.typography.titleSmall)
        }
    }
    when {
        // a tap answers: big buttons, like an approval's
        field.type == "choice" && oneTap -> field.options.forEach { option ->
            item(key = "${field.key} ${option.value}") {
                FilledTonalButton(
                    onClick = {
                        values[field.key] = JsonPrimitive(option.value)
                        answer()
                    },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = enabled,
                    label = { Text(option.label) },
                    secondaryLabel = option.description.takeIf { it.isNotBlank() }?.let { { Text(it, maxLines = 2) } },
                )
            }
        }
        field.type == "choice" -> field.options.forEach { option ->
            item(key = "${field.key} ${option.value}") {
                val chosen = (values[field.key] as? JsonPrimitive)?.content == option.value
                RadioButton(
                    selected = chosen,
                    onSelect = { values[field.key] = JsonPrimitive(option.value) },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = enabled,
                    label = { Text(option.label) },
                    secondaryLabel = option.description.takeIf { it.isNotBlank() }?.let { { Text(it, maxLines = 2) } },
                )
            }
        }
        field.type == "multi" -> field.options.forEach { option ->
            item(key = "${field.key} ${option.value}") {
                val chosen = (values[field.key] as? JsonArray).orEmpty().map { (it as JsonPrimitive).content }
                CheckboxButton(
                    checked = option.value in chosen,
                    onCheckedChange = { on ->
                        val now = if (on) chosen + option.value else chosen - option.value
                        values[field.key] = JsonArray(now.map(::JsonPrimitive))
                    },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = enabled,
                    label = { Text(option.label) },
                )
            }
        }
    }
    if (field.type == "secret") {
        item(key = "secret ${field.key}") {
            val typed = !(values[field.key] as? JsonPrimitive)?.content.isNullOrEmpty()
            FilledTonalButton(
                onClick = onType,
                modifier = Modifier.fillMaxWidth(),
                enabled = enabled,
                label = { Text(if (typed) "••••••" else stringResource(R.string.ui_type_it)) },
                secondaryLabel = { Text(if (typed) stringResource(R.string.ui_tap_change) else field.placeholder.ifBlank { stringResource(R.string.ui_masked) }) },
            )
        }
    }
    if (field.type in setOf("text", "number") || field.custom) {
        item(key = "type ${field.key}") {
            val typed = (values[field.key] as? JsonPrimitive)?.content
                ?.takeIf { value -> field.options.none { it.value == value } }
            FilledTonalButton(
                onClick = onType,
                modifier = Modifier.fillMaxWidth(),
                enabled = enabled,
                label = { Text(typed ?: if (field.options.isEmpty()) stringResource(R.string.ui_type_say) else stringResource(R.string.ui_something_else)) },
                secondaryLabel = typed?.let { { Text(stringResource(R.string.ui_tap_change)) } }
                    ?: field.placeholder.takeIf { it.isNotBlank() }?.let { { Text(it) } },
            )
        }
    }
}

/** A moment's word that it went: "✓ Allowed". */
@Composable
private fun Done(what: String) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text("✓ ${localizedActionResult(what)}", style = MaterialTheme.typography.titleMedium)
    }
}

private const val DONE_MS = 1_200L
private const val GONE_MS = 4_000L

@Composable
private fun Hint(text: String) {
    Text(text, color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
}
