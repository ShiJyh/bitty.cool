// Where Bitty lives, said once: the repository may move, and everything the
// site links to (source, releases, docs on GitHub) follows from here.

/** The repository, without a trailing slash. */
export const REPO = 'https://github.com/avilabss/bitty.cool';
/** Its default branch, for links to files in it. */
export const BRANCH = 'main';

/** The latest release: the watch app's signed APK. */
export const RELEASES = `${REPO}/releases/latest`;
/** What `git clone` takes, and the folder it makes. */
export const CLONE = `${REPO}.git`;
export const CLONE_DIR = REPO.split('/').pop()!;

/** A file or folder in the repository, by its path from the root. */
export function repoFile(path: string): string {
	// GitHub sends a folder's blob address on to its tree
	return `${REPO}/blob/${BRANCH}/${path.replace(/^\/+/, '')}`;
}

export const SITE = 'https://bitty.cool';
export const DESCRIPTION =
	'Bitty is an open-source assistant on your Wear OS watch, with a neon LED face. Hold the key and talk: she answers out loud, runs your commands, asks before your agents act, and keeps what she hears on your own machines.';
