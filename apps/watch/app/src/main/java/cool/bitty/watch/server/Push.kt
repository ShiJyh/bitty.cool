package cool.bitty.watch.server

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import org.unifiedpush.android.connector.UnifiedPush

/**
 * Bitty's messages, by standard Web Push: the watch registers with the
 * server's VAPID key (from [Hello]) through UnifiedPush, whose embedded
 * distributor asks Google Play services for a Web Push endpoint; no Firebase
 * project, nothing built in. The server seals each message for this watch
 * (RFC 8291) and the connector opens it, so the push service never reads it.
 * Without Play services, an installed UnifiedPush distributor (such as ntfy)
 * stands in, if the server allows its host.
 */
object Push {
    private const val TAG = "BittyPush"
    private const val PREFS = "push"
    private const val VAPID = "vapid"
    private const val ASKED = "registered_on_day"
    private const val DAY_MS = 24 * 60 * 60 * 1000L
    private const val ENDPOINT = "endpoint"
    private const val P256DH = "p256dh"
    private const val AUTH = "auth"

    /** Where this watch's push service reaches it, and the public keys the
     * server seals for it with (RFC 8291); the private ones stay in the
     * connector's Keystore-backed store. */
    data class Registration(val endpoint: String, val p256dh: String, val auth: String)

    /**
     * Registers with `vapid`, the server's key: when it's new (a new pairing,
     * a reset server) or once a day, as the connector asks, so a registration
     * lost on the way comes back. The endpoint comes to [cool.bitty.watch.BittyPush].
     * Gives whether a distributor took it. One at a time: a start's hello and
     * an opening's may come together, and both would register anew.
     */
    @Synchronized
    fun register(context: Context, vapid: String): Boolean {
        val kept = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val day = System.currentTimeMillis() / DAY_MS
        if (kept.getString(VAPID, null) == vapid && kept.getLong(ASKED, -1) == day) return true
        val distributor = distributor(context) ?: run {
            Log.w(TAG, "no push distributor: neither Google Play services nor a UnifiedPush app")
            return false
        }
        // another key: the registration for the last one is dropped, its keys with it
        if (kept.getString(VAPID, null).let { it != null && it != vapid }) UnifiedPush.unregister(context)
        UnifiedPush.saveDistributor(context, distributor)
        return runCatching { UnifiedPush.register(context, messageForDistributor = "Bitty", vapid = vapid) }
            .onFailure { Log.w(TAG, "the server's push key was refused", it) }
            .onSuccess { kept.edit(commit = true) { putString(VAPID, vapid).putLong(ASKED, day) } }
            .isSuccess
    }

    /** A registration the distributor couldn't make: asked again at the
     * next hello, not tomorrow. */
    fun failed(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { remove(ASKED) }
    }

    /** Keeps a new endpoint, for [cool.bitty.watch.PushWork] to give the server. */
    fun keep(context: Context, registration: Registration?) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) {
            if (registration == null) {
                remove(ENDPOINT).remove(P256DH).remove(AUTH)
            } else {
                putString(ENDPOINT, registration.endpoint).putString(P256DH, registration.p256dh).putString(AUTH, registration.auth)
            }
        }
    }

    /** The endpoint kept, if the distributor gave one. */
    fun registration(context: Context): Registration? {
        val kept = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return Registration(
            kept.getString(ENDPOINT, null) ?: return null,
            kept.getString(P256DH, null) ?: return null,
            kept.getString(AUTH, null) ?: return null,
        )
    }

    /** The registration and its keys go (the server was forgotten): the
     * push service refuses what's still sent to it. */
    @Synchronized
    fun unregister(context: Context) {
        UnifiedPush.unregister(context)
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { clear() }
    }

    /** Google Play services' (embedded, this app's own) when the watch has
     * them; else the one UnifiedPush app installed, if one is. */
    private fun distributor(context: Context): String? {
        val found = UnifiedPush.getDistributors(context)
        if (context.packageName in found) return context.packageName
        return found.singleOrNull()
    }
}
