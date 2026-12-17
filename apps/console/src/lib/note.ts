// Bitty's day notes, as blocks to render as text: just what her notes use
// (headings, lists, paragraphs, bold). Never HTML: the note is about other
// people's words.

export type Inline = { text: string; strong: boolean };
export type Block =
	| { kind: 'heading'; text: string }
	| { kind: 'paragraph'; parts: Inline[] }
	| { kind: 'list'; items: Inline[][] };

const inline = (line: string): Inline[] =>
	line
		.split(/(\*\*[^*]+\*\*)/)
		.filter(Boolean)
		.map((part) =>
			part.startsWith('**') && part.endsWith('**')
				? { text: part.slice(2, -2), strong: true }
				: { text: part, strong: false }
		);

export function blocks(note: string): Block[] {
	const found: Block[] = [];
	let list: Inline[][] | null = null;
	for (const raw of note.replace(/^---\n[\s\S]*?\n---\n/, '').split('\n')) {
		const line = raw.trimEnd();
		const item = line.match(/^\s*[-*] (?:\[[ x]\] )?(.*)$/);
		if (item) {
			if (!list) found.push({ kind: 'list', items: (list = []) });
			list.push(inline(item[1]));
			continue;
		}
		list = null;
		const heading = line.match(/^#{1,6} (.*)$/);
		if (heading) found.push({ kind: 'heading', text: heading[1] });
		else if (line) found.push({ kind: 'paragraph', parts: inline(line) });
	}
	return found;
}
