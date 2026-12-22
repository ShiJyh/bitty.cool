package cool.bitty.watch

/**
 * The part of a reply Bitty says out loud: its first paragraph. Hermes is
 * asked (platform_hints.api_server in Hermes's config) to answer in a sentence or two
 * there and put details after a blank line, for the screen only.
 */
fun spokenPart(reply: String): String = said(firstParagraph(reply.trimStart()))

/**
 * Picks what to say out of a reply while it streams in, so Bitty starts
 * talking at its first full stop instead of when Hermes is done: each
 * message's first paragraph, a sentence or more at a time. A message ends at
 * Hermes's commentary before it uses a tool ([endMessage]), and the run at
 * its final answer ([finish]).
 */
class Saying {
    private val message = StringBuilder()

    /** how much of this message's first paragraph has been handed out */
    private var said = 0

    /** the first paragraph is all handed out */
    private var over = false

    /** Adds what arrived; gives the sentences it completed, if any. */
    fun add(delta: String): String? {
        message.append(delta)
        if (over) return null
        val text = message.trimStart().toString()
        val end = BLANK_LINE.find(text)?.range?.first
        if (end != null) {
            over = true
            return take(text, end)
        }
        val sentence = SENTENCE_END.findAll(text, said).lastOrNull() ?: return null
        return take(text, sentence.range.last + 1)
    }

    /** A message ended before a tool ran: the rest of its first paragraph. */
    fun endMessage(): String? {
        val text = message.trimStart().toString()
        val rest = if (over) null else take(text, firstParagraph(text).length)
        reset()
        return rest
    }

    /** The run is done and `output` is its answer: what's left to say of it.
     * What was said already isn't said again; if the stream told something
     * else (or nothing), the answer's first paragraph is said whole. */
    fun finish(output: String): String? {
        val heard = message.trimStart().substring(0, said)
        val answer = firstParagraph(output.trimStart())
        val rest = when {
            heard.isNotEmpty() && answer.startsWith(heard) -> if (over) "" else said(answer.substring(heard.length))
            else -> said(answer)
        }
        reset()
        return rest.ifEmpty { null }
    }

    private fun take(text: String, until: Int): String? {
        if (until <= said) return null
        val part = said(text.substring(said, until))
        said = until
        return part.ifEmpty { null }
    }

    private fun reset() {
        message.clear()
        said = 0
        over = false
    }

    private companion object {
        /** the end of a sentence: . ! ? or another script's full stop (the danda), then a space */
        val SENTENCE_END = Regex("""[.!?।](?=\s)|[。！？]""")
    }
}

private val BLANK_LINE = Regex("""\n\s*\n""")

private fun firstParagraph(text: String): String = text.split(BLANK_LINE, limit = 2).first()

/** As it's said: without markdown that slipped through, on one line. */
private fun said(text: String): String =
    text.replace(Regex("""[*_`#>]+"""), "")
        .replace(Regex("""\s+"""), " ")
        .trim()
