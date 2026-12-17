"""Bitty's database: what the watch heard (voices, the lines said, the pieces
they came from) and the day notes, in PostgreSQL.

A line points at its voice by id. What it's called, and whether it's
background, follow from the voice at the time it's read: the user's mark
wins (a kind of sound that isn't a person, or a person), a voice they named
is a person, otherwise the night's judgment of the line stands. So naming,
merging and marking a voice change one row, never the lines.

The schema moves forward by MIGRATIONS, each run once, in order, in its own
transaction; `schema_version` says how far a database has come. Add to the
end, never change one that has shipped.
"""

import os
from pathlib import Path

import psycopg
from psycopg_pool import ConnectionPool

MIGRATIONS = [
    # 1: what the watch heard (a database from before the migrations has it already)
    """
create table if not exists voices (
    id text primary key,
    name text unique,
    print double precision[],
    seconds double precision not null default 0,
    media_seconds double precision not null default 0,
    background boolean,
    sample boolean not null default false
);
create table if not exists counters (
    name text primary key,
    value bigint not null
);
create table if not exists pieces (
    piece bigint primary key,
    day date not null,
    imported_at timestamptz not null default now()
);
create table if not exists lines (
    id bigserial primary key,
    piece bigint not null references pieces (piece) on delete cascade,
    day date not null,
    start_at timestamptz not null,
    end_at timestamptz not null,
    voice text references voices (id) on delete set null,
    music boolean not null default false,
    text text not null,
    media boolean not null default false
);
create index if not exists lines_day on lines (day, start_at);
create index if not exists lines_voice on lines (voice);
create index if not exists lines_words on lines using gin (to_tsvector('simple', text));
""",
    # 2: the words said in a voice's sample, shown under it; which watch a
    # piece came from; the day notes Hermes writes
    """
alter table voices add column sample_text text;
alter table pieces add column watch text;
create table day_notes (
    day date primary key,
    text text not null,
    written_at timestamptz not null default now()
);
""",
    # 3: two voices the user said aren't the same person, so they're never
    # suggested as one again (`voice` < `other`, one row a pair)
    """
create table voices_apart (
    voice text not null references voices (id) on delete cascade,
    other text not null references voices (id) on delete cascade,
    primary key (voice, other),
    check (voice < other)
);
""",
    # 4: what a voice is when it isn't a person (a TV, background noise, an
    # AI agent speaking), from kinds the user keeps: the old background mark
    # becomes the TV's kind, and a voice marked a person says so (`person`)
    """
create table voice_kinds (
    id serial primary key,
    name text not null unique
);
insert into voice_kinds (name) values ('TV or video'), ('Background noise'), ('AI agent');
alter table voices add column kind integer references voice_kinds (id) on delete set null;
alter table voices add column person boolean not null default false;
update voices set kind = (select id from voice_kinds where name = 'TV or video')
    where background is true;
update voices set person = true where background is false;
alter table voices drop column background;
alter table voices add constraint person_or_kind check (not (person and kind is not null));
""",
    # 5: what grew with all that's kept: a piece's lines (replaced by each
    # night, deleted with their piece), a voice's latest lines (the
    # console's Voices) and the pieces of a day
    """
create index lines_piece on lines (piece);
create index lines_voice_latest on lines (voice, start_at desc);
drop index if exists lines_voice;
create index pieces_day on pieces (day);
""",
    # 6: several prints a voice, each the average of one way it's heard (a
    # room, a distance; a presenter of the TV), with the seconds it learned
    # from (`prints` a row each, `print_seconds` in the same order): one
    # average of them all matched none well. A voice's one print becomes its
    # first, learned from all it was heard.
    """
alter table voices add column prints double precision[], add column print_seconds double precision[];
update voices set prints = array[print], print_seconds = array[seconds]
    where cardinality(print) > 0;
alter table voices drop column print;
alter table voices add constraint prints_learned check (
    (prints is null) = (print_seconds is null)
    and array_ndims(prints) = 2 and array_length(prints, 1) = cardinality(print_seconds)
);
""",
]

# what a line is called, and whether it's background, as of now (see above):
# a voice of a kind, unnamed, is called by its kind ("TV or video")
SPEAKER = (
    "case when l.music then 'music' when v.id is null then 'unknown' "
    "else coalesce(v.name, k.name, v.id) end"
)
MEDIA = (
    "case when l.music then true when v.kind is not null then true "
    "when v.person or v.name is not null then false else l.media end"
)
LINES = "lines l left join voices v on v.id = l.voice left join voice_kinds k on k.id = v.kind"
# the user's word on a voice as the worker takes it: background (True), a
# person (False), or nothing yet (None, for the night's judge)
BACKGROUND = "case when v.kind is not null then true when v.person then false end"


def url(path: Path) -> str:
    """The database's connection string (a postgresql:// URL) from its file."""
    return path.read_text().strip()


def local_zone() -> str:
    """The server's time zone, TZ (lines are read in it, as the nights write them)."""
    zone = os.environ.get("TZ") or str(Path("/etc/localtime").resolve())
    return zone.split("zoneinfo/", 1)[1] if "zoneinfo/" in zone else (zone or "UTC")


def set_local_zone(conn: psycopg.Connection) -> None:
    conn.execute("select set_config('timezone', %s, false)", (local_zone(),))
    conn.commit()


def pool(dsn: str, timeout: float = 15) -> ConnectionPool:
    """A few connections, opened as needed: a NAS that's down shows as an
    error when the data is asked for, not when the server starts."""
    return ConnectionPool(
        dsn, min_size=0, max_size=4, open=True, timeout=timeout, configure=set_local_zone
    )


def migrate(dsn: str) -> int:
    """Brings the schema up to date; the version it's at."""
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("create table if not exists schema_version (version integer not null)")
        # one migrator at a time: another server starting at once waits here
        with db.transaction():
            db.execute("lock table schema_version in exclusive mode")
            row = db.execute("select version from schema_version").fetchone()
            at = row[0] if row else 0
            if row is None:
                db.execute("insert into schema_version values (0)")
            for version, step in enumerate(MIGRATIONS[at:], start=at + 1):
                db.execute(step)
                db.execute("update schema_version set version = %s", (version,))
                at = version
        return at
