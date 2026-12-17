package cool.bitty.watch

import android.app.Application

/** The app: Bitty herself, made once, for as long as the process runs. */
class BittyApp : Application() {
    val bitty: Bitty by lazy { Bitty(this) }
}
