package cool.bitty.watch.server

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import cool.bitty.watch.LiveMessages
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
    private const val CONFIRMED = "server_confirmed"
    private const val VERIFIED = "received_push"
    private const val NTFY_PACKAGE = "io.heckel.ntfy"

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
        if (!LiveMessages.wantsPush(context)) return false
        val kept = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val day = System.currentTimeMillis() / DAY_MS
        val distributor = distributor(context) ?: run {
            if (LiveMessages.selectable(context)) keep(context, null)
            Log.w(TAG, "no compatible push distributor")
            return false
        }
        if (kept.getString(VAPID, null) == vapid && kept.getLong(ASKED, -1) == day && registration(context) != null) return true
        // another key: the registration for the last one is dropped, its keys with it
        if (kept.getString(VAPID, null).let { it != null && it != vapid }) {
            UnifiedPush.unregister(context)
            keep(context, null)
        }
        UnifiedPush.saveDistributor(context, distributor)
        return runCatching { UnifiedPush.register(context, messageForDistributor = "Bitty", vapid = vapid) }
            .onFailure { Log.w(TAG, "the server's push key was refused", it) }
            .onSuccess { kept.edit(commit = true) { putString(VAPID, vapid).putLong(ASKED, day) } }
            .isSuccess
    }

    /** A registration the distributor couldn't make: asked again at the
     * next hello, not tomorrow. */
    fun failed(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { remove(ASKED).remove(CONFIRMED).remove(VERIFIED) }
    }

    /** Keeps a new endpoint, for [cool.bitty.watch.PushWork] to give the server. */
    @Synchronized
    fun keep(context: Context, registration: Registration?) {
        val changed = Push.registration(context) != registration
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) {
            if (changed) remove(CONFIRMED).remove(VERIFIED)
            if (registration == null) {
                remove(ENDPOINT).remove(P256DH).remove(AUTH).remove(ASKED).remove(CONFIRMED).remove(VERIFIED)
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

    fun ntfyAvailable(context: Context): Boolean = NTFY_PACKAGE in UnifiedPush.getDistributors(context)
    fun ready(context: Context): Boolean {
        val p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return canUseSharedPush(
            LiveMessages.wantsPush(context), ntfyAvailable(context), registration(context) != null,
            p.getBoolean(CONFIRMED, false), p.getBoolean(VERIFIED, false),
        )
    }
    internal fun canUseSharedPush(wanted: Boolean, installed: Boolean, endpoint: Boolean, confirmed: Boolean, verified: Boolean) =
        wanted && installed && endpoint && confirmed && verified

    fun confirmed(context: Context): Boolean =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(CONFIRMED, false)
    @Synchronized
    fun confirm(context: Context, expected: Registration?, accepted: Boolean) {
        if (expected == null || expected != registration(context) || !LiveMessages.wantsPush(context)) return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) {
            putBoolean(CONFIRMED, accepted)
            if (!accepted) remove(VERIFIED).remove(ASKED)
        }
    }
    @Synchronized
    fun received(context: Context) {
        if (!LiveMessages.wantsPush(context) || registration(context) == null) return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { putBoolean(VERIFIED, true) }
    }
    fun refreshDue(context: Context): Boolean =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getLong(ASKED, -1) != System.currentTimeMillis() / DAY_MS

    /** The registration and its keys go (the server was forgotten): the
     * push service refuses what's still sent to it. */
    @Synchronized
    fun unregister(context: Context) {
        runCatching { UnifiedPush.unregister(context) }.onFailure { Log.w(TAG, "could not unregister distributor") }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { clear() }
    }

    /** Google Play services' (embedded, this app's own) when the watch has
     * them; else the one UnifiedPush app installed, if one is. */
    private fun distributor(context: Context): String? {
        val found = UnifiedPush.getDistributors(context)
        if (LiveMessages.selectable(context)) return NTFY_PACKAGE.takeIf { it in found }
        if (context.packageName in found) return context.packageName
        return found.singleOrNull()
    }
}
