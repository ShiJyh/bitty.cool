<script lang="ts">
	import { onMount } from 'svelte';
	import Watch from './Watch.svelte';
	import type { Mood } from '../../../../../packages/face/player/player';

	// What Bitty does, each shown on the watch beside it: picked by hand, or
	// one after another while nobody has picked one (never with reduced motion)
	type Feature = {
		title: string;
		text: string;
		mood: Mood;
		/** what the watch's screen shows under her eyes */
		line: string;
		/** buttons on the watch, as it offers them */
		taps?: string[];
	};

	const FEATURES: Feature[] = [
		{
			title: 'Talk to her',
			text: 'Hold the watch’s key and ask. She answers out loud with your assistant, starting at its first sentence while the rest is still coming, in English or a second language you set.',
			mood: 'speaking',
			line: 'Two meetings today. The first is at ten.'
		},
		{
			title: 'Commands in a second',
			text: '“Wake the desktop”, “is the NAS up”: the phrases you made instant run in about a second, with no model in the way. When you keep asking for the same thing, she offers to make it one. Nothing runs until you approve it.',
			mood: 'happy',
			line: 'Waking the desktop.'
		},
		{
			title: 'Approvals, one tap',
			text: 'When your agent wants to run something, she shows you exactly what, with her asking face and a buzz. Allow once or deny. “Always” is never offered from the watch.',
			mood: 'asking',
			line: 'Run git push?',
			taps: ['Allow once', 'Deny']
		},
		{
			title: 'Your coding agents',
			text: 'When a coding agent stops for you, it reaches your wrist: allow or deny a tool, pick an answer, or type a short one on the watch’s keyboard. OpenChamber covers OpenCode fully and Claude Code’s questions come through too; from Codex, its permissions and when it’s done.',
			mood: 'asking',
			line: '2 agents waiting'
		},
		{
			title: 'She buzzes when it matters',
			text: 'A reminder, a finished job, something your assistant thinks you should know: the watch buzzes and the message lands in the chat, said aloud if she’s on screen.',
			mood: 'love',
			line: 'Backup finished. All green.'
		},
		{
			title: 'Listen all day',
			text: 'Turn it on and she keeps the day: who said what, for your assistant to make a note of. Name the voices you know. A TV, background noise, an AI agent speaking, or kinds of your own fold away. Quiet is never recorded.',
			mood: 'listening',
			line: 'Listening all day'
		},
		{
			title: 'Her name, your voice',
			text: 'Say “Bitty, …” with the watch on its watch face and she comes up. With Only my voice on, she answers only you, checked against a voice print that never leaves the watch.',
			mood: 'surprised',
			line: 'Bitty, turn off the light'
		},
		{
			title: 'Pause',
			text: 'One switch turns her microphone and her voice off. Every other setting stays as you left it, for when you switch her back on.',
			mood: 'sleepy',
			line: 'Paused'
		}
	];

	const CYCLE_MS = 5000;

	let current = $state(0);
	let picked = $state(false);
	const feature = $derived(FEATURES[current]);
	let section: HTMLElement;

	onMount(() => {
		const still = matchMedia('(prefers-reduced-motion: reduce)');
		let visible = false;
		const seen = new IntersectionObserver(([entry]) => (visible = entry.isIntersecting), {
			threshold: 0.3
		});
		seen.observe(section);
		const timer = window.setInterval(() => {
			if (picked || !visible || still.matches || document.hidden) return;
			current = (current + 1) % FEATURES.length;
		}, CYCLE_MS);
		return () => {
			clearInterval(timer);
			seen.disconnect();
		};
	});

	function pick(index: number) {
		current = index;
		picked = true;
	}
</script>

<section class="features" aria-labelledby="features-title" bind:this={section}>
	<h2 id="features-title">What she does</h2>
	<p class="lede">
		Bitty is an app on your Wear OS watch and a server on a machine of yours. The watch is where you
		talk to her; the server connects her to your assistant, your coding agents and your home.
	</p>

	<div class="split">
		<div class="device">
			<div class="watch-box">
				<Watch mood={feature.mood}>
					<span>{feature.line}</span>
					{#if feature.taps}
						<span class="taps">
							{#each feature.taps as tap, i (tap)}
								<span class="tap" class:main={i === 0}>{tap}</span>
							{/each}
						</span>
					{/if}
				</Watch>
			</div>
			<p class="caption">Her face on the watch, as the app plays it. Pick one to see it.</p>
		</div>

		<ul>
			{#each FEATURES as item, i (item.title)}
				<li class:current={i === current}>
					<h3>
						<button type="button" aria-pressed={i === current} onclick={() => pick(i)}>
							<span class="led" aria-hidden="true"></span>{item.title}
						</button>
					</h3>
					<p>{item.text}</p>
				</li>
			{/each}
		</ul>
	</div>
</section>

<style>
	.split {
		display: grid;
		gap: 2rem;
		margin-top: 2.5rem;
	}

	@media (min-width: 52rem) {
		.split {
			grid-template-columns: minmax(15rem, 20rem) 1fr;
			gap: 3.5rem;
			align-items: start;
		}

		.device {
			position: sticky;
			top: 2rem;
		}
	}

	.device {
		display: flex;
		flex-direction: column;
		align-items: center;
	}

	/* smaller on a phone, where it sits above the list rather than beside it */
	.watch-box {
		width: min(100%, 13rem);
	}

	@media (min-width: 52rem) {
		.watch-box {
			width: min(100%, 17rem);
		}
	}

	.caption {
		margin: 0;
		font-size: 0.85rem;
		color: var(--color-faint);
		text-align: center;
	}

	.taps {
		display: flex;
		gap: 2cqw;
	}

	.tap {
		padding: 1cqw 3cqw;
		border-radius: 99px;
		font-size: 4.4cqw;
		text-shadow: none;
		background: color-mix(in oklab, var(--bitty-violet-800) 80%, #000);
	}

	.tap.main {
		background: var(--bitty-violet-300);
		color: var(--bitty-ink);
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.25rem;
	}

	li {
		position: relative;
		padding: 0.9rem 1rem 1rem 2.6rem;
		border-radius: var(--radius);
		transition: background-color 0.2s;
	}

	li.current {
		background: var(--card);
	}

	li:hover {
		background: color-mix(in oklab, var(--card) 70%, transparent);
	}

	h3 {
		margin: 0;
		font-size: 1.1rem;
		line-height: 1.3;
	}

	/* the whole item picks it; the button is what keyboards reach */
	button {
		all: unset;
		cursor: pointer;
	}

	button::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius);
	}

	button:focus-visible::after {
		outline: 1px solid var(--color-accent);
		outline-offset: 2px;
	}

	/* an LED: lit on what the watch shows */
	.led {
		position: absolute;
		left: 1rem;
		top: 1.3rem;
		width: 0.6rem;
		height: 0.6rem;
		border-radius: 0.15rem;
		background: var(--bitty-led-off);
	}

	li.current .led {
		background: var(--bitty-led);
		box-shadow: 0 0 0.5rem var(--bitty-led);
	}

	li p {
		margin: 0.35rem 0 0;
		color: var(--color-faint);
		line-height: 1.55;
	}

	li.current p {
		color: var(--color-cream);
	}
</style>
