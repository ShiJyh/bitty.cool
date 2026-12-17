package cool.bitty.watch.wake

/** Who what was said around her name was for. */
sealed interface Address {
    /** Called first thing ("Bitty, turn off the light", "yo Bitty, …"):
     * `rest` is what follows her name, empty when it was her name alone. */
    data class ToHer(val rest: String) : Address

    /** Her name elsewhere ("I was wondering if…, Bitty can you check",
     * "I told Bitty about it"): asking her, or talking about her, for Hermes
     * to judge, with all that was said. */
    data class Named(val said: String) : Address

    /** No name of hers in it after all: the spotter heard wrong. */
    data object Nobody : Address

    companion object {
        /**
         * Where in `said` one of her `names` is, as it may sound ([soundsOf],
         * [soundOf]: "Betty", "Biti" and "बिट्टी" are all "Bitty"; "Kitty" isn't).
         */
        fun of(said: String, names: List<String>, hindi: Boolean = false): Address {
            val words = WORD.findAll(said).toList()
            val heard = words.map { soundOf(it.value) }
            fun sounded(name: String) = name.split(' ').filter { it.isNotBlank() }.map(::soundOf)
            val opened = names.map { sounded(opened(it)) }.toSet()
            // with Hindi spoken, "beti" (daughter) sounds like Betty: that
            // sound alone is never a call, only something for Hermes to judge
            val sounds = names.flatMap(::soundsOf).distinct().map(::sounded)
                .filterNot { hindi && it in opened && names.none { name -> sounded(name) == it } }
            val doubtful = if (hindi) opened - names.map(::sounded).toSet() else emptySet()
            // after up to two words of greeting ("hey", "okay so", "arre yaar");
            // Hindi's only when it's spoken: "are" is English too ("Are Bitty and Sam coming?")
            val greetings = if (hindi) GREETINGS + HINDI_GREETINGS else GREETINGS
            val leading = heard.takeWhile { it in greetings }.size.coerceAtMost(2)
            for (at in 0..leading) {
                val parts = sounds.firstOrNull { matches(heard, at, it) } ?: continue
                val after = words[at + parts.size - 1].range.last + 1
                return ToHer(said.substring(after).trimStart(*TRIMMED).trim())
            }
            val named = (sounds + doubtful).any { parts -> heard.indices.any { matches(heard, it, parts) } }
            return if (named) Named(said.trim()) else Nobody
        }

        private val WORD = Regex("[\\p{L}\\p{M}']+")
        private val TRIMMED = charArrayOf(' ', ',', '.', '!', '?', ':', ';', '-', '।')

        // how a call may start, in English and in Hindi, as they sound
        private val GREETINGS = listOf(
            "hey", "hi", "hello", "ok", "okay", "oh", "yo", "so", "listen", "excuse", "me",
        ).map(::soundOf).toSet()
        private val HINDI_GREETINGS = listOf(
            "arre", "are", "suno", "accha", "acha", "haan", "han", "yaar", "oye",
            "अरे", "सुनो", "अच्छा", "हाँ", "यार", "ओए",
        ).map(::soundOf).toSet()

        private fun matches(heard: List<String>, at: Int, parts: List<String>): Boolean =
            at + parts.size <= heard.size && parts.indices.all { heard[at + it] == parts[it] }
    }
}
