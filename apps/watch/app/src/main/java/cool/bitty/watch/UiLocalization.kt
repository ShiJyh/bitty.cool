package cool.bitty.watch

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource

/** Only user-visible labels are localized; page and language codes remain protocol values. */
@Composable
internal fun localizedPageName(page: String): String = when (page) {
    Pages.CHAT -> stringResource(R.string.ui_chat)
    Pages.AGENTS -> stringResource(R.string.ui_agents)
    else -> Pages.ALL[page] ?: page
}

@Composable
internal fun localizedLanguageName(language: Language): String = when (language.code) {
    "hi" -> stringResource(R.string.ui_lang_hindi)
    "es" -> stringResource(R.string.ui_lang_spanish)
    "fr" -> stringResource(R.string.ui_lang_french)
    "it" -> stringResource(R.string.ui_lang_italian)
    "pt" -> stringResource(R.string.ui_lang_portuguese)
    "zh" -> stringResource(R.string.ui_lang_chinese)
    else -> language.name
}

/** Known standard controls can be translated; preserve arbitrary server labels and action IDs. */
@Composable
internal fun localizedActionLabel(action: ChamberAction): String {
    val id = when (action.id to action.label) {
        "once" to "Allow once" -> R.string.ui_allow_once
        "once" to "Allow" -> R.string.ui_action_allow
        "reject" to "Deny" -> R.string.ui_deny
        "approve" to "Approve" -> R.string.ui_approve
        "reject" to "Reject" -> R.string.ui_action_reject
        "decline" to "Decline" -> R.string.ui_action_decline
        "send" to "Send" -> R.string.ui_action_send
        "reply" to "Reply" -> R.string.ui_action_reply
        "dismiss" to "Dismiss" -> R.string.ui_action_dismiss
        "laptop" to "On the computer" -> R.string.ui_action_laptop
        "run" to "Run" -> R.string.ui_action_run
        else -> null
    }
    return if (id == null) action.label else stringResource(id)
}

@Composable
internal fun localizedActionResult(result: String): String {
    val id = when (result.lowercase()) {
        "allowed" -> R.string.ui_action_allowed
        "sent" -> R.string.ui_action_sent
        "rejected" -> R.string.ui_action_rejected
        "denied" -> R.string.ui_action_denied
        "left for the computer" -> R.string.ui_action_left_for_computer
        "dismissed" -> R.string.ui_action_dismissed
        "declined" -> R.string.ui_action_declined
        else -> null
    }
    return if (id == null) result.replaceFirstChar { it.uppercase() } else stringResource(id)
}
