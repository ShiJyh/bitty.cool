<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { favicon } from '$lib/icons';
	import { RELEASES, REPO } from '$lib/site';

	let { data, children } = $props();
</script>

<div class="docs">
	<header>
		<a class="home" href={resolve('/')}>
			<img src={favicon} alt="" width="28" height="28" />
			<span>bitty.cool</span>
		</a>
		<nav aria-label="Site">
			<a href={resolve('/docs')} aria-current={page.url.pathname === '/docs' ? 'page' : undefined}
				>Docs</a
			>
			<a href={RELEASES} rel="external noopener">Releases</a>
			<a href={REPO} rel="external noopener">GitHub</a>
		</nav>
	</header>

	<div class="body">
		<nav class="toc" aria-label="Docs">
			<ul>
				{#each data.docs as doc (doc.slug)}
					<li>
						<a
							href={resolve('/docs/[slug]', { slug: doc.slug })}
							aria-current={page.url.pathname === `/docs/${doc.slug}` ? 'page' : undefined}
							>{doc.title}</a
						>
					</li>
				{/each}
			</ul>
		</nav>
		<main>
			{@render children()}
		</main>
	</div>
</div>

<style>
	.docs {
		width: min(100%, 72rem);
		margin: 0 auto;
		padding: 0 1.25rem 4rem;
	}

	header {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem 1.5rem;
		padding: 1.25rem 0;
		border-bottom: 1px solid var(--border);
	}

	.home {
		display: inline-flex;
		align-items: center;
		gap: 0.6rem;
		color: var(--color-cream);
		text-decoration: none;
		font-family: var(--bitty-font-display);
		font-weight: 600;
		font-size: 1.2rem;
	}

	header nav {
		display: flex;
		gap: 1.25rem;
	}

	header nav a {
		color: var(--color-faint);
		text-decoration: none;
	}

	header nav a:hover,
	header nav a[aria-current='page'] {
		color: var(--color-cream);
	}

	.body {
		display: grid;
		gap: 1.5rem;
		padding-top: 1.5rem;
	}

	@media (min-width: 56rem) {
		.body {
			grid-template-columns: 14rem minmax(0, 1fr);
			gap: 3rem;
			padding-top: 2.5rem;
		}

		.toc {
			position: sticky;
			top: 1.5rem;
			align-self: start;
		}
	}

	.toc ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
	}

	@media (min-width: 56rem) {
		.toc ul {
			flex-direction: column;
		}
	}

	.toc a {
		display: block;
		padding: 0.4rem 0.7rem;
		border-radius: var(--radius);
		color: var(--color-faint);
		text-decoration: none;
		line-height: 1.35;
	}

	@media (max-width: 55.99rem) {
		.toc a {
			background: var(--card);
			font-size: 0.9rem;
		}
	}

	.toc a:hover {
		color: var(--color-cream);
	}

	.toc a[aria-current='page'] {
		color: var(--color-dark);
		background: var(--color-accent);
	}

	main {
		min-width: 0;
	}
</style>
