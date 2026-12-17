package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ChamberTest {
    // as the server's board.py lists them (apps/server tests/test_chamber.py, test_agents.py)
    private val waiting = Chamber.parse(
        """{"reachable": true, "items": [
            {"id": 7, "ref": "a1b2c3d4", "kind": "question", "session": {"id": "ses_1", "title": "Fix the login", "project": "website"},
             "title": "Questions", "text": "",
             "fields": [{"key": "q0", "label": "Which colour?", "type": "choice", "custom": true, "required": false,
                         "options": [{"value": "Red", "label": "Red"}, {"value": "Blue", "label": "Blue", "description": "the calm one"}]}],
             "actions": [{"id": "send", "label": "Send"}]},
            {"id": 8, "ref": "e5f6a7b8", "kind": "permission", "session": {"id": "ses_1", "title": "Fix the login", "project": "website"},
             "title": "Allow bash?", "text": "rm -rf build", "fields": [],
             "actions": [{"id": "once", "label": "Allow"}, {"id": "reject", "label": "Deny"}]},
            {"id": 9, "ref": "c9d0e1f2", "kind": "workflow", "session": null, "title": "Run the workflow audit?", "text": "", "fields": [],
             "actions": [{"id": "approve", "label": "Approve"}, {"id": "decline", "label": "Decline"}]},
            {"id": 10, "ref": "0a1b2c3d", "kind": "question", "harness": "Claude Code", "computer": "Studio",
             "session": {"id": "4f1c", "title": "", "project": "api"}, "title": "A question", "text": "",
             "fields": [{"key": "q0", "label": "Which colour?", "type": "choice", "custom": true, "required": true,
                         "options": [{"value": "Red", "label": "Red"}, {"value": "Blue", "label": "Blue"}]}],
             "actions": [{"id": "send", "label": "Send"}, {"id": "laptop", "label": "On the computer"}]}
        ]}""",
    )

    @Test
    fun `items come with their session, fields and buttons`() {
        assertEquals(true, waiting.reachable)
        val question = waiting.items[0]
        assertEquals("a1b2c3d4", question.ref)
        assertEquals("website", question.project)
        assertEquals("Fix the login", question.session)
        assertEquals(listOf("Red", "Blue"), question.fields[0].options.map { it.label })
        assertEquals("the calm one", question.fields[0].options[1].description)
        assertTrue(question.fields[0].custom)
        assertEquals("", waiting.items[2].project)
    }

    @Test
    fun `a lone choice is answered with a tap, an approval never is`() {
        assertTrue(waiting.items[0].oneTap)
        assertFalse(waiting.items[1].oneTap)
        assertTrue(waiting.items[1].actions[1].refuses)
        // On the computer decides nothing: a lone question with it is still a tap
        assertTrue(waiting.items[3].oneTap)
        assertTrue(waiting.items[3].actions[1].neutral && !waiting.items[3].actions[1].refuses)
    }

    @Test
    fun `each item says who asks, and on which computer`() {
        val claude = waiting.items[3]
        assertEquals("Claude Code on Studio", claude.origin)
        assertEquals("api", claude.project)
        // OpenChamber's from a server that didn't say: nothing made up
        assertEquals("", waiting.items[0].origin)
    }
}
