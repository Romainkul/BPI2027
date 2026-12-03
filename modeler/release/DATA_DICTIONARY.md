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
| `tables/leak-prone-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |
| `tables/coverage.csv` | created and still-open items per month |

## 2. The two variants

The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The two variants have the same objects; the leak-safe variant has fewer events, links and relations, and other ids (below). To relate the two, use the objects' own keys (`number`, `sha`, `id`, `url`).

- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including fields that show something before it was known (`tables/leak-prone-fields.csv`, and the last section). Use it for discovery, descriptive analysis and further exports.
- **`leak-safe/`** removes every such field, so that a model or a time-based analysis cannot use the future through it. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.

| | `full/` | `leak-safe/` |
|---|---|---|
| Events | 119,161 of 57 types | 113,081 of 56 types |
| Objects | 14,111 | 12,664 |
| Event-to-object links | 261,572 | 247,780 |
| Object-to-object relations in the OCEL file (undated) | 21,630: `assignee`, `created`, `referenced_by`, `requested_reviewer`, `requested_team` | 10,133: `committed_by`, `created` |
| Dated object-to-object rows in the DuckDB file | 24,146 | 10,133 |

What the leak-safe variant changes:

| Field | Change |
|---|---|
| `author_association` | 23,530 values removed; `author_history` stays in both |
| Commits | 5,878 `committed` events removed; 4,432 `contains` links on the `merged` events; 4,426 `committed_by` relations; 4,426 commit objects timed at the earliest merge that lists them, with `committer_date`. 1,276 commits of the 417 pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at the last closing would tell which closings are final |
| Items of this repository not in the log | 186 `cross-referenced` events from 119 of them removed, with their `external_issue` objects. The log holds the items closed at extraction, so such an item was still open then (all but two that GitHub's listing no longer holds); the type of the source object would tell the mentioning item's state at extraction |
| Reviews dismissed later | 16 `reviewed` events with `review_state` `dismissed` removed: GitHub gives a review's state at extraction, so a review dismissed later shows `dismissed` from its submission, and the state it was submitted with was not recorded |
| Branch updates while closed | none in this build (`pushed` events come with a live extraction with push records) |
| Relations that change over time | removed from the object-to-object tables (dated rows of the DuckDB file): `assignee` 5,381, `referenced_by` 6,370, `requested_reviewer` 4,771, `requested_team` 1,731; their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv` |
| Links that exist only if a commit survived | none in this build (`head` and `commit` links come with a live extraction) |
| Titles | removed (5,707 values): this build has no title history (1,197 renames without their titles), so the titles are those at extraction |
| `external_issue` values at extraction | none in this build (a live extraction adds title, state and closing times) |
| Ids | all 490,529 rows numbered anew in time order (events by time, objects by the time of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole history. |
| Re-export | in both variants, `pystackt.export_to_ocel2` on the DuckDB file gives the OCEL file next to it, with the PyStack't revision named in the README (checked at build) |

## 3. Identifiers

- The OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files of a variant (`<variant>/tables/`, and `split/` in the leak-safe one) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`).
- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of their initial row). In both variants, every table of the DuckDB and the OCEL file is stored in id order.
- The DuckDB `objects.description` is a readable key: `#<number>` (issue), `sha:<SHA>` (commit), `user:<GitHub id>` or `committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). The OCEL file does not carry these keys; the attributes `number`, `sha`, `id` and `url` identify the objects there.
- Issues and pull requests share one number sequence in camunda/camunda-modeler; `issue.number` is that number.
- All times are UTC with second precision.

## 4. OCEL 2.0 tables

`modeler.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys. The full variant has 68 tables:

| Table | Columns | Rows | Holds |
|---|---|---:|---|
| `event` | `ocel_id`, `ocel_type` | 119,161 | every event and its type |
| `object` | `ocel_id`, `ocel_type` | 14,111 | every object and its type |
| `event_object` | `ocel_event_id`, `ocel_object_id`, `ocel_qualifier` | 261,572 | event-to-object links (E2O) with qualifier |
| `object_object` | `ocel_source_id`, `ocel_target_id`, `ocel_qualifier` | 21,630 | object-to-object relations (O2O) with qualifier, **without time** |
| `event_map_type` | `ocel_type`, `ocel_type_map` | 57 | event type → table-name suffix |
| `object_map_type` | `ocel_type`, `ocel_type_map` | 5 | object type → table-name suffix |
| `event_<type>` (57 tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |
| `object_<type>` (5 tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: none in this build) |

`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced (`cross-referenced` → `event_cross_referenced`). Times are stored as text `YYYY-MM-DD HH:MM:SS`.

## 5. Object types

| Type | Objects | What one object is | `ocel_time` of its row |
|---|---:|---|---|
| `issue` (`object_issue`) | 5,707 | An issue or a pull request of camunda/camunda-modeler. GitHub numbers both in one sequence and the timeline API returns both; `tables/work-items.csv` in each variant tells which one an item is. | opening time (equals the time of its `created` event) |
| `commit` (`object_commit`) | 5,702 | A commit in the final commit list of one or more pull requests; one object per SHA. The leak-safe variant keeps the commits of merged pull requests only. | full: the committer date from the commit's metadata (can predate the push); leak-safe: the earliest merge that brought it in |
| `external_issue` (`object_external_issue`) | 1,851 | An issue or pull request in another repository that mentions an item of the log (GitHub cross-reference). Only the referencing side is in the log; its own timeline is not. | not known in this build: 1970-01-01 |
| `user` (`object_user`) | 848 | Either a GitHub account (key `user:<id>`: a person, a bot or an organization, attribute `type`) or a git identity that committed a commit (key `committer:<name>`, see below). | GitHub accounts: account creation date, with current attribute values; git identities: 1970-01-01 |
| `team` (`object_team`) | 3 | A GitHub team of the camunda organization that was asked to review. | not known: 1970-01-01 |

- 96 `user` objects (89 distinct names) are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). They have no attributes, so their OCEL row has time 1970-01-01 and empty values. The same person usually also has a `user:<id>` object; the two are not linked. `committer:GitHub` (1,059 commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or "Update branch" merges).
- 2 GitHub accounts share the login `Copilot` (different ids); use `id` to tell accounts apart.
- 94 commits belong to more than one pull request (one object, several `committed` events; in the leak-safe variant, one `contains` link per merged pull request).

Object attributes:

| Type | Attribute | Type of value | Values | Distinct | Meaning |
|---|---|---|---:|---:|---|
| `commit` | `commit_message` | varchar | 5,702 | 5,120 | full commit message |
| `commit` | `sha` | varchar | 5,702 | 5,702 | commit SHA |
| `commit` | `url` | varchar | 5,702 | 5,702 | web address of the commit |
| `external_issue` | `kind` | varchar | 1,851 | 2 | `issue` or `pull_request` |
| `external_issue` | `number` | integer | 1,851 | 1,074 | its number there |
| `external_issue` | `repository` | varchar | 1,851 | 120 | `owner/name` of the other repository |
| `external_issue` | `url` | varchar | 1,851 | 1,851 | web address |
| `issue` | `number` | integer | 5,707 | 5,707 | number in camunda/camunda-modeler (`#number` on GitHub) |
| `issue` | `timeline_url` | varchar | 5,707 | 5,707 | API address of the item's timeline |
| `issue` | `title` | varchar | 5,707 | 5,563 | title; from a live extraction dated (the title at opening, then one change row per rename), else the title at extraction, which the leak-safe variant then leaves out |
| `team` | `id` | integer | 3 | 3 | GitHub team id |
| `team` | `name` | varchar | 3 | 3 | team name |
| `team` | `privacy` | varchar | 3 | 1 | team visibility |
| `team` | `slug` | varchar | 3 | 3 | team slug (`@camunda/slug`) |
| `team` | `url` | varchar | 3 | 3 | API address of the team |
| `user` | `id` | integer | 752 | 752 | GitHub account id (stable when the login changes) |
| `user` | `login` | varchar | 752 | 751 | login at extraction time |
| `user` | `type` | varchar | 752 | 3 | `User`, `Bot` or `Organization`; `tables/bots.csv` in each variant also flags automation accounts typed `User` |
| `user` | `url` | varchar | 752 | 752 | web address of the account |
| `commit` | `committer_date` | timestamp | leak-safe only | | leak-safe variant: the commit's git committer date (earliest over its pull requests), the time the full variant gives its `committed` event |

## 6. Event types

Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). The column *Links* lists every link of the type with its count; *Attributes* lists attributes with values.

### Opening and closing

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `closed` | closed; for a merged pull request in the same second as `merged` | 6,049 | 2015-10-06 | 2026-11-27 | `timeline_event`→`issue` 6,049; `actor`→`user` 6,047 | — |
| `created` | the item was opened (made from the item itself; the timeline has no such event) | 5,707 | 2015-09-18 | 2026-11-27 | `created`→`issue` 5,707; `created`→`user` 5,707 | `author_association`, `author_history` |
| `merged` | pull request merged | 2,329 | 2017-09-04 | 2026-11-27 | `actor`→`user` 2,329; `timeline_event`→`issue` 2,329 | — |
| `ready_for_review` | draft pull request marked ready for review | 473 | 2019-04-26 | 2026-11-27 | `timeline_event`→`issue` 473; `actor`→`user` 473 | — |
| `reopened` | reopened | 199 | 2015-11-22 | 2026-10-26 | `actor`→`user` 199; `timeline_event`→`issue` 199 | — |
| `convert_to_draft` | pull request turned back into a draft | 149 | 2020-06-05 | 2026-11-20 | `timeline_event`→`issue` 149; `actor`→`user` 149 | — |
| `locked` | conversation locked | 9 | 2018-08-10 | 2024-02-05 | `actor`→`user` 9; `timeline_event`→`issue` 9 | — |
| `transferred` | issue moved here from another repository | 8 | 2022-12-01 | 2026-03-10 | `timeline_event`→`issue` 8; `actor`→`user` 8 | — |
| `pinned` | issue pinned | 3 | 2019-08-27 | 2023-09-05 | `actor`→`user` 3; `timeline_event`→`issue` 3 | — |
| `unpinned` | issue unpinned | 2 | 2019-08-27 | 2019-08-27 | `timeline_event`→`issue` 2; `actor`→`user` 2 | — |
| `unlocked` | conversation unlocked | 1 | 2018-08-14 | 2018-08-14 | `timeline_event`→`issue` 1; `actor`→`user` 1 | — |

### Conversation

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `commented` | a comment was posted | 14,240 | 2015-10-06 | 2026-11-27 | `actor`→`user` 14,240; `timeline_event`→`issue` 14,240 | `author_association`, `author_history` |
| `subscribed` | an account subscribed to notifications (the `actor` is that account) | 3,988 | 2015-11-17 | 2026-11-27 | `timeline_event`→`issue` 3,988; `actor`→`user` 3,976 | — |
| `mentioned` | an account was @mentioned (the `actor` is the account mentioned) | 3,784 | 2015-11-17 | 2026-11-27 | `timeline_event`→`issue` 3,784; `actor`→`user` 3,772 | — |
| `renamed` | the title changed | 1,197 | 2015-10-06 | 2026-11-20 | `timeline_event`→`issue` 1,197; `actor`→`user` 1,197 | — |
| `unsubscribed` | an account unsubscribed | 30 | 2018-12-04 | 2026-10-15 | `actor`→`user` 30; `timeline_event`→`issue` 30 | — |
| `comment_deleted` | a comment was deleted | 15 | 2017-12-11 | 2025-10-27 | `timeline_event`→`issue` 15; `actor`→`user` 15 | — |

### Review

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `review_requested` | a review was asked of an account or a team | 5,575 | 2017-06-08 | 2026-11-27 | `actor`→`user` 5,575; `timeline_event`→`issue` 5,575; `requested_reviewer`→`user` 4,631; `requested_team`→`team` 944 | — |
| `reviewed` | a review was submitted (`review_state`) | 3,583 | 2018-08-29 | 2026-11-27 | `actor`→`user` 3,583; `timeline_event`→`issue` 3,583 | `author_association`, `author_history`, `review_state` |
| `review_request_removed` | a review request was withdrawn | 927 | 2018-02-12 | 2026-08-26 | `timeline_event`→`issue` 927; `actor`→`user` 927; `requested_team`→`team` 787; `requested_reviewer`→`user` 140 | — |
| `review_dismissed` | a review was dismissed | 16 | 2018-11-01 | 2026-10-22 | `actor`→`user` 16; `timeline_event`→`issue` 16 | — |

### Triage, assignment and planning

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `labeled` | a label was added (`label`) | 17,827 | 2015-09-18 | 2026-11-27 | `timeline_event`→`issue` 17,827; `actor`→`user` 17,452 | `label` |
| `unlabeled` | a label was removed (`label`) | 11,589 | 2015-10-06 | 2026-11-27 | `timeline_event`→`issue` 11,589; `actor`→`user` 10,927 | `label` |
| `assigned` | an account was assigned | 4,463 | 2015-09-18 | 2026-11-27 | `timeline_event`→`issue` 4,463; `actor`→`user` 4,463; `assignee`→`user` 4,463 | — |
| `milestoned` | added to a milestone (`milestone`) | 3,989 | 2016-02-01 | 2026-11-27 | `timeline_event`→`issue` 3,989; `actor`→`user` 3,988 | `milestone` |
| `unassigned` | an account was unassigned | 918 | 2015-10-06 | 2026-10-15 | `assignee`→`user` 918; `actor`→`user` 918; `timeline_event`→`issue` 918 | — |
| `demilestoned` | removed from a milestone (`milestone`) | 862 | 2016-02-01 | 2026-09-18 | `timeline_event`→`issue` 862; `actor`→`user` 861 | `milestone` |
| `parent_issue_added` | made a sub-issue of another issue | 39 | 2025-02-10 | 2026-09-10 | `timeline_event`→`issue` 39; `actor`→`user` 39 | — |
| `marked_as_duplicate` | marked as a duplicate | 31 | 2019-03-19 | 2026-08-17 | `actor`→`user` 31; `timeline_event`→`issue` 31 | — |
| `issue_type_added` | issue type set | 26 | 2025-02-25 | 2026-09-10 | `timeline_event`→`issue` 26; `actor`→`user` 26 | — |
| `sub_issue_added` | a sub-issue was added | 25 | 2025-06-04 | 2026-05-18 | `actor`→`user` 25; `timeline_event`→`issue` 25 | — |
| `connected` | linked to an issue or pull request in the Development sidebar | 24 | 2022-07-10 | 2026-10-15 | `timeline_event`→`issue` 24; `actor`→`user` 24 | — |
| `parent_issue_removed` | parent issue removed | 8 | 2025-10-29 | 2026-09-10 | `timeline_event`→`issue` 8; `actor`→`user` 8 | — |
| `issue_type_removed` | issue type removed | 4 | 2025-09-03 | 2026-02-14 | `actor`→`user` 4; `timeline_event`→`issue` 4 | — |
| `sub_issue_removed` | a sub-issue was removed | 4 | 2025-10-29 | 2026-03-27 | `timeline_event`→`issue` 4; `actor`→`user` 4 | — |
| `unmarked_as_duplicate` | duplicate mark removed | 2 | 2022-06-24 | 2026-04-23 | `timeline_event`→`issue` 2; `actor`→`user` 2 | — |
| `issue_type_changed` | issue type changed | 1 | 2025-09-05 | 2025-09-05 | `actor`→`user` 1; `timeline_event`→`issue` 1 | — |
| `blocking_added` | marked as blocking another issue | 1 | 2026-04-15 | 2026-04-15 | `actor`→`user` 1; `timeline_event`→`issue` 1 | — |
| `added_to_project_v2` | added to a GitHub project | 1 | 2025-02-25 | 2025-02-25 | `actor`→`user` 1; `timeline_event`→`issue` 1 | — |
| `removed_from_project_v2` | removed from a GitHub project | 1 | 2025-03-03 | 2025-03-03 | `timeline_event`→`issue` 1; `actor`→`user` 1 | — |
| `disconnected` | that link removed | 1 | 2026-10-16 | 2026-10-16 | `timeline_event`→`issue` 1; `actor`→`user` 1 | — |

### Code

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `committed` | full variant: a commit of the pull request's final commit list (time from the commit's metadata, which can predate the push) | 5,878 | 2016-03-29 | 2026-11-27 | `timeline_event`→`commit` 5,878; `committer`→`user` 5,878; `timeline_event`→`issue` 5,878 | — |
| `head_ref_force_pushed` | the pull request's branch was force-pushed | 4,131 | 2018-04-05 | 2026-11-26 | `timeline_event`→`issue` 4,131; `actor`→`user` 4,131 | — |
| `head_ref_deleted` | the pull request's branch was deleted | 2,576 | 2016-06-14 | 2026-11-27 | `actor`→`user` 2,576; `timeline_event`→`issue` 2,576 | — |
| `base_ref_changed` | the target branch was changed | 280 | 2018-10-12 | 2026-11-25 | `actor`→`user` 280; `timeline_event`→`issue` 280 | — |
| `base_ref_force_pushed` | the target branch was force-pushed | 144 | 2018-01-31 | 2026-10-22 | `timeline_event`→`issue` 144; `actor`→`user` 144 | — |
| `automatic_base_change_succeeded` | GitHub retargeted the pull request after its base branch was merged | 22 | 2021-11-22 | 2026-10-22 | `actor`→`user` 22; `timeline_event`→`issue` 22 | — |
| `auto_rebase_enabled` | auto-rebase turned on | 14 | 2026-10-15 | 2026-11-27 | `actor`→`user` 14; `timeline_event`→`issue` 14 | — |
| `head_ref_restored` | the branch was restored | 7 | 2019-12-16 | 2025-12-03 | `actor`→`user` 7; `timeline_event`→`issue` 7 | — |
| `added_to_stack` | added to a stack of dependent pull requests | 5 | 2026-10-13 | 2026-10-15 | `actor`→`user` 5; `timeline_event`→`issue` 5 | — |
| `auto_merge_disabled` | auto-merge turned off | 4 | 2026-10-15 | 2026-11-09 | `actor`→`user` 4; `timeline_event`→`issue` 4 | — |
| `auto_squash_enabled` | auto-merge with squash turned on | 2 | 2026-10-15 | 2026-11-08 | `timeline_event`→`issue` 2; `actor`→`user` 2 | — |

### Links between items

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `referenced` | a commit that mentions the item was pushed (`commit_id` in a live extraction) | 10,798 | 2015-10-16 | 2026-11-27 | `timeline_event`→`issue` 10,798; `actor`→`user` 10,797 | — |
| `cross-referenced` | another issue or pull request mentioned the item (`source` link, `source_issue`) | 6,556 | 2015-10-06 | 2026-11-27 | `timeline_event`→`issue` 6,556; `actor`→`user` 6,555; `source`→`issue` 4,447; `source`→`external_issue` 2,109 | `source_issue` |

### Coding agent

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `copilot_work_started` | GitHub's Copilot coding agent started work on the pull request | 533 | 2025-06-26 | 2026-11-27 | `actor`→`user` 533; `timeline_event`→`issue` 533 | — |
| `copilot_work_finished` | the agent finished | 109 | 2025-06-26 | 2026-10-15 | `timeline_event`→`issue` 109; `actor`→`user` 109 | — |
| `copilot_work_finished_failure` | the agent stopped with a failure | 2 | 2026-05-18 | 2026-06-09 | `timeline_event`→`issue` 2; `actor`→`user` 2 | — |

This build has no `pushed` events: the branch updates of pull requests come with a live extraction with push records (`scripts/run.py`), from the repository's activity record.

`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. GitHub's payload names no account for 662 `unlabeled`, 375 `labeled`, 12 `mentioned`, 12 `subscribed`, 2 `closed`, 1 `referenced`, 1 `cross-referenced`, 1 `milestoned`, 1 `demilestoned` events; they have no `actor` link.

## 7. Event-to-object qualifiers (OCEL `event_object`)

An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). `tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the events in that period and no others.

| Qualifier | Meaning | Object types | Event types | Links |
|---|---|---|---:|---:|
| `timeline_event` | the item whose timeline holds the event (an `issue` object); `committed` events also link the commit | `commit`, `issue` | 56 | 119,332 |
| `actor` | the account that did it; for `mentioned` and `subscribed`, the account that was mentioned or subscribed | `user` | 55 | 106,509 |
| `created` | on `created` events: the item itself and its author | `issue`, `user` | 1 | 11,414 |
| `source` | on `cross-referenced` events: the item that mentioned this one, inside the log (`issue`) or outside it (`external_issue`) | `external_issue`, `issue` | 1 | 6,556 |
| `committer` | on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, not a GitHub account) | `user` | 1 | 5,878 |
| `assignee` | on `assigned` and `unassigned` events: the account assigned or unassigned | `user` | 2 | 5,381 |
| `requested_reviewer` | on `review_requested` and `review_request_removed` events: the account asked to review | `user` | 2 | 4,771 |
| `requested_team` | on `review_requested` and `review_request_removed` events: the team asked to review | `team` | 2 | 1,731 |
| `contains` | leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event merges | `commit` | | leak-safe only |
| `head` | full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit | `commit` | | none in this build |
| `commit` | full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit | `commit` | | none in this build |

## 8. Object-to-object relations

The relations exist in two forms:

- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps only relations that hold from the moment their source exists (`created`, `committed_by`).
- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, with its time. The same history can be rebuilt from the OCEL events named below; this was checked entry by entry.

| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |
|---|---|---|---|---|---:|---:|---:|---|---|
| `created` | `issue` → `user` | author of the item | the item's `created` event | never | 5,707 | 5,707 | 0 | 2015-09-18 | 2026-11-27 |
| `requested_reviewer` | `issue` → `user` | account asked to review the pull request | `review_requested` | `review_request_removed`; a request answered by a review ends without a row (GitHub logs no event for that), so pair it with the reviewer's `reviewed` event | 4,215 | 4,631 | 140 | 2017-06-08 | 2026-11-27 |
| `assignee` | `issue` → `user` | account assigned to the item | `assigned` | `unassigned` | 4,224 | 4,463 | 918 | 2015-09-18 | 2026-11-27 |
| `referenced_by` | `issue` → `issue` | the target mentioned the source item (source = item of the log, target = the mentioning item) | `cross-referenced` | never | 4,447 | 4,447 | 0 | 2015-10-06 | 2026-11-27 |
| `referenced_by` | `issue` → `external_issue` | the target mentioned the source item (source = item of the log, target = the mentioning item) | `cross-referenced` | never | 2,109 | 2,109 | 0 | 2015-10-28 | 2026-11-26 |
| `requested_team` | `issue` → `team` | team asked to review the pull request | `review_requested` | `review_request_removed` | 928 | 944 | 787 | 2020-04-28 | 2026-11-27 |
| `committed_by` | `commit` → `user` | leak-safe variant: the git identity that committed the commit (source = commit) | the earliest merge among the pull requests that list the commit (in the training and test logs, the earliest in that log) | never | leak-safe only | | | | |

In the full variant a pull request reaches its commits through its `committed` events; in the leak-safe variant a merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no commits there). The issue a pull request resolves appears as a `cross-referenced` event of the issue, from the pull request (`source`).

## 9. Event attributes

Extended attributes (all but `author_association` and `author_history`) are read from the timeline event itself and describe the event when it happened.

| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |
|---|---|---|---:|---:|---|
| `author_association` | the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) **at extraction time**, not at the event | `commented`, `created`, `reviewed` | 23,530 | 4 | CONTRIBUTOR (8,722); MEMBER (7,165); COLLABORATOR (4,747); NONE (2,896) |
| `author_history` | the author's standing as of the event, from earlier events of the log only (added by the release; see below) | `commented`, `created`, `reviewed` | 23,530 | 4 | maintainer (19,445); returning (1,631); first-time (1,426); contributor (1,028) |
| `label` | name of the label added or removed (the task board uses `backlog`, `ready`, `in progress`, `needs review`) | `labeled`, `unlabeled` | 29,416 | 108 | needs review (9,501); in progress (5,469); ready (3,865); backlog (2,262); bug (1,373) |
| `milestone` | title of the milestone | `milestoned`, `demilestoned` | 4,851 | 161 | Backlog (335); M100 (152); M99 (100); M26 (90); M87 (90) |
| `review_state` | `approved`, `commented`, `changes_requested` or `dismissed` | `reviewed` | 3,583 | 4 | approved (1,755); commented (1,604); changes_requested (208); dismissed (16) |
| `source_issue` | web address of the mentioning item (the same item as the `source` link) | `cross-referenced` | 6,556 | 4,473 |  |

PyStack't also declares `author_association` for 54 event types where GitHub gives no value; their OCEL tables have no such column.

**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the author's standing in the repository as of the event, from earlier events of the log only: `maintainer` (acted on someone else's item with triage or write access before), `contributor` (authored a pull request merged before), `returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it cannot reveal an outcome. Values on `created`, `commented` and `reviewed`: maintainer 19,445, returning 1,631, first-time 1,426, contributor 1,028.

A live extraction also fills `commit_id` (`referenced`, `closed`, `merged`), `state_reason` (`closed`, `reopened`) and `title_from` and `title_to` (`renamed`).

## 10. Companion CSV files

`<variant>/tables/work-items.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the `issue` object |
| `issue_number` | number in camunda/camunda-modeler |
| `kind_at_opening` | `issue` or `pr`: known when the item is opened |
| `timeline_complete` | 1 if the whole timeline was recorded |
| `closing_event_in_log` | 1 if the timeline has a `closed` event (every item is closed on GitHub; 0 for #5305 and #6088) |

`<variant>/tables/bots.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the `user` object |
| `login` | login |
| `github_type` | GitHub account type |
| `automated` | `yes` (type Bot or a curated automation account), `likely` (login pattern) or `suspected` |
| `reason` | why it is listed |

`tables/coverage.csv`

| Column | Meaning |
|---|---|
| `created_month` | month of opening (UTC, `YYYY-MM`) |
| `issues_created` | issues opened that month, open or closed |
| `issues_still_open` | of these, issues still open when the inventory was taken (absent from the log) |
| `prs_created` | pull requests opened that month |
| `prs_still_open` | of these, pull requests still open |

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
| `ocel_source_id` | OCEL id of the source object (an `issue`; a `commit` for `committed_by`) |
| `ocel_target_id` | OCEL id of the target object (`user`, `team`, `issue` or `external_issue`) |
| `ocel_qualifier` | relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out) |
| `ocel_time` | when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`) |
| `change` | `added` or `removed` |

`tables/leak-prone-fields.csv`

| Column | Meaning |
|---|---|
| `where` | table, event type or object type |
| `field` | the field |
| `shown_before_it_was_known` | what the full variant shows before it was known |
| `leak_safe_variant` | what the leak-safe variant does with it |

## 11. Training and test logs (`leak-safe/split/`)

Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with work items as cases (pull requests):

1. The 2% longest cases are dropped: those open longer than 58.5 days (54 PRs).
2. Cases that start in the last 58.5 days before the end of data (2026-11-27), from 2026-09-30, are dropped: the log holds closed items only (79 PRs).
3. The separation time, 2025-08-13 13:46 UTC, is the start of the last 20% of the remaining cases.
4. Training: the 2,087 PRs completed before the separation. Test: the 529 PRs still running at the separation or started after it (5 started before it; their earlier events are in the test log).

Each log keeps only its own period and its own cases:

- **Events.** Training: events before the separation (34,274); test: events up to the end of data (11,404). In both, only events linked to one of the log's cases.
- **Event-to-object links** go with their events (79,778 and 26,074).
- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), kept when their source is one of the log's cases or one of their commits (5,373 and 1,488). An item that only mentions a case is in the log as the `source` of a `cross-referenced` event, without its relations. The dated history of every relation of its cases up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` (12,426 and 3,436 rows).
- **Objects** are those the kept links reach (6,844 and 1,915), with their attribute values up to the log's end.
- **Commits** are timed at the earliest merge in the log that lists them. In the leak-safe log that merge can be of an item the split leaves out (a dropped case, or a training case for the test log); the log does not show it. Re-timed: 0 and 0.
- **Leak audit.** split.json (`checks.leak_audit`) holds the leak audit of both logs.
- **In both logs.** An event that links a training case and a test case is in both logs (1: `cross-referenced` 1), with the objects it reaches. Objects in both: 32 `user`, 3 `team`, 15 `issue`.
- **Which cases each set holds.** A test case is one that closed within the duration cutoff and before the end of data, so the hard cases, long or still open, are not in it. Merge rate of the pull requests still open 48 h after opening: train 80.6% of 638; test 76.8% of 224; dropped: longer than the duration cutoff 20.4% of 54; dropped: starts in the end window 71.0% of 31.

**A hidden test set.** Only `train.*` holds nothing after the separation. Everything else shows the test period or its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, both whole variants and their `tables/`, and `tables/coverage.csv`. A challenge that withholds the test set gives participants `train.*` only. Test prefixes are cut with `split.py window` at a time (every relation and object row after it is removed); a per-case prefix that only deletes events would leave commit objects and `committed_by` rows that start at the merge.

Items without a closing event: 2 (#5305, #6088, 2 issues). GitHub lists them as closed, but their timeline has no `closed` event, so the log does not hold their end and they cannot be cases. split.json lists them with GitHub's closing time; cases.csv lists those of the case kind.

| File | Holds |
|---|---|
| `train.ocel.sqlite, test.ocel.sqlite` | the training and test logs, OCEL 2.0 with the schema of the leak-safe log less the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end) |
| `train.object-relations-dated.csv, test.object-relations-dated.csv` | the dated history, up to each log's end, of every relation whose source is one of its cases or their commits: requests, assignments, cross-references, authors, commit authors |
| `train.event-objects-dated.csv, test.event-objects-dated.csv` | each log's event-to-object links with their events' times |
| `train.window.json, test.window.json` | the window of each log, its row counts and its checks (the counts of the whole log are in split.json only) |
| `cases.csv` | every candidate case and the set it went to, or why it was left out |
| `split.json` | the parameters of the split, counts, the items without a closing event, and all checks (including the leak audit and PM4Py's OCEL 2.0 checks of both files) |

`cases.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the case (an `issue` object; with the default, a pull request) |
| `issue_number` | its number |
| `kind` | `pr` or `issue` |
| `opened` | opening time (UTC) |
| `closed` | last closing time (UTC) |
| `duration_days` | closed − opened, in days |
| `set` | `train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or `excluded: no closing event in the timeline` |

## 12. Native DuckDB tables (Stack't format)

`modeler.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL file next to it is exported from them; `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives it again with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys).

| Table | Holds |
|---|---|
| `events` | one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description` |
| `event_types` | event type names |
| `event_attributes` | attribute names per event type (`event_type_id`, `description`, `datatype`) |
| `event_attribute_values` | attribute values of events |
| `objects` | one row per object: `id`, `object_type_id`, `description` (readable key, see Identifiers) |
| `object_types` | object type names |
| `object_attributes` | attribute names per object type |
| `object_attribute_values` | attribute values of objects, with a `timestamp` (the object's `ocel_time`) |
| `event_to_object` | event-to-object links with `qualifier_id` |
| `object_to_object` | **dated** object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed |
| `relation_qualifiers` | qualifier names for both link tables |
| `event_to_object_attribute_value` | links from events to attribute values (empty in this build) |

## 13. Fields to treat with care

The full variant keeps fields that show something before it was known; `tables/leak-prone-fields.csv` lists them and the
leak-safe variant removes them. In the full variant:

- `author_association` (on `created`, `commented`, `reviewed`) is GitHub's value **at extraction time**, not at the
  event. A newcomer whose PR merged is shown as `CONTRIBUTOR`: of the pull requests whose author shows `NONE`, 2%
  were merged, against 34% of real first pull requests. Use `author_history`, computed as of the event (both variants).
- `committed` events are timed by commit metadata. A commit can be dated before the push that brought it, and later
  rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start: 1,436 PRs have
  commits dated before the PR was created. When the extraction has push records, `pushed` events give GitHub's time of
  every update of the branch. See COMMIT_TIMES.md in the repository of this package.
- The OCEL `object_object` table lists every request, assignment and cross-reference ever made, without time (OCEL 2.0
  has no dated object-to-object relations). The dated history, including removals, is in the DuckDB file, in
  `tables/object-relations-dated.csv` (of both variants), and in the events `review_requested`, `review_request_removed`, `assigned`,
  `unassigned` and `cross-referenced` with their links (checked entry by entry; the README shows the query).
- Without a title history (this build), `issue.title` is the title at extraction, timed at the opening; `renamed`
  events mark changes.
- `head` links (`pushed`) and `commit` links (`referenced`) to commit objects exist only when the commit survived into a
  final commit list.
- `pushed` events: a pull request gets the updates of its branch up to its last closing, so an update made while it was
  closed is there only if it is reopened later (the leak-safe variant removes them). Updates before the opening are
  branch work that is known once the pull request exists.
- Ids (`ocel_id`) and the stored order of rows follow the extraction, item by item, newest item first: the ids of an
  item form one block whose size reflects its whole history (the gap to the next item's first event id has a rank
  correlation of 0.96 with the item's number of events). Do not use them as features; the leak-safe variant numbers
  them in time order.
- `external_issue` objects of `camunda/camunda-modeler` itself are items of the repository that are not in the log:
  still open at extraction (117 of 119; GitHub's listing of 1 December 2026 lacks the other two). So the type of a
  cross-reference's `source` tells whether the mentioning item was closed by the extraction. The leak-safe variant removes these cross-references.
- `review_state` `dismissed` on `reviewed` is GitHub's state at extraction: a review dismissed later (by a
  `review_dismissed` event) shows `dismissed` from its submission, and the state it was submitted with is lost. The
  leak-safe variant removes these reviews.

In both variants:

- User attribute values are current; their timestamp is the account creation date.
- An object is known from the time of its initial row; the OCEL `object` table lists every object without time. In the
  leak-safe variant a commit object starts at the merge that lists it. Do not match a SHA in an event attribute
  (`commit_id`, and `before_sha` and `after_sha` on `pushed`) against commit objects that start later: whether the SHA
  is among them tells whether that commit survived into a final commit list.
- Events in the same second have no reliable order. 35% of events share their second with another event of the
  same item (for example `merged` and `closed` in 81% of merged PRs).
- Extended event attributes (`label`, `review_state`, `source_issue`, `milestone`, and in a live extraction also
  `commit_id`, `state_reason`, `title_from` and `title_to`) come from timeline events only and describe the event when
  it happened, except `review_state` `dismissed` (above).
- `external_issue` objects stand for issues and pull requests outside the log that reference one of its items. This
  build was made offline from payloads recorded on 1 December 2026, which kept only their URL: repository, number, kind
  and URL are filled; a live extraction also fills title, author and times (title, state and closing times as at
  extraction, which the leak-safe variant removes).
- Closed items only: items still open at extraction are absent (`tables/coverage.csv`). Issue #4452 is absent too: during
  capture, an account on its timeline returned 404 and its timeline was not recorded to the end. So an item's presence
  tells that it was closed by the extraction, and a log cut at an earlier time still holds only items that closed
  later; cases that start late are biased towards fast closings (the split drops them, see `leak-safe/split/`).
- Two issues, #5305 and #6088, are closed on GitHub but have no `closed` event in their timeline
  (`tables/work-items.csv` of each variant, `closing_event_in_log`).

