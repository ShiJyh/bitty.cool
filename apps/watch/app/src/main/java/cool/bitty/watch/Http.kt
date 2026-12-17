package cool.bitty.watch

import java.io.IOException
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.Call
import okhttp3.Callback
import okhttp3.Response
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Runs the call and reads its response with `read`, both on OkHttp's thread,
 * never the caller's. Whatever goes wrong, reading included, is an IOException.
 */
internal suspend fun <T> Call.await(read: (Response) -> T): T = suspendCancellableCoroutine { continuation ->
    enqueue(object : Callback {
        override fun onResponse(call: Call, response: Response) {
            try {
                continuation.resume(response.use(read))
            } catch (e: Exception) {
                continuation.resumeWithException(e as? IOException ?: IOException(e))
            }
        }

        override fun onFailure(call: Call, e: IOException) = continuation.resumeWithException(e)
    })
    continuation.invokeOnCancellation { cancel() }
}
