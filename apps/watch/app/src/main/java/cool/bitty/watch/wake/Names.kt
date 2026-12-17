package cool.bitty.watch.wake

/**
 * How a name may sound, for the spotter: as written, its t's between vowels
 * as d's ("Biddy": American English says it so), and its first i as an e
 * ("Betty"). On real speech the spotter took the user's "Bitty" for those two
 * and never for "Bitty" itself. What it hears is checked against the
 * transcript afterwards ([Address]), so a near miss costs little.
 */
internal fun soundsOf(name: String): List<String> {
    val written = name.trim().uppercase()
    val flapped = FLAP.replace(written) { if (it.value.length == 2) "DD" else "D" }
    return (listOf(written, flapped) + opened(written)).distinct()
}

/** The name with its first i said as an e ("Betty"): a word of its own in
 * Hindi ("beti", daughter), so in a transcript it's only ever doubtful. */
internal fun opened(name: String): String = name.trim().uppercase().replaceFirst('I', 'E')

private val FLAP = Regex("(?<=[AEIOUY])TT?(?=[AEIOUY])")
