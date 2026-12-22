package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ApprovalUiTest {
    @Test fun standardTitlesAreLocalizedWithoutGuessingUnknownTools() {
        assertEquals(R.string.approval_execute_command, approvalTitleResource("Allow exec_command?"))
        assertEquals(R.string.approval_execute_command, approvalTitleResource("Allow shell_command?"))
        assertEquals(R.string.approval_apply_patch, approvalTitleResource("Allow apply_patch?"))
        assertNull(approvalTitleResource("Allow custom_tool?"))
        assertNull(approvalTitleResource("Allow exec_command? with an added detail"))
        assertTrue(isApprovalNoticeTitle("Allow custom_tool?"))
        assertFalse(isApprovalNoticeTitle("Done"))
        assertEquals(R.string.approval_review_on_computer, approvalWarningResource("The command was too long to send whole: answer it on the computer."))
        assertNull(approvalWarningResource("git status"))
    }

    @Test fun displayChunksPreserveTheCompleteRequest() {
        val original = "   cd /project && printf '%s' '危险😀'\n\n" +
            "very-long-token=".repeat(12) + "\n" + "echo end  \n"
        val parts = approvalTextParts(original, maxCodePoints = 17, maxLines = 2)
        assertTrue(parts.size > 1)
        assertEquals(original, parts.joinToString(""))
        assertTrue(parts.all { it.codePointCount(0, it.length) <= 17 })
        assertTrue(parts.all { chunk -> chunk.count { it == '\n' } <= 2 })
        assertFalse(parts.any { it.lastOrNull()?.isHighSurrogate() == true || it.firstOrNull()?.isLowSurrogate() == true })
    }

    @Test fun decisionsRequireAnExplicitSecondTapButNeutralActionsDoNot() {
        assertTrue(requiresApprovalConfirmation("permission", ChamberAction("once", "Allow")))
        assertTrue(requiresApprovalConfirmation("permission", ChamberAction("reject", "Deny")))
        assertTrue(requiresApprovalConfirmation("workflow", ChamberAction("run", "Run")))
        assertTrue(requiresApprovalConfirmation("workflow", ChamberAction("approve", "Approve")))
        assertFalse(requiresApprovalConfirmation("permission", ChamberAction("laptop", "On the computer")))
        assertFalse(requiresApprovalConfirmation("question", ChamberAction("send", "Send")))
        assertFalse(requiresApprovalConfirmation("finished", ChamberAction("dismiss", "Dismiss")))
    }
}
