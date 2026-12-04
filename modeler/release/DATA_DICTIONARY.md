# modeler: data dictionary

What every file, table, column, type, qualifier and relation of this package means. Counts, value lists and table layouts were read from the files of this package when it was built: the full variant, unless a passage names the leak-safe one.

Contents: 1 Files · 2 The two variants · 3 Identifiers · 4 OCEL 2.0 tables · 5 Object types · 6 Event types · 7 Event-to-object qualifiers (OCEL `event_object`) · 8 Object-to-object relations · 9 Event attributes · 10 Companion CSV files · 11 Training and test logs (`leak-safe/split/`) · 12 Native DuckDB tables (Stack't format) · 13 Fields to treat with care

## 1. Files

| File | Role |
|---|---|
| `full/modeler.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |
| `full/modeler.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |
| `full/promg/modeler/` | PromG export of the full variant: `data/event_log.csv` and one `data/object_<type>.csv` per object type, with JSON headers in `json_files/` |
| `leak-safe/modeler.duckdb`, `leak-safe/modeler.ocel.sqlite` | the same log without the fields that show something before it was known, with ids in time order |
| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `work-items.csv`, `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |
| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |
| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |

## 2. The two variants

The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer events, objects (no commits of pull requests never merged), links and relations, and other ids (below). To relate the two, use the objects' own keys (`number`, `sha`, `id`, `url`).

- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for discovery, descriptive analysis and further exports.
- **`leak-safe/`** removes every such field, so that a model or a time-based analysis cannot use the future through it. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.

| | `full/` | `leak-safe/` |
|---|---|---|
| Events | 130,323 of 61 types | 124,329 of 60 types |
| Objects | 15,034 | 13,611 |
| Event-to-object links | 287,633 | 271,360 |
| Object-to-object relations in the OCEL file (undated) | 24,882: `assignee`, `created`, `referenced_by`, `requested_reviewer`, `requested_team` | 12,636: `committed_by`, `created` |
| Dated object-to-object rows in the DuckDB file | 27,525 | 12,636 |

What the leak-safe variant changes:

| Field | Change |
|---|---|
| `author_association` | 25,913 values removed, while `author_history` stays in both |
| Commits | 5,994 `committed` events removed. In their place, 4,444 `contains` links on the `merged` events, 4,438 `committed_by` relations and 4,438 commit objects timed at the earliest merge that lists them, with `committer_date`. 1,371 commits of the 446 pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at the last closing would tell which closings are final |
| Relations that change over time | removed from the object-to-object tables (dated rows of the DuckDB file): `assignee` 5,654, `referenced_by` 7,124, `requested_reviewer` 4,805, `requested_team` 1,744. Their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv` |
| Links that exist only if a commit survived | `commit` 1,500, `head` 1,235 removed |
| `external_issue` values at extraction | `external_issue.title` 1,862, `external_issue.state` 1,862, `external_issue.closed_at` 1,754, `external_issue.merged_at` 1,220 removed |
| Ids | all 581,366 rows numbered anew in time order (events by time, objects by the time of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole history. |
| Export | in both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next to it, with the PyStack't revision named in the README |

## 3. Identifiers

- The OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files of a variant (`<variant>/tables/`, and `split/` in the leak-safe one) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`).
- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of their initial row). In both variants, every table of the DuckDB and the OCEL file is stored in id order.
- The DuckDB `objects.description` is a readable key: `#<number>` (issue), `sha:<SHA>` (commit), `user:<GitHub id>` or `committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.
- Issues and pull requests share one number sequence in the repository, and `issue.number` is that number.
- All times are UTC with second precision.

## 4. OCEL 2.0 tables

`modeler.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys. The full variant has 72 tables:

| Table | Columns | Rows | Holds |
|---|---|---:|---|
| `event` | `ocel_id`, `ocel_type` | 130,323 | every event and its type |
| `object` | `ocel_id`, `ocel_type` | 15,034 | every object and its type |
| `event_object` | `ocel_event_id`, `ocel_object_id`, `ocel_qualifier` | 287,633 | event-to-object links (E2O) with qualifier |
| `object_object` | `ocel_source_id`, `ocel_target_id`, `ocel_qualifier` | 24,882 | object-to-object relations (O2O) with qualifier, **without time** |
| `event_map_type` | `ocel_type`, `ocel_type_map` | 61 | event type → table-name suffix |
| `object_map_type` | `ocel_type`, `ocel_type_map` | 5 | object type → table-name suffix |
| `event_<type>` (61 tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |
| `object_<type>` (5 tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: issue 1,333) |

`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced (`cross-referenced` → `event_cross_referenced`). Times are stored as text `YYYY-MM-DD HH:MM:SS`.

## 5. Object types

| Type | Objects | What one object is | `ocel_time` of its row |
|---|---:|---|---|
| `issue` (`object_issue`) | 6,336 | An issue or a pull request of the repository, in any state. GitHub numbers both in one sequence and the timeline API returns both, so `tables/work-items.csv` in each variant tells which one an item is. | opening time (equals the time of its `created` event) |
| `commit` (`object_commit`) | 5,809 | A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe variant keeps the commits of merged pull requests only. | in the full variant the committer date from the commit's metadata, which can predate the push, and in the leak-safe variant the earliest merge that brought it in |
| `external_issue` (`object_external_issue`) | 1,862 | An issue or pull request outside the log (in another repository, or one of this repository that is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing side is in the log, not its own timeline. | its opening time (`opened_at`) |
| `user` (`object_user`) | 1,024 | Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git identity that committed a commit (key `committer:<name>`, see below). | the account creation date for a GitHub account, with current attribute values, and 1970-01-01 for a git identity |
| `team` (`object_team`) | 3 | A GitHub team of the repository's organisation that was asked to review. | not known: 1970-01-01 |

- 100 `user` objects (93 distinct names) are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). They have no attributes, so their OCEL row has time 1970-01-01 and empty values. The same person usually also has a `user:<id>` object, and the two are not linked. `committer:GitHub` (1,060 commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or merges with the button 'Update branch').
- 2 GitHub accounts with different ids share the login `Copilot`: use `id` to tell accounts apart.
- 103 commits belong to more than one pull request (one object with several `committed` events, and in the leak-safe variant, one `contains` link per merged pull request).

Object attributes:

| Type | Attribute | Type of value | Values | Distinct | Meaning |
|---|---|---|---:|---:|---|
| `commit` | `commit_message` | varchar | 5,809 | 5,218 | full commit message |
| `commit` | `sha` | varchar | 5,809 | 5,809 | commit SHA |
| `commit` | `url` | varchar | 5,809 | 5,809 | web address of the commit |
| `external_issue` | `closed_at` | timestamp | 1,754 | 1,735 | when it was closed, as at extraction (full variant) |
| `external_issue` | `kind` | varchar | 1,862 | 2 | `issue` or `pull_request` |
| `external_issue` | `merged_at` | timestamp | 1,220 | 1,220 | when it was merged, as at extraction (full variant) |
| `external_issue` | `number` | integer | 1,862 | 1,028 | its number there |
| `external_issue` | `opened_at` | timestamp | 1,862 | 1,862 | when it was opened |
| `external_issue` | `repository` | varchar | 1,862 | 126 | `owner/name` of the other repository |
| `external_issue` | `state` | varchar | 1,862 | 2 | `open` or `closed` at extraction (full variant) |
| `external_issue` | `title` | varchar | 1,862 | 1,805 | its title at extraction (full variant) |
| `external_issue` | `url` | varchar | 1,862 | 1,862 | web address |
| `issue` | `number` | integer | 6,336 | 6,336 | number in the repository (`#number` on GitHub) |
| `issue` | `timeline_url` | varchar | 6,336 | 6,336 | API address of the item's timeline |
| `issue` | `title` | varchar | 7,670 | 7,439 | title, dated: the title at opening, then one change row per rename |
| `team` | `id` | integer | 3 | 3 | GitHub team id |
| `team` | `name` | varchar | 3 | 3 | team name |
| `team` | `privacy` | varchar | 3 | 1 | team visibility |
| `team` | `slug` | varchar | 3 | 3 | team slug (`@<organisation>/<slug>`) |
| `team` | `url` | varchar | 3 | 3 | API address of the team |
| `user` | `id` | integer | 924 | 924 | GitHub account id (stable when the login changes) |
| `user` | `login` | varchar | 924 | 923 | login at extraction time |
| `user` | `type` | varchar | 924 | 3 | `User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`) |
| `user` | `url` | varchar | 924 | 924 | web address of the account |
| `commit` | `committer_date` | timestamp | leak-safe only | | leak-safe variant: the commit's git committer date (the earliest over its pull requests), which the full variant gives its `committed` event |

## 6. Event types

Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). The column *Links* lists every link of the type with its count, and *Attributes* the attributes with values.

### Opening and closing

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `created` | the item was opened (made from the item itself, since the timeline has no such event) | 6,336 | 2015-09-18 | 2026-12-03 | `created`→`issue` 6,336, `created`→`user` 6,336 | `author_association`, `author_history` |
| `closed` | closed, for a merged pull request in the same second as `merged` | 6,069 | 2015-10-06 | 2026-12-03 | `timeline_event`→`issue` 6,069, `actor`→`user` 6,067 | `commit_id`, `state_reason` |
| `merged` | pull request merged | 2,333 | 2017-09-04 | 2026-12-03 | `timeline_event`→`issue` 2,333, `actor`→`user` 2,333 | `commit_id` |
| `ready_for_review` | draft pull request marked ready for review | 476 | 2019-04-26 | 2026-12-01 | `timeline_event`→`issue` 476, `actor`→`user` 476 | none |
| `reopened` | reopened | 209 | 2015-11-22 | 2026-10-26 | `timeline_event`→`issue` 209, `actor`→`user` 209 | `state_reason` |
| `convert_to_draft` | pull request turned back into a draft | 153 | 2020-06-05 | 2026-12-01 | `timeline_event`→`issue` 153, `actor`→`user` 153 | none |
| `transferred` | issue moved here from another repository | 10 | 2022-12-01 | 2026-03-10 | `timeline_event`→`issue` 10, `actor`→`user` 10 | none |
| `locked` | conversation locked | 9 | 2018-08-10 | 2024-02-05 | `timeline_event`→`issue` 9, `actor`→`user` 9 | none |
| `pinned` | issue pinned | 4 | 2019-06-11 | 2023-09-05 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `unpinned` | issue unpinned | 3 | 2019-06-11 | 2019-08-27 | `timeline_event`→`issue` 3, `actor`→`user` 3 | none |
| `unlocked` | conversation unlocked | 1 | 2018-08-14 | 2018-08-14 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Conversation

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `commented` | a comment was posted | 15,945 | 2015-10-06 | 2026-12-03 | `actor`→`user` 15,945, `timeline_event`→`issue` 15,945 | `author_association`, `author_history` |
| `subscribed` | an account subscribed to notifications (the `actor` is that account) | 4,525 | 2015-11-17 | 2026-12-03 | `timeline_event`→`issue` 4,525, `actor`→`user` 4,513 | none |
| `mentioned` | an account was @mentioned (the `actor` is the account mentioned) | 4,303 | 2015-11-17 | 2026-12-03 | `timeline_event`→`issue` 4,303, `actor`→`user` 4,291 | none |
| `renamed` | the title changed | 1,334 | 2015-10-06 | 2026-12-03 | `timeline_event`→`issue` 1,334, `actor`→`user` 1,334 | `title_from`, `title_to` |
| `unsubscribed` | an account unsubscribed | 33 | 2018-12-04 | 2026-11-05 | `actor`→`user` 33, `timeline_event`→`issue` 33 | none |
| `comment_deleted` | a comment was deleted | 17 | 2017-12-11 | 2025-10-27 | `timeline_event`→`issue` 17, `actor`→`user` 17 | none |

### Review

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `review_requested` | a review was asked of an account or a team | 5,622 | 2017-06-08 | 2026-12-03 | `timeline_event`→`issue` 5,622, `actor`→`user` 5,622, `requested_reviewer`→`user` 4,665, `requested_team`→`team` 957 | none |
| `reviewed` | a review was submitted (`review_state`) | 3,632 | 2018-08-29 | 2026-12-03 | `timeline_event`→`issue` 3,632, `actor`→`user` 3,632 | `author_association`, `author_history`, `commit_id`, `review_state` |
| `review_request_removed` | a review request was withdrawn | 927 | 2018-02-12 | 2026-08-26 | `actor`→`user` 927, `timeline_event`→`issue` 927, `requested_team`→`team` 787, `requested_reviewer`→`user` 140 | none |
| `review_dismissed` | a review was dismissed | 16 | 2018-11-01 | 2026-10-22 | `timeline_event`→`issue` 16, `actor`→`user` 16 | none |

### Triage, assignment and planning

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `labeled` | a label was added (`label`) | 20,404 | 2015-09-18 | 2026-12-03 | `timeline_event`→`issue` 20,404, `actor`→`user` 20,027 | `label` |
| `unlabeled` | a label was removed (`label`) | 12,040 | 2015-10-06 | 2026-12-03 | `timeline_event`→`issue` 12,040, `actor`→`user` 11,378 | `label` |
| `assigned` | an account was assigned | 4,633 | 2015-09-18 | 2026-12-03 | `timeline_event`→`issue` 4,633, `actor`→`user` 4,633, `assignee`→`user` 4,633 | none |
| `milestoned` | added to a milestone (`milestone`) | 4,101 | 2016-02-01 | 2026-12-03 | `timeline_event`→`issue` 4,101, `actor`→`user` 4,100 | `milestone` |
| `unassigned` | an account was unassigned | 1,021 | 2015-10-06 | 2026-11-20 | `timeline_event`→`issue` 1,021, `actor`→`user` 1,021, `assignee`→`user` 1,021 | none |
| `demilestoned` | removed from a milestone (`milestone`) | 965 | 2016-02-01 | 2026-10-06 | `timeline_event`→`issue` 965, `actor`→`user` 964 | `milestone` |
| `parent_issue_added` | made a sub-issue of another issue | 42 | 2025-02-10 | 2026-09-10 | `timeline_event`→`issue` 42, `actor`→`user` 42 | none |
| `issue_type_added` | issue type set | 38 | 2025-02-25 | 2026-11-16 | `timeline_event`→`issue` 38, `actor`→`user` 38 | none |
| `marked_as_duplicate` | marked as a duplicate | 36 | 2019-03-19 | 2026-08-17 | `timeline_event`→`issue` 36, `actor`→`user` 36 | none |
| `sub_issue_added` | a sub-issue was added | 30 | 2025-06-04 | 2026-06-08 | `timeline_event`→`issue` 30, `actor`→`user` 30 | none |
| `connected` | linked to an issue or pull request in the Development sidebar | 25 | 2022-07-10 | 2026-10-15 | `timeline_event`→`issue` 25, `actor`→`user` 25 | none |
| `parent_issue_removed` | parent issue removed | 8 | 2025-10-29 | 2026-09-10 | `timeline_event`→`issue` 8, `actor`→`user` 8 | none |
| `issue_type_changed` | issue type changed | 4 | 2025-09-03 | 2025-09-05 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `issue_type_removed` | issue type removed | 4 | 2025-09-03 | 2026-02-14 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `sub_issue_removed` | a sub-issue was removed | 4 | 2025-10-29 | 2026-03-27 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `blocked_by_added` | marked as blocked by another issue | 4 | 2026-07-03 | 2026-11-16 | `actor`→`user` 4, `timeline_event`→`issue` 4 | none |
| `unmarked_as_duplicate` | duplicate mark removed | 2 | 2022-06-24 | 2026-04-23 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |
| `blocking_added` | marked as blocking another issue | 2 | 2026-04-02 | 2026-04-15 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |
| `issue_field_added` | a value set in a custom issue field | 1 | 2026-08-25 | 2026-08-25 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `blocking_removed` | no longer marked as blocking another issue | 1 | 2026-04-30 | 2026-04-30 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `added_to_project_v2` | added to a GitHub project | 1 | 2025-02-25 | 2025-02-25 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `removed_from_project_v2` | removed from a GitHub project | 1 | 2025-03-03 | 2025-03-03 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `disconnected` | that link removed | 1 | 2026-10-16 | 2026-10-16 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Code

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `committed` | full variant: a commit of the pull request's final commit list (timed by the commit's metadata, which can predate the push) | 5,994 | 2016-03-29 | 2026-12-03 | `timeline_event`→`issue` 5,994, `timeline_event`→`commit` 5,994, `committer`→`user` 5,994 | none |
| `head_ref_force_pushed` | the pull request's branch was force-pushed | 4,163 | 2018-04-05 | 2026-12-03 | `timeline_event`→`issue` 4,163, `actor`→`user` 4,163 | `after_sha`, `before_sha`, `commit_id` |
| `pushed` | the pull request's branch was updated while the pull request was open, at GitHub's time, from the repository activity list (branches of the repository itself, from the date the list starts). A force-push that the timeline already has stays `head_ref_force_pushed` | 2,958 | 2023-03-07 | 2026-12-03 | `timeline_event`→`issue` 2,958, `actor`→`user` 2,958, `head`→`commit` 1,235 | `after_sha`, `before_sha`, `branch`, `push_type` |
| `head_ref_deleted` | the pull request's branch was deleted | 2,579 | 2016-06-14 | 2026-12-03 | `timeline_event`→`issue` 2,579, `actor`→`user` 2,579 | none |
| `base_ref_changed` | the target branch was changed | 282 | 2018-10-12 | 2026-12-01 | `timeline_event`→`issue` 282, `actor`→`user` 282 | none |
| `base_ref_force_pushed` | the target branch was force-pushed | 154 | 2018-01-31 | 2026-12-03 | `actor`→`user` 154, `timeline_event`→`issue` 154 | `commit_id` |
| `automatic_base_change_succeeded` | GitHub retargeted the pull request after its base branch was merged | 23 | 2021-11-22 | 2026-11-20 | `timeline_event`→`issue` 23, `actor`→`user` 23 | none |
| `auto_rebase_enabled` | auto-rebase turned on | 15 | 2026-10-15 | 2026-12-03 | `timeline_event`→`issue` 15, `actor`→`user` 15 | none |
| `head_ref_restored` | the branch was restored | 7 | 2019-12-16 | 2025-12-03 | `timeline_event`→`issue` 7, `actor`→`user` 7 | none |
| `added_to_stack` | added to a stack of dependent pull requests | 7 | 2026-10-13 | 2026-12-01 | `timeline_event`→`issue` 7, `actor`→`user` 7 | none |
| `auto_merge_disabled` | auto-merge turned off | 4 | 2026-10-15 | 2026-11-09 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `auto_squash_enabled` | auto-merge with squash turned on | 2 | 2026-10-15 | 2026-11-08 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |

### Links between items

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `referenced` | a commit that mentions the item was pushed (`commit_id`) | 11,008 | 2015-10-16 | 2026-12-03 | `timeline_event`→`issue` 11,008, `actor`→`user` 11,007, `commit`→`commit` 1,500 | `commit_id` |
| `cross-referenced` | another issue or pull request mentioned the item (`source` link) | 7,124 | 2015-10-06 | 2026-12-03 | `timeline_event`→`issue` 7,124, `actor`→`user` 7,123, `source`→`issue` 5,039, `source`→`external_issue` 2,085 | none |

### Coding agent

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `copilot_work_started` | GitHub's Copilot coding agent started work on the pull request | 566 | 2025-06-26 | 2026-12-03 | `actor`→`user` 566, `timeline_event`→`issue` 566 | none |
| `copilot_work_finished` | the agent finished | 110 | 2025-06-26 | 2026-10-15 | `actor`→`user` 110, `timeline_event`→`issue` 110 | none |
| `copilot_work_finished_failure` | the agent stopped with a failure | 2 | 2026-05-18 | 2026-06-09 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |

`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. GitHub's payload names no account for 662 `unlabeled`, 377 `labeled`, 12 `mentioned`, 12 `subscribed`, 2 `closed`, 1 `referenced`, 1 `cross-referenced`, 1 `milestoned`, 1 `demilestoned` events, which therefore have no `actor` link.

## 7. Event-to-object qualifiers (OCEL `event_object`)

An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). `tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the events in that period and no others.

| Qualifier | Meaning | Object types | Event types | Links |
|---|---|---|---:|---:|
| `timeline_event` | the item whose timeline holds the event (an `issue` object), and on `committed` events also the commit | `commit`, `issue` | 60 | 129,981 |
| `actor` | the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed) | `user` | 59 | 116,924 |
| `created` | on `created` events: the item itself and its author | `issue`, `user` | 1 | 12,672 |
| `source` | on `cross-referenced` events: the item that mentioned this one, inside the log (`issue`) or outside it (`external_issue`) | `external_issue`, `issue` | 1 | 7,124 |
| `committer` | on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, not a GitHub account) | `user` | 1 | 5,994 |
| `assignee` | on `assigned` and `unassigned` events: the account assigned or unassigned | `user` | 2 | 5,654 |
| `requested_reviewer` | on `review_requested` and `review_request_removed` events: the account asked to review | `user` | 2 | 4,805 |
| `requested_team` | on `review_requested` and `review_request_removed` events: the team asked to review | `team` | 2 | 1,744 |
| `commit` | full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit | `commit` | 1 | 1,500 |
| `head` | full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit | `commit` | 1 | 1,235 |
| `contains` | leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event merges | `commit` | | leak-safe only |

## 8. Object-to-object relations

The relations exist in two forms:

- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps only relations that hold from the moment their source exists (`created`, `committed_by`).
- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.

| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |
|---|---|---|---|---|---:|---:|---:|---|---|
| `created` | `issue` → `user` | author of the item | the item's `created` event | never | 8,198 | 6,336 | 0 | 2015-09-18 | 2026-12-03 |
| `referenced_by` | `issue` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 5,039 | 5,039 | 0 | 2015-10-06 | 2026-12-03 |
| `requested_reviewer` | `issue` → `user` | account asked to review the pull request | `review_requested` | `review_request_removed`, while a request answered by a review ends without a row (GitHub logs no event for it), so pair the request with the reviewer's `reviewed` event | 4,233 | 4,665 | 140 | 2017-06-08 | 2026-12-03 |
| `assignee` | `issue` → `user` | account assigned to the item | `assigned` | `unassigned` | 4,386 | 4,633 | 1,021 | 2015-09-18 | 2026-12-03 |
| `referenced_by` | `issue` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 2,085 | 2,085 | 0 | 2015-10-28 | 2026-12-03 |
| `created` | `external_issue` → `user` | author of the item | the item's `created` event | never | 8,198 | 1,862 | 0 | 2015-09-01 | 2026-12-03 |
| `requested_team` | `issue` → `team` | team asked to review the pull request | `review_requested` | `review_request_removed` | 941 | 957 | 787 | 2020-04-28 | 2026-12-03 |
| `committed_by` | `commit` → `user` | leak-safe variant: the git identity that committed the commit (the source is the commit) | the earliest merge among the pull requests that list the commit (in the training and test logs, the earliest in that log) | never | leak-safe only | | | | |

In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no commits there). The issue a pull request resolves appears as a `cross-referenced` event of the issue, from the pull request (`source`).

## 9. Event attributes

Extended attributes (all but `author_association` and `author_history`) are read from the timeline event itself and describe the event when it happened.

| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |
|---|---|---|---:|---:|---|
| `after_sha` | on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after | `pushed`, `head_ref_force_pushed` | 5,269 | 5,218 |  |
| `author_association` | the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) at extraction time, not at the event | `commented`, `created`, `reviewed` | 25,913 | 4 | CONTRIBUTOR (9,331), MEMBER (7,935), COLLABORATOR (5,141), NONE (3,506) |
| `author_history` | the author's standing as of the event, from earlier events of the log only (added by the release, described below) | `commented`, `created`, `reviewed` | 25,913 | 4 | maintainer (21,139), returning (2,058), first-time (1,667), contributor (1,049) |
| `before_sha` | on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch head before | `pushed`, `head_ref_force_pushed` | 5,269 | 3,743 |  |
| `branch` | on `pushed`: the branch updated (`refs/heads/...`) | `pushed` | 2,958 | 1,060 | refs/heads/renovate/camunda-infra-global-github-actions-digest (197), refs/heads/renovate/npm-nodemailer-vulnerability (115), refs/heads/renovate/peter-evans-create-or-update-comment-digest (85), refs/heads/barmac-patch-2 (37), refs/heads/copilot/register-custom-callback-protocol (36) |
| `commit_id` | SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the merge commit | `referenced`, `head_ref_force_pushed`, `reviewed`, `merged`, `closed`, `base_ref_force_pushed` | 21,743 | 15,621 |  |
| `label` | name of the label added or removed | `labeled`, `unlabeled` | 32,444 | 115 | needs review (9,556), in progress (5,625), ready (4,141), backlog (2,967), bug (1,611) |
| `milestone` | title of the milestone | `milestoned`, `demilestoned` | 5,066 | 161 | Backlog (407), M100 (152), M99 (100), M26 (96), M87 (90) |
| `push_type` | on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push) or `pr_merge` (another pull request merged into this branch) | `pushed` | 2,958 | 4 | branch_creation (1,490), push (1,050), force_push (404), pr_merge (14) |
| `review_state` | the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later dismissal is its own `review_dismissed` event) | `reviewed` | 3,632 | 3 | approved (1,767), commented (1,645), changes_requested (220) |
| `state_reason` | why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ... | `closed`, `reopened` | 272 | 3 | not_planned (166), reopened (83), duplicate (23) |
| `title_from` | on `renamed`: the title before | `renamed` | 1,334 | 1,299 |  |
| `title_to` | on `renamed`: the title after | `renamed` | 1,334 | 1,307 |  |

PyStack't also declares `author_association` for 58 event types where GitHub gives no value, and their OCEL tables have no such column.

**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the author's standing in the repository as of the event, from earlier events of the log only: `maintainer` (acted on someone else's item with triage or write access before), `contributor` (authored a pull request merged before), `returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it cannot reveal an outcome. Values on `created`, `commented` and `reviewed`: maintainer 21,139, returning 2,058, first-time 1,667, contributor 1,049.

## 10. Companion CSV files

`<variant>/tables/work-items.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the `issue` object |
| `issue_number` | number in the repository |
| `kind_at_opening` | `issue` or `pr`, known when the item is opened |

`<variant>/tables/bots.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the `user` object |
| `login` | login |
| `github_type` | GitHub account type |
| `automated` | `yes` (type Bot or a listed automation account), `likely` (login pattern) or `suspected` |
| `reason` | why it is listed |

`<variant>/tables/event-objects-dated.csv`

| Column | Meaning |
|---|---|
| `ocel_event_id` | OCEL id of the event |
| `ocel_activity` | its event type |
| `ocel_time` | its time, which is the time of the link (UTC, `YYYY-MM-DD HH:MM:SS`) |
| `ocel_object_id` | OCEL id of the object |
| `ocel_object_type` | its object type |
| `ocel_qualifier` | the link's qualifier, as in OCEL `event_object` |

`<variant>/tables/object-relations-dated.csv`

| Column | Meaning |
|---|---|
| `ocel_source_id` | OCEL id of the source object (an `issue`, or a `commit` for `committed_by`) |
| `ocel_target_id` | OCEL id of the target object (`user`, `team`, `issue` or `external_issue`) |
| `ocel_qualifier` | relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out) |
| `ocel_time` | when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`) |
| `change` | `added` or `removed` |

`tables/leaking-fields.csv`

| Column | Meaning |
|---|---|
| `where` | table, event type or object type |
| `field` | the field |
| `shown_before_it_was_known` | what the full variant shows before it was known |
| `leak_safe_variant` | what the leak-safe variant does with it |

## 11. Training and test logs (`leak-safe/split/`)

Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the 2,782 pull requests as cases, each from its opening to its last closing (29 still open at the end of data):

1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training set. It drops the 96 pull requests (3.5%) open longer than 34.1 days.
2. Cases that start in the last 34.1 days before the end of data (2026-12-03), from 2026-10-30, are dropped (44): which of them will be complete is not certain.
3. The separation time, 2025-09-26 09:27 UTC, is the start of the last 20% of the remaining cases.
4. Training: the 2,110 pull requests completed before the separation. Test: the 532 still running at the separation or started after it (3 started before it, with their earlier events in the test log).

The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes that end between the separation and the start of the end window (2025-09-26 09:27 to 2026-10-30 15:26 UTC) are evaluated.

Each log keeps only its own period and its own cases:

- **Events.** The training log holds the events before the separation (36,026), the test log those up to the end of data (12,564). Both hold only events linked to one of their cases.
- **Event-to-object links** go with their events (83,447 and 28,414).
- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), kept when their source is one of the log's cases or one of their commits (5,421 and 1,475). An item that only mentions a case is in the log as the `source` of a `cross-referenced` event, without its relations. The dated history of every relation of its cases up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` (12,565 and 3,453 rows).
- **Objects** are those the kept links reach (6,927 and 1,917), with their attribute values up to the log's end.
- **Commits** are timed at the earliest merge in the log that lists them. In the leak-safe log that merge can be of an item the split leaves out (a dropped case, or a training case for the test log), which the log does not show. Such a commit is timed at its first link in the log instead: 0 in the training log and 0 in the test log.
- **Checks.** split.json holds the checks of both cuts. The leak audit and PM4Py's OCEL 2.0 checks of both logs passed with those of the two variants.
- **In both logs.** An event that links a training case and a test case is in both logs, with the objects it reaches (none in this split). Objects in both: 29 `user`, 3 `team`, 12 `issue`.
- **Which cases each set holds.** A case of either log closed within 34.1 days, so pull requests that stay open longer, often abandoned, are in neither log: results on the split describe pull requests that close within that time.

**A hidden test set.** Only `train.*` holds nothing after the separation. Everything else shows the test period or its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their `tables/`. A challenge that withholds the test set gives participants `train.*` (with `train.cases.csv`) only. Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it. A per-case prefix that only deletes events would leave commit objects and `committed_by` rows that start at the merge.

| File | Holds |
|---|---|
| `train.ocel.sqlite, test.ocel.sqlite` | the training and test logs in OCEL 2.0, with the schema of the leak-safe log less the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end) |
| `train.object-relations-dated.csv, test.object-relations-dated.csv` | the dated history, up to each log's end, of every relation whose source is one of its cases or their commits: requests, assignments, cross-references, authors and commit authors |
| `train.event-objects-dated.csv, test.event-objects-dated.csv` | each log's event-to-object links with their events' times |
| `train.window.json, test.window.json` | the period of each log, its row counts and its checks (the counts of the whole log are in split.json only) |
| `cases.csv` | every candidate case and the set it went to, or why it was left out (it shows the test cases' outcomes) |
| `train.cases.csv` | the training cases only: the rows of cases.csv that hold nothing after the separation time |
| `split.json` | the parameters of the split (with the training set size for each number of longest cases dropped), counts and the checks of both cuts |

`cases.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the case (an `issue` object that is a pull request) |
| `issue_number` | its number |
| `opened` | opening time (UTC) |
| `closed` | last closing time (UTC), empty if open at the end of the data |
| `duration_days` | closed − opened, in days (to the end of the log if open) |
| `set` | `train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or `dropped: open at the end of data` |

## 12. Native DuckDB tables (Stack't format)

`modeler.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives it again with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys).

| Table | Holds |
|---|---|
| `events` | one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description` |
| `event_types` | event type names |
| `event_attributes` | attribute names per event type (`event_type_id`, `description`, `datatype`) |
| `event_attribute_values` | attribute values of events |
| `objects` | one row per object: `id`, `object_type_id`, `description` (a readable key, see Identifiers) |
| `object_types` | object type names |
| `object_attributes` | attribute names per object type |
| `object_attribute_values` | attribute values of objects, with a `timestamp` (the object's `ocel_time`) |
| `event_to_object` | event-to-object links with `qualifier_id` |
| `object_to_object` | dated object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed |
| `relation_qualifiers` | qualifier names for both link tables |
| `event_to_object_attribute_value` | links from events to attribute values (PyStack't writes none) |

## 13. Fields to treat with care

The full variant keeps fields that show something before it was known. `tables/leaking-fields.csv` lists them, and the
leak-safe variant removes them. In the full variant:

- `author_association` (on `created`, `commented`, `reviewed`) is GitHub's value at extraction time, not at the event: a
  newcomer whose pull request was merged shows `CONTRIBUTOR` on it. Use `author_history`, computed as of the event, which
  both variants hold.
- `committed` events are timed by commit metadata. A commit can be dated before the push that brought it, and later
  rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start. `pushed` events
  give GitHub's time of every update of the branch.
- The OCEL `object_object` table lists every request, assignment and cross-reference ever made, without time, because
  OCEL 2.0 has no dated object-to-object relations. The dated history, removals included, is in the DuckDB file, in
  `tables/object-relations-dated.csv` of both variants, and in the events `review_requested`, `review_request_removed`,
  `assigned`, `unassigned` and `cross-referenced` with their links (the README shows the query).
- `head` links (on `pushed`) and `commit` links (on `referenced`) to commit objects exist only when the commit survived
  into a final commit list.
- Ids (`ocel_id`) and the stored order of rows follow the extraction, item by item and newest item first, so the ids of
  an item form one block whose size reflects its whole history. Do not use them as features. The leak-safe variant
  numbers them in time order.
- The `title`, `state`, `closed_at` and `merged_at` of `external_issue` objects are values at extraction.

In both variants:

- Items still open at extraction are in the log, and their traces are still running (right-censored).
- User attribute values are current values, timed at the account creation date.
- An object is known from the time of its initial row, while the OCEL `object` table lists every object without time.
  In the leak-safe variant a commit object starts at the merge that lists it. Do not match a SHA in an event attribute
  (`commit_id`, and `before_sha` and `after_sha` on `pushed`) against commit objects that start later: whether the SHA
  is among them tells whether that commit survived into a final commit list.
- Events in the same second have no reliable order, for example `merged` and `closed`.
- Event attributes other than `author_association` and `author_history` come from the timeline event itself and describe
  the event when it happened.
- `pushed` events cover the branches of the repository itself (not forks), from the date the repository activity list
  starts, which is the time of the first `pushed` event. Updates before the opening of a pull request are branch work
  that is known once the pull request exists.

