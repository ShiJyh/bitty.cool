<script lang="ts">
	import { onMount, type Snippet } from 'svelte';
	import { Face, type Mood } from '../../../../../packages/face/player/player';

	// A watch, drawn, with Bitty's face on its round screen: the watch's own
	// frames (the round export, served at /watch-face), each cell an LED as the
	// watch paints them, nothing outside the circle. The case is the watch's;
	// her face itself has no frame. `children` is what the screen shows over her.
	let { mood, children }: { mood: Mood; children?: Snippet } = $props();

	const FRAME_INTERVAL = 1000 / 30;
	const RETRY_MS = 5000;

	let screen: HTMLDivElement;
	let canvas: HTMLCanvasElement;
	let redraw: (() => void) | undefined;

	$effect(() => {
		void mood;
		redraw?.();
	});

	onMount(() => {
		const ctx = canvas.getContext('2d')!;
		const still = matchMedia('(prefers-reduced-motion: reduce)');
		let face: Face | undefined;
		let loading = false;
		let side = 0;
		let shown: Mood | null = null;
		let loopStart = performance.now();
		let visible = false;
		let raf = 0;
		let lastFrame = 0;
		let retry = 0;

		function layout() {
			const dpr = Math.min(devicePixelRatio || 1, 2);
			side = screen.clientWidth;
			canvas.width = Math.round(side * dpr);
			canvas.height = Math.round(side * dpr);
			ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
		}

		function render(now: number) {
			if (!face) return;
			if (mood !== shown) {
				shown = mood;
				loopStart = now;
			}
			const length = face.loopMs(mood);
			const ms = still.matches ? length / 2 : (now - loopStart) % length;
			const pixels = face.frame(mood, ms, new Date());
			if (!pixels) {
				face.prepare(mood).then(
					() => render(performance.now()),
					() => {}
				);
				return;
			}
			paint(pixels, face.size);
		}

		function paint(pixels: Uint8ClampedArray, size: number) {
			const cell = side / size;
			const gap = cell >= 4 ? cell * 0.14 : 0;
			ctx.clearRect(0, 0, side, side);
			ctx.save();
			ctx.beginPath();
			ctx.arc(side / 2, side / 2, side / 2, 0, Math.PI * 2);
			ctx.clip();
			for (let i = 0; i < size * size; i++) {
				const p = i * 4;
				ctx.fillStyle = `rgb(${pixels[p]},${pixels[p + 1]},${pixels[p + 2]})`;
				ctx.beginPath();
				ctx.roundRect(
					(i % size) * cell + gap / 2,
					Math.floor(i / size) * cell + gap / 2,
					cell - gap,
					cell - gap,
					gap
				);
				ctx.fill();
			}
			ctx.restore();
		}

		function tick(now: number) {
			raf = requestAnimationFrame(tick);
			if (now - lastFrame < FRAME_INTERVAL) return;
			lastFrame = now;
			render(now);
		}

		function run() {
			cancelAnimationFrame(raf);
			if (visible && face && !still.matches) raf = requestAnimationFrame(tick);
			else render(performance.now());
		}

		// her frames are fetched only once the watch comes near the screen
		function load() {
			if (face || loading) return;
			loading = true;
			Face.load('/watch-face').then(
				(loaded) => {
					face = loaded;
					loaded.prepare(mood).then(run, () => {});
				},
				() => {
					loading = false;
					retry = window.setTimeout(load, RETRY_MS);
				}
			);
		}

		const seen = new IntersectionObserver(
			([entry]) => {
				visible = entry.isIntersecting;
				if (visible) load();
				run();
			},
			{ rootMargin: '200px' }
		);
		seen.observe(screen);
		const resize = new ResizeObserver(() => {
			layout();
			render(performance.now());
		});
		resize.observe(screen);
		still.addEventListener('change', run);
		redraw = () => {
			if (still.matches || !visible) render(performance.now());
		};

		return () => {
			redraw = undefined;
			cancelAnimationFrame(raf);
			clearTimeout(retry);
			seen.disconnect();
			resize.disconnect();
			still.removeEventListener('change', run);
		};
	});
</script>

<div class="watch" aria-hidden="true">
	<div class="case">
		<div class="screen" bind:this={screen}>
			<canvas bind:this={canvas}></canvas>
			{#if children}
				<div class="over">{@render children()}</div>
			{/if}
		</div>
	</div>
</div>

<style>
	/* a round watch, as seen from the front: strap, case, crown, screen */
	.watch {
		position: relative;
		width: 100%;
		padding: 34% 0;
		container-type: inline-size;
	}

	/* the strap, behind the case, top and bottom */
	.watch::before {
		content: '';
		position: absolute;
		inset: 0 22%;
		border-radius: 18% / 8%;
		background:
			repeating-linear-gradient(
				to bottom,
				transparent 0 6cqw,
				color-mix(in oklab, var(--bitty-violet-300) 6%, transparent) 6cqw 6.6cqw
			),
			linear-gradient(
				to right,
				color-mix(in oklab, var(--bitty-violet-800) 55%, var(--bitty-ink)),
				color-mix(in oklab, var(--bitty-violet-800) 80%, var(--bitty-ink)) 50%,
				color-mix(in oklab, var(--bitty-violet-800) 55%, var(--bitty-ink))
			);
		mask-image: linear-gradient(to bottom, transparent, #000 14%, #000 86%, transparent);
	}

	.case {
		position: relative;
		aspect-ratio: 1;
		border-radius: 50%;
		padding: 7.5%;
		background: conic-gradient(
			from 210deg,
			#3a3550,
			#8e88a6 12%,
			#4a4462 28%,
			#272338 45%,
			#6d6788 62%,
			#2c283d 80%,
			#3a3550
		);
		box-shadow:
			0 2cqw 6cqw rgb(0 0 0 / 0.5),
			inset 0 0 0 0.6cqw rgb(255 255 255 / 0.06);
	}

	/* the crown, and the button under it */
	.case::before,
	.case::after {
		content: '';
		position: absolute;
		right: -3.2%;
		width: 4.5%;
		height: 12%;
		border-radius: 1.5cqw;
		background: linear-gradient(to right, #4a4462, #8e88a6, #3a3550);
	}

	.case::before {
		top: 28%;
	}

	.case::after {
		top: 60%;
		height: 9%;
	}

	.screen {
		position: relative;
		aspect-ratio: 1;
		border-radius: 50%;
		background: #000;
		overflow: hidden;
		box-shadow: 0 0 0 1.4cqw #000;
	}

	canvas {
		display: block;
		width: 100%;
		height: 100%;
	}

	/* what the screen shows under her eyes */
	.over {
		position: absolute;
		inset: auto 14% 9%;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 2cqw;
		text-align: center;
		font-size: 5.2cqw;
		line-height: 1.2;
		color: var(--bitty-violet-100);
		text-shadow:
			0 0 1cqw #000,
			0 0 2cqw #000;
	}
</style>
