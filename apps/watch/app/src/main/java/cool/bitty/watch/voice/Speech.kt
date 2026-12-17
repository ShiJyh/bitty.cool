package cool.bitty.watch.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager

/** How Bitty speaks, whichever voice: as an assistant does. */
object Speech {
    /** Through connected Bluetooth earbuds when there are some, the watch's
     * speaker otherwise. */
    val ATTRIBUTES: AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANT)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()

    /** Ducks whatever else is playing while Bitty speaks. */
    class Focus(context: Context) {
        private val audio = context.getSystemService(AudioManager::class.java)
        private val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(ATTRIBUTES)
            .build()

        suspend fun <T> holding(block: suspend () -> T): T {
            audio.requestAudioFocus(request)
            try {
                return block()
            } finally {
                audio.abandonAudioFocusRequest(request)
            }
        }
    }
}
