package cool.bitty.watch

import android.content.Intent
import android.provider.Settings
import android.widget.Toast
import java.text.DateFormat
import java.util.Date
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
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
fun SettingsPage(talk: Talk, known: Known, onPause: (Boolean) -> Unit, onOpen: (Opened) -> Unit) = SettingsList(stringResource(R.string.ui_settings)) {
    item {
        Switch(stringResource(R.string.ui_pause), talk.paused, onPause, if (talk.paused) stringResource(R.string.ui_pause_on) else stringResource(R.string.ui_pause_off))
    }
    item {
        Row(stringResource(R.string.ui_conversation), listOfNotNull(stringResource(R.string.ui_replies_spoken).takeIf { talk.speak }, stringResource(R.string.ui_followups_short).takeIf { talk.keepListening && talk.connected.hermes })
            .joinToString(", ").ifEmpty { stringResource(R.string.ui_replies_shown) }) { onOpen(Opened.Conversation) }
    }
    item {
        Row(stringResource(R.string.ui_languages_voices), listOfNotNull(stringResource(R.string.ui_english), Languages.of(Languages.effectiveSecond(talk.secondLanguage))?.let { localizedLanguageName(it) }).joinToString(stringResource(R.string.ui_and_separator))) {
            onOpen(Opened.Languages)
        }
    }
    if (talk.connected.listening || talk.connected.worker) item {
        Row(
            stringResource(R.string.ui_listening_settings),
            listOfNotNull(
                stringResource(R.string.ui_all_day).takeIf { talk.ambient },
                stringResource(R.string.ui_her_name).takeIf { talk.wake },
                stringResource(R.string.ui_only_my_voice_short).takeIf { talk.onlyMe },
            ).joinToString(", ").ifEmpty { stringResource(R.string.ui_only_when_opened) }.replaceFirstChar(Char::uppercase),
        ) { onOpen(Opened.Listening) }
    }
    item {
        Row(stringResource(R.string.ui_pages), Pages.shown(talk.pages, talk.connected).map { localizedPageName(it) }.joinToString(", ").ifEmpty { stringResource(R.string.ui_face_only) }) {
            onOpen(Opened.Pages)
        }
    }
    item {
        Row(
            stringResource(R.string.ui_commands),
            when {
                known.proposals.isNotEmpty() -> stringResource(R.string.ui_commands_pending, known.proposals.size)
                known.approved.isNotEmpty() -> stringResource(R.string.ui_commands_approved, known.approved.size)
                else -> stringResource(R.string.ui_made_instant)
            },
        ) { onOpen(Opened.Commands) }
    }
    item {
        Row(stringResource(R.string.ui_connection), if (talk.outdated) stringResource(R.string.ui_update_app) else talk.home?.removePrefix("https://")?.trimEnd('/').orEmpty()) {
            onOpen(Opened.Connection)
        }
    }
}

@Composable
fun ConversationSettings(bitty: Bitty, talk: Talk) = SettingsList(stringResource(R.string.ui_conversation)) {
    item { Switch(stringResource(R.string.ui_speak_replies), talk.speak, bitty::setSpeak, if (talk.speak) null else stringResource(R.string.ui_shown_only)) }
    // a follow-up goes only to Hermes
    if (talk.connected.hermes) item {
        Switch(stringResource(R.string.ui_followups), talk.keepListening, bitty::setKeepListening, stringResource(R.string.ui_followups_hint))
    }
    item {
        FilledTonalButton(
            onClick = bitty::clearChat,
            modifier = Modifier.fillMaxWidth(),
            enabled = talk.chat.isNotEmpty(),
            label = { Text(stringResource(R.string.ui_clear_chat)) },
        )
    }
}

@Composable
fun LanguageSettings(talk: Talk, onOpen: (Opened) -> Unit) = SettingsList(stringResource(R.string.ui_languages_voices)) {
    val second = Languages.of(Languages.effectiveSecond(talk.secondLanguage))
    val worker = talk.connected.worker && talk.speakOn == WORKER
    item {
        Row(stringResource(R.string.ui_second_language), second?.let { localizedLanguageName(it) } ?: stringResource(R.string.ui_none)) { onOpen(Opened.SecondLanguage) }
    }
    item {
        Hint(
            second?.let { stringResource(R.string.ui_second_language_hint, localizedLanguageName(it)) }
                ?: stringResource(R.string.ui_add_language),
        )
    }
    item { Group(stringResource(R.string.ui_english)) }
    if (worker) item { Row(stringResource(R.string.ui_voice), talk.workerVoice?.let(::kokoroName) ?: stringResource(R.string.ui_default)) { onOpen(Opened.WorkerVoice) } }
    item {
        Row(if (worker) stringResource(R.string.ui_watch_voice) else stringResource(R.string.ui_voice), talk.voice?.let(::voiceLabel) ?: stringResource(R.string.ui_default)) { onOpen(Opened.Voice) }
    }
    if (second != null) {
        item { Group(localizedLanguageName(second)) }
        if (talk.secondLanguage == null) item { Hint(stringResource(R.string.ui_system_language_hint)) }
        if (talk.secondLanguage != null && worker) item {
            Row(stringResource(R.string.ui_voice), (talk.workerVoiceSecond ?: second.workerVoice).let(::kokoroName)) { onOpen(Opened.WorkerVoiceSecond) }
        }
        if (talk.secondLanguage != null) item {
            Row(if (worker) stringResource(R.string.ui_watch_voice) else stringResource(R.string.ui_voice), talk.voiceSecond?.let(::voiceLabel) ?: stringResource(R.string.ui_default)) {
                onOpen(Opened.VoiceSecond)
            }
        }
    }
    if (worker) item { Hint(stringResource(R.string.ui_worker_voice_fallback)) }
}

@Composable
fun SecondLanguagePicker(talk: Talk, onPick: (String?) -> Unit) = SettingsList(stringResource(R.string.ui_second_language)) {
    item {
        RadioButton(
            selected = talk.secondLanguage == null,
            onSelect = { onPick(null) },
            modifier = Modifier.fillMaxWidth(),
            label = { Text(stringResource(if (Languages.effectiveSecond(null) == "zh") R.string.ui_follow_system else R.string.ui_none)) },
            secondaryLabel = { Text(stringResource(if (Languages.effectiveSecond(null) == "zh") R.string.ui_english_chinese else R.string.ui_english_only)) },
        )
    }
    Languages.SECOND.filter { it.code != "zh" || talk.connected.mandarin }.forEach { language ->
        item(key = language.code) {
            RadioButton(
                selected = talk.secondLanguage == language.code,
                onSelect = { onPick(language.code) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(localizedLanguageName(language)) },
            )
        }
    }
}

@Composable
fun ListeningSettings(bitty: Bitty, talk: Talk, onOpen: (Opened) -> Unit) = SettingsList(stringResource(R.string.ui_listening_settings)) {
    if (talk.connected.listening) item {
        Switch(stringResource(R.string.ui_listen_all_day), talk.ambient, bitty::setAmbient, stringResource(R.string.ui_transcript_hint))
    }
    // the worker's ears confirm each call
    if (talk.connected.worker) item {
        Switch(
            stringResource(R.string.ui_answer_to_name),
            talk.wake,
            bitty::setWake,
            if (talk.hearOn == WORKER) talk.wakeWords.joinToString(", ") { "“$it”" } else stringResource(R.string.ui_worker_hearing_required),
        )
    }
    item {
        Switch(
            stringResource(R.string.ui_only_my_voice),
            talk.onlyMe,
            // learned first: till then there's no voice to tell
            { on -> if (on && !talk.voiceLearned) onOpen(Opened.LearnVoiceThenOn) else bitty.setOnlyMe(on) },
            when {
                talk.voiceLearned -> stringResource(R.string.ui_when_called)
                talk.onlyMe -> stringResource(R.string.ui_learn_first)
                else -> stringResource(R.string.ui_learns_voice)
            },
        )
    }
    item { Row(if (talk.voiceLearned) stringResource(R.string.ui_learn_voice_again) else stringResource(R.string.ui_learn_voice), stringResource(R.string.ui_read_five)) { onOpen(Opened.LearnVoice) } }
    item { Hint(stringResource(R.string.ui_console_names)) }
}

/** The pages between her face and settings: each on or off, moved earlier
 * with a tap. The console can drag them. */
@Composable
fun PagesSettings(bitty: Bitty, talk: Talk) = SettingsList(stringResource(R.string.ui_pages)) {
    val order = talk.pages
    Pages.rows(order).forEachIndexed { at, (page, on) ->
        val there = page != Pages.AGENTS || talk.connected.agents
        item(key = page) {
            Switch(localizedPageName(page), on, { bitty.setPages(Pages.turned(order, page, it)) }, if (there) null else stringResource(R.string.ui_not_connected))
        }
        if (on && at > 0) item(key = "$page-up") {
            FilledTonalButton(
                onClick = { bitty.setPages(Pages.earlier(order, page)) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(stringResource(R.string.ui_move_page_earlier, localizedPageName(page))) },
            )
        }
    }
    item { Hint(stringResource(R.string.ui_page_order)) }
}

@Composable
fun ConnectionSettings(bitty: Bitty, talk: Talk, onOpen: (Opened) -> Unit) {
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(LiveMessages.enabled(context)) }
    val status by LiveMessages.status.collectAsState()
    var preferPush by remember { mutableStateOf(LiveMessages.prefersPush(context)) }
    val pushState by LiveMessages.pushState.collectAsState()
    val pollInterval by LiveMessages.intervalSeconds.collectAsState()
    val diagnostic by LiveDiagnostics.state.collectAsState()
    var shareMetrics by remember { mutableStateOf(LiveDiagnostics.sharing(context)) }
    androidx.compose.runtime.LaunchedEffect(context) {
        LiveDiagnostics.load(context)
        LiveDiagnostics.sample(context)
    }
    SettingsList(stringResource(R.string.ui_connection)) {
        item { Group(stringResource(R.string.bg_title)) }
        item {
            Switch(stringResource(R.string.bg_switch), enabled, { on ->
                enabled = on
                LiveMessages.setEnabled(context, on)
            }, if (!enabled) stringResource(R.string.bg_off) else if (status == LiveMessages.Status.Live) stringResource(R.string.bg_live, pollInterval) else stringResource(when (status) {
                LiveMessages.Status.Off -> R.string.bg_off
                LiveMessages.Status.Connecting -> R.string.bg_connecting
                LiveMessages.Status.Live -> R.string.bg_live
                LiveMessages.Status.Legacy -> R.string.bg_legacy
                LiveMessages.Status.Offline -> R.string.bg_offline
                LiveMessages.Status.Unauthorized -> R.string.bg_unauthorized
                LiveMessages.Status.Push -> R.string.bg_recovery_slow
                LiveMessages.Status.PushWaiting -> R.string.bg_push_pending
            }))
        }
        if (LiveMessages.selectable(context)) {
            item {
                Switch(stringResource(R.string.bg_use_ntfy), preferPush, { on ->
                    preferPush = on
                    LiveMessages.setPushMode(context, on)
                }, stringResource(if (preferPush) R.string.bg_push_mode else R.string.bg_off))
            }
            if (preferPush) {
                item { Hint(stringResource(when (pushState) {
                    LiveMessages.PushState.Missing -> R.string.bg_push_missing
                    LiveMessages.PushState.Waiting -> R.string.bg_push_waiting
                    LiveMessages.PushState.Registered -> R.string.bg_push_registered
                    LiveMessages.PushState.Verified -> R.string.bg_push_active
                })) }
                item { Hint(stringResource(if (enabled) R.string.bg_recovery_enabled else R.string.bg_recovery_disabled)) }
                item {
                    FilledTonalButton(
                        modifier = Modifier.fillMaxWidth(),
                        onClick = { bitty.refreshPushTransport(); LiveMessages.startIfWanted(context) },
                        label = { Text(stringResource(R.string.bg_push_retry)) },
                    )
                }
            }
            item { Hint(stringResource(R.string.bg_push_hint)) }
        }
        item { Hint(stringResource(R.string.bg_hint)) }
        item {
            FilledTonalButton(
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    val intent = Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                        .putExtra(Settings.EXTRA_CHANNEL_ID, LiveMessagesService.CHANNEL)
                    try { context.startActivity(intent) }
                    catch (_: android.content.ActivityNotFoundException) {
                        Toast.makeText(context, R.string.diag_channel_unavailable, Toast.LENGTH_SHORT).show()
                    }
                },
                label = { Text(stringResource(R.string.diag_notification_settings)) },
            )
        }
        item { Hint(stringResource(R.string.diag_channel_hint)) }
        item { Group(stringResource(R.string.diag_title)) }
        item { Hint(stringResource(R.string.diag_last_ok, diagnostic.lastSuccessAt.takeIf { it > 0 }?.let { DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(Date(it)) } ?: stringResource(R.string.diag_no_data))) }
        item { Hint(stringResource(R.string.diag_checks, diagnostic.ok, diagnostic.fail)) }
        item {
            Hint(stringResource(R.string.diag_latency, diagnostic.lastLatencyMs?.let { stringResource(R.string.diag_ms, it) } ?: stringResource(R.string.diag_no_data)))
        }
        item {
            Hint(stringResource(R.string.diag_device_battery, diagnostic.batteryPct?.let { stringResource(R.string.diag_pct, it) } ?: stringResource(R.string.diag_no_data),
                if (diagnostic.charging) stringResource(R.string.diag_charging) else ""))
        }
        item {
            Hint(stringResource(R.string.diag_drain, diagnostic.drainPerHour()?.let { stringResource(R.string.diag_rate, it) } ?: stringResource(R.string.diag_waiting)))
        }
        item { Hint(stringResource(R.string.diag_battery_hint)) }
        item {
            Switch(stringResource(R.string.diag_share), shareMetrics, { on ->
                shareMetrics = on
                LiveDiagnostics.setSharing(context, on)
            }, stringResource(R.string.diag_share_hint))
        }

        if (talk.connected.worker) {
            item { Group(stringResource(R.string.ui_worker)) }
            item {
                Switch(stringResource(R.string.ui_server_hearing), talk.hearOn == WORKER, { bitty.setHearOn(if (it) WORKER else WATCH) },
                    if (talk.hearOn == WORKER) null else stringResource(R.string.ui_watch_hears))
            }
            item {
                Switch(stringResource(R.string.ui_server_speaking), talk.speakOn == WORKER, { bitty.setSpeakOn(if (it) WORKER else WATCH) },
                    if (talk.speakOn == WORKER) null else stringResource(R.string.ui_watch_speaks))
            }
        }
        item { Hint(stringResource(if (talk.connected.worker) R.string.ui_hearing_choice_hint else R.string.ui_watch_hearing_only_hint)) }
        item { Group(stringResource(R.string.ui_paired_with)) }
        item {
            FilledTonalButton(
                onClick = { onOpen(Opened.Unpair) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(talk.home?.removePrefix("https://")?.trimEnd('/').orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                secondaryLabel = { Text(if (talk.outdated) stringResource(R.string.ui_update_app) else stringResource(R.string.ui_forget_pair)) },
            )
        }
        item { Group(stringResource(R.string.ui_this_app)) }
        item { Row(stringResource(R.string.ui_notices), stringResource(R.string.ui_models_libraries)) { onOpen(Opened.Notices) } }
    }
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
    SettingsList(stringResource(R.string.ui_notices)) {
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
