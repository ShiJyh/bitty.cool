// The repository's docs/*.md, rendered at build: docs/ stays the one source,
// and whatever is there becomes a page under /docs, prerendered.
import { Marked, type Tokens } from 'marked';
import { repoFile } from '$lib/site';

const files = import.meta.glob('../../../../../docs/*.md', {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;

/** Install first, then the order someone setting Bitty up reads them in;
 * a doc not listed here comes after, by name. */
const ORDER = ['install', 'connections', 'configuration', 'worker', 'architecture', 'extending'];

export type Doc = { slug: string; title: string; summary: string; markdown: string };

const docs: Doc[] = Object.entries(files)
	.map(([file, markdown]) => {
		const slug = file.split('/').pop()!.replace(/\.md$/, '');
		const title = markdown.match(/^#\s+(.+)$/m)?.[1].trim() ?? slug;
		return { slug, title, summary: summarise(markdown), markdown };
	})
	.sort((a, b) => rank(a.slug) - rank(b.slug) || a.slug.localeCompare(b.slug));

function rank(slug: string): number {
	const at = ORDER.indexOf(slug);
	return at < 0 ? ORDER.length : at;
}

/** The first paragraph, as plain text, for the page's description. */
function summarise(markdown: string): string {
	const paragraph =
		markdown
			.replace(/^#.*$/gm, '')
			.split(/\n\s*\n/)
			.map((p) => p.trim())
			.find((p) => p && !/^[-|`>*\d]/.test(p)) ?? '';
	const text = paragraph
		.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
		.replace(/[`*_]/g, '')
		.replace(/\s+/g, ' ');
	return text.length > 200 ? `${text.slice(0, 197).replace(/\s+\S*$/, '')}…` : text;
}

export function listDocs(): Pick<Doc, 'slug' | 'title' | 'summary'>[] {
	return docs.map(({ slug, title, summary }) => ({ slug, title, summary }));
}

export function findDoc(slug: string): Doc | undefined {
	return docs.find((doc) => doc.slug === slug);
}

/** A heading's anchor as GitHub makes it, so links like
 * connections.md#openchamber-coding-agents land on the site too. */
function anchor(html: string, seen: Map<string, number>): string {
	const text = html
		.replace(/<[^>]+>/g, '')
		.replace(/&#39;|&apos;/g, "'")
		.replace(/&quot;/g, '"')
		.replace(/&lt;/g, '<')
		.replace(/&gt;/g, '>')
		.replace(/&amp;/g, '&');
	const base = text
		.trim()
		.toLowerCase()
		.replace(/[^\p{L}\p{N}\s_-]/gu, '')
		.replace(/\s/g, '-');
	const n = seen.get(base) ?? 0;
	seen.set(base, n + 1);
	return n ? `${base}-${n}` : base;
}

/** Where a link in a doc goes on the site: another doc is its page here;
 * anything else in the repository opens on GitHub. */
function resolve(href: string): string {
	if (/^([a-z][a-z\d+.-]*:|#|\/\/)/i.test(href)) return href;
	const url = new URL(href, 'https://repo.invalid/docs/');
	const doc = url.pathname.match(/^\/docs\/([^/]+)\.md$/);
	if (doc && findDoc(doc[1])) return `/docs/${doc[1]}${url.hash}`;
	return repoFile(url.pathname) + url.hash;
}

function escapeAttr(value: string): string {
	return value.replace(/&/g, '&amp;').replace(/"/g, '&quot;');
}

export function renderDoc(doc: Doc): string {
	const seen = new Map<string, number>();
	const marked = new Marked({ gfm: true });
	marked.use({
		renderer: {
			heading({ tokens, depth }: Tokens.Heading) {
				const inner = this.parser.parseInline(tokens);
				const id = anchor(inner, seen);
				if (depth === 1) return `<h1 id="${id}">${inner}</h1>\n`;
				return `<h${depth} id="${id}"><a class="anchor" href="#${id}">${inner}</a></h${depth}>\n`;
			},
			link({ href, title, tokens }: Tokens.Link) {
				const inner = this.parser.parseInline(tokens);
				const to = resolve(href);
				const external = /^https?:/.test(to);
				const attrs = [
					`href="${escapeAttr(to)}"`,
					title ? `title="${escapeAttr(title)}"` : '',
					external ? 'rel="noopener"' : ''
				].filter(Boolean);
				return `<a ${attrs.join(' ')}>${inner}</a>`;
			},
			image({ href, title, text }: Tokens.Image) {
				const src = /^[a-z][a-z\d+.-]*:/i.test(href)
					? href
					: resolve(href).replace('/blob/', '/raw/');
				const t = title ? ` title="${escapeAttr(title)}"` : '';
				return `<img src="${escapeAttr(src)}" alt="${escapeAttr(text)}"${t} loading="lazy" />`;
			}
		}
	});
	const html = marked.parse(doc.markdown, { async: false });
	// a wide table scrolls on its own, not the page
	return html
		.replace(/<table>/g, '<div class="table" tabindex="0" role="region" aria-label="Table"><table>')
		.replace(/<\/table>/g, '</table></div>');
}
