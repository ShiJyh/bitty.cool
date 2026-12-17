// The web app manifest, for each build's own address (Bitty's server's
// /console, or Hermes's dashboard), in her ink from Bitty's look
import { resolve } from '$app/paths';
import brand from '../../../../../design/brand/brand.json';
import { icon192, icon512 } from '#lib/icons.js';

export const prerender = true;

export function GET() {
	const manifest = {
		name: 'Bitty',
		short_name: 'Bitty',
		start_url: resolve('/'),
		scope: resolve('/'),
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
