<script lang="ts">
	import { onMount } from 'svelte';
	import { Face, MOODS, type Gaze, type Mood } from '../../../../../packages/face/player/player';

	let { mood = 'auto', playing = $bindable('idle') }: { mood?: Mood | 'auto'; playing?: Mood } =
		$props();

	// What Bitty does when nobody picks a mood, like the panel's --keep list.
	const PLAYLIST: Mood[] = [
		'idle',
		'happy',
		'idle',
		'surprised',
		'clock',
		'love',
		'idle',
		'sleepy',
		'thinking'
	];
	const FRAME_INTERVAL = 1000 / 30;
	const RETRY_MS = 5000; // after a failed download

	// Her eyes follow the pointer in the moods where they're open and free to:
	// not happy's arcs, the hearts, sleepy eyes, the clock, or a mood that
	// looks somewhere of its own (thinking, asking, offline).
	const FOLLOWS = new Set<Mood>(['idle', 'surprised', 'listening', 'speaking']);
	// how far, in LEDs of the 32×32 panel: inside her own glances (about 2)
	const LOOK_X = 1.5;
	const LOOK_Y = 1;
	const TOWARD_MS = 120; // easing toward the pointer
	const BACK_MS = 400; // and back to the middle, more slowly
	// back at once in a mood that doesn't follow: every mood starts on the same
	// open eyes, and its hearts or arcs come after a blink (550 ms in), by when
	// nothing of the gaze is left on them
	const AWAY_MS = 80;
	// She notices the pointer only near her: within this share of her width
	// around the panel (the picker under her too), not across the page. While
	// it moves there, her moods hold and her eyes follow it; once it stops for
	// PAUSE_MS or leaves, they ease back and her moods carry on.
	const NEAR = 0.2;
	const PAUSE_MS = 1500;
	// from a mood whose eyes can't follow into her open eyes, and back
	const FADE_MS = 300;

	let box: HTMLButtonElement;
	let canvas: HTMLCanvasElement;
	let redraw: (() => void) | undefined;

	// a still face (reduced motion) is drawn again only when something changes
	$effect(() => {
		void mood;
		redraw?.();
	});

	onMount(() => {
		const ctx = canvas.getContext('2d')!;
		const still = matchMedia('(prefers-reduced-motion: reduce)');
		let face: Face | undefined;
		let side = 0;

		let current: Mood = mood === 'auto' ? PLAYLIST[0] : mood;
		let step = 0; // in the playlist
		let reaction: Mood | null = null; // played once on a click, then back to `current`
		let reactionTimer = 0; // ends a reaction when nothing animates (reduced motion)
		let loopStart = performance.now();
		let loopAt = new Date(); // the time the clock shows in this loop
		let lastMood = mood;
		let shownMinute = -1; // for redrawing a still clock when the minute changes
		let asked: Mood | null = null; // the mood whose frames were last asked for
		let retryAt = 0; // when to ask again, if they failed to load
		let loadTimer = 0; // tries again: the manifest, or frames that failed
		// the pointer, where it last was (null once it left the window), and the
		// gaze easing toward it
		let pointer: { x: number; y: number; at: number } | null = null;
		// the playlist's mood she left to follow the pointer, resumed after
		let interrupted: Mood | null = null;
		// the mood she was in when she was pressed, or had left to follow the
		// pointer: a poke reacts to that (a sleeping face wakes up surprised)
		let pressed: Mood | null = null;
		// what was on the panel when the mood changed under her eyes, faded from
		let fade: { from: Uint8ClampedArray; start: number } | null = null;
		let lastPixels: Uint8ClampedArray | null = null;
		const gaze: Gaze = { x: 0, y: 0 };
		let gazedAt = 0;
		let lookReady = false; // the glass a gaze needs, loaded
		let lookRetryAt = 0;

		function layout() {
			const dpr = Math.min(devicePixelRatio || 1, 2);
			side = box.clientWidth;
			canvas.width = Math.round(side * dpr);
			canvas.height = Math.round(side * dpr);
			ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
		}

		function shownMood(): Mood {
			return reaction ?? current;
		}

		/** Whether the pointer is near her and moved lately. */
		function watched(now: number): boolean {
			if (!pointer || now - pointer.at > PAUSE_MS) return false;
			const r = box.getBoundingClientRect();
			const dx = Math.max(r.left - pointer.x, 0, pointer.x - r.right);
			const dy = Math.max(r.top - pointer.y, 0, pointer.y - r.bottom);
			return Math.hypot(dx, dy) <= r.width * NEAR;
		}

		/** Where she'd look now: toward the pointer while it's watching her, as
		 * far as LOOK_X and LOOK_Y once it's a face's width away; ahead
		 * otherwise, while her face fades, or when the mood doesn't follow. */
		function aim(shown: Mood, size: number, looked: boolean): Gaze {
			if (!pointer || !looked || fade || !FOLLOWS.has(shown)) return { x: 0, y: 0 };
			const r = box.getBoundingClientRect();
			const dx = pointer.x - (r.left + r.width / 2);
			const dy = pointer.y - (r.top + r.height / 2);
			const away = Math.hypot(dx, dy);
			if (!away || !r.width) return { x: 0, y: 0 };
			const reach = (Math.min(1, away / r.width) / away) * (size / 32);
			return { x: dx * reach * LOOK_X, y: dy * reach * LOOK_Y };
		}

		/** Asks for the glass, again after a failed download, at most every RETRY_MS. */
		function needLook(now: number) {
			if (lookReady || !face || now < lookRetryAt) return;
			lookRetryAt = now + RETRY_MS;
			face.prepareLook().then(
				() => (lookReady = true),
				() => {}
			);
		}

		function follow(now: number, shown: Mood, size: number, looked: boolean): Gaze | undefined {
			const target = aim(shown, size, looked);
			const dt = Math.min(now - gazedAt, 200);
			gazedAt = now;
			const back = !target.x && !target.y;
			if (!back) needLook(now);
			const easing = !FOLLOWS.has(shown) ? AWAY_MS : back ? BACK_MS : TOWARD_MS;
			const step = 1 - Math.exp(-dt / easing);
			gaze.x += (target.x - gaze.x) * step;
			gaze.y += (target.y - gaze.y) * step;
			if (back && Math.hypot(gaze.x, gaze.y) < 0.02) gaze.x = gaze.y = 0;
			return gaze.x || gaze.y ? gaze : undefined;
		}

		function restart(now: number) {
			loopStart = now;
			loopAt = new Date();
		}

		/** Changes the mood at once, fading from what's on the panel. */
		function cut(to: Mood, now: number) {
			current = to;
			restart(now);
			if (lastPixels) fade = { from: lastPixels, start: now };
		}

		function advance(now: number, looked: boolean) {
			if (!face) return;
			// watched, her moods hold: from one whose eyes can't follow, to her open eyes
			if (looked && mood === 'auto' && !reaction && !interrupted && !FOLLOWS.has(current)) {
				interrupted = current;
				cut('idle', now);
			}
			// let go, once her eyes are back: the mood she left
			if (!looked && interrupted && !reaction && !gaze.x && !gaze.y) {
				cut(interrupted, now);
				interrupted = null;
			}
			const length = face.loopMs(shownMood());
			if (now - loopStart < length) return;
			restart(now - loopStart > 2 * length ? now : loopStart + length); // after a pause
			if (reaction) reaction = null;
			else if (mood === 'auto' && !looked && !interrupted) {
				step = (step + 1) % PLAYLIST.length;
				current = PLAYLIST[step];
			}
		}

		/** `pixels`, faded in from what was shown before the mood changed. */
		function faded(pixels: Uint8ClampedArray, now: number): Uint8ClampedArray {
			if (!fade) return pixels;
			const t = (now - fade.start) / FADE_MS;
			if (t >= 1) {
				fade = null;
				return pixels;
			}
			const out = new Uint8ClampedArray(pixels.length);
			for (let i = 0; i < pixels.length; i++)
				out[i] = fade.from[i] + (pixels[i] - fade.from[i]) * t;
			return out;
		}

		function render(now: number) {
			if (mood !== lastMood) {
				lastMood = mood;
				step = 0;
				current = mood === 'auto' ? PLAYLIST[0] : mood;
				reaction = null;
				interrupted = null;
				fade = null;
				clearTimeout(reactionTimer);
				restart(now);
			}
			if (!face) return;
			// a still face follows no one, and its moods change only when picked
			const looked = !still.matches && watched(now);
			if (!still.matches) advance(now, looked);
			const shown = shownMood();
			// a still face shows the middle of its loop, where each mood is most itself
			const ms = still.matches ? face.loopMs(shown) / 2 : now - loopStart;
			const at = still.matches ? new Date() : loopAt;
			// a still face looks straight ahead
			const drawn = face.frame(
				shown,
				ms,
				at,
				still.matches ? undefined : follow(now, shown, face.size, looked)
			);
			if (!drawn) {
				// not loaded yet: the last face stays, and its frames are asked for
				if (shown !== asked || now >= retryAt) {
					asked = shown;
					retryAt = now + RETRY_MS;
					face.prepare(shown).then(
						() => render(performance.now()),
						// a still face has no next frame to ask again from
						() => (loadTimer = window.setTimeout(() => render(performance.now()), RETRY_MS))
					);
				}
				return;
			}
			const pixels = faded(drawn, now);
			lastPixels = pixels;
			playing = shown;
			shownMinute = at.getMinutes();
			paint(pixels, face.size);
		}

		function paint(pixels: Uint8ClampedArray, size: number) {
			// one lit LED per pixel
			const cell = side / size;
			// LEDs apart, unless they are too small on screen to show a gap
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

		let raf = 0;
		let lastFrame = 0;
		function tick(now: number) {
			raf = requestAnimationFrame(tick);
			if (now - lastFrame < FRAME_INTERVAL) return;
			lastFrame = now;
			render(now);
		}

		// where the pointer is, or that it left the window; the frames read it
		function onPointer(event: PointerEvent) {
			if (event.type === 'pointerout') {
				// a finger lifted leaves too: its last point stands until it rests
				if (!event.relatedTarget && event.pointerType !== 'touch') pointer = null;
				return;
			}
			if (event.type === 'pointerdown' && box.contains(event.target as Node))
				pressed = interrupted ?? shownMood();
			pointer = { x: event.clientX, y: event.clientY, at: performance.now() };
		}

		function onClick() {
			if (!face) return;
			// woken up, it's surprised; otherwise it's glad of the attention
			reaction = (pressed ?? current) === 'sleepy' ? 'surprised' : 'happy';
			pressed = null;
			restart(performance.now());
			if (!still.matches) return;
			render(performance.now());
			clearTimeout(reactionTimer);
			reactionTimer = window.setTimeout(() => {
				reaction = null;
				render(performance.now());
			}, face.loopMs(reaction));
		}

		// a still clock keeps the time; an animated one reads it every loop
		const minutes = window.setInterval(() => {
			if (still.matches && shownMood() === 'clock' && new Date().getMinutes() !== shownMinute) {
				render(performance.now());
			}
		}, 1000);

		function start() {
			Face.load().then(
				(loaded) => {
					face = loaded;
					restart(performance.now());
					render(performance.now());
					for (const m of MOODS) loaded.prepare(m).catch(() => {});
					needLook(performance.now());
				},
				() => (loadTimer = window.setTimeout(start, RETRY_MS))
			);
		}
		start();

		redraw = () => render(performance.now());
		const resize = new ResizeObserver(() => {
			layout();
			render(performance.now());
		});
		resize.observe(box);
		box.addEventListener('click', onClick);
		// a tap or a drag on a phone moves it too
		const passive = { passive: true };
		for (const kind of ['pointermove', 'pointerdown', 'pointerout'] as const) {
			window.addEventListener(kind, onPointer, passive);
		}
		if (!still.matches) raf = requestAnimationFrame(tick);
		const onStill = () => {
			cancelAnimationFrame(raf);
			if (!still.matches) raf = requestAnimationFrame(tick);
			else {
				// a still face shows the mood she'd left, if she was following,
				// from its start when she moves again
				if (interrupted) {
					current = interrupted;
					restart(performance.now());
				}
				interrupted = fade = null;
				render(performance.now());
			}
		};
		still.addEventListener('change', onStill);

		return () => {
			redraw = undefined;
			cancelAnimationFrame(raf);
			clearTimeout(reactionTimer);
			clearTimeout(loadTimer);
			clearInterval(minutes);
			resize.disconnect();
			box.removeEventListener('click', onClick);
			for (const kind of ['pointermove', 'pointerdown', 'pointerout'] as const) {
				window.removeEventListener(kind, onPointer);
			}
			still.removeEventListener('change', onStill);
		};
	});
</script>

<button
	class="face"
	bind:this={box}
	aria-label="Bitty's face on an LED panel, mood: {playing}. Poke it for a reaction."
>
	<canvas bind:this={canvas}></canvas>
</button>

<style>
	.face {
		display: block;
		width: 100%;
		aspect-ratio: 1;
		padding: 0;
		border: none;
		background: none;
		cursor: pointer;
		-webkit-tap-highlight-color: transparent;
	}

	canvas {
		display: block;
		width: 100%;
		height: 100%;
	}
</style>
