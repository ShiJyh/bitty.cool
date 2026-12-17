import { error } from '@sveltejs/kit';
import { findDoc, listDocs, renderDoc } from '$lib/server/docs';
import type { EntryGenerator, PageServerLoad } from './$types';

// every doc in docs/, whether or not another page links to it
export const entries: EntryGenerator = () => listDocs().map(({ slug }) => ({ slug }));

export const load: PageServerLoad = ({ params }) => {
	const doc = findDoc(params.slug);
	if (!doc) error(404, 'No such doc');
	return {
		slug: doc.slug,
		title: doc.title,
		description: doc.summary,
		html: renderDoc(doc)
	};
};
