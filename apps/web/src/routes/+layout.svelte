<script lang="ts">
	import './layout.css';
	import { page } from '$app/state';
	import { injectSpeedInsights } from '@vercel/speed-insights/sveltekit';
	// her ink for the browser's own colours, which can't read CSS variables
	import brand from '../../../../design/brand/brand.json';
	import { favicon, faviconIco, touch } from '$lib/icons';
	import { DESCRIPTION, SITE } from '$lib/site';

	injectSpeedInsights();

	let { children } = $props();

	// a page names itself with `title` and `description` in its data; the
	// home page takes the site's own
	const title = $derived(
		page.data.title ? `${page.data.title} | bitty.cool` : 'bitty.cool: Bitty, on your wrist'
	);
	const description = $derived(page.data.description || DESCRIPTION);
	const url = $derived(`${SITE}${page.url.pathname === '/' ? '' : page.url.pathname}`);
</script>

<svelte:head>
	<title>{title}</title>
	<meta name="description" content={description} />
	<link rel="canonical" href={url} />
	<meta property="og:title" content={title} />
	<meta property="og:description" content={description} />
	<meta property="og:url" content={url} />
	<meta name="twitter:title" content={title} />
	<meta name="twitter:description" content={description} />
	<meta name="theme-color" content={brand.colours.ink} />
	<link rel="icon" href={faviconIco} sizes="32x32" />
	<link rel="icon" href={favicon} type="image/svg+xml" />
	<link rel="apple-touch-icon" href={touch} />
	<link rel="manifest" href="/site.webmanifest" />
</svelte:head>
{@render children()}
