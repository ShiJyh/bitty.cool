// What the console shows on every page, beside Bitty's face: what waits on
// the user, and whether the worker answers. refresh() reads it all again (at
// login, on Now, when the console's tab comes back into view); a page that
// has just read the voices or commands itself counts them with counted().
import { api, type Commands, type Worker, type Voice } from './api.svelte.js';

export const status = $state({
	loaded: false,
	/** people heard but not named yet, but for the brief ones ([BRIEF]) */
	unnamed: 0,
	/** commands Bitty proposed, waiting for approval */
	proposals: 0,
	/** whether the last refresh could read both counts: zero is only "none" then */
	counted: false,
	worker: null as Worker | null
});

/** A person, unless the user said what other kind of sound it is, or it's
 * unnamed, unmarked and mostly sounded played back. */
export const isPerson = (voice: Voice) =>
	voice.kind === null && (voice.person || voice.name !== null || voice.media_share < 0.5);

/** Seconds under which a voice is brief: a few words, often a misheard
 * snippet of someone known. Brief ones wait under their own filter, and
 * don't count as waiting on the user. */
export const BRIEF = 10;

/** A voice that waits on the user for a name. */
export const toName = (voice: Voice) =>
	voice.name === null && isPerson(voice) && voice.seconds >= BRIEF;

/** Counts what waits from lists a page read itself, without asking again. */
export function counted(found: { voices?: Voice[]; commands?: Commands }): void {
	if (found.voices) status.unnamed = found.voices.filter(toName).length;
	if (found.commands) status.proposals = found.commands.proposals.length;
}

// asked twice at once (logging in on Now), it's read once
let reading: Promise<void> | null = null;

export function refresh(): Promise<void> {
	reading ??= reread().finally(() => (reading = null));
	return reading;
}

async function reread(): Promise<void> {
	// the server counts by toName's rule, so the badge needn't fetch every voice
	const [waiting, worker] = await Promise.allSettled([
		api<{ unnamed: number | null; proposals: number }>('/v1/console/waiting'),
		api<Worker>('/v1/console/worker')
	]);
	const found = waiting.status === 'fulfilled' ? waiting.value : null;
	if (found) {
		// null: the database didn't answer, so the voices weren't counted
		if (found.unnamed !== null) status.unnamed = found.unnamed;
		status.proposals = found.proposals;
	}
	status.counted = found !== null && found.unnamed !== null;
	status.worker = worker.status === 'fulfilled' ? worker.value : null;
	status.loaded = true;
}

/** The worker's lamp: lit when it answers, warn when set up but silent. */
export function workerLamp(worker: Worker | null): { lit: boolean | 'warn'; text: string } {
	if (!worker) return { lit: false, text: 'Asking it…' };
	if (!worker.set_up) return { lit: false, text: 'Not set up for this Bitty.' };
	if (worker.reachable) return { lit: true, text: 'Answers.' };
	return { lit: 'warn', text: 'Doesn’t answer right now.' };
}

/** Her mood: asking when something waits on the user, sleepy at night, else idle. */
export function mood(): 'asking' | 'sleepy' | 'idle' {
	if (status.unnamed + status.proposals > 0) return 'asking';
	// eslint-disable-next-line svelte/prefer-svelte-reactivity -- read once, never changed
	const hour = new Date().getHours();
	return hour >= 23 || hour < 7 ? 'sleepy' : 'idle';
}
