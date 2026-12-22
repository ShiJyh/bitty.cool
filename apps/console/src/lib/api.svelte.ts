// Bitty's server's console API (apps/server console.py): the session cookie
// rides along; every change also carries the console's own header, which a
// page on another site can't send.
import { resolve } from '$app/paths';

// Where the API is: on Bitty's server, beside /console; in Hermes's
// dashboard, behind the bitty plugin's proxy, beside its /console there
// (the build for it, BITTY_CONSOLE_BASE). There the dashboard signs in.
export const API = resolve('/').replace(/\/console\/?$/, '');
export const inHermes = API !== '';

export const session = $state({ checked: false, in: false, setUp: true });

export class Unauthorized extends Error {}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
	const headers: Record<string, string> = { Accept: 'application/json' };
	if (method !== 'GET') headers['X-Bitty-Console'] = '1';
	if (body !== undefined) headers['Content-Type'] = 'application/json';
	let response: Response;
	try {
		response = await fetch(API + path, {
			method,
			headers,
			body: body === undefined ? undefined : JSON.stringify(body),
			credentials: 'same-origin'
		});
	} catch {
		throw new Error('Bitty’s server can’t be reached: check the connection, then try again.');
	}
	if (response.status === 401 && path !== '/v1/console/login') {
		session.in = false;
		throw new Unauthorized('Logged out');
	}
	const text = await response.text();
	if (!response.ok) throw new Error(reason(response, text));
	try {
		return (text ? JSON.parse(text) : {}) as T;
	} catch {
		// a proxy's or a login page's HTML where Bitty's answer should be
		throw new Error(
			'Something other than Bitty’s server answered: check the proxy in front of it.'
		);
	}
}

/** Why a request failed, as a sentence: the server's own words (short plain
 * text, as it writes them), never a proxy's error page. */
export function reason(response: Response, text: string): string {
	const type = response.headers.get('Content-Type') ?? '';
	// aiohttp's own body for a bare status ("404: Not Found") says no more than the status
	if (text && text.length <= 300 && type.startsWith('text/plain') && !/^\d{3}: /.test(text))
		return text;
	const status = `${response.status}${response.statusText ? ` ${response.statusText}` : ''}`;
	if (response.status === 404) return `There’s nothing here (${status}).`;
	if ([502, 503, 504].includes(response.status))
		return `Bitty’s server isn’t answering behind its proxy (${status}): is it running? Its /health page says.`;
	return `Bitty’s server answered ${status}.`;
}

export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>(path, 'POST', body);

export async function checkSession(): Promise<void> {
	const found = await api<{ in: boolean; set_up: boolean }>('/v1/console/session');
	session.in = found.in;
	session.setUp = found.set_up;
	session.checked = true;
}

// -- what the API answers ---------------------------------------------------------

export interface Voice {
	id: string;
	name: string | null;
	seconds: number;
	last_heard: string | null;
	said: string[];
	sample: boolean;
	/** the words said in its sample; null until the night hears them */
	sample_text: string | null;
	/** the user's word: the kind of sound it is when it isn't a person (an id of `Kind`) */
	kind: number | null;
	/** the user's word: a person */
	person: boolean;
	/** how much of it the nights took for played back, 0 to 1 */
	media_share: number;
	/** a new sample asked for: taken the next night it's heard */
	resampling: boolean;
	/** who it likely is, by voice print; `sure` ones may be merged in bulk */
	likely: Likely | null;
}

export interface Likely {
	id: string;
	name: string | null;
	/** someone named, a background voice, or another unnamed voice heard longer */
	kind: 'person' | 'background' | 'unnamed';
	/** how alike the two voice prints are, 0 to 1 */
	similarity: number;
	sure: boolean;
	/** a background voice's kind (an id of `Kind`) */
	of: number | null;
}

/** A kind of sound that isn't a person (a TV or video, background noise, an
 * AI agent, or one of the user's): its voices' lines are background */
export interface Kind {
	id: number;
	name: string;
	/** how many voices are of it */
	voices: number;
}

export interface Command {
	id: string;
	phrases: string[];
	enabled?: boolean;
	said_as?: string[];
	command?: string;
	description?: string;
}

export interface Commands {
	commands: Command[];
	proposals: Command[];
	disabled: Command[];
}

export interface BatteryPoint {
	at: string;
	percent: number;
	charging: boolean;
}

export interface Listening {
	waiting: number;
	waiting_bytes: number;
	last_piece: BatteryPoint | null;
	battery: BatteryPoint[];
	/** null when Bitty's database isn't answering */
	days: number | null;
	keep_days: number;
	/** recordings are kept this long after their night, never longer than transcripts */
	keep_audio_days: number;
	ambient: boolean;
	/** paused for privacy on the watch: nothing is heard, whatever's on */
	paused: boolean;
	night: Night;
	/** the second language the user speaks to Bitty, heard at night too */
	second_language: SecondLanguage | null;
	night_status: NightStatus;
}

/** When the night runs (server time) and the languages spoken around the user. */
export interface Night {
	at: string;
	languages: string[];
}

/** One of the night's judges, as the server lists it: whether it has a key, never the key. */
export interface Judge {
	url: string;
	model: string;
	key: boolean;
}

export interface Judges {
	judges: Judge[];
	/** the environment's default, or a list saved on the console */
	from: 'environment' | 'console';
}

/** Whether a judge answers the worker; `model` null when it lists no models. */
export interface JudgeCheck {
	answers: boolean;
	model: boolean | null;
	error?: string;
}

export interface NightStatus {
	/** a worker and the database are both there */
	set_up: boolean;
	running: boolean;
	waiting: number;
	/** recordings the console asked to transcribe again */
	again: number;
	last: {
		started: number;
		finished: number;
		done?: number;
		set_aside?: number;
		forgotten?: number;
		failed?: string;
	} | null;
}

export interface DaySummary {
	day: string;
	utterances: number;
	background: number;
	speakers: string[];
	note: boolean;
	/** recordings kept of the day, transcribed or not */
	recordings: number;
	/** of them, those transcribed, which may be transcribed again */
	transcribed: number;
}

export interface Utterance {
	start: string;
	end: string;
	speaker: string;
	text: string;
	/** music, or a voice that isn't a person (a TV, background noise, an AI agent) */
	media?: boolean;
	/** the recording it's in */
	piece: number;
}

/** A piece the watch recorded, kept on the server: played from `recordingPath`. */
export interface Recording {
	/** the watch that recorded it: two may begin the same millisecond */
	watch: string;
	piece: number;
	start: string;
	/** null when it can't be told (a piece cut short) */
	seconds: number | null;
	/** false while it waits for its night */
	transcribed: boolean;
}

export interface Day {
	day: string;
	said: Utterance[];
	note: string | null;
	recordings: Recording[];
}

export const recordingPath = (recording: Recording) =>
	`/v1/console/recordings/${encodeURIComponent(recording.watch)}/${recording.piece}.ogg`;

export type Where = 'worker' | 'watch';

/** The second languages every part can hear and say (the server's SECOND_LANGUAGES). */
export const SECOND_LANGUAGES = {
	hi: 'Hindi',
	es: 'Spanish',
	fr: 'French',
	it: 'Italian',
	pt: 'Portuguese',
	zh: 'Chinese (Mandarin)'
} as const;
export type SecondLanguage = keyof typeof SECOND_LANGUAGES;

/** The watch's pages that may be turned on and ordered (the server's PAGES). */
export const PAGES = { chat: 'Chat', agents: 'Agents' } as const;
export type Page = keyof typeof PAGES;

export interface WatchSettings {
	watch: {
		speak: boolean;
		follow_ups: boolean;
		voice: string | null;
		ambient: boolean;
		/** where Bitty hears and speaks: the worker or the watch's own */
		hearing: Where;
		speaking: Where;
		worker_voice: string | null;
		/** answering to her name, heard on the watch */
		wake: boolean;
		/** the names she answers to: English words */
		wake_words: string[];
		/** a language the user speaks to her besides English (Whisper's code), or none */
		second_language: SecondLanguage | null;
		/** the watch's voice for it, and the worker's, when one was picked */
		voice_second: string | null;
		worker_voice_second: string | null;
		/** she answers only the user's voice, learned on the watch, when called or overhearing */
		only_me: boolean;
		/** paused for privacy: the watch's microphone and voice off, the rest kept */
		paused: boolean;
		/** the watch's pages between her face and settings, in order; the rest are off */
		pages: Page[];
	};
	changed_at: string | null;
	/** the watch's own voices, as it last said, and the language each speaks */
	voices: { name: string; label: string; language: string }[];
	keep_days: number;
}

/** Changes some of the watch's settings; what the server has now. */
export const changeWatch = (watch: Partial<WatchSettings['watch']>) =>
	post<WatchSettings>('/v1/console/watch', { watch });

export interface Worker {
	set_up: boolean;
	reachable: boolean;
	/** each voice's language: Whisper's code ('en', 'hi', …); a worker from
	 * before voices said it has English only */
	voices: { id: string; name: string; about: string; language?: string }[];
}

/** Device-wide battery/connection counters (not per-app energy attribution). */
export interface WatchMetricSample {
	at: number;
	battery_pct: number | null;
	charging: 0 | 1 | null;
	poll_ok: number | null;
	poll_fail: number | null;
	last_latency_ms: number | null;
}

export interface WatchMetrics extends Omit<WatchMetricSample, 'at'> {
	name: string;
	last_poll: number;
	metrics_at: number | null;
	acknowledged: number;
	pending: number;
	history: WatchMetricSample[];
}

export interface WatchMetricsResponse {
	interval_seconds: number;
	watches: Record<string, WatchMetrics>;
}

export interface PairedWatch {
	id: string;
	name: string;
	paired_at: number;
	last_seen: number | null;
	address: string | null;
	/** registered for messages: on, or its app predates Web Push and needs an update */
	push: 'on' | 'blocked' | 'update' | null;
}

export interface Watches {
	watches: PairedWatch[];
	/** the address a watch pairs with (BITTY_PUBLIC_URL), or null when not set */
	address: string | null;
	/** pairing is open until then (epoch seconds), or closed */
	open_until: number | null;
	pending: { code: string; name: string; address: string; asked_at: number }[];
}

/** A computer whose Claude Code and Codex reach the watch (its token is never shown again). */
export interface Computer {
	id: string;
	name: string;
	made_at: number;
	/** when its hook last asked (epoch seconds), or never */
	last_seen: number | null;
}

export interface Computers {
	computers: Computer[];
}

/** What's connected to this Bitty. */
export interface Connected {
	/** an assistant is connected, whichever: `assistant` says which */
	hermes: boolean;
	assistant?: 'hermes' | 'openclaw' | null;
	openchamber: boolean;
	/** OpenChamber or a computer: the watch has its Agents page */
	agents: boolean;
	/** how many computers' Claude Code and Codex are connected */
	computers: number;
	home_assistant: boolean;
	worker: boolean;
	listening: boolean;
	/** the assistant's plugin asked for instant commands lately */
	commands_runner: boolean;
	/** the server signs pushes (it makes its key at first start) */
	push: boolean;
	/** how many watches pushes reach, and why not the others */
	push_watches: {
		watches: number;
		registered: number;
		blocked: number;
		update: number;
		refused: number;
	};
	openchamber_reachable?: boolean | null;
	worker_status: Worker;
}

/** The assistant's name, as the user knows it (a server from before
 * OpenClaw names none: Hermes); "Assistant" while none is connected. */
export function assistantName(connected: Pick<Connected, 'hermes' | 'assistant'>): string {
	if (connected.assistant === 'openclaw') return 'OpenClaw';
	return connected.assistant === 'hermes' || connected.hermes ? 'Hermes' : 'Assistant';
}
