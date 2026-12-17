package cool.bitty.watch

import cool.bitty.watch.server.Connected
import org.junit.Assert.assertEquals
import org.junit.Test

class PagesTest {
    @Test
    fun `the pages shown are those turned on, in order, and connected`() {
        val order = listOf(Pages.AGENTS, Pages.CHAT)
        assertEquals(order, Pages.shown(order, Connected(agents = true)))
        // no agent connected: hidden, but kept in its place
        assertEquals(listOf(Pages.CHAT), Pages.shown(order, Connected()))
        // a page this watch doesn't know (from a newer console) is skipped
        assertEquals(listOf(Pages.CHAT), Pages.shown(listOf("tasks", Pages.CHAT), Connected()))
    }

    @Test
    fun `a page moves earlier, and is turned on at the end or off`() {
        val order = listOf(Pages.CHAT, Pages.AGENTS)
        assertEquals(listOf(Pages.AGENTS, Pages.CHAT), Pages.earlier(order, Pages.AGENTS))
        assertEquals(order, Pages.earlier(order, Pages.CHAT))
        assertEquals(listOf(Pages.AGENTS), Pages.turned(order, Pages.CHAT, on = false))
        assertEquals(listOf(Pages.AGENTS, Pages.CHAT), Pages.turned(listOf(Pages.AGENTS), Pages.CHAT, on = true))
    }

    @Test
    fun `OpenChamber's page from before is the Agents page, in its place`() {
        assertEquals(listOf(Pages.AGENTS, Pages.CHAT), Pages.current(listOf("openchamber", Pages.CHAT)))
        assertEquals(listOf(Pages.CHAT, Pages.AGENTS), Pages.current(listOf(Pages.CHAT, "openchamber", Pages.AGENTS)))
        assertEquals(listOf(Pages.CHAT), Pages.current(listOf(Pages.CHAT)))
    }

    @Test
    fun `Settings lists the pages this watch knows, and keeps those it doesn't in place`() {
        val order = listOf("tasks", Pages.AGENTS)
        assertEquals(listOf(Pages.AGENTS to true, Pages.CHAT to false), Pages.rows(order))
        assertEquals(listOf("tasks", Pages.CHAT, Pages.AGENTS), Pages.earlier(listOf("tasks", Pages.AGENTS, Pages.CHAT), Pages.CHAT))
    }
}
