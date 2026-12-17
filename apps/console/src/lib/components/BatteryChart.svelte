<script lang="ts">
	import type { BatteryPoint } from '#lib/api.svelte.js';
	import { when } from '#lib/format.js';

	let { points }: { points: BatteryPoint[] } = $props();

	const W = 600;
	const H = 160;
	const t0 = $derived(Date.parse(points[0]?.at ?? '0'));
	const t1 = $derived(Date.parse(points.at(-1)?.at ?? '0'));
	const x = (p: BatteryPoint) => ((Date.parse(p.at) - t0) / Math.max(1, t1 - t0)) * W;
	const y = (p: BatteryPoint) => H - 8 - p.percent * ((H - 16) / 100);
	const line = $derived(points.map((p) => `${x(p)},${y(p)}`).join(' '));
	const area = $derived(`0,${H} ${line} ${W},${H}`);
</script>

{#if points.length < 2}
	<p class="text-sm text-muted-foreground">
		Not enough yet: each recording the watch sends adds a point.
	</p>
{:else}
	<svg
		viewBox="0 0 {W} {H}"
		preserveAspectRatio="none"
		class="h-40 w-full"
		role="img"
		aria-label="Battery over the last 48 hours"
	>
		<defs>
			<linearGradient id="battery-fill" x1="0" x2="0" y1="0" y2="1">
				<stop offset="0%" stop-color="var(--chart-2)" stop-opacity="0.35" />
				<stop offset="100%" stop-color="var(--chart-2)" stop-opacity="0" />
			</linearGradient>
		</defs>
		{#each [0, 50, 100] as level (level)}
			<line
				x1="0"
				x2={W}
				y1={H - 8 - level * ((H - 16) / 100)}
				y2={H - 8 - level * ((H - 16) / 100)}
				stroke="var(--border)"
			/>
		{/each}
		<polygon points={area} fill="url(#battery-fill)" />
		<polyline
			points={line}
			fill="none"
			stroke="var(--chart-2)"
			stroke-width="2"
			vector-effect="non-scaling-stroke"
		/>
	</svg>
	<div class="mt-1 flex justify-between text-xs text-muted-foreground">
		<span>{when(points[0].at)}</span>
		<span>{when(points.at(-1)!.at)}</span>
	</div>
{/if}
