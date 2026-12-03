"""The two variants of the release, how the leak-safe one is made, and the leak audit.

  full       PyStack't's output: the Stack't tables (DuckDB) with one added event attribute, `author_history`, and their
             OCEL 2.0 export. Fields that show something before it was known are kept and labelled (LEAK_PRONE).
  leak-safe  the same tables with every known leak removed, and their OCEL 2.0 export: nothing in it is shown before it
             was known, so a model or a time-based analysis cannot use the future through it.

`build_variants` (run by `release.py variants`) reads <extraction>/events.duckdb and writes
<out>/<variant>/<name>.duckdb and <name>.ocel.sqlite. Both OCEL files are made by PyStack't's own exporter, so
`pystackt.export_to_ocel2` on a released DuckDB file reproduces the released OCEL file (checked by `reexport_identical`).

The leak-safe tables differ from the full ones as follows (`make_leak_safe`, then `renumber_in_time_order`):
  1. `author_association` (GitHub's value at extraction) is removed; `author_history` (as of the event) stays.
  2. `committed` events are removed: their time is git metadata, which predates the push and is rewritten by rebases.
     A commit is linked (qualifier `contains`) from the `merged` event of its pull request, where the commit list is
     final (a merge cannot be undone). `committed_by` (commit -> git identity) and the commit's attributes, with the git
     date as `committer_date`, are timed at the earliest such merge (a commit can be in several pull requests).
 2b. Commits of pull requests never merged are left out (the full variant keeps every commit): a closing can be
     followed by a reopening, so a commit list shown only at the last closing would tell a final closing from one that
     will be reopened (17 pull requests were closed more than once).
  3. Object-to-object relations that change over time (review requests, assignments, cross-references) are removed:
     OCEL 2.0 stores them without time. Their dated history stays in the events (`review_requested`, `assigned`,
     `cross-referenced`, ...) and in tables/object-relations-dated.csv. `created` and `committed_by` stay: they hold
     from the moment their source exists.
  4. Links from `pushed` events (qualifier `head`) and `referenced` events (qualifier `commit`) to commit objects are
     removed: such a link exists only when the commit survived into a final commit list, so its absence reveals a later
     rewrite. The SHAs stay as attributes (`after_sha`, `commit_id`).
  5. Titles stay only with their dated history (live extractions keep the titles before and after every rename);
     without it the title is removed, as it would be the title at extraction, stamped from the opening.
  6. The attributes of `external_issue` that are values at extraction (`title`, `state`, `closed_at`, `merged_at`) are
     removed.
  7. The export copies PyStack't leaves inside the DuckDB file (schemas `ocel2`, `promg`) are not shipped (either
     variant).
  9. `pushed` events made while their pull request was closed are removed. PyStack't gives a pull request the updates
     of its branch up to its last closing, so an update between a closing and a reopening is there only if the pull
     request is reopened later. (Logs with push records only; the updates before the opening stay, as they are known
     once the pull request exists.)
 10. Cross-references made by an item of this repository that is not in the log are removed, with that item's
     `external_issue` object. The log holds the items closed at extraction, so such an item was still open then (117
     of 119 in this log; GitHub's listing of 1 December 2026 lacks the other two): the type of the source object would
     tell the mentioning item's state at extraction.
 11. `reviewed` events whose `review_state` is `dismissed` are removed. GitHub reports a review's state at extraction,
     so a review dismissed later shows `dismissed` from its submission; its state at submission was not recorded, and
     an empty value would mark the later dismissal just the same.
  8. Ids follow time. PyStack't numbers every row of every table from one counter while it works through the items one
     by one, so an item's ids form one block whose size is its whole history, future included (in this log the gap
     between two items' first event ids has a rank correlation of 0.96 with the item's number of events), and rows are
     stored in that order. The leak-safe variant numbers all rows anew in one sequence (SEQUENCE): types, attributes
     and qualifiers by name; objects by the time of their initial row (ties by a hash of their key); their attribute
     values; events by time (ties in the original order, which is GitHub's within an item); the rows that belong to an
     event; object-to-object rows by time. Every table is stored in id order. Its ids therefore differ from the full
     variant's: join the two by the objects' own keys (`number`, `sha`, `id`, `url`).

The numbers follow the order in which the leaks were found; fix 8 is applied last. Before it, `check_commits` checks
fixes 2 and 2b against the full variant; after it, `fingerprint` (independent of ids) checks that the content is
unchanged and `ids_out_of_time_order` that ids follow time.

`audit` checks every file of a release folder for these leaks: `ok`, `labelled` (a documented leak of the full
variant) or `LEAK`.

  python -B scripts/release/leaksafe.py audit modeler/release [--name modeler] [--out <file.json>]
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from common import background_resources

background_resources()
import duckdb

STATIC_RELATIONS = ("created", "committed_by")        # hold from the moment their source exists
SURVIVAL_LINKS = ("head", "commit")                    # E2O to a commit object that exists only if the commit survived
EXTRACTION_TIME_ATTRIBUTES = {"external_issue": ("title", "state", "closed_at", "merged_at")}
HISTORY_EVENTS = ("created", "commented", "reviewed")
EXPORT_COPIES = ("ocel2", "promg")
CONTAINS_TEXT = "commit in the final commit list of the pull request this event merges"
REMOVED_TYPES = ("committed", "pushed", "reviewed", "cross-referenced")   # fixes 2, 9, 11, 10
ID_TABLES = ("events", "objects", "event_to_object", "object_to_object", "event_attribute_values", "object_attribute_values",
             "event_attributes", "object_attributes", "event_types", "object_types", "relation_qualifiers",
             "event_to_object_attribute_value")

# Fields of the full variant that show something before it was known: (where, field, what it reveals, leak-safe variant)
LEAK_PRONE = [
    ("events created, commented, reviewed", "author_association",
     "GitHub's value at extraction: a newcomer whose pull request was merged shows CONTRIBUTOR on that pull request",
     "removed; use author_history"),
    ("event type committed", "the event and its time",
     "git metadata: predates the push and is rewritten by rebases and squashes; a pull request rewritten later shows its "
     "final commits from the start", "commits linked to the merge (contains); commits of pull requests never merged left out"),
    ("object commit", "row time (ocel_time) and attributes",
     "timed at the git date, before the commit reached GitHub", "timed at the earliest merge that lists it (its final commit list)"),
    ("object_object", "assignee, requested_reviewer, requested_team, referenced_by",
     "undated in OCEL 2.0: every relation ever made looks as if it held from the start", "removed; dated in the events and tables"),
    ("object issue", "title", "the title at extraction, stamped from the opening (when the log has no title history)",
     "dated title history, or removed"),
    ("event_object", "head (pushed), commit (referenced)",
     "the link exists only when the commit survived into a final commit list", "removed; the SHAs stay as attributes"),
    ("event type pushed", "updates made while the pull request was closed",
     "assigned only when the pull request is reopened later (updates are assigned up to the last closing)", "removed"),
    ("object external_issue", "title, state, closed_at, merged_at", "values at extraction", "removed"),
    ("object external_issue of this repository, and its cross-references", "the object type",
     "an item of this repository is an external_issue when it is not in the log, that is, still open at extraction",
     "removed with their cross-referenced events"),
    ("event type reviewed", "review_state dismissed",
     "the state at extraction: a review dismissed later shows dismissed from its submission", "removed (state at submission unknown)"),
    ("object user", "login, type, url", "values at extraction (no outcome information found)", "kept in both variants"),
    ("every table", "ids (ocel_id) and the order of rows",
     "extraction order, item by item: an item's ids form one block whose size reflects its whole history",
     "numbered anew in time order (ids differ from the full variant)"),
]

# Fix 8. table -> {column: the table whose new ids it takes}
REMAP = {
    "object_types": {"id": "object_types"},
    "event_types": {"id": "event_types"},
    "relation_qualifiers": {"id": "relation_qualifiers"},
    "object_attributes": {"id": "object_attributes", "object_type_id": "object_types"},
    "event_attributes": {"id": "event_attributes", "event_type_id": "event_types"},
    "objects": {"id": "objects", "object_type_id": "object_types"},
    "object_attribute_values": {"id": "object_attribute_values", "object_id": "objects", "object_attribute_id": "object_attributes"},
    "events": {"id": "events", "event_type_id": "event_types"},
    "event_attribute_values": {"id": "event_attribute_values", "event_id": "events", "event_attribute_id": "event_attributes"},
    "event_to_object": {"id": "event_to_object", "event_id": "events", "object_id": "objects", "qualifier_id": "relation_qualifiers"},
    "object_to_object": {"id": "object_to_object", "source_object_id": "objects", "target_object_id": "objects",
                         "qualifier_id": "relation_qualifiers"},
    "event_to_object_attribute_value": {"id": "event_to_object_attribute_value", "event_id": "events",
                                        "object_attribute_value_id": "object_attribute_values", "qualifier_id": "relation_qualifiers"},
}
# Fix 8. The order of the new sequence: (table, rows with their sort keys, order)
SEQUENCE = [
    ("object_types", "select id as old, description as k from main.object_types", "k, old"),
    ("event_types", "select id as old, description as k from main.event_types", "k, old"),
    ("relation_qualifiers", "select id as old, description as k from main.relation_qualifiers", "k, old"),
    ("object_attributes", """select a.id as old, m.new as t, a.description as k from main.object_attributes a
                             join m_object_types m on m.old = a.object_type_id""", "t, k, old"),
    ("event_attributes", """select a.id as old, m.new as t, a.description as k from main.event_attributes a
                            join m_event_types m on m.old = a.event_type_id""", "t, k, old"),
    ("objects", """select o.id as old, coalesce(min(v.timestamp), timestamp '1970-01-01') as t, md5(o.description) as h
                   from main.objects o left join main.object_attribute_values v on v.object_id = o.id group by o.id, o.description""",
     "t, h, old"),   # old: only for git identities that share a key (no attributes, nothing else to order them by)
    ("object_attribute_values", """select v.id as old, v.timestamp as t, mo.new as o, ma.new as a from main.object_attribute_values v
                                   join m_objects mo on mo.old = v.object_id join m_object_attributes ma on ma.old = v.object_attribute_id""",
     "t, o, a, old"),
    ("events", "select id as old, timestamp as t from main.events", "t, old"),
    ("event_attribute_values", """select v.id as old, me.new as e, ma.new as a from main.event_attribute_values v
                                  join m_events me on me.old = v.event_id join m_event_attributes ma on ma.old = v.event_attribute_id""",
     "e, a, old"),
    ("event_to_object", """select l.id as old, me.new as e, mo.new as o from main.event_to_object l
                           join m_events me on me.old = l.event_id join m_objects mo on mo.old = l.object_id""", "e, o, old"),
    ("object_to_object", "select id as old, timestamp as t from main.object_to_object", "t, old"),
    ("event_to_object_attribute_value", """select x.id as old, me.new as e from main.event_to_object_attribute_value x
                                           join m_events me on me.old = x.event_id""", "e, old"),
]


def connect(db, read_only=False):
    return duckdb.connect(str(db), read_only=read_only, config={"threads": "1"})


# ---------------- copies and exports -------------------------------------------------------------------------------
def compact_copy(src, dst):
    """Copy a DuckDB file without PyStack't's export copies (fix 7), into a new file that holds no deleted rows."""
    dst = Path(dst)
    dst.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work.duckdb"
        shutil.copyfile(src, work)
        with connect(work) as c:
            for schema in EXPORT_COPIES:
                c.execute(f"drop schema if exists {schema} cascade")
        with duckdb.connect(config={"threads": "1"}) as c:
            c.execute(f"attach '{work.as_posix()}' as w (read_only)")
            c.execute(f"attach '{dst.as_posix()}' as d")
            c.execute("copy from database w to d")
    return dst


def export_ocel(db, sqlite_path):
    """PyStack't's OCEL 2.0 export of a DuckDB file, made from a copy (the exporter writes a schema into the file)."""
    import pystackt
    sqlite_path = Path(sqlite_path)
    sqlite_path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "export.duckdb"
        shutil.copyfile(db, copy)
        pystackt.export_to_ocel2(str(copy), "main", "ocel2", str(sqlite_path))
    order_rows(sqlite_path)
    return sqlite_path


def order_key(columns):
    """The order in which `order_rows` stores a table with these columns: by id (as a number), then the rest."""
    num = lambda c: f'cast("{c}" as integer), "{c}"'
    if "ocel_id" in columns:
        rest = [c for c in ("ocel_time", "ocel_changed_field") if c in columns]
        return ", ".join([num("ocel_id")] + [f'"{c}"' for c in rest] + [f'"{c}"' for c in columns if c not in rest and c != "ocel_id"])
    if "ocel_event_id" in columns:
        return ", ".join([num("ocel_event_id"), num("ocel_object_id"), '"ocel_qualifier"'])
    if "ocel_source_id" in columns:
        return ", ".join([num("ocel_source_id"), num("ocel_target_id"), '"ocel_qualifier"'])
    return ", ".join(f'"{c}"' for c in columns)


def order_rows(sqlite_path):
    """Store every table of an OCEL file in id order, rows unchanged. PyStack't's exporter writes rows in whatever order
    its queries return them (unique triples in hash order, pivots in thread order), which can differ between exports;
    in id order the stored order says nothing the ids do not (in the leak-safe variant: time order)."""
    s = sqlite3.connect(Path(sqlite_path), isolation_level=None)
    s.execute("pragma foreign_keys = off")
    s.execute("begin")
    for (t,) in s.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%'").fetchall():
        columns = [r[1] for r in s.execute(f'pragma table_info("{t}")')]
        s.execute(f'create temp table _ordered as select * from "{t}" order by {order_key(columns)}')
        s.execute(f'delete from "{t}"')
        s.execute(f'insert into "{t}" select * from _ordered order by rowid')
        s.execute("drop table _ordered")
    s.execute("commit")
    s.execute("vacuum")
    s.close()


def ocel_rows(sqlite_path):
    """Every table of an OCEL file as a multiset of rows."""
    s = sqlite3.connect(f"file:{Path(sqlite_path).as_posix()}?mode=ro", uri=True)
    tables = [t for (t,) in s.execute("select name from sqlite_master where type = 'table' order by name")]
    rows = {}
    for t in tables:   # columns by name, so that the comparison is about content
        columns = sorted(r[1] for r in s.execute(f'pragma table_info("{t}")'))
        rows[t] = Counter(s.execute(f'select {", ".join(chr(34) + c + chr(34) for c in columns)} from "{t}"').fetchall())
    s.close()
    return rows


def reexport_identical(db, sqlite_path):
    """Does PyStack't's export of the DuckDB file give the OCEL file? Returns the tables that differ (empty: identical)."""
    with tempfile.TemporaryDirectory() as tmp:
        again = export_ocel(db, Path(tmp) / "again.sqlite")
        a, b = ocel_rows(sqlite_path), ocel_rows(again)
    return sorted(set(a) ^ set(b)) + sorted(t for t in set(a) & set(b) if a[t] != b[t])


# ---------------- helpers on the Stack't tables --------------------------------------------------------------------
class Ids:
    """New ids above every id in the file (PyStack't numbers all rows of all tables from one counter)."""
    def __init__(self, c):
        maxima = " union all ".join(f"select max(id) as m from main.{t}" for t in ID_TABLES)
        self.last = c.execute(f"select max(m) from ({maxima})").fetchone()[0] or 0

    def __call__(self):
        self.last += 1
        return self.last


def type_id(c, table, name):
    row = c.execute(f"select id from main.{table} where description = ?", [name]).fetchone()
    return row[0] if row else None


def qualifier(c, ids, name):
    row = c.execute("select id from main.relation_qualifiers where description = ?", [name]).fetchone()
    if row:
        return row[0]
    new = ids()
    c.execute("insert into main.relation_qualifiers values (?, ?, 'varchar')", [new, name])
    return new


def event_attribute(c, ids, event_type, name):
    """Id of a varchar attribute of an event type, added if missing; None if the event type does not exist."""
    row = c.execute("""select a.id from main.event_attributes a join main.event_types t on t.id = a.event_type_id
                       where t.description = ? and a.description = ?""", [event_type, name]).fetchone()
    if row:
        return row[0]
    event_type_id = type_id(c, "event_types", event_type)
    if event_type_id is None:
        return None
    new = ids()
    c.execute("insert into main.event_attributes values (?, ?, ?, ?)", [new, event_type_id, name, "varchar"])
    return new


def object_attribute(c, ids, object_type, name, datatype="varchar"):
    """Id of an attribute of an object type, added if missing."""
    row = c.execute("""select a.id from main.object_attributes a join main.object_types t on t.id = a.object_type_id
                       where t.description = ? and a.description = ?""", [object_type, name]).fetchone()
    if row:
        return row[0]
    new = ids()
    object_type_id = c.execute("select id from main.object_types where description = ?", [object_type]).fetchone()[0]
    c.execute("insert into main.object_attributes values (?, ?, ?, ?)", [new, object_type_id, name, datatype])
    return new


def drop_object_attribute(c, object_type, name):
    """Remove an attribute of an object type with its values. Returns how many values it had (None: no such attribute)."""
    row = c.execute("""select a.id from main.object_attributes a join main.object_types t on t.id = a.object_type_id
                       where t.description = ? and a.description = ?""", [object_type, name]).fetchone()
    if not row:
        return None
    n = c.execute("select count(*) from main.object_attribute_values where object_attribute_id = ?", [row[0]]).fetchone()[0]
    c.execute("delete from main.object_attribute_values where object_attribute_id = ?", [row[0]])
    c.execute("delete from main.object_attributes where id = ?", [row[0]])
    return n


def delete_events(c, ids):
    """Remove events with everything that hangs on them. Returns how many."""
    if ids:
        c.execute("create temp table gone (id bigint)")
        c.executemany("insert into gone values (?)", [(e,) for e in sorted(ids)])
        for table in ("event_attribute_values", "event_to_object_attribute_value", "event_to_object"):
            c.execute(f"delete from main.{table} where event_id in (select id from gone)")
        c.execute("delete from main.events where id in (select id from gone)")
        c.execute("drop table gone")
    return len(ids)


def remove_orphans(c):
    """Objects that no event and no relation reaches any more."""
    orphans = c.execute("""select o.id, t.description from main.objects o join main.object_types t on t.id = o.object_type_id
        where not exists (select 1 from main.event_to_object l where l.object_id = o.id)
          and not exists (select 1 from main.object_to_object r where r.source_object_id = o.id or r.target_object_id = o.id)""").fetchall()
    if orphans:
        c.execute("create temp table orphan (id bigint)")
        c.executemany("insert into orphan values (?)", [(o,) for o, _ in orphans])
        c.execute("delete from main.object_attribute_values where object_id in (select id from orphan)")
        c.execute("delete from main.objects where id in (select id from orphan)")
        c.execute("drop table orphan")
    return dict(Counter(t for _, t in orphans))


# ---------------- transformations ----------------------------------------------------------------------------------
def add_author_history(db, values):
    """Add `author_history` ({event id: value}, see release.author_history) to the `created`, `commented` and
    `reviewed` events of a DuckDB file."""
    with connect(db) as c:
        ids = Ids(c)
        c.execute("begin")
        rows = []
        for et in HISTORY_EVENTS:
            attribute = event_attribute(c, ids, et, "author_history")
            if attribute is None:
                continue
            c.execute("delete from main.event_attribute_values where event_attribute_id = ?", [attribute])
            for (event,) in c.execute("""select e.id from main.events e join main.event_types t on t.id = e.event_type_id
                                         where t.description = ? order by e.id""", [et]).fetchall():
                if values.get(str(event)) is not None:
                    rows.append((ids(), event, attribute, values[str(event)]))
        c.executemany("insert into main.event_attribute_values values (?, ?, ?, ?)", rows)
        c.execute("commit")
    return len(rows)


def drop_author_association(c):
    """Fix 1. Returns the number of values removed."""
    ids = [r[0] for r in c.execute("select id from main.event_attributes where description = 'author_association'").fetchall()]
    n = 0
    for i in ids:
        n += c.execute("select count(*) from main.event_attribute_values where event_attribute_id = ?", [i]).fetchone()[0]
        c.execute("delete from main.event_attribute_values where event_attribute_id = ?", [i])
        c.execute("delete from main.event_attributes where id = ?", [i])
    return n


def merges(c):
    """Pull request object id -> (event id, time) of its `merged` event (GitHub records at most one)."""
    rows = c.execute("""select l.object_id, e.id, e.timestamp
            from main.events e join main.event_types t on t.id = e.event_type_id and t.description = 'merged'
            join main.event_to_object l on l.event_id = e.id
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event'""").fetchall()
    out = {}
    for o, e, ts in rows:
        if o in out:
            raise SystemExit(f"object {o} has two merged events")
        out[o] = (e, ts)
    return out


def commit_facts(c):
    """From the `committed` events: (pull request, commit) pairs, (commit, git identity) pairs, earliest git date."""
    rows = c.execute("""select e.id, e.timestamp, l.object_id, q.description, ot.description
        from main.events e join main.event_types et on et.id = e.event_type_id and et.description = 'committed'
        join main.event_to_object l on l.event_id = e.id join main.relation_qualifiers q on q.id = l.qualifier_id
        join main.objects o on o.id = l.object_id join main.object_types ot on ot.id = o.object_type_id""").fetchall()
    per = {}
    for e, ts, o, q, ot in rows:
        per.setdefault(e, [ts, []])[1].append((o, q, ot))
    contains, committed_by, git_date = set(), set(), {}
    for ts, links in per.values():
        prs = [o for o, q, ot in links if q == "timeline_event" and ot == "issue"]
        commits = [o for o, q, ot in links if q == "timeline_event" and ot == "commit"]
        who = [o for o, q, ot in links if q == "committer"]
        for cm in commits:
            contains.update((p, cm) for p in prs)
            committed_by.update((cm, u) for u in who)
            git_date[cm] = min(git_date.get(cm, ts), ts)
    return {"events": set(per), "contains": contains, "committed_by": committed_by, "git_date": git_date}


def commits_known_at_merge(c, ids):
    """Fixes 2 and 2b. Returns counts."""
    ct = type_id(c, "event_types", "committed")
    if ct is None:
        return {"changed": False}
    f = commit_facts(c)
    close = merges(c)
    linked = {(p, cm) for p, cm in f["contains"] if p in close}
    first = {}
    for p, cm in linked:
        first[cm] = min(first.get(cm, close[p][1]), close[p][1])
    q_contains, q_by = qualifier(c, ids, "contains"), qualifier(c, ids, "committed_by")
    e2o = [(ids(), close[p][0], cm, q_contains, CONTAINS_TEXT) for p, cm in sorted(linked)]
    o2o = [(ids(), cm, u, q_by, first[cm], "committed by") for cm, u in sorted(f["committed_by"]) if cm in first]
    c.execute("delete from main.event_attribute_values where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.event_to_object_attribute_value where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.event_to_object where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.events where event_type_id = ?", [ct])
    c.execute("delete from main.event_attributes where event_type_id = ?", [ct])
    c.execute("delete from main.event_types where id = ?", [ct])
    c.executemany("insert into main.event_to_object values (?, ?, ?, ?, ?)", e2o)
    c.executemany("insert into main.object_to_object values (?, ?, ?, ?, ?, ?)", o2o)
    # the commit's attributes become known at that merge: one row per attribute, timed there
    c.execute("create temp table first_close (object_id bigint, ts timestamp)")
    c.executemany("insert into first_close values (?, ?)", sorted(first.items()))
    c.execute("""delete from main.object_attribute_values v using (
            select v2.id, row_number() over (partition by v2.object_id, v2.object_attribute_id order by v2.timestamp, v2.id) as k
            from main.object_attribute_values v2 join first_close f on f.object_id = v2.object_id) d
        where v.id = d.id and d.k > 1""")
    c.execute("update main.object_attribute_values v set timestamp = f.ts from first_close f where f.object_id = v.object_id")
    date_attribute = object_attribute(c, ids, "commit", "committer_date", "timestamp")
    c.executemany("insert into main.object_attribute_values values (?, ?, ?, ?, ?)",
                  [(ids(), cm, date_attribute, first[cm], f["git_date"][cm].strftime("%Y-%m-%d %H:%M:%S")) for cm in sorted(first)])
    c.execute("drop table first_close")
    return {"changed": True, "committed_events_removed": len(f["events"]), "contains_links": len(e2o),
            "committed_by": len(o2o), "commits_known_at_merge": len(first),
            "pull_requests_with_commits": len({p for p, _ in f["contains"]}),
            "pull_requests_not_merged": len({p for p, _ in f["contains"] if p not in close}),
            "commits_only_in_pull_requests_not_merged": len({cm for _, cm in f["contains"]} - set(first))}


def keep_static_relations(c):
    """Fix 3. Returns the relations removed per qualifier."""
    rows = dict(c.execute(f"""select q.description, count(*) from main.object_to_object o join main.relation_qualifiers q
        on q.id = o.qualifier_id where q.description not in {STATIC_RELATIONS} group by 1""").fetchall())
    c.execute(f"""delete from main.object_to_object where qualifier_id in
        (select id from main.relation_qualifiers where description not in {STATIC_RELATIONS})""")
    return rows


def drop_survival_links(c):
    """Fix 4. Returns the links removed per qualifier."""
    names = "(" + ", ".join(f"'{n}'" for n in SURVIVAL_LINKS) + ")"
    rows = dict(c.execute(f"""select q.description, count(*) from main.event_to_object l join main.relation_qualifiers q
        on q.id = l.qualifier_id join main.objects o on o.id = l.object_id join main.object_types t on t.id = o.object_type_id
        where q.description in {names} and t.description = 'commit' group by 1""").fetchall())
    c.execute(f"""delete from main.event_to_object where qualifier_id in (select id from main.relation_qualifiers where description in {names})
        and object_id in (select o.id from main.objects o join main.object_types t on t.id = o.object_type_id and t.description = 'commit')""")
    return rows


def title_history_complete(c):
    """(renamed events, renamed events with both titles): a title history exists when every rename has both."""
    return c.execute("""select count(*), count(*) filter (where n = 2) from (
            select e.id, count(distinct a.description) filter (where a.description in ('title_from', 'title_to')) as n
            from main.events e join main.event_types t on t.id = e.event_type_id and t.description = 'renamed'
            left join main.event_attribute_values v on v.event_id = e.id left join main.event_attributes a on a.id = v.event_attribute_id
            group by e.id)""").fetchone()


def titles(c):
    """Fix 5."""
    renamed, complete = title_history_complete(c)
    if renamed == complete:
        return {"renamed_events": renamed, "title_history": True, "titles_removed": 0}
    return {"renamed_events": renamed, "renamed_with_both_titles": complete, "title_history": False,
            "titles_removed": drop_object_attribute(c, "issue", "title") or 0}


def drop_extraction_time_attributes(c):
    """Fix 6. Returns the values removed per attribute."""
    removed = {}
    for typ, names in EXTRACTION_TIME_ATTRIBUTES.items():
        for name in names:
            n = drop_object_attribute(c, typ, name)
            if n is not None:
                removed[f"{typ}.{name}"] = n
    return removed


def closed_periods(c):
    """Item object id -> [(closing time, next reopening time or None)], from the timeline's closings and reopenings."""
    rows = c.execute("""select l.object_id, e.timestamp, t.description
            from main.events e join main.event_types t on t.id = e.event_type_id and t.description in ('closed', 'reopened')
            join main.event_to_object l on l.event_id = e.id
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event'
            order by l.object_id, e.timestamp, e.id""").fetchall()
    periods = {}
    for o, ts, typ in rows:
        ps = periods.setdefault(o, [])
        if typ == "closed" and (not ps or ps[-1][1] is not None):
            ps.append((ts, None))
        elif typ == "reopened" and ps and ps[-1][1] is None:
            ps[-1] = (ps[-1][0], ts)
    return periods


def pushes_while_closed(c):
    """Fix 9: `pushed` event ids made while their item was closed (after a closing and before the next reopening)."""
    if type_id(c, "event_types", "pushed") is None:
        return []
    periods = closed_periods(c)
    rows = c.execute("""select e.id, e.timestamp, l.object_id
            from main.events e join main.event_types t on t.id = e.event_type_id and t.description = 'pushed'
            join main.event_to_object l on l.event_id = e.id
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event'""").fetchall()
    return sorted({e for e, ts, o in rows if any(ts > a and (b is None or ts < b) for a, b in periods.get(o, []))})


def repository(c):
    """owner/name of the log's repository, from the timeline addresses of its items."""
    row = c.execute("""select v.attribute_value from main.object_attribute_values v join main.object_attributes a
        on a.id = v.object_attribute_id and a.description = 'timeline_url' limit 1""").fetchone()
    return row[0].split("/repos/")[1].split("/issues/")[0] if row else None


def mentions_by_items_not_in_log(c):
    """(event ids, object ids): `cross-referenced` events whose source is an `external_issue` of the log's own repository."""
    objects = [o for (o,) in c.execute("""select o.id from main.objects o join main.object_types t on t.id = o.object_type_id
        and t.description = 'external_issue' join main.object_attribute_values v on v.object_id = o.id
        join main.object_attributes a on a.id = v.object_attribute_id and a.description = 'repository'
        where v.attribute_value = ?""", [repository(c)]).fetchall()]
    if not objects:
        return [], []
    events = [e for (e,) in c.execute(f"""select distinct l.event_id from main.event_to_object l
        where l.object_id in ({", ".join(map(str, objects))})""").fetchall()]
    return events, objects


def drop_mentions_by_items_not_in_log(c):
    """Fix 10. Returns counts."""
    events, objects = mentions_by_items_not_in_log(c)
    types = dict(c.execute(f"""select t.description, count(*) from main.events e join main.event_types t on t.id = e.event_type_id
        where e.id in ({", ".join(map(str, events)) or "null"}) group by 1""").fetchall())
    delete_events(c, events)
    if objects:   # with their relations (an external item's author is a `created` relation) and attribute values
        ids = ", ".join(map(str, objects))
        c.execute(f"delete from main.object_to_object where source_object_id in ({ids}) or target_object_id in ({ids})")
        c.execute(f"""delete from main.event_to_object_attribute_value where object_attribute_value_id in
            (select id from main.object_attribute_values where object_id in ({ids}))""")
        c.execute(f"delete from main.object_attribute_values where object_id in ({ids})")
        c.execute(f"delete from main.objects where id in ({ids})")
    return {"events": types, "objects": len(objects)}


def dismissed_reviews(c):
    """Fix 11: `reviewed` event ids whose review_state is `dismissed`."""
    return [e for (e,) in c.execute("""select v.event_id from main.event_attribute_values v
        join main.event_attributes a on a.id = v.event_attribute_id and a.description = 'review_state'
        join main.event_types t on t.id = a.event_type_id and t.description = 'reviewed'
        where v.attribute_value = 'dismissed'""").fetchall()]


# ---------------- ids in time order (fix 8) ------------------------------------------------------------------------
def renumber_in_time_order(c):
    """Fix 8, on an open connection. Returns rows per table."""
    offset, counts = 0, {}
    for table, rows, order in SEQUENCE:
        c.execute(f"""create or replace temp table m_{table} as
            select old, {offset} + row_number() over (order by {order}) as new from ({rows})""")
        counts[table] = c.execute(f"select count(*) from main.{table}").fetchone()[0]
        mapped = c.execute(f"select count(*), count(distinct old) from m_{table}").fetchone()
        if mapped != (counts[table], counts[table]):
            raise SystemExit(f"renumbering {table}: {mapped[0]:,} of {counts[table]:,} rows mapped (a reference to a missing row?)")
        offset += counts[table]
    for table, columns in REMAP.items():
        described = c.execute(f"describe main.{table}").fetchall()
        select, joins = [], []
        for i, (column, datatype, *_) in enumerate(described):
            if column in columns:
                joins.append(f"left join m_{columns[column]} j{i} on j{i}.old = t.{column}")
                select.append(f"cast(j{i}.new as {datatype}) as {column}")
            else:
                select.append(f"t.{column}")
        c.execute(f"create or replace temp table n_{table} as select {', '.join(select)} from main.{table} t {' '.join(joins)}")
        for column in columns:
            before = c.execute(f"select count(*) from main.{table} where {column} is null").fetchone()[0]
            after = c.execute(f"select count(*) from n_{table} where {column} is null").fetchone()[0]
            if before != after:
                raise SystemExit(f"renumbering {table}.{column}: {after - before:,} references to rows that do not exist")
    for table in REMAP:   # rewritten in id order, so that the stored order says no more than the ids
        c.execute(f"delete from main.{table}")
        c.execute(f"insert into main.{table} select * from n_{table} order by id")
        c.execute(f"drop table n_{table}")
    for table, _, _ in SEQUENCE:
        c.execute(f"drop table m_{table}")
    return counts


def fingerprint(c):
    """A hash per kind of row that does not depend on ids: equal before and after renumbering iff the content is equal."""
    q = {
        "objects": """select t.description || '|' || o.description || '|' || coalesce((select string_agg(a.description || '@' ||
                          cast(v.timestamp as varchar) || '=' || coalesce(v.attribute_value, ''), ';' order by a.description, v.timestamp, v.attribute_value)
                          from main.object_attribute_values v join main.object_attributes a on a.id = v.object_attribute_id
                          where v.object_id = o.id), '') as x
                      from main.objects o join main.object_types t on t.id = o.object_type_id""",
        "events": """select t.description || '|' || cast(e.timestamp as varchar) || '|' || coalesce(e.description, '') || '|' ||
                         coalesce((select string_agg(a.description || '=' || coalesce(v.attribute_value, ''), ';' order by a.description, v.attribute_value)
                          from main.event_attribute_values v join main.event_attributes a on a.id = v.event_attribute_id where v.event_id = e.id), '') || '|' ||
                         coalesce((select string_agg(q.description || ':' || o.description || ':' || coalesce(l.qualifier_value, ''), ';'
                                                     order by q.description, o.description)
                          from main.event_to_object l join main.objects o on o.id = l.object_id
                          join main.relation_qualifiers q on q.id = l.qualifier_id where l.event_id = e.id), '') as x
                     from main.events e join main.event_types t on t.id = e.event_type_id""",
        "object_to_object": """select s.description || '|' || g.description || '|' || q.description || '|' || cast(r.timestamp as varchar)
                                   || '|' || coalesce(r.qualifier_value, '<null>') as x
                               from main.object_to_object r join main.objects s on s.id = r.source_object_id
                               join main.objects g on g.id = r.target_object_id join main.relation_qualifiers q on q.id = r.qualifier_id""",
        "object_links": """select o.description || '|' || (select count(*) from main.event_to_object l where l.object_id = o.id) || '|' ||
                               coalesce((select string_agg(cast(e.timestamp as varchar) || ':' || t.description, ';' order by e.timestamp, t.description)
                                         from main.event_to_object l join main.events e on e.id = l.event_id
                                         join main.event_types t on t.id = e.event_type_id where l.object_id = o.id), '') || '|' ||
                               (select count(*) from main.object_to_object r where r.source_object_id = o.id) || '|' ||
                               (select count(*) from main.object_to_object r where r.target_object_id = o.id) as x
                           from main.objects o""",
        "attributes": """select 'o|' || t.description || '|' || a.description || '|' || a.datatype as x from main.object_attributes a
                             join main.object_types t on t.id = a.object_type_id
                         union all select 'e|' || t.description || '|' || a.description || '|' || a.datatype from main.event_attributes a
                             join main.event_types t on t.id = a.event_type_id""",
        "event_to_object_attribute_value": "select cast(count(*) as varchar) as x from main.event_to_object_attribute_value",
    }
    return {k: c.execute(f"select count(*), md5(coalesce(string_agg(x, chr(10) order by x), '')) from ({sql})").fetchone()
            for k, sql in q.items()}


def ids_out_of_time_order(c):
    """Events whose id is above that of a later event, and objects whose id is above that of an object whose initial
    row is later. 0 and 0 when ids follow time."""
    events = c.execute("""select count(*) from (select timestamp, max(timestamp) over (order by id rows between unbounded
                          preceding and 1 preceding) as before from main.events) where timestamp < before""").fetchone()[0]
    objects = c.execute("""select count(*) from (select t, max(t) over (order by id rows between unbounded preceding and 1 preceding) as before
                           from (select o.id, coalesce(min(v.timestamp), timestamp '1970-01-01') as t from main.objects o
                                 left join main.object_attribute_values v on v.object_id = o.id group by o.id))
                           where t < before""").fetchone()[0]
    return {"events": events, "objects": objects}


# ---------------- the two variants ---------------------------------------------------------------------------------
def make_leak_safe(db):
    """Apply fixes 1-6 and 9-11 to a DuckDB file in place. Returns what each fix changed."""
    with connect(db) as c:
        ids = Ids(c)
        c.execute("begin")
        report = {"author_association_values_removed": drop_author_association(c),                # 1
                  "commits": commits_known_at_merge(c, ids),                                        # 2, 2b
                  "pushes_while_closed_removed": delete_events(c, pushes_while_closed(c)),          # 9
                  "mentions_by_items_not_in_log_removed": drop_mentions_by_items_not_in_log(c),     # 10
                  "dismissed_reviews_removed": delete_events(c, dismissed_reviews(c)),              # 11
                  "relations_removed": keep_static_relations(c),                                    # 3
                  "survival_links_removed": drop_survival_links(c),                                 # 4
                  "titles": titles(c),                                                              # 5
                  "extraction_time_attributes_removed": drop_extraction_time_attributes(c)}         # 6
        report["orphan_objects_removed"] = remove_orphans(c)
        c.execute("commit")
    return report


def build_variants(folder, out, name, history):
    """<out>/full and <out>/leak-safe, each with <name>.duckdb and <name>.ocel.sqlite. `history`: author_history values.
    Returns what each variant changed, and `checks`: the commit invariants (compared before the leak-safe ids change)
    and the renumbering (same content, ids in time order)."""
    report = {"checks": {}}
    with tempfile.TemporaryDirectory() as tmp:
        works = {}
        for variant in ("full", "leak-safe"):
            target = Path(out) / variant
            target.mkdir(parents=True, exist_ok=True)
            work = works[variant] = compact_copy(Path(folder) / "events.duckdb", Path(tmp) / f"{variant}.duckdb")
            r = {"author_history_values": add_author_history(work, history)}
            if variant == "leak-safe":
                r.update(make_leak_safe(work))
                report["checks"]["commits"] = check_commits(works["full"], work)
                with connect(work) as c:
                    before = fingerprint(c)
                    c.execute("begin")
                    r["ids_renumbered"] = renumber_in_time_order(c)
                    c.execute("commit")
                    after, order = fingerprint(c), ids_out_of_time_order(c)
                report["checks"]["renumbering"] = {"content_unchanged": before == after, "out_of_time_order": order,
                                                   "fingerprint": {k: v[0] for k, v in after.items()}}
            else:
                with connect(work, read_only=True) as c:
                    r["ids_out_of_time_order"] = ids_out_of_time_order(c)
            compact_copy(work, target / f"{name}.duckdb")
            export_ocel(target / f"{name}.duckdb", target / f"{name}.ocel.sqlite")
            report[variant] = r
    rn = report["checks"]["renumbering"]
    rn["all_passed"] = rn["content_unchanged"] and not any(rn["out_of_time_order"].values())
    return report


# ---------------- checks -------------------------------------------------------------------------------------------
def check_commits(full_db, safe_db):
    """Invariants of fixes 2 and 2b (and the event counts of fixes 9-11), comparing the two DuckDB files."""
    with connect(full_db, read_only=True) as a, connect(safe_db, read_only=True) as b:
        f = commit_facts(a)
        close = merges(a)
        per_type = lambda c: dict(c.execute("""select t.description, count(*) from main.events e
            join main.event_types t on t.id = e.event_type_id group by 1""").fetchall())
        ta, tb = per_type(a), per_type(b)
        links = set(b.execute("""select l.event_id, l.object_id from main.event_to_object l
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'contains'""").fetchall())
        expected = {(close[p][0], cm) for p, cm in f["contains"] if p in close}
        by = set(b.execute("""select o.source_object_id, o.target_object_id from main.object_to_object o
            join main.relation_qualifiers q on q.id = o.qualifier_id and q.description = 'committed_by'""").fetchall())
        kept = {cm for _, cm in expected}
        first = {}
        for p, cm in f["contains"]:
            if p in close:
                first[cm] = min(first.get(cm, close[p][1]), close[p][1])
        attr_times = b.execute("""select v.object_id, min(v.timestamp), max(v.timestamp), count(*), count(distinct a.description)
            from main.object_attribute_values v join main.object_attributes a on a.id = v.object_attribute_id
            join main.objects o on o.id = v.object_id join main.object_types t on t.id = o.object_type_id and t.description = 'commit'
            group by 1""").fetchall()
        dates = dict(b.execute("""select v.object_id, v.attribute_value from main.object_attribute_values v
            join main.object_attributes a on a.id = v.object_attribute_id and a.description = 'committer_date'""").fetchall())
        merge_events = set(b.execute("select e.id from main.events e join main.event_types t on t.id = e.event_type_id and t.description = 'merged'").fetchall())
        shared = lambda pairs: sum(1 for n in Counter(cm for _, cm in pairs).values() if n > 1)
        res = {
            "no_committed_events_left": "committed" not in tb,
            "other_event_types_unchanged": {k: v for k, v in ta.items() if k not in REMOVED_TYPES} ==
                {k: v for k, v in tb.items() if k not in REMOVED_TYPES},
            "every_contains_link_on_the_merge": links == expected,
            "contains_links_only_on_merged_events": all((e,) in merge_events for e, _ in links),
            "committed_by_matches": by == {(cm, u) for cm, u in f["committed_by"] if cm in kept},
            "commit_attributes_timed_at_first_merge": all(lo == hi == first.get(o) for o, lo, hi, n, k in attr_times),
            "one_value_per_commit_attribute": all(n == k for o, lo, hi, n, k in attr_times),
            "committer_date_is_the_earliest_git_date": all(dates.get(cm) == f["git_date"][cm].strftime("%Y-%m-%d %H:%M:%S") for cm in kept),
            "pushed_events_less_those_while_closed": tb.get("pushed", 0) == ta.get("pushed", 0) - len(pushes_while_closed(a)),
            "reviewed_events_less_the_dismissed": tb.get("reviewed", 0) == ta.get("reviewed", 0) - len(dismissed_reviews(a)),
            "cross_references_less_those_by_items_not_in_log": tb.get("cross-referenced", 0) ==
                ta.get("cross-referenced", 0) - len(mentions_by_items_not_in_log(a)[0]),
            "no_external_issue_of_this_repository_left": not mentions_by_items_not_in_log(b)[1],
            "commits_in_several_merged_pull_requests": {"full": shared({(p, cm) for p, cm in f["contains"] if p in close}),
                                                        "leak_safe": shared(links)},
            "counts": {"committed_events": len(f["events"]), "contains_links": len(links), "committed_by": len(by),
                       "commits": len(kept), "pull_requests_with_commits": len({p for p, _ in f["contains"]}),
                       "merged_pull_requests_with_commits": len({p for p, _ in f["contains"] if p in close})}}
    several = res["commits_in_several_merged_pull_requests"]
    res["all_passed"] = all(v for k, v in res.items() if isinstance(v, bool)) and several["full"] == several["leak_safe"]
    return res


def closings_by_finality(s, emap):
    """On an open OCEL file: (the qualifiers found on closings of one kind only, final or followed by a reopening, with
    their shares; the number of `pushed` events made while their item was closed). A link that only final closings
    carry, or only the others, tells a model at the closing whether the item will be reopened."""
    if "closed" not in emap:
        return [], 0
    times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in emap.values())
    rows = s.execute(f"""select eo.ocel_object_id, e.ocel_id, e.ocel_type, t.ocel_time from event e
        join event_object eo on eo.ocel_event_id = e.ocel_id and eo.ocel_qualifier = 'timeline_event'
        join ({times}) t on t.ocel_id = e.ocel_id where e.ocel_type in ('closed', 'reopened', 'pushed')
        order by eo.ocel_object_id, t.ocel_time, e.ocel_id""").fetchall()
    per = {}
    for o, e, typ, ts in rows:
        per.setdefault(o, []).append((ts, typ, e))
    kind, pushes = {}, 0
    for evs in per.values():
        closings = [(ts, e) for ts, typ, e in evs if typ == "closed"]
        reopenings = [ts for ts, typ, _ in evs if typ == "reopened"]
        for ts, e in closings:
            kind[e] = "followed by a reopening" if any(r >= ts for r in reopenings) else "final"
        periods = [(ts, min((r for r in reopenings if r >= ts), default=None)) for ts, _ in closings]
        pushes += sum(1 for ts, typ, _ in evs if typ == "pushed" and any(ts > a and (b is None or ts < b) for a, b in periods))
    n = Counter(kind.values())
    has = Counter()
    for e, q in s.execute("""select eo.ocel_event_id, eo.ocel_qualifier from event_object eo join event e on e.ocel_id = eo.ocel_event_id
                             where e.ocel_type = 'closed' group by 1, 2"""):
        has[(q, kind.get(e))] += 1
    found = []
    a, b = "final", "followed by a reopening"
    for q in sorted({q for q, _ in has}):
        if not (n[a] and n[b]):
            continue
        share = {k: has[(q, k)] / n[k] for k in (a, b)}
        # absent from one kind where the other kind's rate expects at least 3
        if (has[(q, b)] == 0 and share[a] * n[b] >= 3) or (has[(q, a)] == 0 and share[b] * n[a] >= 3):
            found.append(f"{q} on {has[(q, a)]:,} of {n[a]:,} final closings and {has[(q, b)]:,} of {n[b]:,} followed by a reopening")
    return found, pushes


def order_out_of_time(s, emap, omap):
    """Rows of an open OCEL file that come after a later row: events by `ocel_id`; by their stored order in `event`, in
    each `event_<type>` table and in `event_object`; objects other than commits by `ocel_id` and by their stored order
    in each `object_<type>` table, against the time of their initial row (a commit of a training or test log is timed
    at its first link in that log, later than its id says)."""
    times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in emap.values())
    s.execute("drop table if exists temp.et")
    s.execute(f"create temp table et as {times}")
    s.execute("create index temp.et_id on et(ocel_id)")
    late = lambda sql: s.execute(f"""select count(*) from (select t, max(t) over (order by k rows between unbounded preceding
                                     and 1 preceding) as before from ({sql})) where t < before""").fetchone()[0]
    first = " union all ".join(f"select ocel_id, ocel_time from 'object_{m}' where ocel_changed_field is null"
                               for t, m in omap.items() if t != "commit")
    return {"events by id": late("select cast(ocel_id as integer) as k, ocel_time as t from et"),
            "events by stored order": late("select e.rowid as k, et.ocel_time as t from event e join et on et.ocel_id = e.ocel_id"),
            "event tables by stored order": sum(late(f"select rowid as k, ocel_time as t from 'event_{m}'") for m in emap.values()),
            "event_object by stored order": late("""select eo.rowid as k, et.ocel_time as t from event_object eo
                                                    join et on et.ocel_id = eo.ocel_event_id"""),
            "objects by id": late(f"select cast(ocel_id as integer) as k, ocel_time as t from ({first})") if first else 0,
            "object tables by stored order": sum(late(f"""select rowid as k, ocel_time as t from 'object_{m}'
                                                          where ocel_changed_field is null""") for t, m in omap.items() if t != "commit")}


def audit_ocel(path):
    """Leaks found in one OCEL file: {check: finding}, an empty finding meaning none."""
    s = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    omap = dict(s.execute("select ocel_type, ocel_type_map from object_map_type"))
    cols = lambda t: [r[1] for r in s.execute(f"pragma table_info('{t}')")]
    found = {}
    found["author_association"] = ", ".join(f"event_{m}" for m in emap.values() if "author_association" in cols(f"event_{m}"))
    committed = s.execute(f"select count(*) from 'event_{emap['committed']}'").fetchone()[0] if "committed" in emap else None
    found["committed events (git dates)"] = f"{committed:,} events" if committed is not None else ""
    o2o = dict(s.execute(f"select ocel_qualifier, count(*) from object_object where ocel_qualifier not in {STATIC_RELATIONS} group by 1"))
    found["undated object-to-object relations that change over time"] = ", ".join(f"{k} {v:,}" for k, v in sorted(o2o.items()))
    links = dict(s.execute(f"""select eo.ocel_qualifier, count(*) from event_object eo join object o on o.ocel_id = eo.ocel_object_id
        where o.ocel_type = 'commit' and eo.ocel_qualifier in ('{SURVIVAL_LINKS[0]}', '{SURVIVAL_LINKS[1]}') group by 1"""))
    found["links to commits that exist only if the commit survived"] = ", ".join(f"{k} {v:,}" for k, v in sorted(links.items()))
    if "issue" in omap and "title" in cols(f"object_{omap['issue']}"):
        renamed = s.execute(f"select count(*) from 'event_{emap['renamed']}'").fetchone()[0] if "renamed" in emap else 0
        changes = s.execute(f"select count(*) from 'object_{omap['issue']}' where ocel_changed_field = 'title'").fetchone()[0]
        both = (s.execute(f"select count(*) from 'event_{emap['renamed']}' where title_from is not null and title_to is not null").fetchone()[0]
                if renamed and {"title_from", "title_to"} <= set(cols(f"event_{emap['renamed']}")) else 0)
        found["titles without their history"] = ("" if renamed == both else
            f"object_{omap['issue']}.title ({renamed - both:,} of {renamed:,} renames without both titles; {changes:,} dated changes)")
    else:
        found["titles without their history"] = ""
    fut = [f"{t}.{a}" for t, names in EXTRACTION_TIME_ATTRIBUTES.items() if t in omap for a in names if a in cols(f"object_{omap[t]}")]
    found["values at extraction of items in other repositories"] = ", ".join(fut)
    if "commit" in omap:
        times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in emap.values())
        early = s.execute(f"""with t as ({times}),
            first as (select eo.ocel_object_id as o, min(t.ocel_time) as t from event_object eo join t on t.ocel_id = eo.ocel_event_id group by 1)
            select count(*) from 'object_{omap['commit']}' c join first f on f.o = c.ocel_id
            where c.ocel_changed_field is null and c.ocel_time < f.t""").fetchone()[0]
        found["commits timed before any event links them"] = f"{early:,} commits" if early else ""
    found["ids or row order in extraction order"] = ", ".join(f"{k} {v:,}" for k, v in order_out_of_time(s, emap, omap).items() if v)
    if "external_issue" in omap and "repository" in cols(f"object_{omap['external_issue']}") and "timeline_url" in cols(f"object_{omap['issue']}"):
        url = s.execute(f"select timeline_url from 'object_{omap['issue']}' where timeline_url is not null limit 1").fetchone()
        repo = url[0].split("/repos/")[1].split("/issues/")[0] if url else None
        own = s.execute(f"select count(*) from 'object_{omap['external_issue']}' where ocel_changed_field is null and repository = ?",
                        (repo,)).fetchone()[0]
        found["external_issue objects of the log's own repository (items not closed at extraction)"] = f"{own:,} objects" if own else ""
    if "reviewed" in emap and "review_state" in cols(f"event_{emap['reviewed']}"):
        d = s.execute(f"select count(*) from 'event_{emap['reviewed']}' where review_state = 'dismissed'").fetchone()[0]
        found["review states at extraction (dismissed)"] = f"{d:,} events" if d else ""
    final, pushes = closings_by_finality(s, emap)
    found["closings whose links tell whether the item will be reopened"] = ", ".join(final)
    found["pushed events while the item was closed"] = f"{pushes:,} events" if pushes else ""
    s.close()
    return found


def audit(folder, name="modeler"):
    """Every known leak in a release folder. Returns rows {variant, file, check, result}: `ok`; for the full variant
    a found leak is `labelled` (expected, documented); anywhere else it is `LEAK`."""
    folder = Path(folder)
    rows = []

    def add(variant, file, check, finding):
        rows.append({"variant": variant, "file": file, "check": check,
                     "result": "ok" if not finding else ("labelled: " if variant == "full" else "LEAK: ") + finding})

    for variant in ("full", "leak-safe"):
        base = folder / variant
        ocels = [base / f"{name}.ocel.sqlite"] + [base / "split" / f"{p}.ocel.sqlite" for p in ("train", "test")]
        for path in ocels:
            if path.exists():
                for check, finding in audit_ocel(path).items():
                    add(variant, path.relative_to(folder).as_posix(), check, finding)
        db = base / f"{name}.duckdb"
        if db.exists():
            with connect(db, read_only=True) as c:
                one = lambda sql: c.execute(sql).fetchone()[0]
                aa = one("""select count(*) from main.event_attribute_values v join main.event_attributes a on a.id = v.event_attribute_id
                            where a.description = 'author_association'""")
                add(variant, db.relative_to(folder).as_posix(), "author_association", f"{aa:,} values" if aa else "")
                cm = one("select count(*) from main.events e join main.event_types t on t.id = e.event_type_id where t.description = 'committed'")
                add(variant, db.relative_to(folder).as_posix(), "committed events (git dates)", f"{cm:,} events" if cm else "")
                sch = [r[0] for r in c.execute("select schema_name from information_schema.schemata").fetchall() if r[0] in EXPORT_COPIES]
                rows.append({"variant": variant, "file": db.relative_to(folder).as_posix(), "check": "export copies inside the file",
                             "result": "ok" if not sch else "LEAK: " + ", ".join(sch)})
        promg = base / "promg" / name / "data" / "event_log.csv"
        if promg.exists():
            with promg.open(encoding="utf-8") as fh:
                header = fh.readline()
                committed = sum(1 for line in fh if ",committed," in line)
            add(variant, promg.relative_to(folder).as_posix(), "author_association", "column present" if "author_association" in header else "")
            add(variant, promg.relative_to(folder).as_posix(), "committed events (git dates)", f"{committed:,} rows" if committed else "")
        cases = base / "split" / "cases.csv"
        if cases.exists():
            rows.append({"variant": variant, "file": cases.relative_to(folder).as_posix(), "check": "outcomes of the test cases in the package",
                         "result": "note: closing times and durations of the test cases; keep this file with the organizers if the test log is withheld"})
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    au = sub.add_parser("audit", help="every known leak in a release folder")
    au.add_argument("folder", type=Path)
    au.add_argument("--name", default="modeler")
    au.add_argument("--out", type=Path)
    a = p.parse_args()
    res = audit(a.folder, a.name)
    text = json.dumps(res, indent=1, default=str)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8")
    for r in res:
        print(f"{r['result'].split(':')[0]:9s} {r['file']}: {r['check']}" + ("" if r["result"] == "ok" else f" ({r['result'].split(': ', 1)[-1]})"))
