package cool.bitty.watch

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.LocusId
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.wear.ambient.AmbientLifecycleObserver
import cool.bitty.watch.server.Credentials
import java.time.LocalTime
import kotlinx.coroutines.launch

/**
 * Bitty's face. It listens as soon as it opens, from the launcher, the tile,
 * the complication or a long press of the Home key once Bitty is the digital
 * assistant; opened from a notification or the ongoing-activity chip, it just
 * shows her. With the wrist down while Hermes works, it dims to her clock and
 * wakes for the answer.
 */
class BittyActivity : ComponentActivity() {
    private val bitty get() = (application as BittyApp).bitty

    private val askForPermissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { answers ->
        // without the microphone, listening fails and says why
        bitty.start()
        // turned down for good: Android won't ask again, so her app info is where it's allowed
        if (answers[Manifest.permission.RECORD_AUDIO] == false && !shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) {
            try {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
            } catch (_: ActivityNotFoundException) {
                // a watch without it: what she said is all there is
            }
        }
    }

    // just paired: the permissions she'll need, asked once she has a server to
    // listen for (an unpaired watch asks for nothing)
    private val askWhenPaired = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}

    // Listening waits until Bitty is on screen: before that the microphone
    // gives an app silence, which ends as "didn't hear anything".
    private var listenWhenShown = false

    // each long press of the Home key brings the face back up
    private var showFace by mutableIntStateOf(0)

    // an OpenChamber item a notification opened; each tap opens it again
    private var showChamber by mutableStateOf<ChamberAsk?>(null)

    private var ambient by mutableStateOf(false)
    private var time by mutableStateOf(LocalTime.now())

    private val ambientCallback = object : AmbientLifecycleObserver.AmbientLifecycleCallback {
        override fun onEnterAmbient(ambientDetails: AmbientLifecycleObserver.AmbientDetails) {
            ambient = true
            time = LocalTime.now()
            bitty.shown = false
            bitty.cancelVoiceCapture()
            stepAside()
        }

        override fun onUpdateAmbient() {
            time = LocalTime.now()
        }

        override fun onExitAmbient() {
            ambient = false
            bitty.shown = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // the screen remembers which ask it last showed the face for
        showFace = savedInstanceState?.getInt(SHOW_FACE) ?: 0
        lifecycle.addObserver(AmbientLifecycleObserver(this, ambientCallback))
        // her ongoing activity's: the launcher lists the two as one app
        setLocusContext(LocusId(BittyService.LOCUS), null)
        setContent {
            val talk by bitty.talk.collectAsStateWithLifecycle()
            val face by bitty.face.collectAsStateWithLifecycle()
            // asked when this screen sees the watch become paired, by code or
            // over adb, never at a cold start of a paired watch (its home
            // loads late, and the Home key's listen() asks), so two dialogs
            // never race
            var unpaired by remember { mutableStateOf(!Credentials(this@BittyActivity).paired()) }
            LaunchedEffect(unpaired, talk.home) {
                if (unpaired && talk.home != null) {
                    unpaired = false
                    missingPermissions().takeIf { it.isNotEmpty() }?.let { askWhenPaired.launch(it.toTypedArray()) }
                }
            }
            DisposableEffect(talk.awake) {
                if (talk.awake) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                onDispose { window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
            }
            BittyScreen(bitty, talk, face, showFace, showChamber, ambient, time, onTalk = ::listen)
        }
        // an answer, or Hermes asking for an OK, wakes the screen from ambient
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                bitty.wake.collect { if (ambient) wakeScreen() }
            }
        }

        listenWhenShown = savedInstanceState == null && intent?.action != SHOW
        if (savedInstanceState == null) intent?.let(::openChamber)
        intent?.let(::wakeIfCalled)
    }

    /** Called by her name with the screen off: the full-screen notification
     * that brings her (Alerts.called) turns it on, as an alarm's does, only
     * if she asks to be; only for that, not each time she opens. Never over
     * the lock screen: a locked watch shows its lock first. */
    private fun wakeIfCalled(intent: Intent) {
        if (intent.getBooleanExtra(FACE, false)) setTurnScreenOn(true)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt(SHOW_FACE, showFace)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action != SHOW) {
            listenWhenShown = true
            showFace++
        } else if (intent.getBooleanExtra(FACE, false)) {
            // called by her name: her face, whichever page was showing
            showFace++
            wakeIfCalled(intent)
        }
        openChamber(intent)
    }

    private fun openChamber(intent: Intent) {
        val ref = intent.getStringExtra(CHAMBER) ?: return
        showChamber = ChamberAsk(ref, SystemClock.elapsedRealtimeNanos())
    }

    override fun onResume() {
        super.onResume()
        bitty.shown = !ambient
        bitty.opened()
        LiveMessages.startIfWanted(this)
        if (listenWhenShown) {
            listenWhenShown = false
            listen()
        }
    }

    override fun onStart() {
        super.onStart()
        bitty.started = true
    }

    override fun onStop() {
        super.onStop()
        bitty.started = false
        setTurnScreenOn(false)
        // the screen switched off (not another app, or the keyboard, over her)
        if (!getSystemService(PowerManager::class.java).isInteractive) stepAside()
    }

    /**
     * Dimmed or switched off with nothing going on while she listens in the
     * background, she leaves the screen to the watch face: the watch brings
     * back, on every wrist raise, a task tied to an ongoing activity, and
     * hers is up all day then. Her ongoing activity, the Home key or her name
     * bring her back. Never while pairing: its code stays up.
     */
    private fun stepAside() {
        if (bitty.resting && bitty.talk.value.home != null && BittyService.listensInBackground) finishAndRemoveTask()
    }

    override fun onPause() {
        super.onPause()
        bitty.shown = false
        bitty.cancelVoiceCapture()
    }

    @Suppress("DEPRECATION") // still how a watch app lights its screen for news
    private fun wakeScreen() {
        val power = getSystemService(PowerManager::class.java)
        power.newWakeLock(
            PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP,
            "bitty:answer",
        ).acquire(WAKE_MS)
    }

    private fun listen() {
        // not paired: nothing to listen for yet, so no microphone asked for
        // (pairing asks for nothing; being paired does, see askWhenPaired)
        if (!Credentials(this).paired()) return
        val missing = missingPermissions()
        if (missing.isEmpty()) bitty.start() else askForPermissions.launch(missing.toTypedArray())
    }

    private fun missingPermissions() = listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)
        .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }

    companion object {
        /** Opens Bitty without listening: from a notification or the ongoing activity. */
        const val SHOW = "cool.bitty.watch.SHOW"

        /** With [SHOW]: back to her face, without listening (she is already). */
        const val FACE = "face"

        /** With [SHOW]: the OpenChamber item to open, by its ref. */
        const val CHAMBER = "chamber"

        private const val WAKE_MS = 3_000L
        private const val SHOW_FACE = "show_face"
    }
}
