<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import Board from '#lib/components/Board.svelte';
	import Lamp from '#lib/components/Lamp.svelte';
	import LedFace from '#lib/components/LedFace.svelte';
	import LedLine from '#lib/components/LedLine.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import Section from '#lib/components/Section.svelte';
	import { read } from '#lib/act.js';
	import {
		api,
		assistantName,
		type Connected,
		type DaySummary,
		type Listening,
		type Watches,
		type WatchSettings
	} from '#lib/api.svelte.js';
	import { dayName, plural, when } from '#lib/format.js';
	import { messagesLamp } from '#lib/push.js';
	import { mood, refresh, status, workerLamp } from '#lib/status.svelte.js';

	// where the watch app is published, for a first watch
	const WATCH_APP = 'https://github.com/avilabss/bitty.cool/releases/latest';

	let settings = $state<WatchSettings | null>(null);
	let listening = $state<Listening | null>(null);
	let latest = $state<DaySummary | null | undefined>(undefined);
	let connected = $state<Connected | null>(null);
	/** how many watches are paired; null until known */
	let paired = $state<number | null>(null);
	let problem = $state<string | null>(null);
	// without Bitty's database there are no days or listening: said, not hidden
	let listeningProblem = $state<string | null>(null);
	let daysProblem = $state<string | null>(null);

	async function loadConnected() {
		problem = await read(async () => {
			[settings, connected] = await Promise.all([
				api<WatchSettings>('/v1/console/watch'),
				api<Connected>('/v1/console/connected')
			]);
		});
	}

	onMount(() => {
		void refresh();
		void loadConnected();
		void api<Watches>('/v1/console/watches').then(
			(found) => (paired = found.watches.length),
			() => {}
		);
		void read(async () => (listening = await api<Listening>('/v1/console/listening'))).then(
			(why) => (listeningProblem = why)
		);
		void read(async () => {
			latest = (await api<{ days: DaySummary[] }>('/v1/console/days')).days[0] ?? null;
		}).then((why) => (daysProblem = why));
	});

	const words = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine'];
	const waiting = $derived(status.unnamed + status.proposals);
	const worker = $derived(status.worker);
	const workerNow = $derived(workerLamp(worker));
	const messages = $derived(messagesLamp(connected?.push_watches));
	const where = (on: 'worker' | 'watch') => (on === 'worker' ? 'the worker' : 'the watch');
	// whether the watch is set to hear or speak with the worker
	// without a worker set up, the watch does both whatever the settings say
	const hearing = $derived(
		worker?.set_up === false ? 'watch' : (settings?.watch.hearing ?? 'watch')
	);
	const speaking = $derived(
		worker?.set_up === false ? 'watch' : (settings?.watch.speaking ?? 'watch')
	);
	const workerUsed = $derived(
		settings !== null &&
			(settings.watch.hearing === 'worker' ||
				(settings.watch.speak && settings.watch.speaking === 'worker'))
	);
</script>

<svelte:head>
	<title>Bitty</title>
</svelte:head>

<header class="hero">
	<div class="hero-face">
		<LedFace mood={status.loaded ? mood() : 'idle'} label="Bitty's face" />
	</div>
	<div class="min-w-0 space-y-5">
		<h1 class="headline bitty-display">
			{#if paired === 0}
				No watch yet.
			{:else if !status.loaded}
				Looking around…
			{:else if waiting === 0 && !status.counted}
				Couldn’t count what waits for you.
			{:else if waiting === 0}
				Nothing waits for you.
			{:else}
				{waiting < words.length ? words[waiting] : waiting}
				{waiting === 1 ? 'thing waits' : 'things wait'} for you.
			{/if}
		</h1>
		{#if paired === 0}
			<p class="max-w-[52ch] text-muted-foreground">
				Install Bitty on your Wear OS watch, then pair it here. Everything else starts from there.
			</p>
			<div class="flex flex-wrap gap-2">
				<Button href="{resolve('/settings')}#watches">Pair a watch</Button>
				<Button href={WATCH_APP} variant="outline" target="_blank" rel="noreferrer">
					Get the watch app
				</Button>
			</div>
		{:else if status.loaded && !status.counted}
			<p class="text-muted-foreground">
				Bitty's server didn't say how many voices or commands wait{waiting
					? ', so there may be more'
					: ''}. She asks again when you come back to Now.
			</p>
		{:else if status.loaded && waiting === 0}
			<p class="text-muted-foreground">Everyone heard has a name, and no command waits.</p>
		{/if}
		{#if waiting && paired !== 0}
			<div class="flex flex-wrap gap-2">
				{#if status.unnamed}
					<Button href={resolve('/voices')}>
						Name {plural(status.unnamed, 'voice', 'voices')}
					</Button>
				{/if}
				{#if status.proposals}
					<Button href={resolve('/commands')} variant={status.unnamed ? 'outline' : 'default'}>
						Review {plural(status.proposals, 'command', 'commands')}
					</Button>
				{/if}
			</div>
		{/if}
	</div>
</header>

<div class="led-rule mb-10"></div>

{#if connected === null}
	<Section title="Connected" about="What this Bitty reaches, and whether each answers now.">
		<Loading {problem} retry={loadConnected}>
			<p class="text-sm text-muted-foreground">Asking…</p>
		</Loading>
	</Section>
{:else}
	<Section title="Connected" about="What this Bitty reaches, and whether each answers now.">
		<Board label="Connections">
			<Lamp title={assistantName(connected)} lit={connected.hermes}>
				{connected.hermes
					? 'Answers on the watch.'
					: 'Not connected: the watch runs only its commands.'}
			</Lamp>
			<Lamp title="{assistantName(connected)}’s plugin" lit={connected.commands_runner}>
				{connected.commands_runner
					? 'Runs the commands you approved.'
					: 'Not seen lately: approved commands can’t run.'}
			</Lamp>
			<Lamp
				title="OpenChamber"
				lit={connected.openchamber ? (connected.openchamber_reachable ? true : 'warn') : false}
			>
				{!connected.openchamber
					? 'Not connected.'
					: connected.openchamber_reachable
						? 'What it waits on reaches the watch.'
						: 'Connected, but it doesn’t answer right now.'}
			</Lamp>
			<Lamp title="Claude Code and Codex" lit={connected.computers > 0} href={resolve('/settings')}>
				{connected.computers
					? `${plural(connected.computers, 'computer asks', 'computers ask')} on the watch while you’re away.`
					: 'No computer connected: connect one in Settings.'}
			</Lamp>
			<Lamp title="Home Assistant" lit={connected.home_assistant}>
				{connected.home_assistant ? 'Takes home commands.' : 'Not connected.'}
			</Lamp>
			<Lamp title="Messages" lit={messages.lit}>{messages.text}</Lamp>
			<Lamp title="Worker" lit={workerNow.lit} href={resolve('/settings')}>
				{workerNow.text}
			</Lamp>
			{#if settings}
				<Lamp title="Talking" lit={settings.watch.speak} href={resolve('/settings')}>
					Hears with {where(hearing)}; {settings.watch.speak
						? `speaks with ${where(speaking)}`
						: 'replies are shown, not spoken'}.{workerUsed && worker?.set_up && !worker.reachable
						? ' The watch stands in while the worker doesn’t answer.'
						: ''}
				</Lamp>
			{/if}
		</Board>
	</Section>
{/if}

{#if listeningProblem}
	<Section title="Listening all day">
		<LedLine>Not shown: {listeningProblem}</LedLine>
	</Section>
{:else if listening}
	<Section title="Listening all day" about="What the watch recorded, waiting for the night.">
		<Board label="Listening">
			<Lamp
				title="Listen all day"
				lit={listening.ambient && !listening.paused}
				href={resolve('/listening')}
			>
				{listening.paused ? 'Paused.' : listening.ambient ? 'On.' : 'Off.'}
			</Lamp>
			<Lamp
				title="recordings waiting for tonight's transcription"
				figure={String(listening.waiting)}
			/>
			<Lamp
				title={listening.last_piece
					? `battery at the last recording, ${when(listening.last_piece.at)}${listening.last_piece.charging ? ', charging' : ''}`
					: 'nothing recorded yet'}
				figure={listening.last_piece ? `${listening.last_piece.percent}%` : '–'}
			/>
		</Board>
	</Section>
{/if}

{#if daysProblem}
	<Section title="The last day heard">
		<LedLine>Not shown: {daysProblem}</LedLine>
	</Section>
{:else if latest !== undefined}
	<Section title="The last day heard">
		{#if latest}
			<a class="day" href={resolve('/days/[day]', { day: latest.day })}>
				<span class="day-name bitty-display">{dayName(latest.day)}</span>
				<span class="text-muted-foreground">
					{plural(latest.utterances, 'thing said', 'things said')}{latest.note
						? ", with Bitty's note"
						: ''}
				</span>
			</a>
		{:else}
			<p class="text-muted-foreground">
				Nothing transcribed yet. With <a class="underline" href={resolve('/listening')}>
					listening all day
				</a> on, the night transcribes what the watch heard.
			</p>
		{/if}
	</Section>
{/if}

<style>
	.hero {
		display: grid;
		grid-template-columns: 9rem minmax(0, 1fr);
		align-items: center;
		gap: 2.5rem;
		margin: 1.5rem 0 2.5rem;
	}
	.hero-face {
		width: 9rem;
	}
	.headline {
		font-size: clamp(1.75rem, 3.2vw, 2.75rem);
		line-height: 1.1;
		letter-spacing: -0.01em;
		color: var(--bitty-violet-100);
	}
	@media (min-width: 64rem) {
		.hero {
			grid-template-columns: 12rem minmax(0, 1fr);
			gap: 3rem;
		}
		.hero-face {
			width: 12rem;
		}
	}
	@media (max-width: 36rem) {
		.hero {
			grid-template-columns: 5rem minmax(0, 1fr);
			gap: 1.25rem;
		}
		.hero-face {
			width: 5rem;
		}
	}
	.day {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
	}
	.day-name {
		font-size: 1.75rem;
		color: var(--bitty-violet-100);
	}
	.day:hover .day-name {
		color: var(--bitty-led);
	}
</style>
