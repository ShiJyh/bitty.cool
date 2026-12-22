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
import androidx.compose.ui.text.font.FontFamily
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
                item(key = waits.ref) {
                    FilledTonalButton(
                        onClick = { actions.open(waits.ref) },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("#${waits.id} ${approvalHeading(waits)}", maxLines = 2, overflow = TextOverflow.Ellipsis) },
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
    // Confirmation belongs to this exact request, including its contents.
    var confirming by remember(item.ref, item.title, item.text, item.fields, item.actions) { mutableStateOf<ChamberAction?>(null) }

    fun send(action: String) {
        // Disable duplicate taps even before Compose redraws the button.
        if (sending || item.actions.none { it.id == action }) return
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

    fun perform(action: ChamberAction) {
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

    // Keep the detail position while confirming or typing, so Back returns to the reviewed content.
    val list = key(item.ref) { rememberTransformingLazyColumnState() }
    confirming?.let { action ->
        BackHandler { confirming = null }
        ApprovalConfirmation(
            item,
            action,
            onCancel = { confirming = null },
            onConfirm = {
                confirming = null
                perform(action)
            },
        )
        return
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

    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            val localizedHeading = item.kind != "question" || item.fields.size != 1
            item { ListHeader { Text(approvalHeading(item), textAlign = TextAlign.Center) } }
            // Keep IDs, source, project, session and original tool names readable:
            // in a round display a single ellipsized line isn't enough to approve.
            val source = listOf("#${item.id}", item.origin).filter { it.isNotBlank() }.joinToString(" · ")
            detailRows("origin", source, null)
            detailRows("project", item.project, R.string.approval_project)
            detailRows("session", item.session, R.string.approval_session)
            if (localizedHeading && approvalTitleResource(item.heading) != null) {
                item {
                    val heading = stringResource(approvalTitleResource(item.heading)!!)
                    if (heading != item.heading) Hint(stringResource(R.string.approval_original_title, item.heading))
                }
            }
            if (item.text.isNotEmpty()) {
                val parts = approvalTextParts(item.text)
                if (item.kind == "permission" && approvalWarningResource(item.text) != null) {
                    item { Hint(stringResource(approvalWarningResource(item.text)!!)) }
                }
                item { Hint(stringResource(R.string.approval_original_details)) }
                parts.forEachIndexed { index, part ->
                    if (parts.size > 1) item(key = "detail-$index") {
                        Hint(stringResource(R.string.approval_detail_page, index + 1, parts.size))
                    }
                    item(key = "body-$index") {
                        // No ellipsis/maxLines. Preserve every character the server supplied.
                        Text(
                            part,
                            Modifier.fillMaxWidth(0.92f).background(Panel, RoundedCornerShape(10.dp)).padding(8.dp),
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = if (item.kind == "permission") FontFamily.Monospace else FontFamily.Default,
                        )
                    }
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
                        if (!sending) {
                            if (requiresApprovalConfirmation(item.kind, action)) confirming = action
                            else perform(action)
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

/**
 * An explicit second tap in a separate card confirms a decision, never a swipe.
 * Briefly disable the confirm button to avoid an accidental double tap from
 * the previous card carrying through. Back/Cancel makes no server request.
 */
@Composable
private fun ApprovalConfirmation(
    item: ChamberItem,
    action: ChamberAction,
    onCancel: () -> Unit,
    onConfirm: () -> Unit,
) {
    val list = rememberTransformingLazyColumnState()
    var ready by remember(item.ref, action.id) { mutableStateOf(false) }
    LaunchedEffect(item.ref, action.id) {
        delay(CONFIRM_MS)
        ready = true
    }
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(stringResource(if (action.refuses) R.string.approval_confirm_deny else R.string.approval_confirm_action), textAlign = TextAlign.Center) } }
            item { Hint(approvalHeading(item)) }
            item { Hint("#${item.id} · ${item.origin}") }
            item { Hint(stringResource(if (action.refuses) R.string.approval_deny_explanation else R.string.approval_allow_explanation)) }
            item {
                FilledTonalButton(
                    onClick = onCancel,
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text(stringResource(R.string.approval_review_again)) },
                )
            }
            item {
                Button(
                    onClick = {
                        if (ready) {
                            ready = false
                            onConfirm()
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = ready,
                    colors = if (action.refuses) ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                        contentColor = MaterialTheme.colorScheme.onErrorContainer,
                    ) else ButtonDefaults.buttonColors(),
                    label = { Text(stringResource(R.string.approval_confirm_button, localizedActionLabel(action))) },
                )
            }
        }
    }
}

private const val CONFIRM_MS = 500L

/** Render source information as wrapped rows, not cropped metadata. */
private fun TransformingLazyColumnScope.detailRows(key: String, value: String, label: Int?) {
    if (value.isBlank()) return
    if (label != null) item(key = "${key}-label") { Hint(stringResource(label)) }
    approvalTextParts(value).forEachIndexed { index, text ->
        item(key = "$key-$index") {
            Text(text, Modifier.fillMaxWidth(0.9f), color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelSmall)
        }
    }
}

/** Known titles only. Unknown titles are user/server data and must stay intact. */
internal fun approvalTitleResource(title: String): Int? = when (title) {
    "Allow exec_command?", "Allow shell_command?", "Allow Bash?" -> R.string.approval_execute_command
    "Allow apply_patch?" -> R.string.approval_apply_patch
    "Allow write_stdin?" -> R.string.approval_terminal_input
    "Allow read_file?", "Allow Read?" -> R.string.approval_read_file
    "Allow Write?", "Allow Edit?" -> R.string.approval_edit_file
    "A question" -> R.string.approval_question
    "Questions" -> R.string.approval_questions
    "Done" -> R.string.approval_done
    "Failed" -> R.string.approval_failed
    else -> null
}

/** Server-side refusal warnings are exact-known phrases, never translated freeform commands. */
internal fun approvalWarningResource(text: String): Int? = when (text) {
    "The command was too long to send whole: answer it on the computer.",
    "The command is too long to show here: answer it on the computer." -> R.string.approval_review_on_computer
    else -> null
}

/** Notifications lack a kind field. An approval-like title only changes its presentation. */
internal fun isApprovalNoticeTitle(title: String): Boolean =
    title.startsWith("Allow ") && title.endsWith("?")

@Composable
private fun approvalHeading(item: ChamberItem): String {
    if (item.kind == "question" && item.fields.size == 1) return item.heading
    val id = approvalTitleResource(item.heading)
    return if (id == null) item.heading else stringResource(id)
}

/** Only server-issued approval/denial actions are confirmed; ordinary answers aren't reinterpreted. */
internal fun requiresApprovalConfirmation(kind: String, action: ChamberAction): Boolean =
    action.id in setOf("once", "approve", "run") || (kind == "permission" && action.refuses)

/**
 * Bounded, contiguous pieces avoid a huge lazy item on a tiny circular display.
 * Prefer splitting at a real newline, preserving it; never trim or alter the
 * supplied command. Code point boundaries keep non-BMP characters intact.
 */
internal fun approvalTextParts(text: String, maxCodePoints: Int = 72, maxLines: Int = 4): List<String> {
    require(maxCodePoints > 0 && maxLines > 0)
    if (text.isEmpty()) return emptyList()
    val result = mutableListOf<String>()
    var start = 0
    while (start < text.length) {
        var end = start
        var points = 0
        var newlines = 0
        var lastNewline = -1
        while (end < text.length && points < maxCodePoints && newlines < maxLines) {
            val ch = text.codePointAt(end)
            end += Character.charCount(ch)
            points++
            if (ch == '\n'.code) {
                newlines++
                lastNewline = end
            }
        }
        if (end < text.length && newlines < maxLines && lastNewline > start) end = lastNewline
        result += text.substring(start, end)
        start = end
    }
    return result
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
