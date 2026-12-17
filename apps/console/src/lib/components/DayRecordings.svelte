<script lang="ts">
	import { API, recordingPath, type Recording } from '#lib/api.svelte.js';
	import { heard, time } from '#lib/format.js';

	let { recordings }: { recordings: Recording[] } = $props();

	let player = $state<HTMLAudioElement>();
	const key = (recording: Recording) => `${recording.watch}/${recording.piece}`;
	// the one asked for, or the first, ready to play; nothing plays until asked
	let picked = $state<string | null>(null);
	const current = $derived(
		recordings.find((recording) => key(recording) === picked) ?? recordings[0] ?? null
	);
	// where to start once the recording asked for has loaded (seconds)
	let startAt: number | null = null;

	/** Plays the recording `piece` (its transcribed one, which a line's is)
	 * from `at` seconds into it. */
	export function play(piece: number | Recording, at = 0) {
		const found =
			typeof piece === 'number'
				? (recordings.find((recording) => recording.piece === piece && recording.transcribed) ??
					recordings.find((recording) => recording.piece === piece))
				: piece;
		if (!found || !player) return;
		if (
			current &&
			key(current) === key(found) &&
			player.readyState >= HTMLMediaElement.HAVE_METADATA
		) {
			player.currentTime = at;
			void player.play();
			return;
		}
		startAt = at;
		picked = key(found);
	}

	function loaded() {
		if (!player || startAt === null) return;
		player.currentTime = startAt;
		startAt = null;
		void player.play();
	}
</script>

<div class="space-y-3">
	<audio
		bind:this={player}
		controls
		preload="metadata"
		class="h-10 w-full"
		src={current ? API + recordingPath(current) : undefined}
		onloadedmetadata={loaded}
	></audio>
	<ul class="flex flex-wrap gap-1.5" aria-label="The day's recordings">
		{#each recordings as recording (key(recording))}
			<li>
				<button
					type="button"
					class="rounded-md border px-2 py-1 text-sm tabular-nums hover:bg-accent {current &&
					key(current) === key(recording)
						? 'border-primary text-primary'
						: 'text-muted-foreground'}"
					aria-current={current !== null && key(current) === key(recording)}
					onclick={() => play(recording)}
				>
					{time(recording.start)}
					<span class="opacity-70">
						{recording.seconds === null ? '' : heard(recording.seconds)}
					</span>
				</button>
			</li>
		{/each}
	</ul>
</div>
