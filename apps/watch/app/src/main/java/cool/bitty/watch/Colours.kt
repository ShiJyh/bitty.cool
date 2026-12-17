package cool.bitty.watch

import androidx.compose.ui.graphics.Color

// The watch's colours: her palette (Palette.kt, written from packages/face),
// and the watch's own surfaces on its black screen

// text
internal val Cream = Palette.Violet100
internal val Faint = Palette.Violet100.copy(alpha = 0.6f)

// what the user said, and what's said to them or shown in a panel
internal val Mine = Color(0xFF3B2A6B)
internal val Panel = Color(0xFF1A1433)
