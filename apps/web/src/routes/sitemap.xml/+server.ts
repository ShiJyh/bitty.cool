// The sitemap, prerendered: the home page and every doc in docs/
import { listDocs } from '$lib/server/docs';
import { SITE } from '$lib/site';

export const prerender = true;

export function GET() {
	const paths = ['/', '/docs', ...listDocs().map(({ slug }) => `/docs/${slug}`)];
	const urls = paths.map((path) => `\t<url><loc>${SITE}${path === '/' ? '/' : path}</loc></url>`);
	const xml = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
		...urls,
		'</urlset>',
		''
	].join('\n');
	return new Response(xml, { headers: { 'Content-Type': 'application/xml' } });
}
