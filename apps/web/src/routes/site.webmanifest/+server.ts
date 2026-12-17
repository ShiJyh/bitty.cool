// The web app manifest, in her ink from Bitty's look (design/brand/brand.json)
import brand from '../../../../../design/brand/brand.json';
import { icon192, icon512 } from '$lib/icons';

export const prerender = true;

export function GET() {
	const manifest = {
		name: 'bitty.cool',
		short_name: 'Bitty',
		description:
			'Bitty, an open-source, self-hosted assistant on your Wear OS watch, with a neon LED face.',
		start_url: '/',
		display: 'standalone',
		background_color: brand.colours.ink,
		theme_color: brand.colours.ink,
		icons: [
			{ src: icon192, sizes: '192x192', type: 'image/png' },
			{ src: icon512, sizes: '512x512', type: 'image/png' }
		]
	};
	return new Response(JSON.stringify(manifest), {
		headers: { 'Content-Type': 'application/manifest+json' }
	});
}
