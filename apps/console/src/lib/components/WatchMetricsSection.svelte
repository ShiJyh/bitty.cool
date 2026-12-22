<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type WatchMetricSample, type WatchMetricsResponse } from '#lib/api.svelte.js';
	import { ago, when } from '#lib/format.js';
	import Board from '#lib/components/Board.svelte';
	import Lamp from '#lib/components/Lamp.svelte';
	import Loading from '#lib/components/Loading.svelte';
	import Section from '#lib/components/Section.svelte';
	import { Button } from '#lib/components/ui/button/index.js';

	let found = $state<WatchMetricsResponse | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state(false);

	async function load() {
		if (busy) return;
		busy = true;
		try {
			found = await api<WatchMetricsResponse>('/v1/console/watch-metrics');
			problem = null;
		} catch (error) {
			problem = (error as Error).message;
		} finally {
			busy = false;
		}
	}

	onMount(() => {
		void load();
		const refresh = setInterval(() => {
			if (document.visibilityState === 'visible') void load();
		}, 60_000);
		return () => clearInterval(refresh);
	});

	const points = (history: WatchMetricSample[]) =>
		history.filter(
			(sample): sample is WatchMetricSample & { battery_pct: number } => sample.battery_pct !== null
		);

	const time = (at: number) => when(new Date(at * 1000).toISOString());

	/** Longest observed stretch >= 1 h, no sampled charging, no gaps >3 poll intervals (min 15 min).
	 * This is an estimate of total watch drain, not app-specific power. */
	function drain(history: WatchMetricSample[], interval: number): string {
		let start: (WatchMetricSample & { battery_pct: number }) | null = null;
		let previous: (WatchMetricSample & { battery_pct: number }) | null = null;
		let best: { hours: number; used: number } | null = null;
		for (const sample of points(history)) {
			if (sample.charging !== 0) {
				start = null;
				previous = null;
				continue;
			}
			if (
				!start ||
				(previous &&
					(sample.at - previous.at > Math.max(900, interval * 3) ||
						sample.battery_pct > previous.battery_pct))
			) {
				start = sample;
			}
			const hours = (sample.at - start.at) / 3600;
			if (hours >= 1 && (!best || hours > best.hours))
				best = { hours, used: start.battery_pct - sample.battery_pct };
			previous = sample;
		}
		return best ? `${(best.used / best.hours).toFixed(1)}% / h` : '–';
	}

	const ratio = (ok: number | null, failed: number | null) =>
		ok !== null && failed !== null && ok + failed > 0
			? `${((failed / (ok + failed)) * 100).toFixed(1)}%`
			: '–';

	const recent = (last: number, interval: number) =>
		Date.now() / 1000 - last <= Math.max(360, interval * 3);

	// Each point is a sample, not continuous device activity. Break the line
	// when a watch stopped reporting, so those gaps aren't drawn as readings.
	const W = 600;
	const H = 120;
	function traces(history: WatchMetricSample[], interval: number): string[] {
		const battery = points(history);
		if (!battery.length) return [];
		const t0 = battery[0].at;
		const span = Math.max(1, battery[battery.length - 1].at - t0);
		const chunks: string[][] = [];
		let last: number | null = null;
		for (const p of battery) {
			if (last === null || p.at - last > Math.max(900, interval * 3)) chunks.push([]);
			chunks[chunks.length - 1].push(
				`${((p.at - t0) * W) / span},${H - 6 - (p.battery_pct / 100) * (H - 12)}`
			);
			last = p.at;
		}
		return chunks.filter((chunk) => chunk.length > 1).map((chunk) => chunk.join(' '));
	}
</script>

<Section
	id="watch-metrics"
	title="Background checks · 后台监控"
	about="Battery and connection samples ride on the watch's existing notification checks. No extra watch requests. These are total watch battery readings, not MyBitty's app-only energy use."
>
	{#if found === null}
		<Loading {problem} retry={load}><p class="text-sm text-muted-foreground">Asking…</p></Loading>
	{:else}
		<div class="mb-4 flex flex-wrap items-center justify-between gap-2">
			<p class="text-sm text-muted-foreground">
				Server interval: <strong>{found.interval_seconds} sec</strong>. Samples retained 7 days;
				this view shows the last 48 hours.
			</p>
			<Button size="sm" variant="outline" disabled={busy} onclick={load}>Refresh</Button>
		</div>
		{#if problem}<p class="mb-2 text-sm text-muted-foreground">
				Last refresh failed: {problem}
			</p>{/if}
		{#each Object.entries(found.watches) as [id, watch] (id)}
			{@const battery = points(watch.history)}
			<div class="mb-8">
				<h3 class="mb-2 font-medium">{watch.name}</h3>
				<Board label={watch.name + ' background checks'}>
					<Lamp title="Last poll" lit={recent(watch.last_poll, found.interval_seconds)}>
						{ago(watch.last_poll)} · {recent(watch.last_poll, found.interval_seconds)
							? 'Recently checked'
							: 'No recent poll (sleep, network or background checks off)'}
					</Lamp>
					<Lamp
						title={`Whole watch battery · 整表电量 · ${
							watch.metrics_at
								? `${ago(watch.metrics_at)}${!recent(watch.metrics_at, found.interval_seconds) ? ' · stale sample' : ''}${watch.charging === 1 ? ', charging' : ''}`
								: 'No battery sample'
						}`}
						figure={watch.battery_pct === null ? '–' : `${watch.battery_pct}%`}
					/>
					<Lamp title="Whole watch drain" figure={drain(watch.history, found.interval_seconds)} />
					<Lamp title="Reported failures" figure={ratio(watch.poll_ok, watch.poll_fail)} />
					<Lamp
						title="Successful / failed polls"
						figure={watch.poll_ok === null || watch.poll_fail === null
							? '–'
							: `${watch.poll_ok} / ${watch.poll_fail}`}
					/>
					<Lamp
						title="Previous request latency"
						figure={watch.last_latency_ms === null ? '–' : `${watch.last_latency_ms} ms`}
					/>
					<Lamp title="Retained events awaiting receipt" figure={String(watch.pending)} />
				</Board>
				<p class="mt-3 text-xs text-muted-foreground">
					Poll counters are reported by the watch and may reset. A receipt confirms the watch
					processed a batch, not that the user read or approved anything.
				</p>
				{#if battery.length < 2}
					<p class="mt-4 text-sm text-muted-foreground">
						Waiting for battery history (a sample at most every five minutes).
					</p>
				{:else}
					<svg
						viewBox="0 0 {W} {H}"
						preserveAspectRatio="none"
						class="mt-4 h-32 w-full"
						role="img"
						aria-label="Whole watch battery over the reported period"
					>
						{#each [0, 50, 100] as level (level)}
							<line
								x1="0"
								x2={W}
								y1={H - 6 - (level / 100) * (H - 12)}
								y2={H - 6 - (level / 100) * (H - 12)}
								stroke="var(--border)"
							/>
						{/each}
						{#each traces(watch.history, found.interval_seconds) as line, index (index)}
							<polyline
								points={line}
								fill="none"
								stroke="var(--chart-2)"
								stroke-width="2"
								vector-effect="non-scaling-stroke"
							/>
						{/each}
					</svg>
					<div class="mt-1 flex justify-between text-xs text-muted-foreground">
						<span>{time(battery[0].at)}</span>
						<span>{time(battery[battery.length - 1].at)}</span>
					</div>
				{/if}
			</div>
		{:else}
			<p class="text-sm text-muted-foreground">
				No watch has checked for background notifications yet. Pair MyBitty and enable background
				checks.
			</p>
		{/each}
	{/if}
</Section>
