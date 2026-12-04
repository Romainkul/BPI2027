# modeler: object-centric event log of camunda/camunda-modeler (BPI Challenge 2027)

Every issue and pull request of the public GitHub repository `camunda/camunda-modeler`, in any state, with its full GitHub timeline and the updates of pull request branches, as an object-centric event log in OCEL 2.0 format and in PyStack't's Stack't format.

## Two variants

| | `full/` | `leak-safe/` |
|---|---|---|
| What it is | PyStack't's output, with `author_history` added | the same log without the fields that show something before it was known |
| Use it for | discovery, descriptive analysis, further exports with PyStack't | prediction, analyses of what was known when, the training and test logs |
| Events | 130,323 of 61 types | 124,329 of 60 types |
| Objects | 6,336 issue, 5,809 commit, 1,862 external_issue, 1,024 user, 3 team | 6,336 issue, 4,438 commit, 1,862 external_issue, 972 user, 3 team |
| Event-to-object links | 287,633 | 271,360 |

The leak-safe variant removes what the full variant shows before it was known: GitHub's `author_association` (a value at extraction), commit events dated by git (a merged pull request is linked to its final commits from its merge instead, and the commits of pull requests never merged are only in the full variant), object-to-object relations that change over time (they stay dated in the events), links that exist only for commits that survived, and the values at extraction of items outside the log. It also numbers events and objects anew in time order. `tables/leaking-fields.csv` lists these fields, and `DATA_DICTIONARY.md` §2 every difference with its count.

| | |
|---|---|
| Time span | 2015-09-18 to 2026-12-03 (UTC) |
| Observation | GitHub timelines collected 2026-12-03 17:26 to 19:31 UTC |
| Extraction | PyStack't 0.1.0, commit `f605a26` on branch `extraction-speed-and-richer-events`, `get_github_log` with `only_closed=False` and `push_records=True` |
| Export | PyStack't 0.1.0, commit `f605a26` on branch `extraction-speed-and-richer-events`: each OCEL file is `export_to_ocel2` of the DuckDB file next to it |

## Files

| File | Contents |
|---|---|
| `full/modeler.ocel.sqlite`, `leak-safe/modeler.ocel.sqlite` | **The event log** (OCEL 2.0 SQLite, with declared keys and one initial row per object), which PM4Py, Ocelot and other OCEL 2.0 tools open. PM4Py's importer leaves out the objects that no event links to, with their object-to-object relations: accounts that only authored items outside the log and, in the leak-safe variant, the git identities of commits (`committed_by`). The SQLite and DuckDB files hold them. |
| `full/modeler.duckdb`, `leak-safe/modeler.duckdb` | The same logs in PyStack't's Stack't tables (DuckDB), from which the OCEL files were exported (see Export above). |
| `full/promg/` | The full variant as CSV tables with JSON headers, for PromG (event knowledge graphs). |
| `leak-safe/split/` | A training and a test log (OCEL 2.0) made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases. `DATA_DICTIONARY.md` explains it. |
| `full/tables/`, `leak-safe/tables/` | Tables keyed to the OCEL ids of their variant (the ids differ between the variants): `object-relations-dated.csv` (when each review request, team request and assignment was added or removed, and when each cross-reference was made), `event-objects-dated.csv` (every event-to-object link with its event's time and type), `work-items.csv` (whether each item is an issue or a pull request, as known when it was opened), `bots.csv` (automated accounts, including some that GitHub types as `User`). |
| `tables/leaking-fields.csv` | The fields of the full variant that show something before it was known, and what the leak-safe variant does with them. |
| `DATA_DICTIONARY.md` | What every file, table, column, object and event type, qualifier and relation means, the two variants, and fields to treat with care. |
| `examples/` | Loading examples with PM4Py and with Python's `sqlite3`, run on both variants before release. |
| `deposit.json` | Metadata for the repository deposit. |
| `SHA256SUMS` | SHA-256 checksums of all files. |

## Loading

```
pip install pm4py
python examples/load_pm4py.py leak-safe/modeler.ocel.sqlite
python examples/load_sql.py full/modeler.ocel.sqlite

pip install pystackt   # the Stack't tables: explore them, or export again (see below)
python -c "import pystackt; pystackt.export_to_ocel2('full/modeler.duckdb', 'main', 'ocel2', 'again.sqlite')"
```

The export writes a copy of the log into schema `ocel2` of the DuckDB file, so run it on a copy if the file should stay as released. To get the OCEL files of this package again, use the PyStack't revision named under Export, or a release that includes its changes. PyStack't 0.1.0 exports the same events, objects and relations from these files, but without keys and without an initial row per object, so that PM4Py then reads only the objects without attributes.

OCEL 2.0 stores object-to-object relations without time. Who was asked to review, or assigned, at a given moment can be recovered from the `review_requested`, `review_request_removed`, `assigned` and `unassigned` events and their links (qualifiers `requested_reviewer`, `requested_team`, `assignee`), and cross-references from the `cross-referenced` events and their `source` link. `examples/load_sql.py` shows the query. This was checked against the dated history in the DuckDB file: every entry of the log's items is recovered. `tables/object-relations-dated.csv` of each variant holds the same history ready to use.

## Reuse

The data describe public activity on GitHub and include public account logins and commit messages. GitHub's terms govern the reuse of information collected from GitHub, including the Acceptable Use Policies on information usage (https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies). The organisers set the licence of this package at deposit.

## Verify

`sha256sum -c SHA256SUMS` (Linux, macOS, Git Bash).
