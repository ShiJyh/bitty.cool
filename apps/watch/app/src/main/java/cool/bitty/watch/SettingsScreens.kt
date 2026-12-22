package cool.bitty.watch

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnScope
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.RadioButton
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.SwitchButton
import androidx.wear.compose.material3.Text
import cool.bitty.watch.voice.voiceLabel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** What Settings opens over the pages; each a screen of its own. */
enum class Opened {
    Conversation, Languages, SecondLanguage, Listening, Pages, Connection,
    Voice, WorkerVoice, VoiceSecond, WorkerVoiceSecond,
    Commands, Typing, Unpair, LearnVoice, LearnVoiceThenOn, Notices,
}

/** Settings, as a phone's: a short list, each row saying where it stands
 * and opening its own screen; but Pause, first, a switch on the list itself,
 * so going private is one tap. */
@Composable
fun SettingsPage(talk: Talk, known: Known, onPause: (Boolean) -> Unit, onOpen: (Opened) -> Unit) = SettingsList("Settings") {
    item {
        Switch("Pause", talk.paused, onPause, if (talk.paused) "Not listening or speaking" else "Mic and voice off, settings kept")
    }
    item {
        Row("Conversation", listOfNotNull("Replies spoken".takeIf { talk.speak }, "follow-ups".takeIf { talk.keepListening && talk.connected.hermes })
            .joinToString(", ").ifEmpty { "Replies shown only" }) { onOpen(Opened.Conversation) }
    }
    item {
        Row("Languages & voices", listOfNotNull("English", Languages.of(talk.secondLanguage)?.name).joinToString(" and ")) {
            onOpen(Opened.Languages)
        }
    }
    if (talk.connected.listening || talk.connected.worker) item {
        Row(
            "Listening",
            listOfNotNull(
                "all day".takeIf { talk.ambient },
                "her name".takeIf { talk.wake },
                "only my voice".takeIf { talk.onlyMe },
            ).joinToString(", ").ifEmpty { "Only when opened" }.replaceFirstChar(Char::uppercase),
        ) { onOpen(Opened.Listening) }
    }
    item {
        Row("Pages", Pages.shown(talk.pages, talk.connected).joinToString(", ") { Pages.ALL.getValue(it) }.ifEmpty { "Her face only" }) {
            onOpen(Opened.Pages)
        }
    }
    item {
        Row(
            "Commands",
            when {
                known.proposals.isNotEmpty() -> "${known.proposals.size} to approve"
                known.approved.isNotEmpty() -> "${known.approved.size} of Bitty's"
                else -> "Made instant"
            },
        ) { onOpen(Opened.Commands) }
    }
    item {
        Row("Watch & server", if (talk.outdated) "Update this app" else talk.home?.removePrefix("https://")?.trimEnd('/').orEmpty()) {
            onOpen(Opened.Connection)
        }
    }
}

@Composable
fun ConversationSettings(bitty: Bitty, talk: Talk) = SettingsList("Conversation") {
    item { Switch("Speak replies", talk.speak, bitty::setSpeak, if (talk.speak) null else "Shown only") }
    // a follow-up goes only to Hermes
    if (talk.connected.hermes) item {
        Switch("Follow-ups", talk.keepListening, bitty::setKeepListening, "Listens again after answers, wrist up")
    }
    item {
        FilledTonalButton(
            onClick = bitty::clearChat,
            modifier = Modifier.fillMaxWidth(),
            enabled = talk.chat.isNotEmpty(),
            label = { Text("Clear chat") },
        )
    }
}

@Composable
fun LanguageSettings(talk: Talk, onOpen: (Opened) -> Unit) = SettingsList("Languages & voices") {
    val second = Languages.of(talk.secondLanguage)
    val worker = talk.connected.worker && talk.speakOn == WORKER
    item {
        Row("Second language", second?.name ?: "None") { onOpen(Opened.SecondLanguage) }
    }
    item {
        Hint(
            second?.let { "She answers in the one you speak: English, ${it.name} or the two mixed." }
                ?: "Add one you speak to her too, and she answers in it.",
        )
    }
    item { Group("English") }
    if (worker) item { Row("Voice", talk.workerVoice?.let(::kokoroName) ?: "The default") { onOpen(Opened.WorkerVoice) } }
    item {
        Row(if (worker) "Watch voice" else "Voice", talk.voice?.let(::voiceLabel) ?: "The default") { onOpen(Opened.Voice) }
    }
    if (second != null) {
        item { Group(second.name) }
        if (worker) item {
            Row("Voice", (talk.workerVoiceSecond ?: second.workerVoice).let(::kokoroName)) { onOpen(Opened.WorkerVoiceSecond) }
        }
        item {
            Row(if (worker) "Watch voice" else "Voice", talk.voiceSecond?.let(::voiceLabel) ?: "The default") {
                onOpen(Opened.VoiceSecond)
            }
        }
    }
    if (worker) item { Hint("The watch voice speaks when the worker doesn't answer.") }
}

@Composable
fun SecondLanguagePicker(talk: Talk, onPick: (String?) -> Unit) = SettingsList("Second language") {
    item {
        RadioButton(
            selected = talk.secondLanguage == null,
            onSelect = { onPick(null) },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("None") },
            secondaryLabel = { Text("English only") },
        )
    }
    Languages.SECOND.forEach { language ->
        item(key = language.code) {
            RadioButton(
                selected = talk.secondLanguage == language.code,
                onSelect = { onPick(language.code) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(language.name) },
            )
        }
    }
}

@Composable
fun ListeningSettings(bitty: Bitty, talk: Talk, onOpen: (Opened) -> Unit) = SettingsList("Listening") {
    if (talk.connected.listening) item {
        Switch("Listen all day", talk.ambient, bitty::setAmbient, "For the day's transcript")
    }
    // the worker's ears confirm each call
    if (talk.connected.worker) item {
        Switch(
            "Answer to her name",
            talk.wake,
            bitty::setWake,
            if (talk.hearOn == WORKER) talk.wakeWords.joinToString(", ") { "“$it”" } else "Needs the worker's hearing",
        )
    }
    item {
        Switch(
            "Only my voice",
            talk.onlyMe,
            // learned first: till then there's no voice to tell
            { on -> if (on && !talk.voiceLearned) onOpen(Opened.LearnVoiceThenOn) else bitty.setOnlyMe(on) },
            when {
                talk.voiceLearned -> "When called or overheard"
                talk.onlyMe -> "Learn it: till then, only taps"
                else -> "Learns your voice first"
            },
        )
    }
    item { Row(if (talk.voiceLearned) "Learn my voice again" else "Learn my voice", "Read five sentences") { onOpen(Opened.LearnVoice) } }
    item { Hint("Her names are set on the console.") }
}

/** The pages between her face and settings: each on or off, moved earlier
 * with a tap. The console can drag them. */
@Composable
fun PagesSettings(bitty: Bitty, talk: Talk) = SettingsList("Pages") {
    val order = talk.pages
    Pages.rows(order).forEachIndexed { at, (page, on) ->
        val there = page != Pages.AGENTS || talk.connected.agents
        item(key = page) {
            Switch(Pages.ALL.getValue(page), on, { bitty.setPages(Pages.turned(order, page, it)) }, if (there) null else "Not connected")
        }
        if (on && at > 0) item(key = "$page-up") {
            FilledTonalButton(
                onClick = { bitty.setPages(Pages.earlier(order, page)) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Move ${Pages.ALL.getValue(page)} earlier") },
            )
        }
    }
    item { Hint("Her face is always first, Settings last.") }
}

@Composable
fun ConnectionSettings(bitty: Bitty, talk: Talk, onOpen: (Opened) -> Unit) = SettingsList("Watch & server") {
    if (talk.connected.worker) {
        item { Group("Worker") }
        item {
            Switch("Hear with it", talk.hearOn == WORKER, { bitty.setHearOn(if (it) WORKER else WATCH) },
                if (talk.hearOn == WORKER) null else "The watch hears instead")
        }
        item {
            Switch("Speak with it", talk.speakOn == WORKER, { bitty.setSpeakOn(if (it) WORKER else WATCH) },
                if (talk.speakOn == WORKER) null else "The watch speaks instead")
        }
    }
    item { Group("Paired with") }
    item {
        FilledTonalButton(
            onClick = { onOpen(Opened.Unpair) },
            modifier = Modifier.fillMaxWidth(),
            label = { Text(talk.home?.removePrefix("https://")?.trimEnd('/').orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis) },
            secondaryLabel = { Text(if (talk.outdated) "Update this app" else "Forget, pair again") },
        )
    }
    item { Group("This app") }
    item { Row("Notices", "Models and libraries it ships") { onOpen(Opened.Notices) } }
}

/** The models and libraries the app ships, with their licences (`assets/notices.txt`). */
@Composable
fun Notices() {
    val context = LocalContext.current
    val paragraphs by produceState(emptyList<String>()) {
        value = withContext(Dispatchers.IO) {
            context.assets.open(NOTICES).use { it.reader().readText() }.split("\n\n").map(String::trim).filter(String::isNotEmpty)
        }
    }
    SettingsList("Notices") {
        items(paragraphs.size) { Text(paragraphs[it], style = MaterialTheme.typography.bodySmall) }
    }
}

private const val NOTICES = "notices.txt"

/** A Kokoro voice's name from its id: af_heart is "Heart". */
private fun kokoroName(id: String) = id.substringAfterLast('_').replaceFirstChar(Char::uppercase)

@Composable
private fun SettingsList(title: String, content: TransformingLazyColumnScope.() -> Unit) {
    val list = rememberTransformingLazyColumnState()
    ScreenScaffold(scrollState = list) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(title) } }
            content()
        }
    }
}

/** A row that opens a screen, saying where it stands. */
@Composable
private fun Row(label: String, state: String, onClick: () -> Unit) {
    FilledTonalButton(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        label = { Text(label) },
        secondaryLabel = { Text(state, maxLines = 1, overflow = TextOverflow.Ellipsis) },
    )
}

@Composable
private fun Switch(label: String, checked: Boolean, onChange: (Boolean) -> Unit, about: String? = null) {
    SwitchButton(
        checked = checked,
        onCheckedChange = onChange,
        modifier = Modifier.fillMaxWidth(),
        label = { Text(label) },
        secondaryLabel = about?.let { { Text(it) } },
    )
}

/** A group's name, small and faint above its rows. */
@Composable
private fun Group(name: String) {
    Text(name, modifier = Modifier.fillMaxWidth(), color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelSmall)
}

@Composable
private fun Hint(text: String) {
    Text(text, modifier = Modifier.fillMaxWidth(), color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
}
