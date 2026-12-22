package cool.bitty.watch

import android.os.BatteryManager
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.foundation.pager.HorizontalPager
import androidx.wear.compose.foundation.pager.rememberPagerState
import androidx.wear.compose.material3.AnimatedPage
import androidx.wear.compose.material3.AppScaffold
import androidx.wear.compose.material3.FilledIconButton
import androidx.wear.compose.material3.FilledTonalButton
import androidx.wear.compose.material3.FilledTonalIconButton
import androidx.wear.compose.material3.HorizontalPagerScaffold
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.SwitchButton
import androidx.wear.compose.material3.Text
import cool.bitty.watch.face.AmbientClock
import cool.bitty.watch.face.Face
import cool.bitty.watch.face.FaceView
import cool.bitty.watch.face.LOW_BATTERY
import cool.bitty.watch.face.Mood
import cool.bitty.watch.face.PersonalFace
import cool.bitty.watch.face.rememberPersonalFace
import cool.bitty.watch.face.resting
import cool.bitty.watch.voice.voiceLabel
import java.time.LocalTime
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch


/** A notification's OpenChamber item to open, by its ref; `tap` (when it was
 * tapped) tells taps apart, so each is acted on once. */
data class ChamberAsk(val ref: String, val tap: Long)

/**
 * Bitty's screens. Dimmed (ambient), her clock. While Hermes waits for an OK,
 * the approval. Otherwise pages, swiped between: her face, filling the
 * screen; the chat; what OpenChamber waits on (her face asks for it while
 * something does); and settings, from which her voice is picked
 * and her commands approved. Asking her anything from the Home key comes
 * back to the face.
 */
@Composable
fun BittyScreen(
    bitty: Bitty,
    talk: Talk,
    face: Face?,
    showFace: Int,
    showChamber: ChamberAsk?,
    ambient: Boolean,
    time: LocalTime,
    onTalk: () -> Unit,
) {
    MaterialTheme {
        // what's open, the page and a draft outlive the dimmed screen: a
        // wrist lowered mid-question finds it all as it was
        val screens = rememberSaveableStateHolder()
        if (ambient) {
            Box(Modifier.fillMaxSize().background(Color.Black)) {
                face?.let { AmbientClock(it, time, Modifier.fillMaxSize()) }
            }
            return@MaterialTheme
        }
        screens.SaveableStateProvider("awake") {
            AppScaffold(timeText = {}) {
                // the screens opened over the pages, the last on top: Back
                // closes one at a time (kept as names, to outlive a recreation)
                var trail by rememberSaveable { mutableStateOf("") }
                var voiceOpen by remember { mutableStateOf(false) }
                val screens = trail.split(',').filter { it.isNotEmpty() }.map(Opened::valueOf)
                val opened = screens.lastOrNull()
                fun open(screen: Opened) {
                    trail = (screens + screen).joinToString(",")
                }
                fun back() {
                    trail = screens.dropLast(1).joinToString(",")
                }
                fun close() {
                    trail = ""
                }
                val known by bitty.commandsKnown.collectAsState()
                val waiting by bitty.chamberWaiting.collectAsState()
                val chamberOpen by bitty.chamberOpen.collectAsState()
                // Bitty, the chat, OpenChamber when it's connected, settings
                val pager = rememberPagerState { pages(talk).size }
                // a notification's item: its page, opened on it; once per tap,
                // not again on waking from the dimmed screen
                var chamberTapSeen by rememberSaveable { mutableLongStateOf(0L) }
                LaunchedEffect(showChamber) {
                    if (showChamber == null || showChamber.tap == chamberTapSeen) return@LaunchedEffect
                    chamberTapSeen = showChamber.tap
                    // a notification from before its page was turned off: nowhere to open it
                    val at = pages(talk).indexOf(Pages.AGENTS).takeIf { it >= 0 } ?: return@LaunchedEffect
                    bitty.openChamber(showChamber.ref)
                    voiceOpen = false
                    close()
                    pager.scrollToPage(at)
                }
                // back to the face for each new ask from the Home key, not on waking
                var faceShown by rememberSaveable { mutableIntStateOf(showFace) }
                LaunchedEffect(showFace) {
                    if (showFace == faceShown) return@LaunchedEffect
                    faceShown = showFace
                    voiceOpen = false
                    close()
                    pager.animateScrollToPage(0)
                }
                if (opened != null) BackHandler { back() }
                val scope = rememberCoroutineScope()
                val approval = talk.approval
                val pages = pages(talk)
                when {
                    talk.home == null -> PairingScreen(talk.pairing, talk.heldFor, onPair = bitty::pair, onCancel = bitty::cancelPairing)
                    approval != null -> ApprovalScreen(approval, face, talk.connected.assistantName, onAnswer = bitty::approve)
                    voiceOpen -> VoiceDraftScreen(
                        bitty, talk,
                        onCancel = { voiceOpen = false },
                        onSend = { draft -> voiceOpen = false; bitty.askVoiceDraft(draft) },
                        onAutoListen = { voiceOpen = false; onTalk() },
                    )
                    opened == Opened.Unpair -> UnpairScreen(
                        talk.home,
                        unpair = {
                            close()
                            bitty.unpair(discard = true)
                        },
                        cancel = { back() },
                    )
                    opened == Opened.Typing -> TypeIn(
                        stringResource(R.string.ui_ask_bitty),
                        "",
                        done = {
                            close()
                            bitty.ask(it)
                        },
                        cancel = { back() },
                    )
                    opened == Opened.LearnVoice || opened == Opened.LearnVoiceThenOn -> LearnVoice(
                        talk,
                        bitty,
                        // learned for Only my voice: it's switched on, as asked
                        onLearned = { if (opened == Opened.LearnVoiceThenOn) bitty.setOnlyMe(true) },
                        onDone = { back() },
                    )
                    opened == Opened.Conversation -> ConversationSettings(bitty, talk)
                    opened == Opened.Languages -> LanguageSettings(talk, ::open)
                    opened == Opened.SecondLanguage -> SecondLanguagePicker(talk) {
                        bitty.setSecondLanguage(it)
                        back()
                    }
                    opened == Opened.Listening -> ListeningSettings(bitty, talk, ::open)
                    opened == Opened.Pages -> PagesSettings(bitty, talk)
                    opened == Opened.Connection -> ConnectionSettings(bitty, talk, ::open)
                    opened == Opened.Notices -> Notices()
                    opened == Opened.Voice -> VoicePicker(stringResource(R.string.ui_english_voice), talk.voice, load = { bitty.voices() }, onPick = bitty::setVoice)
                    opened == Opened.WorkerVoice -> WorkerVoicePicker(
                        stringResource(R.string.ui_english_voice), talk.workerVoice, load = { bitty.workerVoices() }, onPick = bitty::setWorkerVoice,
                    )
                    // a second language's voices, while there is one (the console may take it away)
                    opened == Opened.VoiceSecond || opened == Opened.WorkerVoiceSecond -> {
                        val second = Languages.of(talk.secondLanguage)
                        when {
                            second == null -> LaunchedEffect(Unit) { back() }
                            opened == Opened.VoiceSecond -> VoicePicker(
                                stringResource(R.string.ui_language_voice, localizedLanguageName(second)), talk.voiceSecond, load = { bitty.voices(second.code) }, onPick = bitty::setVoiceSecond,
                            )
                            else -> WorkerVoicePicker(
                                stringResource(R.string.ui_language_voice, localizedLanguageName(second)),
                                talk.workerVoiceSecond ?: second.workerVoice,
                                load = { bitty.workerVoices(second.code) },
                                onPick = bitty::setWorkerVoiceSecond,
                            )
                        }
                    }
                    opened == Opened.Commands -> CommandsPage(
                        known,
                        CommandActions(
                            refresh = bitty::refreshCommands,
                            approve = bitty::approveCommand,
                            remove = bitty::removeCommand,
                            enable = bitty::enableCommand,
                            rephrase = bitty::rephraseCommand,
                        ),
                    )
                    else -> HorizontalPagerScaffold(pagerState = pager) {
                        // keyed by what each page is, so its state follows it when the order changes
                        HorizontalPager(state = pager, key = { pages.getOrElse(it) { SETTINGS } }) { page ->
                            AnimatedPage(page, pager) {
                                when (pages.getOrElse(page) { SETTINGS }) {
                                    FACE -> FacePage(talk, face, if (Pages.AGENTS in pages(talk)) waiting.items.size else 0, active = pager.currentPage == page, onTap = bitty::tap)
                                    Pages.CHAT -> ChatPage(talk, onTalk = { voiceOpen = true }, onType = { open(Opened.Typing) })
                                    Pages.AGENTS -> ChamberPage(
                                        waiting,
                                        chamberOpen,
                                        ChamberActions(
                                            refresh = bitty::refreshChamber,
                                            open = bitty::openChamber,
                                            draft = bitty::chamberDraft,
                                            answer = bitty::answerChamber,
                                        ),
                                        // the last one answered: back to her face
                                        leave = { scope.launch { pager.animateScrollToPage(0) } },
                                    )
                                    else -> SettingsPage(talk, known, bitty::setPaused, ::open)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

private const val FACE = "face"
private const val SETTINGS = "settings"

/** Her face, then the pages turned on in the user's order (those connected),
 * then settings; keyed by what each page is, so its state follows it when
 * the order changes. */
private fun pages(talk: Talk): List<String> = listOf(FACE) + Pages.shown(talk.pages, talk.connected) + SETTINGS

/**
 * Her face. While she's quiet and OpenChamber waits on the user, she asks for them,
 * with how many wait and that their page is to the right.
 */
@Composable
private fun FacePage(talk: Talk, face: Face?, waiting: Int, active: Boolean, onTap: () -> Unit) {
    // quiet: not in an exchange and nothing under her eyes, whatever mood she
    // rests in (idle, or sleepy after a while)
    val asking = waiting > 0 && !talk.busy && talk.approval == null && talk.caption.isEmpty()
    // her rest by the hour and the battery, looked at each minute while she's shown
    val context = LocalContext.current
    val resting by produceState(Mood.Idle, face) {
        while (true) {
            val battery = context.getSystemService(BatteryManager::class.java)
            val low = !battery.isCharging && battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) <= LOW_BATTERY
            value = resting(face?.manifest?.clock?.night, LocalTime.now(), low)
            delay(60_000L - System.currentTimeMillis() % 60_000L)
        }
    }
    // paused for privacy, she sleeps
    fun rest(mood: Mood?) = if (mood == Mood.Idle) (if (talk.paused) Mood.Sleepy else resting) else mood
    val mood = if (asking) Mood.Asking else rest(talk.mood)!!
    val caption = when {
        asking -> stringResource(R.string.ui_agents_waiting, waiting)
        // until it's updated, every question would fail: said where it's seen
        talk.caption.isEmpty() && talk.outdated && !talk.busy -> stringResource(R.string.ui_update_face)
        else -> talk.caption
    }
    val description = stringResource(R.string.ui_face_state, doing(mood))
    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            // her face is a picture: TalkBack says what she's doing and what a tap does
            .semantics { contentDescription = description }
            .clickable(interactionSource = null, indication = null, onClickLabel = if (talk.busy) stringResource(R.string.ui_stop) else stringResource(R.string.ui_talk), onClick = onTap),
    ) {
        val personal = rememberPersonalFace()
        if (personal != null) PersonalFace(personal, active = active, modifier = Modifier.fillMaxSize())
        else face?.let { FaceView(it, mood, Modifier.fillMaxSize(), then = if (asking) null else rest(talk.then)) }
        val displayedCaption = caption.ifEmpty { if (personal != null && talk.busy) doing(mood) else "" }
        if (displayedCaption.isNotEmpty()) {
            // under the eyes (and the thinking dots), where the round screen is
            // still wide enough for a line
            Text(
                displayedCaption,
                Modifier
                    .align(Alignment.TopCenter)
                    .offset(y = maxHeight * 0.79f)
                    .fillMaxWidth(0.6f)
                    .then(if (personal != null) Modifier.background(Color.Black.copy(alpha = 0.72f), RoundedCornerShape(12.dp)).padding(4.dp) else Modifier)
                    // what she hears and says, read out as it changes
                    .semantics { liveRegion = LiveRegionMode.Polite },
                color = Cream,
                textAlign = TextAlign.Center,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                style = MaterialTheme.typography.bodySmall.copy(shadow = Shadow(Color.Black, blurRadius = 6f)),
            )
        }
    }
}

/** What her face shows she's doing, in words. */
@Composable
private fun doing(mood: Mood): String = when (mood) {
    Mood.Listening -> stringResource(R.string.ui_listening)
    Mood.Thinking -> stringResource(R.string.ui_thinking)
    Mood.Speaking -> stringResource(R.string.ui_speaking)
    Mood.Asking -> stringResource(R.string.ui_asking)
    Mood.Offline -> stringResource(R.string.ui_offline)
    Mood.Surprised -> stringResource(R.string.ui_surprised)
    Mood.Sleepy -> stringResource(R.string.ui_sleepy)
    Mood.Happy, Mood.Love -> stringResource(R.string.ui_happy)
    Mood.Idle -> stringResource(R.string.ui_resting)
}

@Composable
private fun ChatPage(talk: Talk, onTalk: () -> Unit, onType: () -> Unit) {
    val list = rememberTransformingLazyColumnState()
    val pending = listOfNotNull(
        talk.hearing.takeIf { it.isNotEmpty() }?.let { Line(mine = true, text = it) },
        talk.replying.takeIf { it.isNotEmpty() }?.let { Line(mine = false, text = it) },
    )
    val lines = talk.chat + pending
    // the newest at the bottom, in view
    LaunchedEffect(lines.size, lines.lastOrNull()?.text?.length) {
        list.scrollToItem(lines.size)
    }
    ScreenScaffold(
        scrollState = list,
        // talk or type, side by side at the bottom edge
        edgeButton = {
            Row(Modifier.padding(bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                FilledIconButton(onClick = onTalk, enabled = !talk.busy, modifier = Modifier.size(52.dp)) {
                    Icon(painterResource(R.drawable.ic_mic), contentDescription = stringResource(R.string.ui_talk_button))
                }
                FilledTonalIconButton(onClick = onType, enabled = !talk.busy, modifier = Modifier.size(52.dp)) {
                    Icon(painterResource(R.drawable.ic_keyboard), contentDescription = stringResource(R.string.ui_type_button))
                }
            }
        },
    ) { padding ->
        TransformingLazyColumn(
            state = list,
            contentPadding = padding,
            modifier = Modifier.fillMaxSize(),
            rotaryScrollableBehavior = compatibleRotaryBehavior(list),
        ) {
            item { ListHeader { Text(stringResource(R.string.ui_chat)) } }
            if (lines.isEmpty()) {
                item { Text(stringResource(R.string.ui_empty_chat), color = Faint, textAlign = TextAlign.Center) }
            }
            items(lines.size) { index -> Bubble(lines[index]) }
        }
    }
}

@Composable
private fun Bubble(line: Line) {
    val description = stringResource(R.string.ui_chat_line, if (line.mine) stringResource(R.string.ui_you) else stringResource(R.string.app_name), line.text)
    Box(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp)
            // who said it is only its side and colour on screen
            .clearAndSetSemantics { contentDescription = description },
        contentAlignment = if (line.mine) Alignment.CenterEnd else Alignment.CenterStart,
    ) {
        Text(
            line.text,
            Modifier
                .widthIn(max = 170.dp)
                .background(if (line.mine) Mine else Panel, RoundedCornerShape(14.dp))
                .padding(horizontal = 10.dp, vertical = 6.dp),
            color = Cream,
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

