import tailwindcss from '@tailwindcss/vite';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

const base = (process.env.BITTY_CONSOLE_BASE ?? '/console') as `/${string}`;
const out = process.env.BITTY_CONSOLE_OUT ?? 'build';

export default defineConfig({
	// fonts stay files: the policy below lets fonts come only from the console itself
	build: { assetsInlineLimit: (file) => (/\.woff2?$/.test(file) ? false : undefined) },
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// a single-page app: Bitty's server hands out 200.html for every page
			// under /console and the files beside it. Built again for Hermes's
			// dashboard, under the bitty plugin's path there (package.json's build)
			// precompressed (.br, .gz beside each file), which Bitty's server
			// hands out as the browser accepts them: no proxy needs to compress
			adapter: adapter({ pages: out, assets: out, fallback: '200.html', precompress: true }),
			paths: { base },
			// transcripts are other people's words: no script but the console's own
			csp: {
				mode: 'hash',
				directives: {
					'default-src': ['self'],
					'script-src': ['self'],
					'style-src': ['self', 'unsafe-inline'],
					'img-src': ['self', 'data:'],
					'font-src': ['self'],
					'media-src': ['self'],
					'connect-src': ['self'],
					'object-src': ['none'],
					'base-uri': ['self'],
					'form-action': ['self']
				}
			}
		})
	]
});
