package cool.bitty.watch

import cool.bitty.watch.server.Connected

/**
 * The watch's pages: her face first, settings last, and between them those
 * the user turned on, in their order (a setting shared with the console):
 * the chat, and what waits on the user from the coding agents connected to
 * her server (OpenChamber, Claude Code and Codex: Agents). A page for
 * something not connected isn't shown, but keeps its place for when it is.
 */
object Pages {
    const val CHAT = "chat"
    const val AGENTS = "agents"

    /** the Agents page's id before Claude Code and Codex joined OpenChamber there */
    private const val OPENCHAMBER = "openchamber"

    /** the shared setting's name, as the server knows it */
    const val KEY = "pages"

    /** each page that may be turned on, with its name */
    val ALL = linkedMapOf(CHAT to "Chat", AGENTS to "Agents")

    val DEFAULT = listOf(CHAT, AGENTS)

    /** An order as kept or sent before, in today's ids: OpenChamber's page is
     * the Agents page, in the same place. */
    fun current(order: List<String>): List<String> =
        if (OPENCHAMBER in order) order.map { if (it == OPENCHAMBER) AGENTS else it }.distinct() else order

    /** The pages shown between her face and settings, in the user's order. */
    fun shown(order: List<String>, connected: Connected): List<String> =
        order.filter { it in ALL && (it != AGENTS || connected.agents) }

    /** Settings' list: the pages this watch knows, those on first in their
     * order, then those off. A page from a newer console isn't listed. */
    fun rows(order: List<String>): List<Pair<String, Boolean>> =
        order.filter { it in ALL }.map { it to true } + (ALL.keys - order.toSet()).map { it to false }

    /** `order` with `page` moved one place earlier among the pages this
     * watch knows; one it doesn't know keeps its place. */
    fun earlier(order: List<String>, page: String): List<String> {
        val known = order.filter { it in ALL }
        val at = known.indexOf(page)
        if (at <= 0) return order
        val before = known[at - 1]
        return order.map { if (it == page) before else if (it == before) page else it }
    }

    /** `order` with `page` on (at the end) or off. */
    fun turned(order: List<String>, page: String, on: Boolean): List<String> =
        if (on) (order - page) + page else order - page

    /** Whether the Agents page is on: off, what the agents wait on doesn't
     * buzz, notify or show on her face either. */
    fun chamberOn(order: List<String>) = AGENTS in order
}
