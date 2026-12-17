/** Now's Messages lamp: whether pushes reach the paired watches, and what
 * keeps one out (an app older than Web Push, a key its push service refuses,
 * a push service this server no longer sends to). */
export function messagesLamp(
	found:
		| { watches: number; registered: number; blocked: number; update: number; refused: number }
		| undefined
): { lit: boolean | 'warn'; text: string } {
	if (!found) return { lit: false, text: 'Asking…' };
	if (found.update)
		return {
			lit: 'warn',
			text: 'A watch’s app is older than this server: update the watch app to get messages.'
		};
	if (found.refused)
		return {
			lit: 'warn',
			text: 'A watch’s push service refused this server’s key: open Bitty on the watch.'
		};
	if (found.blocked)
		return {
			lit: 'warn',
			text: 'A watch is registered on a push service this server no longer sends to: add its host to BITTY_PUSH_HOSTS.'
		};
	if (!found.watches) return { lit: false, text: 'No watch is paired yet.' };
	if (!found.registered)
		return { lit: false, text: 'No watch has registered yet: open Bitty on it.' };
	return { lit: true, text: 'Bitty can buzz the watch.' };
}
