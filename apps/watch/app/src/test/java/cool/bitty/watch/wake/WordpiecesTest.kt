package cool.bitty.watch.wake

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

class WordpiecesTest {
    private val pieces = Wordpieces.parse(File("src/main/assets/wake/bpe.vocab").readText())

    @Test
    fun `words split as SentencePiece splits them`() {
        // from SentencePiece itself, with the model's bpe.model
        val expected = mapOf(
            "BITTY" to "▁BI T TY",
            "HEY BITTY" to "▁HE Y ▁BI T TY",
            "COMPUTER" to "▁COMP U TER",
            "JARVIS" to "▁JA R VI S",
            "OK NOVA" to "▁O K ▁NO V A",
            "HEY MARVIN" to "▁HE Y ▁MAR VI N",
            "ALEXANDRA" to "▁A LE X AN D RA",
            "HELLO WORLD" to "▁HE LL O ▁WORLD",
            "BITTY'S" to "▁BI T TY ' S",
            "ZYXWQ" to "▁ Z Y X W Q",
            "A" to "▁A",
            "MISSISSIPPI" to "▁MI S S IS S I PP I",
            "SUPERCALIFRAGILISTIC" to "▁SU PER C AL IF RA G IL IST IC",
        )
        for ((phrase, split) in expected) assertEquals(phrase, split, pieces.split(phrase).joinToString(" "))
    }

    @Test
    fun `a hit reads back as the split it was given`() {
        // the spotter gives back a word's mark as a space
        assertEquals("▁BI T TY", Wordpieces.asSplit(arrayOf(" BI", "T", "TY")))
        assertEquals(pieces.split("hey Bitty").joinToString(" "), Wordpieces.asSplit(arrayOf(" HE", "Y", " BI", "T", "TY")))
    }

    @Test
    fun `as typed, in any case and spacing`() {
        assertEquals(listOf("▁HE", "Y", "▁BI", "T", "TY"), pieces.split("  hey   Bitty "))
    }
}
