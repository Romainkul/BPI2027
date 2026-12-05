# modeler: data dictionary

What every file, table, column, type, qualifier and relation of this package means. Counts, value lists and table layouts were read from the files of this package when it was built: the full variant, unless a passage names the leak-safe one.

Contents: 1 Files · 2 The two variants · 3 Identifiers · 4 OCEL 2.0 tables · 5 Object types · 6 Event types · 7 Event-to-object qualifiers (OCEL `event_object`) · 8 Object-to-object relations · 9 Event attributes · 10 Companion CSV files · 11 Training and test logs (`leak-safe/split/`) · 12 Native DuckDB tables (Stack't format) · 13 Fields to treat with care

## 1. Files

| File | Role |
|---|---|
| `full/modeler.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |
| `full/modeler.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |
| `leak-safe/modeler.duckdb`, `leak-safe/modeler.ocel.sqlite` | the same log with the fields that show something before it was known removed or replaced (apart from those `tables/leaking-fields.csv` marks kept), with ids in time order |
| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |
| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |
| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |

## 2. The two variants

The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer events, objects (no commits of pull requests never merged, no account `ghost` and nothing it created), links and relations, other times for objects, and other ids (below). To relate the two, use the objects' own keys (`number`, `sha`, `id`, `url`).

- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for discovery, descriptive analysis and further exports.
- **`leak-safe/`** removes or replaces these fields, so that a model or a time-based analysis cannot use the future through them. It keeps two kinds of values, the account and team values and the events without an actor, which `tables/leaking-fields.csv` marks `kept` with the reason. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.

| | `full/` | `leak-safe/` |
|---|---|---|
| Events | 130,384 of 61 types | 121,773 of 60 types |
| Objects | 15,045 | 13,599 |
| Event-to-object links | 287,769 | 265,900 |
| Object-to-object relations in the OCEL file (undated) | 24,904: `assignee`, `created`, `referenced_by`, `requested_reviewer`, `requested_team` | 12,628: `committed_by`, `created` |
| Dated object-to-object rows in the DuckDB file | 27,547 | 12,628 |

What the leak-safe variant changes:

| Field | Change |
|---|---|
| `author_association` | 25,926 values removed, while `author_history` stays, computed from the earlier events that the leak-safe variant keeps |
| Commits | 5,995 `committed` events removed. In their place, 4,444 `contains` links on the `merged` events, 4,438 `committed_by` relations and 4,438 commit objects that start at the earliest merge that lists them, with `committer_date`. 1,372 commits of the 448 pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at the last closing would tell which closings are final |
| Relations that change over time | removed from the object-to-object tables (dated rows of the DuckDB file): `assignee` 5,655, `referenced_by` 7,134, `requested_reviewer` 4,807, `requested_team` 1,745. Their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv` |
| Links that exist only if a commit survived | `commit` 1,497, `head` 391 removed |
| SHAs in event attributes | 28,294 values (`commit_id`, `before_sha`, `after_sha`) of 16,666 SHAs replaced by pseudonyms (`sha-1`, `sha-2`, ..., in the order in which they first appear), which keep equal SHAs equal but match no commit object |
| Values at extraction | `external_issue.title` 1,866, `external_issue.state` 1,866, `external_issue.closed_at` 1,758, `external_issue.merged_at` 1,224, `closed.inferred_from` 2 removed |
| Events before the opening of an item they link | `pushed` 1,987, `labeled` 11, `created` 10, `commented` 9, `subscribed` 8, `cross-referenced` 4, `mentioned` 4, `assigned` 2, `closed` 1, `issue_type_added` 1, `pinned` 1, `renamed` 1, `unlabeled` 1 removed: branch updates made before their pull request was opened, the events of a draft issue before the issue made from it was opened, and the events of a transferred item and its cross-references before the transfer |
| Deleted accounts (`ghost`) | 576 events removed (`assigned` 338, `commented` 58, `labeled` 47, `referenced` 28, `unlabeled` 27, `cross-referenced` 17, `subscribed` 12, `unassigned` 12, `closed` 11, `created` 10, `mentioned` 6, `milestoned` 4, `renamed` 3, `demilestoned` 2, `reopened` 1): those that link the account `ghost` or an object it created, and the other events of the assignments and review requests these start or end. Objects removed: `issue` 10, `external_issue` 2, `user` 1 |
| Objects that nothing links any more | `commit` 1,372, `user` 57, `external_issue` 4 removed, with 4 relations: the commits above that no merge lists, and the accounts, git identities and items outside the log that only removed events, commits or items linked |
| Object times | every object starts at its first link, with the value that each attribute has then: `commit` 4,438, `external_issue` 1,317, `user` 920, `issue` 10, `team` 3 moved there (1 earlier attribute value left out), and 1,327 relations moved to the later of their objects' first links. Every account has `created_at`, its creation date (919, empty for 49: git identities and accounts whose date GitHub does not give) |
| Ids | all 569,793 rows numbered anew in time order (events by time, ties by a hash of their item's key, objects by the time of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole history. |
| Export | in both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next to it, with the PyStack't revision named in the README, and its rows then stored in id order (a new export holds the same rows, not necessarily in that order) |

## 3. Identifiers

- In each variant, the OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files of a variant (`<variant>/tables/`) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`), and those of `leak-safe/split/` the ids of their log, except `cases.csv`, which uses the leak-safe log's.
- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of their initial row). The training and test logs number their objects anew from 1 and then their events, each in time order. In every file, every table is stored in id order.
- The DuckDB `objects.description` is a readable key: `#<number>` (issue or pull request), `sha:<SHA>` (commit), `user:<GitHub id>` or `committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.
- Issues and pull requests share one number sequence in the repository, and `number` of an `issue` or `pull_request` is that number.
- All times are UTC with second precision.

## 4. OCEL 2.0 tables

`modeler.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys. The full variant has 73 tables:

| Table | Columns | Rows | Holds |
|---|---|---:|---|
| `event` | `ocel_id`, `ocel_type` | 130,384 | every event and its type |
| `object` | `ocel_id`, `ocel_type` | 15,045 | every object and its type |
| `event_object` | `ocel_event_id`, `ocel_object_id`, `ocel_qualifier` | 287,769 | event-to-object links (E2O) with qualifier |
| `object_object` | `ocel_source_id`, `ocel_target_id`, `ocel_qualifier` | 24,904 | object-to-object relations (O2O) with qualifier, **without time** |
| `event_map_type` | `ocel_type`, `ocel_type_map` | 61 | event type → table-name suffix |
| `object_map_type` | `ocel_type`, `ocel_type_map` | 6 | object type → table-name suffix |
| `event_<type>` (61 tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |
| `object_<type>` (6 tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: issue 588, pull_request 745) |

`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced (`cross-referenced` → `event_cross_referenced`). Times are stored as text `YYYY-MM-DD HH:MM:SS`.

## 5. Object types

| Type | Objects | What one object is | `ocel_time` of its row |
|---|---:|---|---|
| `commit` (`object_commit`) | 5,810 | A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe variant keeps the commits of merged pull requests only. | in the full variant the committer date from the commit's metadata, which can predate the push, and in the leak-safe variant the earliest merge that brought it in |
| `issue` (`object_issue`) | 3,554 | An issue of the repository, in any state. Issues and pull requests share one sequence of numbers. | opening time (equals the time of its `created` event), and in the leak-safe variant, for an issue transferred from another repository, the transfer |
| `pull_request` (`object_pull_request`) | 2,784 | A pull request of the repository, in any state. GitHub's REST API gives a pull request as an issue with a `pull_request` field, so the two share one sequence of numbers. | opening time (equals the time of its `created` event), and in the training and test logs, for a pull request outside the cases, its first link there |
| `external_issue` (`object_external_issue`) | 1,868 | An issue or pull request outside the log (in another repository, or one of this repository that is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing side is in the log, not its own timeline. | in the full variant its opening time (`opened_at`), and in the leak-safe variant its first link |
| `user` (`object_user`) | 1,026 | Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git identity that committed a commit (key `committer:<name>`, see below). | in the full variant the account creation date for a GitHub account, with current attribute values, and 1970-01-01 for a git identity, and in the leak-safe variant its first link (the creation date is the attribute `created_at`) |
| `team` (`object_team`) | 3 | A GitHub team of the repository's organisation that was asked to review. | in the full variant not known (1970-01-01), and in the leak-safe variant its first link |

- 101 `user` objects (94 distinct names) are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). In the full variant they have no attributes, so their OCEL row has time 1970-01-01 and empty values. In the leak-safe variant their row is timed at the first merge of one of their commits, with an empty `created_at`. The same person usually also has a `user:<id>` object, and the two are not linked. `committer:GitHub` (1,060 commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or merges with the button 'Update branch').
- 2 GitHub accounts with different ids share the login `Copilot`: use `id` to tell accounts apart.
- 103 commits belong to more than one pull request (one object with several `committed` events, and in the leak-safe variant, one `contains` link per merged pull request).

Object attributes:

| Type | Attribute | Type of value | Values | Distinct | Meaning |
|---|---|---|---:|---:|---|
| `commit` | `commit_message` | varchar | 5,810 | 5,219 | full commit message |
| `commit` | `sha` | varchar | 5,810 | 5,810 | commit SHA |
| `commit` | `url` | varchar | 5,810 | 5,810 | web address of the commit |
| `external_issue` | `closed_at` | timestamp | 1,760 | 1,741 | when it was closed, as at extraction (full variant) |
| `external_issue` | `kind` | varchar | 1,868 | 2 | `issue` or `pull_request` |
| `external_issue` | `merged_at` | timestamp | 1,224 | 1,224 | when it was merged, as at extraction (full variant) |
| `external_issue` | `number` | integer | 1,868 | 1,028 | its number there |
| `external_issue` | `opened_at` | timestamp | 1,868 | 1,868 | when it was opened |
| `external_issue` | `repository` | varchar | 1,868 | 126 | `owner/name` of the other repository |
| `external_issue` | `state` | varchar | 1,868 | 2 | `open` or `closed` at extraction (full variant) |
| `external_issue` | `title` | varchar | 1,868 | 1,811 | its title at extraction (full variant) |
| `external_issue` | `url` | varchar | 1,868 | 1,868 | web address |
| `issue` | `number` | integer | 3,554 | 3,554 | number in the repository (`#number` on GitHub) |
| `issue` | `timeline_url` | varchar | 3,554 | 3,554 | API address of the item's timeline |
| `issue` | `title` | varchar | 4,143 | 4,117 | title, dated: the title at opening, then one change row per rename |
| `pull_request` | `number` | integer | 2,784 | 2,784 | number in the repository (`#number` on GitHub) |
| `pull_request` | `timeline_url` | varchar | 2,784 | 2,784 | API address of the item's timeline |
| `pull_request` | `title` | varchar | 3,529 | 3,351 | title, dated: the title at opening, then one change row per rename |
| `team` | `id` | integer | 3 | 3 | GitHub team id |
| `team` | `name` | varchar | 3 | 3 | team name |
| `team` | `privacy` | varchar | 3 | 1 | team visibility |
| `team` | `slug` | varchar | 3 | 3 | team slug (`@<organisation>/<slug>`) |
| `team` | `url` | varchar | 3 | 3 | web page of the team |
| `user` | `id` | integer | 925 | 925 | GitHub account id (stable when the login changes) |
| `user` | `login` | varchar | 925 | 924 | login at extraction time |
| `user` | `type` | varchar | 925 | 3 | `User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`) |
| `user` | `url` | varchar | 925 | 925 | web address of the account |
| `commit` | `committer_date` | timestamp | leak-safe only | | leak-safe variant: the commit's git committer date (the earliest over its pull requests), which the full variant gives its `committed` event |
| `user` | `created_at` | timestamp | leak-safe only | | leak-safe variant: the account's creation date, which the full variant gives as the time of the account's row (empty for git identities and for accounts whose date GitHub does not give) |

## 6. Event types

Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). The column *Links* lists every link of the type with its count, and *Attributes* the attributes with values.

### Opening and closing

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `created` | the item was opened (made from the item itself, since the timeline has no such event) | 6,338 | 2015-09-18 | 2026-12-04 | `created`→`user` 6,338, `created`→`issue` 3,554, `created`→`pull_request` 2,784 | `author_association`, `author_history` |
| `closed` | closed, for a merged pull request in the same second as `merged` | 6,074 | 2015-10-06 | 2026-12-04 | `actor`→`user` 6,070, `timeline_event`→`issue` 3,302, `timeline_event`→`pull_request` 2,772 | `commit_id`, `inferred_from`, `state_reason` |
| `merged` | pull request merged | 2,333 | 2017-09-04 | 2026-12-03 | `timeline_event`→`pull_request` 2,333, `actor`→`user` 2,333 | `commit_id` |
| `ready_for_review` | draft pull request marked ready for review | 476 | 2019-04-26 | 2026-12-01 | `actor`→`user` 476, `timeline_event`→`pull_request` 476 | none |
| `reopened` | reopened | 209 | 2015-11-22 | 2026-10-26 | `actor`→`user` 209, `timeline_event`→`issue` 192, `timeline_event`→`pull_request` 17 | `state_reason` |
| `convert_to_draft` | pull request turned back into a draft | 153 | 2020-06-05 | 2026-12-01 | `actor`→`user` 153, `timeline_event`→`pull_request` 153 | none |
| `transferred` | issue moved here from another repository | 10 | 2022-12-01 | 2026-03-10 | `timeline_event`→`issue` 10, `actor`→`user` 10 | none |
| `locked` | conversation locked | 9 | 2018-08-10 | 2024-02-05 | `actor`→`user` 9, `timeline_event`→`issue` 6, `timeline_event`→`pull_request` 3 | none |
| `pinned` | issue pinned | 4 | 2019-06-11 | 2023-09-05 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `unpinned` | issue unpinned | 3 | 2019-06-11 | 2019-08-27 | `timeline_event`→`issue` 3, `actor`→`user` 3 | none |
| `unlocked` | conversation unlocked | 1 | 2018-08-14 | 2018-08-14 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Conversation

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `commented` | a comment was posted | 15,953 | 2015-10-06 | 2026-12-04 | `actor`→`user` 15,953, `timeline_event`→`issue` 10,832, `timeline_event`→`pull_request` 5,121 | `author_association`, `author_history` |
| `subscribed` | an account subscribed to notifications (the `actor` is that account) | 4,526 | 2015-11-17 | 2026-12-04 | `actor`→`user` 4,514, `timeline_event`→`issue` 2,964, `timeline_event`→`pull_request` 1,562 | none |
| `mentioned` | an account was @mentioned (the `actor` is the account mentioned) | 4,304 | 2015-11-17 | 2026-12-04 | `actor`→`user` 4,292, `timeline_event`→`issue` 2,807, `timeline_event`→`pull_request` 1,497 | none |
| `renamed` | the title changed | 1,334 | 2015-10-06 | 2026-12-03 | `actor`→`user` 1,334, `timeline_event`→`pull_request` 745, `timeline_event`→`issue` 589 | `title_from`, `title_to` |
| `unsubscribed` | an account unsubscribed | 33 | 2018-12-04 | 2026-11-05 | `actor`→`user` 33, `timeline_event`→`issue` 21, `timeline_event`→`pull_request` 12 | none |
| `comment_deleted` | a comment was deleted | 17 | 2017-12-11 | 2025-10-27 | `actor`→`user` 17, `timeline_event`→`pull_request` 14, `timeline_event`→`issue` 3 | none |

### Review

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `review_requested` | a review was asked of an account or a team | 5,625 | 2017-06-08 | 2026-12-04 | `timeline_event`→`pull_request` 5,625, `actor`→`user` 5,625, `requested_reviewer`→`user` 4,667, `requested_team`→`team` 958 | none |
| `reviewed` | a review was submitted (`review_state`) | 3,635 | 2018-08-29 | 2026-12-04 | `actor`→`user` 3,635, `timeline_event`→`pull_request` 3,635 | `author_association`, `author_history`, `commit_id`, `review_id`, `review_state` |
| `review_request_removed` | a review request was withdrawn | 927 | 2018-02-12 | 2026-08-26 | `actor`→`user` 927, `timeline_event`→`pull_request` 927, `requested_team`→`team` 787, `requested_reviewer`→`user` 140 | none |
| `review_dismissed` | a review was dismissed | 16 | 2018-11-01 | 2026-10-22 | `timeline_event`→`pull_request` 16, `actor`→`user` 16 | `review_id` |

### Triage, assignment and planning

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `labeled` | a label was added (`label`) | 20,407 | 2015-09-18 | 2026-12-04 | `actor`→`user` 20,030, `timeline_event`→`issue` 15,839, `timeline_event`→`pull_request` 4,568 | `label` |
| `unlabeled` | a label was removed (`label`) | 12,044 | 2015-10-06 | 2026-12-04 | `actor`→`user` 11,382, `timeline_event`→`issue` 8,355, `timeline_event`→`pull_request` 3,689 | `label` |
| `assigned` | an account was assigned | 4,634 | 2015-09-18 | 2026-12-04 | `actor`→`user` 4,634, `assignee`→`user` 4,634, `timeline_event`→`issue` 3,026, `timeline_event`→`pull_request` 1,608 | none |
| `milestoned` | added to a milestone (`milestone`) | 4,103 | 2016-02-01 | 2026-12-04 | `actor`→`user` 4,102, `timeline_event`→`issue` 2,957, `timeline_event`→`pull_request` 1,146 | `milestone` |
| `unassigned` | an account was unassigned | 1,021 | 2015-10-06 | 2026-11-20 | `actor`→`user` 1,021, `assignee`→`user` 1,021, `timeline_event`→`issue` 982, `timeline_event`→`pull_request` 39 | none |
| `demilestoned` | removed from a milestone (`milestone`) | 966 | 2016-02-01 | 2026-12-04 | `actor`→`user` 965, `timeline_event`→`issue` 900, `timeline_event`→`pull_request` 66 | `milestone` |
| `parent_issue_added` | made a sub-issue of another issue | 42 | 2025-02-10 | 2026-09-10 | `timeline_event`→`issue` 42, `actor`→`user` 42 | none |
| `issue_type_added` | issue type set | 38 | 2025-02-25 | 2026-11-16 | `timeline_event`→`issue` 38, `actor`→`user` 38 | none |
| `marked_as_duplicate` | marked as a duplicate | 36 | 2019-03-19 | 2026-08-17 | `actor`→`user` 36, `timeline_event`→`issue` 35, `timeline_event`→`pull_request` 1 | none |
| `sub_issue_added` | a sub-issue was added | 30 | 2025-06-04 | 2026-06-08 | `timeline_event`→`issue` 30, `actor`→`user` 30 | none |
| `connected` | linked to an issue or pull request in the Development sidebar | 25 | 2022-07-10 | 2026-10-15 | `actor`→`user` 25, `timeline_event`→`issue` 16, `timeline_event`→`pull_request` 9 | none |
| `parent_issue_removed` | parent issue removed | 8 | 2025-10-29 | 2026-09-10 | `timeline_event`→`issue` 8, `actor`→`user` 8 | none |
| `issue_type_changed` | issue type changed | 4 | 2025-09-03 | 2025-09-05 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `issue_type_removed` | issue type removed | 4 | 2025-09-03 | 2026-02-14 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `sub_issue_removed` | a sub-issue was removed | 4 | 2025-10-29 | 2026-03-27 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `blocked_by_added` | marked as blocked by another issue | 4 | 2026-07-03 | 2026-11-16 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `unmarked_as_duplicate` | duplicate mark removed | 2 | 2022-06-24 | 2026-04-23 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |
| `blocking_added` | marked as blocking another issue | 2 | 2026-04-02 | 2026-04-15 | `timeline_event`→`issue` 2, `actor`→`user` 2 | none |
| `issue_field_added` | a value set in a custom issue field | 1 | 2026-08-25 | 2026-08-25 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `blocking_removed` | no longer marked as blocking another issue | 1 | 2026-04-30 | 2026-04-30 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `added_to_project_v2` | added to a GitHub project | 1 | 2025-02-25 | 2025-02-25 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `removed_from_project_v2` | removed from a GitHub project | 1 | 2025-03-03 | 2025-03-03 | `actor`→`user` 1, `timeline_event`→`issue` 1 | none |
| `disconnected` | that link removed | 1 | 2026-10-16 | 2026-10-16 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Code

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `committed` | full variant: a commit of the pull request's final commit list (timed by the commit's metadata, which can predate the push) | 5,995 | 2016-03-29 | 2026-12-04 | `timeline_event`→`pull_request` 5,995, `timeline_event`→`commit` 5,995, `committer`→`user` 5,995 | none |
| `head_ref_force_pushed` | the pull request's branch was force-pushed | 4,164 | 2018-04-05 | 2026-12-03 | `timeline_event`→`pull_request` 4,164, `actor`→`user` 4,164 | `after_sha`, `before_sha`, `commit_id` |
| `pushed` | the pull request's branch was updated, at GitHub's time, from the repository activity list (branches of the repository itself, from the date the list starts). Updates count from the branch's creation, so some come before the pull request was opened (the leak-safe variant leaves these out), and updates made after it closed are left out. A force-push that the timeline already has stays `head_ref_force_pushed` | 2,959 | 2023-03-07 | 2026-12-04 | `timeline_event`→`pull_request` 2,959, `actor`→`user` 2,959, `head`→`commit` 1,236 | `after_sha`, `before_sha`, `branch`, `push_type` |
| `head_ref_deleted` | the pull request's branch was deleted | 2,581 | 2016-06-14 | 2026-12-04 | `timeline_event`→`pull_request` 2,581, `actor`→`user` 2,581 | none |
| `base_ref_changed` | the target branch was changed | 282 | 2018-10-12 | 2026-12-01 | `timeline_event`→`pull_request` 282, `actor`→`user` 282 | none |
| `base_ref_force_pushed` | the target branch was force-pushed | 154 | 2018-01-31 | 2026-12-03 | `timeline_event`→`pull_request` 154, `actor`→`user` 154 | `commit_id` |
| `automatic_base_change_succeeded` | GitHub retargeted the pull request after its base branch was merged | 23 | 2021-11-22 | 2026-11-20 | `timeline_event`→`pull_request` 23, `actor`→`user` 23 | none |
| `auto_rebase_enabled` | auto-rebase turned on | 15 | 2026-10-15 | 2026-12-03 | `timeline_event`→`pull_request` 15, `actor`→`user` 15 | none |
| `head_ref_restored` | the branch was restored | 7 | 2019-12-16 | 2025-12-03 | `timeline_event`→`pull_request` 7, `actor`→`user` 7 | none |
| `added_to_stack` | added to a stack of dependent pull requests | 7 | 2026-10-13 | 2026-12-01 | `timeline_event`→`pull_request` 7, `actor`→`user` 7 | none |
| `auto_merge_disabled` | auto-merge turned off | 4 | 2026-10-15 | 2026-11-09 | `timeline_event`→`pull_request` 4, `actor`→`user` 4 | none |
| `auto_squash_enabled` | auto-merge with squash turned on | 2 | 2026-10-15 | 2026-11-08 | `timeline_event`→`pull_request` 2, `actor`→`user` 2 | none |

### Links between items

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `referenced` | a commit that mentions the item was pushed (`commit_id`) | 11,018 | 2015-10-16 | 2026-12-04 | `actor`→`user` 11,017, `timeline_event`→`issue` 10,826, `commit`→`commit` 1,500, `timeline_event`→`pull_request` 192 | `commit_id` |
| `cross-referenced` | another issue or pull request mentioned the item (`source` link) | 7,134 | 2015-10-06 | 2026-12-04 | `actor`→`user` 7,133, `timeline_event`→`issue` 5,621, `source`→`issue` 2,794, `source`→`pull_request` 2,248, `source`→`external_issue` 2,092, `timeline_event`→`pull_request` 1,513 | none |

### Coding agent

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `copilot_work_started` | GitHub's Copilot coding agent started work on the pull request | 568 | 2025-06-26 | 2026-12-04 | `timeline_event`→`pull_request` 568, `actor`→`user` 568 | none |
| `copilot_work_finished` | the agent finished | 110 | 2025-06-26 | 2026-10-15 | `timeline_event`→`pull_request` 110, `actor`→`user` 110 | none |
| `copilot_work_finished_failure` | the agent stopped with a failure | 2 | 2026-05-18 | 2026-06-09 | `timeline_event`→`pull_request` 2, `actor`→`user` 2 | none |

`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. GitHub's payload names no account for 662 `unlabeled`, 377 `labeled`, 12 `mentioned`, 12 `subscribed`, 2 `closed`, 1 `referenced`, 1 `cross-referenced`, 1 `milestoned`, 1 `demilestoned` events, which therefore have no `actor` link. The 2 closings added from the item's state at extraction (`inferred_from`) have no `actor` link either.

## 7. Event-to-object qualifiers (OCEL `event_object`)

An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). `tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the events in that period and no others.

| Qualifier | Meaning | Object types | Event types | Links |
|---|---|---|---:|---:|
| `timeline_event` | the item whose timeline holds the event (an `issue` or `pull_request` object), and on `committed` events also the commit | `commit`, `issue`, `pull_request` | 60 | 130,041 |
| `actor` | the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed) | `user` | 59 | 116,980 |
| `created` | on `created` events: the item itself and its author | `issue`, `pull_request`, `user` | 1 | 12,676 |
| `source` | on `cross-referenced` events: the item that mentioned this one, inside the log (`issue` or `pull_request`) or outside it (`external_issue`) | `external_issue`, `issue`, `pull_request` | 1 | 7,134 |
| `committer` | on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, not a GitHub account) | `user` | 1 | 5,995 |
| `assignee` | on `assigned` and `unassigned` events: the account assigned or unassigned | `user` | 2 | 5,655 |
| `requested_reviewer` | on `review_requested` and `review_request_removed` events: the account asked to review | `user` | 2 | 4,807 |
| `requested_team` | on `review_requested` and `review_request_removed` events: the team asked to review | `team` | 2 | 1,745 |
| `commit` | full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit | `commit` | 1 | 1,500 |
| `head` | full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit | `commit` | 1 | 1,236 |
| `contains` | leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event merges | `commit` | | leak-safe only |

## 8. Object-to-object relations

The relations exist in two forms:

- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps only relations that hold from the moment their source exists (`created`, `committed_by`).
- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.

| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |
|---|---|---|---|---|---:|---:|---:|---|---|
| `requested_reviewer` | `pull_request` → `user` | account asked to review the pull request | `review_requested` | `review_request_removed`, while a request answered by a review ends without a row (GitHub logs no event for it), so pair the request with the reviewer's `reviewed` event | 4,235 | 4,667 | 140 | 2017-06-08 | 2026-12-04 |
| `created` | `issue` → `user` | author of the item | the item's `created` event | never | 3,554 | 3,554 | 0 | 2015-09-18 | 2026-12-01 |
| `assignee` | `issue` → `user` | account assigned to the item | `assigned` | `unassigned` | 2,784 | 3,026 | 982 | 2015-09-18 | 2026-12-01 |
| `created` | `pull_request` → `user` | author of the item | the item's `created` event | never | 2,784 | 2,784 | 0 | 2016-03-29 | 2026-12-04 |
| `referenced_by` | `issue` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,955 | 1,955 | 0 | 2015-10-06 | 2026-12-01 |
| `referenced_by` | `issue` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,888 | 1,888 | 0 | 2015-10-28 | 2026-12-04 |
| `created` | `external_issue` → `user` | author of the item in the other repository | its opening there (no event of the log) | never | 1,868 | 1,868 | 0 | 2015-09-01 | 2026-12-04 |
| `referenced_by` | `issue` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,778 | 1,778 | 0 | 2017-10-25 | 2026-12-04 |
| `assignee` | `pull_request` → `user` | account assigned to the item | `assigned` | `unassigned` | 1,603 | 1,608 | 39 | 2016-03-29 | 2026-12-04 |
| `requested_team` | `pull_request` → `team` | team asked to review the pull request | `review_requested` | `review_request_removed` | 942 | 958 | 787 | 2020-04-28 | 2026-12-03 |
| `referenced_by` | `pull_request` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 839 | 839 | 0 | 2018-02-09 | 2026-12-04 |
| `referenced_by` | `pull_request` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 470 | 470 | 0 | 2018-07-18 | 2026-12-03 |
| `referenced_by` | `pull_request` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 204 | 204 | 0 | 2018-10-29 | 2026-12-04 |
| `committed_by` | `commit` → `user` | leak-safe variant: the git identity that committed the commit (the source is the commit) | the earliest merge among the pull requests that list the commit (in the training and test logs, the earliest in that log) | never | leak-safe only | | | | |

In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no commits there). The issue a pull request resolves appears as a `cross-referenced` event of the issue, from the pull request (`source`).

## 9. Event attributes

Event attributes describe the event when it happened. They are read from the timeline event itself, except `author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed` events (from the repository activity list).

| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |
|---|---|---|---:|---:|---|
| `after_sha` | on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after (in the leak-safe variant a pseudonym) | `pushed`, `head_ref_force_pushed` | 5,270 | 5,219 |  |
| `author_association` | the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) at extraction time, not at the event | `commented`, `created`, `reviewed` | 25,926 | 4 | CONTRIBUTOR (9,334), MEMBER (7,937), COLLABORATOR (5,145), NONE (3,510) |
| `author_history` | the author's standing as of the event, from earlier events of the log only (added by the release, described below) | `commented`, `created`, `reviewed` | 25,895 | 4 | maintainer (21,119), returning (2,058), first-time (1,669), contributor (1,049) |
| `before_sha` | on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch head before (in the leak-safe variant a pseudonym) | `pushed`, `head_ref_force_pushed` | 5,270 | 3,743 |  |
| `branch` | on `pushed`: the branch updated (`refs/heads/...`) | `pushed` | 2,959 | 1,061 | refs/heads/renovate/camunda-infra-global-github-actions-digest (197), refs/heads/renovate/npm-nodemailer-vulnerability (115), refs/heads/renovate/peter-evans-create-or-update-comment-digest (85), refs/heads/barmac-patch-2 (37), refs/heads/copilot/register-custom-callback-protocol (36) |
| `commit_id` | SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the merge commit, on `reviewed` the commit reviewed (in the leak-safe variant a pseudonym, see below) | `referenced`, `head_ref_force_pushed`, `reviewed`, `merged`, `closed`, `base_ref_force_pushed` | 21,757 | 15,632 |  |
| `inferred_from` | full variant, on `closed`: `closed_at` for a closing that GitHub has no event for, added at the item's closing time without an actor | `closed` | 2 | 1 | closed_at (2) |
| `label` | name of the label added or removed | `labeled`, `unlabeled` | 32,451 | 115 | needs review (9,556), in progress (5,629), ready (4,143), backlog (2,968), bug (1,611) |
| `milestone` | title of the milestone | `milestoned`, `demilestoned` | 5,069 | 161 | Backlog (407), M100 (152), M99 (100), M26 (96), M87 (90) |
| `push_type` | on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push), or `pr_merge` and `merge_queue_merge` (another pull request merged into this branch, directly or through the merge queue) | `pushed` | 2,959 | 4 | branch_creation (1,491), push (1,050), force_push (404), pr_merge (14) |
| `review_id` | GitHub's id of the review, on `reviewed` and on the `review_dismissed` event that dismissed it | `reviewed`, `review_dismissed` | 3,651 | 3,635 | 1426788744 (2), 1717224513 (2), 168417348 (2), 172012662 (2), 170597005 (2) |
| `review_state` | the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later dismissal is its own `review_dismissed` event) | `reviewed` | 3,635 | 3 | approved (1,767), commented (1,648), changes_requested (220) |
| `state_reason` | why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ... | `closed`, `reopened` | 274 | 3 | not_planned (166), reopened (83), duplicate (25) |
| `title_from` | on `renamed`: the title before | `renamed` | 1,334 | 1,299 |  |
| `title_to` | on `renamed`: the title after | `renamed` | 1,334 | 1,307 |  |

PyStack't also declares `author_association` for 58 event types where GitHub gives no value, and their OCEL tables have no such column.

**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the author's standing in the repository as of the event, from earlier events of the variant's log only, so that it differs between the variants where the leak-safe variant removes events: `maintainer` (acted on someone else's item with triage or write access before), `contributor` (authored a pull request merged before), `returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it shows nothing of later events. Events of the account `ghost`, which stands for every deleted account, have none. Values on `created`, `commented` and `reviewed`: maintainer 21,119, returning 2,058, first-time 1,669, contributor 1,049, None 31.

## 10. Companion CSV files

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
| `ocel_source_id` | OCEL id of the source object (an `issue` or `pull_request`, a `commit` for `committed_by`, an `external_issue` for its `created`) |
| `ocel_target_id` | OCEL id of the target object (`user`, `team`, `issue`, `pull_request` or `external_issue`) |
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

Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the 2,784 pull requests as cases, each from its opening to its last closing (29 still open at the end of data, which are dropped):

1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training set. It drops the 94 pull requests (3.4%) open longer than 35.0 days.
2. Cases that start in the last 35.0 days before the end of data (2026-12-04), from 2026-10-30, are dropped (45): which of them will be complete is not certain. The pull requests still open at the end of data that started earlier are dropped too (0).
3. The separation time, 2025-09-26 13:30 UTC, is the start of the last 20% of the remaining cases.
4. Training: the 2,113 pull requests completed before the separation. Test: the 532 still running at the separation or started after it (3 started before it, with their earlier events in the test log).

The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes that end between the separation and the start of the end window (2025-09-26 13:30 to 2026-10-30 21:04 UTC) are evaluated.

Each log keeps only its own period and its own cases:

- **Events.** The training log holds the events before the separation (93,711), the test log those up to the end of data (82,715). Both hold the events linked to one of their cases, and the events of issues linked to no other pull request.
- **Event-to-object links** go with their events (204,408 and 175,809).
- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), kept when their source is one of the log's cases, one of their commits or one of its issues (8,515 and 5,020). A pull request outside the cases appears only in cross-references between it and a case: as the `source` of a case's `cross-referenced` event, or as the item (`timeline_event`) of a `cross-referenced` event whose source is a case (training log: 10, test log: 18). It has none of its other events and relations, so take the cases from `train.cases.csv`, not from the pull requests of the log. The dated history of every relation of its cases and issues up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` (23,215 and 15,097 rows).
- **Objects** are those the kept links reach (10,728 and 7,633), with their attribute values up to the log's end.
- **Object times.** Every object of the leak-safe log starts at its first link there, which can be an event of an item the split leaves out (a dropped case, or a training case for the test log): a commit merged first in another pull request, or an account active first in another item. A pull request outside the cases starts at its opening, while the log keeps only its cross-references with a case. Each log times every such object at its first link in the log instead, with the value that each attribute has then, and no dated relation before its two objects (training log: 18 `pull_request`, 11 `user`, 2 `external_issue`, test log: 49 `user`, 17 `pull_request`, 5 `external_issue`, 3 `team`).
- **Ids.** Each log numbers its objects anew from 1, by the time of their initial row, then its events, by time, and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it leaves out. `cases.csv` gives the ids of the leak-safe log, and `train.cases.csv` and `test.cases.csv` those of each log. A log cut with `split.py window` has ids of its own too, so match its cases to `cases.csv` by `number`.
- **Checks.** split.json holds the checks of both cuts and of the two sets against the DuckDB file. The build of the package fails unless these pass, and unless the leak audit and PM4Py's OCEL 2.0 checks pass on both logs and both variants.
- **In both logs** (with other ids in each). The events of issues before the separation are in both logs, since both logs start at the beginning of the data, and so is an event that links a training case and a test case, with the objects these reach (`labeled` 13,458, `commented` 9,391, `referenced` 7,593, `unlabeled` 7,034, `cross-referenced` 3,121, `created` 3,082, `closed` 2,817, `subscribed` 2,613, `assigned` 2,513, `mentioned` 2,498, `milestoned` 2,484, `unassigned` 865, `demilestoned` 806, `renamed` 498, `reopened` 158, `marked_as_duplicate` 16, `unsubscribed` 14, `issue_type_added` 13, `transferred` 8, `locked` 6, `connected` 5, `parent_issue_added` 5, `sub_issue_added` 4, `issue_type_changed` 4, `comment_deleted` 3, `pinned` 3, `unpinned` 3, `unlocked` 1, `unmarked_as_duplicate` 1, `added_to_project_v2` 1, `removed_from_project_v2` 1, `issue_type_removed` 1). Objects in both: 3,090 `issue`, 1,304 `external_issue`, 737 `user`, 4 `pull_request`, 3 `team`.
- **Which cases each set holds.** A case of either log closed within 35.0 days, so pull requests that stay open longer, most of them never merged, are in neither log: results on the split describe pull requests that close within that time.

**A hidden test set.** Only `train.*` holds nothing after the separation, apart from the values that `tables/leaking-fields.csv` marks kept: values at extraction of accounts, teams and the items outside the log that identify them, and events without an actor (a closing without one can show that no reopening followed up to the extraction). Everything else shows the test period or its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their `tables/`. A challenge that withholds the test set gives participants `train.*` (with `train.cases.csv`) only. Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it (and gives ids of its own, so cases are matched by `number`). A per-case prefix that only deletes events would leave objects and relations that start after it, such as commits, which start at their merge.

| File | Holds |
|---|---|
| `train.ocel.sqlite, test.ocel.sqlite` | the training and test logs in OCEL 2.0, with the schema of the leak-safe log less the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end) |
| `train.object-relations-dated.csv, test.object-relations-dated.csv` | the dated history, up to each log's end, of every relation whose source is one of its cases, their commits or its issues: requests, assignments, cross-references, authors and committers |
| `train.event-objects-dated.csv, test.event-objects-dated.csv` | each log's event-to-object links with their events' times |
| `train.window.json, test.window.json` | the period of each log, its row counts and its checks (the counts of the whole log, and the types it lacks because they first occur later, are in split.json only) |
| `cases.csv` | every candidate case and the set it went to, or why it was left out (it shows the test cases' outcomes) |
| `train.cases.csv, test.cases.csv` | the cases of each log, with their ids in that log (the training cases hold nothing after the separation time) |
| `split.json` | the parameters of the split (with the training set size for each number of longest cases dropped), counts and the checks of both cuts |

`cases.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the case (a `pull_request` object) in the leak-safe log, and in `train.cases.csv` and `test.cases.csv` its id in that log |
| `number` | its number |
| `opened` | opening time (UTC) |
| `closed` | last closing time (UTC), empty if open at the end of the data |
| `duration_days` | closed − opened, in days (to the end of the log if open) |
| `set` | `train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or `dropped: open at the end of data` |

## 12. Native DuckDB tables (Stack't format)

`modeler.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives its rows again with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys). The release stores them in id order, which a new export does not.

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

The full variant keeps fields that show something before it was known. `tables/leaking-fields.csv` lists them with what
the leak-safe variant does with each: it removes or replaces them, apart from the account and team values and the
events without an actor, which both variants keep (see 'In both variants'). In the full variant:

- `author_association` (on `created`, `commented`, `reviewed`, `line-commented` and `commit-commented`) is GitHub's
  value at extraction time, not at the event: a newcomer whose pull request was merged shows `CONTRIBUTOR` on it. Use
  `author_history`, computed as of the event, which both variants hold.
- `committed` events are timed by commit metadata. A commit can be dated before the push that brought it, and later
  rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start. `pushed` events
  give GitHub's time of every update of the branch.
- The OCEL `object_object` table lists every request, assignment and cross-reference ever made, without time, because
  OCEL 2.0 has no dated object-to-object relations. The dated history, removals included, is in the DuckDB file, in
  `tables/object-relations-dated.csv` of both variants, and in the events `review_requested`, `review_request_removed`,
  `assigned`, `unassigned` and `cross-referenced` with their links (the README shows the query).
- `head` links (on `pushed`) and `commit` links (on `referenced`) to commit objects exist only when the commit survived
  into a final commit list, and a SHA in an event attribute (`commit_id`, `before_sha`, `after_sha`) is among the commit
  objects only then.
- Ids (`ocel_id`) and the stored order of rows follow the extraction, item by item and newest item first, so the ids of
  an item form one block whose size reflects its whole history. Do not use them as features. The leak-safe variant
  numbers them in time order.
- The `title`, `state`, `closed_at` and `merged_at` of `external_issue` objects are values at extraction.
- `inferred_from` marks a `closed` event that GitHub has no event for, added from the item's state at extraction. It is
  always the item's last closing.
- GitHub shows every deleted account as one account, `ghost` (id 10137). The events of an account deleted later link
  `ghost`, which shows the deletion from the event's time on. These events have no `author_history`, since `ghost`
  pools the histories of all deleted accounts. The leak-safe variant removes every event that links `ghost` or an
  object whose `created` relation points to it, with these objects, and the other events of each assignment or review
  request that one of these events starts or ends.
- Updates of a pull request's branch count from the branch's creation, so `pushed` events made before the opening of
  a pull request are linked to it and show at their time that a pull request will be opened from the branch. An issue
  made from a draft issue in a GitHub project (`converted_from_draft`) is likewise linked to the draft's earlier events
  in the project, such as its addition (`added_to_project_v2`), and an item transferred from another repository keeps
  its events there, from its opening there, with the number that the transfer gave it, and is the source of the
  cross-references it made there. The leak-safe variant removes every event that links an item before the item's
  opening, which for a transferred item is the transfer.
- An account is timed at its creation, an item outside the log at its opening, a team or git identity at 1970-01-01,
  often long before anything in the log links it, so the object's initial row shows that it will be linked. The
  leak-safe variant times every object at its first link and keeps an account's creation date as `created_at`.

In both variants:

- Items still open at extraction are in the log, and their traces are still running (right-censored).
- User and team attribute values are current values.
- An object is known from the time of its initial row, while the OCEL `object` table lists every object without time.
  In the leak-safe variant every object starts at its first link, a commit object at the merge that lists it, and the
  SHAs in event attributes
  (`commit_id`, `before_sha`, `after_sha`) are pseudonyms (`sha-1`, `sha-2`, ..., numbered in the order in which they
  first appear): equal SHAs have equal pseudonyms, but no pseudonym matches a commit object.
- If GitHub has no event for an item's closing, a `closed` event is added at the item's closing time, without an
  actor, and it is always the item's last closing. Only a few of GitHub's own closings lack an actor, so a closing
  without an actor can tell that the item is not reopened. Leave such closings out when predicting reopenings. GitHub
  gives no actor for some events of other types too, perhaps of accounts deleted later (the leak audit counts them).
- Events in the same second have no reliable order, for example `merged` and `closed`.
- Event attributes describe the event when it happened. They come from the timeline event itself, except
  `author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the
  item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed`
  events (from the repository activity list).
- `pushed` events cover the branches of the repository itself (not forks), from the date the repository activity list
  starts, which is the time of the first `pushed` event.

