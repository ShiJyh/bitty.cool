<script lang="ts">
	import { onMount } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { Switch } from '#lib/components/ui/switch/index.js';
	import BatteryChart from '#lib/components/BatteryChart.svelte';
	import Board from '#lib/components/Board.svelte';
	import Lamp from '#lib/components/Lamp.svelte';
	import JudgesSection from '#lib/components/JudgesSection.svelte';
	import LedLine from '#lib/components/LedLine.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Section from '#lib/components/Section.svelte';
	import { act, read, runNight } from '#lib/act.js';
	import { api, changeWatch, post, SECOND_LANGUAGES, type Listening } from '#lib/api.svelte.js';
	import { drain, plural, when } from '#lib/format.js';

	let status = $state<Listening | null>(null);
	let problem = $state<string | null>(null);
	let keep = $state(30);
	let keepAudio = $state(7);
	let at = $state('04:30');
	let languages = $state('en');
	let saving = $state(false);
	// what the fields were last filled with from the server: a field is
	// filled again only when the server's value changed, never over typing
	let filled = { keep: NaN, keepAudio: NaN, at: '', languages: '' };

	/** Reads it all again; whether it could. */
	async function load(): Promise<boolean> {
		let fresh = false;
		problem = await read(async () => {
			const found = await api<Listening>('/v1/console/listening');
			const night = found.night.languages.join(', ');
			if (found.keep_days !== filled.keep) keep = filled.keep = found.keep_days;
			if (found.keep_audio_days !== filled.keepAudio)
				keepAudio = filled.keepAudio = found.keep_audio_days;
			if (found.night.at !== filled.at) at = filled.at = found.night.at;
			if (night !== filled.languages) languages = filled.languages = night;
			status = found;
			fresh = true;
		}, status !== null);
		return fresh;
	}

	const codes = (typed: string) =>
		typed
			.split(/[\s,]+/)
			.map((code) => code.trim().toLowerCase())
			.filter(Boolean);

	async function saveNight(event: SubmitEvent) {
		event.preventDefault();
		const night = { at, languages: codes(languages) };
		if (await act(() => post('/v1/console/night', night), 'Saved')) await load();
	}

	// while the night runs, looked at again until it's done; stopped on leaving
	let watching = 0;
	async function runNow() {
		if (!(await runNight())) return;
		await load();
		clearInterval(watching);
		watching = window.setInterval(async () => {
			// a read that fails stops it: the page says why, once
			if (!(await load()) || !status?.night_status.running) clearInterval(watching);
		}, 5000);
	}

	function lastNight(): string {
		const last = status?.night_status.last;
		if (!last) return 'It hasn’t run since the server started.';
		const ended = when(new Date(last.finished * 1000).toISOString());
		if (last.failed) return `The last one, ${ended}, stopped: ${last.failed}`;
		const parts = [`${plural(last.done ?? 0, 'recording', 'recordings')} transcribed`];
		if (last.set_aside) parts.push(`${last.set_aside} set aside, unreadable`);
		if (last.forgotten) parts.push(`${last.forgotten} old ones forgotten`);
		return `The last one, ${ended}: ${parts.join(', ')}.`;
	}

	onMount(() => {
		void load();
		return () => clearInterval(watching);
	});

	async function listen(on: boolean) {
		const done = on ? 'On: it starts the next time Bitty opens on the watch' : 'Off';
		saving = true;
		// the server's answer first, then a fresh read (after a failure too)
		await act(async () => {
			status!.ambient = (await changeWatch({ ambient: on })).watch.ambient;
		}, done);
		await load();
		saving = false;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const kept = { keep_days: keep, keep_audio_days: Math.min(keepAudio, keep) };
		if (await act(() => post('/v1/console/listening', kept), 'Saved')) await load();
	}
</script>

<PageHeader
	title="Listening"
	lead="The watch records what's said around you all day. Each night the worker transcribes it; the recordings are kept as long as you say below, to play and to transcribe again, and a few seconds of each voice to put a name to it."
/>

{#if status === null}
	<Loading {problem} retry={load}><Skeleton class="h-96 w-full rounded-xl" /></Loading>
{:else}
	<Section
		title="Listen all day"
		about="Switched on here, it starts the next time Bitty opens on the watch (Android's rule for the microphone)."
	>
		<label class="flex items-center gap-3">
			<!-- shows what the server has; a change shows once it's saved -->
			<Switch
				bind:checked={() => status!.ambient, (on) => listen(on)}
				disabled={saving}
				aria-label="Listen all day"
			/>
			<span>{status.ambient ? 'On' : 'Off'}</span>
		</label>
		{#if status.paused}
			<p class="mt-2 text-sm text-muted-foreground">
				Bitty is paused, so nothing is heard till you turn Pause off in Settings.
			</p>
		{/if}
	</Section>

	<Section title="Tonight and the battery">
		<Board label="Tonight and the battery">
			<Lamp
				title="recordings waiting for tonight ({(status.waiting_bytes / 1e6).toFixed(0)} MB){status
					.night_status.again
					? `, and ${status.night_status.again} to transcribe again`
					: ''}"
				figure={String(status.waiting + status.night_status.again)}
			/>
			<Lamp
				title={status.last_piece
					? `battery at the last recording, ${when(status.last_piece.at)}${status.last_piece.charging ? ', charging' : ''}`
					: 'nothing recorded yet'}
				figure={status.last_piece ? `${status.last_piece.percent}%` : '–'}
			/>
			<Lamp title="battery used while listening, off the charger" figure={drain(status.battery)} />
			<Lamp
				title="days of transcripts kept"
				figure={status.days === null ? '–' : String(status.days)}
			/>
		</Board>
		<div class="mt-8"><BatteryChart points={status.battery} /></div>
		<p class="mt-2 text-sm text-muted-foreground">Battery over the last 48 hours.</p>
	</Section>

	<Section
		title="The night"
		about="When the worker transcribes the day, and the languages spoken around you, which it listens for."
	>
		{#if !status.night_status.set_up}
			<LedLine class="mb-4">
				No worker is set up for this Bitty, so nothing is transcribed. What the watch records waits
				here.
			</LedLine>
		{:else}
			<LedLine lit={status.night_status.running} class="mb-4">
				{status.night_status.running ? 'Running now.' : lastNight()}
			</LedLine>
		{/if}
		<form class="flex flex-wrap items-center gap-2" onsubmit={saveNight}>
			<span>At</span>
			<Input type="time" class="w-32" aria-label="When the night runs" bind:value={at} />
			<span>in</span>
			<Input class="w-40" aria-label="Languages" placeholder="en, es" bind:value={languages} />
			<Button
				type="submit"
				disabled={at === status.night.at &&
					codes(languages).join() === status.night.languages.join()}
			>
				Save
			</Button>
			<Button
				variant="outline"
				disabled={!status.night_status.set_up || status.night_status.running}
				onclick={runNow}
			>
				Run it now
			</Button>
		</form>
		<p class="mt-2 text-sm text-muted-foreground">
			Languages as two-letter codes (en, es, de…){status.second_language
				? `, and ${SECOND_LANGUAGES[status.second_language]} too, the second language you speak to her (Settings)`
				: ''}. The time is Bitty's server's.
		</p>
	</Section>

	<JudgesSection />

	<Section
		title="Keeping"
		about="Older days are deleted each night. Recordings are kept to be played on a day's page and transcribed again (Days), never longer than the day's transcript; 0 deletes each once it's transcribed."
	>
		<form class="grid max-w-md grid-cols-[auto_6rem_auto] items-center gap-2" onsubmit={save}>
			<span>Keep each day's transcript for</span>
			<Input type="number" min="1" max="365" aria-label="Days of transcripts" bind:value={keep} />
			<span>days</span>
			<span>and its recordings for</span>
			<Input
				type="number"
				min="0"
				max={keep}
				aria-label="Days of recordings"
				bind:value={keepAudio}
			/>
			<span>days</span>
			<Button
				type="submit"
				class="col-start-1 justify-self-start"
				disabled={keep === status.keep_days && keepAudio === status.keep_audio_days}
			>
				Save
			</Button>
		</form>
	</Section>
{/if}
