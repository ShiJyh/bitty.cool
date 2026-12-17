package cool.bitty.watch.wake

import java.text.Normalizer

/**
 * What a word sounds like, roughly, so her name is found in a transcript
 * however the ears spelled it: "Bitty", "Biti", "बिट्टी" (Whisper writes
 * Hindi in Devanagari) all sound alike, while "Kitty", "Billy" and "bitter"
 * don't. Devanagari is written out in Latin letters first, then letters that
 * sound alike are made one: an h after a consonant (Hindi's breathy
 * consonants), d and t (as English flaps the t of "Bitty"), c, k and q, w and
 * v, a final y and i; doubled letters, and the vowels written two ways.
 */
internal fun soundOf(word: String): String {
    var s = latin(word).lowercase().filter { it in 'a'..'z' }
    for ((from, to) in SPELLINGS) s = s.replace(from, to)
    s = s.replace(Regex("(?<=[^aeiou])h"), "")
        .replace('d', 't')
        .replace('q', 'k').replace('c', 'k')
        .replace('w', 'v')
        .replace(Regex("(?<=[^aeiou])y"), "i")
    return s.replace(Regex("(.)\\1+"), "$1")
}

// spelled differently, said the same; in this order
private val SPELLINGS = listOf(
    "ph" to "f", "ck" to "k", "ee" to "i", "ea" to "i", "ie" to "i", "ey" to "i",
    "oo" to "u", "ou" to "o", "au" to "o", "ai" to "e", "ay" to "e",
)

/** Devanagari written out in Latin letters, roughly as it's said; anything
 * else as it is. A consonant says its "a" unless a vowel sign or a virama
 * follows, and not at a word's end. */
internal fun latin(written: String): String {
    // a dotted consonant (क़, ड़) as the consonant and its dot
    val text = Normalizer.normalize(written, Normalizer.Form.NFD)
    val out = StringBuilder()
    for ((i, c) in text.withIndex()) {
        val consonant = CONSONANTS[c]
        when {
            consonant != null -> {
                out.append(if (text.getOrNull(i + 1) == NUKTA) DOTTED[consonant] ?: consonant else consonant)
                val next = text.getOrNull(i + 1)
                val sounded = next != null && next !in SIGNS && next != VIRAMA && next != NUKTA && isDevanagari(next)
                if (sounded) out.append('a')
            }
            c in SIGNS -> out.append(SIGNS.getValue(c))
            c in VOWELS -> out.append(VOWELS.getValue(c))
            c == VIRAMA || c == NUKTA -> Unit
            c == 'ं' || c == 'ँ' -> out.append('n')
            c == 'ः' -> out.append('h')
            else -> out.append(c)
        }
    }
    return out.toString()
}

private fun isDevanagari(c: Char) = c in 'ऀ'..'ॿ'

private const val VIRAMA = '्'
private const val NUKTA = '़'

private val CONSONANTS = mapOf(
    'क' to "k", 'ख' to "kh", 'ग' to "g", 'घ' to "gh", 'ङ' to "n",
    'च' to "ch", 'छ' to "chh", 'ज' to "j", 'झ' to "jh", 'ञ' to "n",
    'ट' to "t", 'ठ' to "th", 'ड' to "d", 'ढ' to "dh", 'ण' to "n",
    'त' to "t", 'थ' to "th", 'द' to "d", 'ध' to "dh", 'न' to "n",
    'प' to "p", 'फ' to "ph", 'ब' to "b", 'भ' to "bh", 'म' to "m",
    'य' to "y", 'र' to "r", 'ल' to "l", 'व' to "v",
    'श' to "sh", 'ष' to "sh", 'स' to "s", 'ह' to "h",
)

// a consonant with a dot under it, as it's said
private val DOTTED = mapOf("j" to "z", "d" to "r", "dh" to "rh", "ph" to "f")

// vowel signs after a consonant
private val SIGNS = mapOf(
    'ा' to "a", 'ि' to "i", 'ी' to "i", 'ु' to "u", 'ू' to "u",
    'े' to "e", 'ै' to "ai", 'ो' to "o", 'ौ' to "au", 'ृ' to "ri", 'ॅ' to "e", 'ॉ' to "o",
)

private val VOWELS = mapOf(
    'अ' to "a", 'आ' to "a", 'इ' to "i", 'ई' to "i", 'उ' to "u", 'ऊ' to "u",
    'ए' to "e", 'ऐ' to "ai", 'ओ' to "o", 'औ' to "au", 'ऋ' to "ri", 'ऑ' to "o",
)
