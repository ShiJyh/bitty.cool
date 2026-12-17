<script lang="ts">
	import { resolve } from '$app/paths';

	let { data } = $props();
</script>

<h1>Bitty’s docs</h1>
<p class="lede">
	How to install Bitty, connect what you have and set her up, and how the parts fit together. Start
	with the first.
</p>

<ul class="list">
	{#each data.docs as doc (doc.slug)}
		<li>
			<a href={resolve('/docs/[slug]', { slug: doc.slug })}>{doc.title}</a>
			<p>{doc.summary}</p>
		</li>
	{/each}
</ul>

<style>
	h1 {
		margin: 0;
		font-size: clamp(2rem, 1.5rem + 2vw, 2.8rem);
	}

	.list {
		list-style: none;
		margin: 2.5rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.75rem;
		max-width: 46rem;
	}

	li {
		position: relative;
		padding: 1rem 1.2rem;
		border-radius: var(--radius);
		background: var(--card);
	}

	li:hover {
		background: color-mix(in oklab, var(--bitty-violet-800) 40%, var(--bitty-ink));
	}

	a {
		font-weight: 650;
		font-size: 1.15rem;
		color: var(--color-cream);
		text-decoration: none;
	}

	/* the whole card follows its link */
	a::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius);
	}

	p {
		margin: 0.4rem 0 0;
		line-height: 1.55;
		color: var(--color-faint);
	}
</style>
