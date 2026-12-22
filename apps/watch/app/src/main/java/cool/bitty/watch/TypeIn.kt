package cool.bitty.watch

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicSecureTextField
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.TextObfuscationMode
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.Button
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text


/**
 * Typing on the watch: a field that brings up the watch's keyboard (its input
 * method, Gboard here, with voice typing on its mic key) as it opens; Done, or
 * the keyboard's ✓, gives what was typed. A `secret` is masked (the last
 * letter shows a moment), typed on a password keyboard that learns nothing,
 * kept out of saved state, and given exactly as typed. An `address` gets the
 * keyboard for web addresses. Callers key it by field, so one field's text
 * never shows up in the next.
 */
@Composable
fun TypeIn(
    label: String,
    initial: String,
    done: (String) -> Unit,
    cancel: () -> Unit,
    secret: Boolean = false,
    address: Boolean = false,
) {
    // a secret is never put in saved state, where it could outlive the screen
    val text = if (secret) remember { TextFieldState(initial) } else rememberTextFieldState(initial)
    val focus = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    BackHandler(onBack = cancel)
    LaunchedEffect(Unit) {
        focus.requestFocus()
        keyboard?.show()
    }
    val finish = {
        when {
            text.text.isBlank() -> cancel()
            secret -> done(text.text.toString())
            else -> done(text.text.toString().trim())
        }
    }
    ScreenScaffold {
        Column(
            Modifier.fillMaxSize().padding(horizontal = 32.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(label, color = Faint, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelMedium)
            val look = Modifier
                .fillMaxWidth()
                .focusRequester(focus)
                .background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(18.dp))
                .padding(horizontal = 14.dp, vertical = 12.dp)
            val style = MaterialTheme.typography.bodyLarge.copy(
                color = MaterialTheme.colorScheme.onSurface,
                textAlign = TextAlign.Center,
            )
            val cursor = SolidColor(MaterialTheme.colorScheme.primary)
            if (secret) {
                BasicSecureTextField(
                    state = text,
                    modifier = look,
                    textStyle = style,
                    cursorBrush = cursor,
                    textObfuscationMode = TextObfuscationMode.RevealLastTyped,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                    onKeyboardAction = { finish() },
                )
            } else {
                BasicTextField(
                    state = text,
                    modifier = look,
                    textStyle = style,
                    cursorBrush = cursor,
                    keyboardOptions = if (address) {
                        KeyboardOptions(keyboardType = KeyboardType.Uri, autoCorrectEnabled = false, imeAction = ImeAction.Done)
                    } else {
                        KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done)
                    },
                    onKeyboardAction = { finish() },
                    lineLimits = TextFieldLineLimits.MultiLine(maxHeightInLines = 4),
                )
            }
            Button(onClick = finish, label = { Text(stringResource(R.string.ui_done)) })
        }
    }
}
