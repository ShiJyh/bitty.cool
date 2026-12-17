<script lang="ts" module>
	import { Face, type Mood } from '../../../../../packages/face/player/player';

	// one face for every copy on the page (the sidebar's and Now's): its
	// manifest and frames are loaded once; a failed load is tried again
	let loading: Promise<Face> | null = null;
	function loadFace(base: string): Promise<Face> {
		loading ??= Face.load(base).catch((error) => {
			loading = null;
			throw error;
		});
		return loading;
	}
</script>

<script lang="ts">
	// Bitty's face as the site and the watch show it: an LED panel playing
	// one mood, from the frames packages/face exports (static/face is the
	// site's, linked), through packages/face's player. Reduced motion shows each mood still, at its middle.
	import { onMount } from 'svelte';
	import { asset } from '$app/paths';

	let { mood = 'idle', label }: { mood?: Mood; label: string } = $props();

	const FRAME_MS = 1000 / 30;
	const RETRY_MS = 5000;

	let box: HTMLDivElement;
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
		let side = 0;
		let shown: Mood = mood;
		let loopStart = performance.now();
		let raf = 0;
		let last = 0;
		let retry = 0;
		// the pixels last drawn: the same frame again isn't drawn again
		let drawn: Uint8ClampedArray | null = null;
		let onScreen = true;

		function layout() {
			const dpr = Math.min(devicePixelRatio || 1, 2);
			side = box.clientWidth;
			drawn = null;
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
			const length = face.loopMs(shown);
			const ms = still.matches ? length / 2 : (now - loopStart) % length;
			const pixels = face.frame(shown, ms, new Date());
			if (!pixels) {
				face.prepare(shown).then(
					() => render(performance.now()),
					() => {}
				);
				return;
			}
			if (drawn && pixels.every((value, i) => value === drawn![i])) return;
			drawn = pixels;
			const size = face.size;
			const cell = side / size;
			const gap = cell >= 4 ? cell * 0.14 : 0;
			ctx.clearRect(0, 0, side, side);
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
		}

		function tick(now: number) {
			// off screen (scrolled away, a folded sidebar's hidden copy): no frames
			if (!onScreen) return;
			raf = requestAnimationFrame(tick);
			if (now - last < FRAME_MS) return;
			last = now;
			render(now);
		}

		function start() {
			// the folder the face's frames are in, beside its manifest
			loadFace(asset('face/face.json').replace(/\/face\.json$/, '')).then(
				(loaded) => {
					face = loaded;
					render(performance.now());
				},
				() => (retry = window.setTimeout(start, RETRY_MS))
			);
		}

		layout();
		start();
		redraw = () => {
			drawn = null;
			render(performance.now());
		};
		const resize = new ResizeObserver(() => {
			layout();
			render(performance.now());
		});
		resize.observe(box);
		const seen = new IntersectionObserver(([entry]) => {
			const was = onScreen;
			onScreen = entry.isIntersecting;
			if (onScreen && !was && !still.matches) {
				cancelAnimationFrame(raf);
				raf = requestAnimationFrame(tick);
			}
		});
		seen.observe(box);
		const onStill = () => {
			cancelAnimationFrame(raf);
			if (still.matches) render(performance.now());
			else raf = requestAnimationFrame(tick);
		};
		still.addEventListener('change', onStill);
		if (!still.matches) raf = requestAnimationFrame(tick);
		return () => {
			redraw = undefined;
			cancelAnimationFrame(raf);
			clearTimeout(retry);
			resize.disconnect();
			seen.disconnect();
			still.removeEventListener('change', onStill);
		};
	});
</script>

<div class="face" bind:this={box} role="img" aria-label={label}>
	<canvas bind:this={canvas}></canvas>
</div>

<style>
	.face {
		width: 100%;
		aspect-ratio: 1;
		border-radius: 18%;
		overflow: hidden;
		background: var(--bitty-ink);
		box-shadow: 0 0 48px -12px var(--bitty-violet-500);
	}
	canvas {
		display: block;
		width: 100%;
		height: 100%;
	}
</style>
