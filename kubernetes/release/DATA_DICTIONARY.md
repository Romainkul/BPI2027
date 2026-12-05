# kubernetes: data dictionary

What every file, table, column, type, qualifier and relation of this package means. Counts, value lists and table layouts were read from the files of this package when it was built: the full variant, unless a passage names the leak-safe one.

Contents: 1 Files · 2 The two variants · 3 Identifiers · 4 OCEL 2.0 tables · 5 Object types · 6 Event types · 7 Event-to-object qualifiers (OCEL `event_object`) · 8 Object-to-object relations · 9 Event attributes · 10 Companion CSV files · 11 Training and test logs (`leak-safe/split/`) · 12 Native DuckDB tables (Stack't format) · 13 Fields to treat with care

## 1. Files

| File | Role |
|---|---|
| `full/kubernetes.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |
| `full/kubernetes.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |
| `leak-safe/kubernetes.duckdb`, `leak-safe/kubernetes.ocel.sqlite` | the same log with the fields that show something before it was known removed or replaced (apart from those `tables/leaking-fields.csv` marks kept), with ids in time order |
| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |
| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |
| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |

## 2. The two variants

The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer events, objects (no commits of pull requests never merged), links and relations, and other ids (below). To relate the two, use the objects' own keys (`number`, `sha`, `id`, `url`).

- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for discovery, descriptive analysis and further exports.
- **`leak-safe/`** removes or replaces these fields, so that a model or a time-based analysis cannot use the future through them. It keeps a few, which `tables/leaking-fields.csv` marks `kept` with the reason. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.

| | `full/` | `leak-safe/` |
|---|---|---|
| Events | 452,702 of 50 types | 437,951 of 49 types |
| Objects | 39,555 | 34,408 |
| Event-to-object links | 965,225 | 930,172 |
| Object-to-object relations in the OCEL file (undated) | 61,917: `assignee`, `created`, `referenced_by`, `requested_reviewer` | 27,202: `committed_by`, `created` |
| Dated object-to-object rows in the DuckDB file | 63,071 | 27,202 |

What the leak-safe variant changes:

| Field | Change |
|---|---|
| `author_association` | 112,955 values removed, while `author_history` stays in both |
| Commits | 14,751 `committed` events removed. In their place, 9,595 `contains` links on the `merged` events, 9,544 `committed_by` relations and 9,544 commit objects timed at the earliest merge that lists them, with `committer_date`. 4,732 commits of the 1,172 pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at the last closing would tell which closings are final |
| Relations that change over time | removed from the object-to-object tables (dated rows of the DuckDB file): `assignee` 10,998, `referenced_by` 21,432, `requested_reviewer` 12,983. Their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv` |
| Links that exist only if a commit survived | `commit` 260, `head` 135 removed |
| SHAs in event attributes | 43,574 values (`commit_id`, `before_sha`, `after_sha`) of 26,278 SHAs replaced by pseudonyms (`sha-1`, `sha-2`, ..., in the order in which they first appear), which keep equal SHAs equal but match no commit object |
| Values at extraction | `external_issue.title` 11,142, `external_issue.state` 11,142, `external_issue.closed_at` 10,152, `external_issue.merged_at` 5,194 removed |
| Ids | all 1,850,288 rows numbered anew in time order (events by time, objects by the time of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole history. |
| Export | in both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next to it, with the PyStack't revision named in the README, and its rows then stored in id order (a new export holds the same rows, not necessarily in that order) |

## 3. Identifiers

- In each variant, the OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files of a variant (`<variant>/tables/`) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`), and those of `leak-safe/split/` the ids of their log, except `cases.csv`, which uses the leak-safe log's.
- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of their initial row). The training and test logs number their objects anew from 1 and then their events, each in time order. In every file, every table is stored in id order.
- The DuckDB `objects.description` is a readable key: `#<number>` (issue or pull request), `sha:<SHA>` (commit), `user:<GitHub id>` or `committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.
- Issues and pull requests share one number sequence in the repository, and `number` of an `issue` or `pull_request` is that number.
- All times are UTC with second precision.

## 4. OCEL 2.0 tables

`kubernetes.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys. The full variant has 62 tables:

| Table | Columns | Rows | Holds |
|---|---|---:|---|
| `event` | `ocel_id`, `ocel_type` | 452,702 | every event and its type |
| `object` | `ocel_id`, `ocel_type` | 39,555 | every object and its type |
| `event_object` | `ocel_event_id`, `ocel_object_id`, `ocel_qualifier` | 965,225 | event-to-object links (E2O) with qualifier |
| `object_object` | `ocel_source_id`, `ocel_target_id`, `ocel_qualifier` | 61,917 | object-to-object relations (O2O) with qualifier, **without time** |
| `event_map_type` | `ocel_type`, `ocel_type_map` | 50 | event type → table-name suffix |
| `object_map_type` | `ocel_type`, `ocel_type_map` | 6 | object type → table-name suffix |
| `event_<type>` (50 tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |
| `object_<type>` (6 tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: issue 534, pull_request 1,435) |

`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced (`cross-referenced` → `event_cross_referenced`, `line-commented` → `event_line_commented`). Times are stored as text `YYYY-MM-DD HH:MM:SS`.

## 5. Object types

| Type | Objects | What one object is | `ocel_time` of its row |
|---|---:|---|---|
| `commit` (`object_commit`) | 14,276 | A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe variant keeps the commits of merged pull requests only. | in the full variant the committer date from the commit's metadata, which can predate the push, and in the leak-safe variant the earliest merge that brought it in |
| `external_issue` (`object_external_issue`) | 11,142 | An issue or pull request outside the log (in another repository, or one of this repository that is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing side is in the log, not its own timeline. | its opening time (`opened_at`) |
| `user` (`object_user`) | 7,621 | Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git identity that committed a commit (key `committer:<name>`, see below). | the account creation date for a GitHub account, with current attribute values, and 1970-01-01 for a git identity |
| `pull_request` (`object_pull_request`) | 4,949 | A pull request of the repository, in any state. GitHub's REST API gives a pull request as an issue with a `pull_request` field, so the two share one sequence of numbers. | opening time (equals the time of its `created` event) |
| `issue` (`object_issue`) | 1,567 | An issue of the repository, in any state. Issues and pull requests share one sequence of numbers. | opening time (equals the time of its `created` event) |

- 1170 `user` objects (1043 distinct names) are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). They have no attributes, so their OCEL row has time 1970-01-01 and empty values. The same person usually also has a `user:<id>` object, and the two are not linked. `committer:GitHub` (2,318 commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or merges with the button 'Update branch').
- 2 GitHub accounts with different ids share the login `Copilot`: use `id` to tell accounts apart.
- 443 commits belong to more than one pull request (one object with several `committed` events, and in the leak-safe variant, one `contains` link per merged pull request).

Object attributes:

| Type | Attribute | Type of value | Values | Distinct | Meaning |
|---|---|---|---:|---:|---|
| `commit` | `commit_message` | varchar | 14,276 | 12,523 | full commit message |
| `commit` | `sha` | varchar | 14,276 | 14,276 | commit SHA |
| `commit` | `url` | varchar | 14,276 | 14,276 | web address of the commit |
| `external_issue` | `closed_at` | timestamp | 10,152 | 10,057 | when it was closed, as at extraction (full variant) |
| `external_issue` | `kind` | varchar | 11,142 | 2 | `issue` or `pull_request` |
| `external_issue` | `merged_at` | timestamp | 5,194 | 5,191 | when it was merged, as at extraction (full variant) |
| `external_issue` | `number` | integer | 11,142 | 9,715 | its number there |
| `external_issue` | `opened_at` | timestamp | 11,142 | 11,142 | when it was opened |
| `external_issue` | `repository` | varchar | 11,142 | 1,137 | `owner/name` of the other repository |
| `external_issue` | `state` | varchar | 11,142 | 2 | `open` or `closed` at extraction (full variant) |
| `external_issue` | `title` | varchar | 11,142 | 10,891 | its title at extraction (full variant) |
| `external_issue` | `url` | varchar | 11,142 | 11,142 | web address |
| `issue` | `number` | integer | 1,567 | 1,567 | number in the repository (`#number` on GitHub) |
| `issue` | `timeline_url` | varchar | 1,567 | 1,567 | API address of the item's timeline |
| `issue` | `title` | varchar | 2,101 | 2,076 | title, dated: the title at opening, then one change row per rename |
| `pull_request` | `number` | integer | 4,949 | 4,949 | number in the repository (`#number` on GitHub) |
| `pull_request` | `timeline_url` | varchar | 4,949 | 4,949 | API address of the item's timeline |
| `pull_request` | `title` | varchar | 6,384 | 6,220 | title, dated: the title at opening, then one change row per rename |
| `team` | `id` | integer | 0 | 0 | GitHub team id |
| `team` | `name` | varchar | 0 | 0 | team name |
| `team` | `privacy` | varchar | 0 | 0 | team visibility |
| `team` | `slug` | varchar | 0 | 0 | team slug (`@<organisation>/<slug>`) |
| `team` | `url` | varchar | 0 | 0 | web page of the team |
| `user` | `id` | integer | 6,451 | 6,451 | GitHub account id (stable when the login changes) |
| `user` | `login` | varchar | 6,451 | 6,450 | login at extraction time |
| `user` | `type` | varchar | 6,451 | 3 | `User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`) |
| `user` | `url` | varchar | 6,451 | 6,451 | web address of the account |
| `commit` | `committer_date` | timestamp | leak-safe only | | leak-safe variant: the commit's git committer date (the earliest over its pull requests), which the full variant gives its `committed` event |

## 6. Event types

Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). The column *Links* lists every link of the type with its count, and *Attributes* the attributes with values.

### Opening and closing

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `closed` | closed, for a merged pull request in the same second as `merged` | 6,658 | 2016-05-03 | 2026-12-04 | `actor`→`user` 6,643, `timeline_event`→`pull_request` 4,965, `timeline_event`→`issue` 1,693 | `commit_id`, `state_reason` |
| `created` | the item was opened (made from the item itself, since the timeline has no such event) | 6,516 | 2016-05-02 | 2026-12-04 | `created`→`user` 6,516, `created`→`pull_request` 4,949, `created`→`issue` 1,567 | `author_association`, `author_history` |
| `merged` | pull request merged | 3,771 | 2016-05-03 | 2026-12-04 | `timeline_event`→`pull_request` 3,771, `actor`→`user` 3,771 | `commit_id` |
| `reopened` | reopened | 566 | 2016-07-22 | 2026-11-27 | `actor`→`user` 565, `timeline_event`→`issue` 438, `timeline_event`→`pull_request` 128 | `state_reason` |
| `ready_for_review` | draft pull request marked ready for review | 230 | 2019-06-21 | 2026-12-04 | `actor`→`user` 230, `timeline_event`→`pull_request` 230 | none |
| `convert_to_draft` | pull request turned back into a draft | 78 | 2020-07-30 | 2026-11-18 | `timeline_event`→`pull_request` 78, `actor`→`user` 78 | none |
| `transferred` | issue moved here from another repository | 4 | 2020-08-06 | 2025-05-08 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `pinned` | issue pinned | 3 | 2020-08-15 | 2025-11-02 | `timeline_event`→`issue` 3, `actor`→`user` 3 | none |
| `unpinned` | issue unpinned | 3 | 2020-08-15 | 2025-11-02 | `actor`→`user` 3, `timeline_event`→`issue` 3 | none |

### Conversation

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `subscribed` | an account subscribed to notifications (the `actor` is that account) | 86,024 | 2016-05-02 | 2026-12-04 | `actor`→`user` 85,707, `timeline_event`→`issue` 48,158, `timeline_event`→`pull_request` 37,866 | none |
| `commented` | a comment was posted | 84,779 | 2016-05-02 | 2026-12-04 | `actor`→`user` 84,779, `timeline_event`→`issue` 47,487, `timeline_event`→`pull_request` 37,292 | `author_association`, `author_history` |
| `mentioned` | an account was @mentioned (the `actor` is the account mentioned) | 70,112 | 2016-05-02 | 2026-12-04 | `actor`→`user` 69,910, `timeline_event`→`issue` 37,976, `timeline_event`→`pull_request` 32,136 | none |
| `renamed` | the title changed | 1,969 | 2016-06-09 | 2026-12-02 | `actor`→`user` 1,962, `timeline_event`→`pull_request` 1,435, `timeline_event`→`issue` 534 | `title_from`, `title_to` |
| `unsubscribed` | an account unsubscribed | 1,446 | 2016-08-25 | 2026-11-29 | `actor`→`user` 1,444, `timeline_event`→`issue` 907, `timeline_event`→`pull_request` 539 | none |
| `comment_deleted` | a comment was deleted | 38 | 2019-03-14 | 2026-06-17 | `actor`→`user` 38, `timeline_event`→`issue` 25, `timeline_event`→`pull_request` 13 | none |
| `issue_comment_pinned` | a comment was pinned above the conversation | 1 | 2026-06-23 | 2026-06-23 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `issue_comment_unpinned` | a pinned comment was unpinned | 1 | 2026-06-23 | 2026-06-23 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Review

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `reviewed` | a review was submitted (`review_state`) | 21,639 | 2016-12-06 | 2026-12-04 | `timeline_event`→`pull_request` 21,639, `actor`→`user` 21,639 | `author_association`, `author_history`, `commit_id`, `review_id`, `review_state` |
| `review_requested` | a review was asked of an account or a team | 12,805 | 2016-12-09 | 2026-12-04 | `actor`→`user` 12,805, `requested_reviewer`→`user` 12,805, `timeline_event`→`pull_request` 12,805 | none |
| `review_request_removed` | a review request was withdrawn | 178 | 2017-02-11 | 2026-11-08 | `actor`→`user` 178, `requested_reviewer`→`user` 178, `timeline_event`→`pull_request` 178 | none |
| `line-commented` | a comment on a line of the pull request's diff (one event per comment, with its author) | 21 | 2016-05-05 | 2016-07-22 | `timeline_event`→`pull_request` 21, `actor`→`user` 21 | `author_association`, `author_history` |
| `review_dismissed` | a review was dismissed | 9 | 2016-12-12 | 2025-06-19 | `timeline_event`→`pull_request` 9, `actor`→`user` 9 | `review_id` |

### Triage, assignment and planning

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `labeled` | a label was added (`label`) | 49,665 | 2016-06-23 | 2026-12-04 | `actor`→`user` 49,620, `timeline_event`→`pull_request` 36,112, `timeline_event`→`issue` 13,553 | `label` |
| `unlabeled` | a label was removed (`label`) | 15,645 | 2016-07-15 | 2026-12-04 | `actor`→`user` 15,643, `timeline_event`→`issue` 9,252, `timeline_event`→`pull_request` 6,393 | `label` |
| `assigned` | an account was assigned | 10,568 | 2016-05-02 | 2026-12-04 | `actor`→`user` 10,568, `assignee`→`user` 10,553, `timeline_event`→`pull_request` 8,855, `timeline_event`→`issue` 1,713 | none |
| `project_v2_item_status_changed` | its status in a GitHub project changed | 10,226 | 2022-03-31 | 2026-12-04 | `actor`→`user` 10,226, `timeline_event`→`issue` 9,076, `timeline_event`→`pull_request` 1,150 | none |
| `milestoned` | added to a milestone (`milestone`) | 6,671 | 2016-05-06 | 2026-12-04 | `actor`→`user` 6,631, `timeline_event`→`issue` 3,347, `timeline_event`→`pull_request` 3,324 | `milestone` |
| `added_to_project_v2` | added to a GitHub project | 3,771 | 2022-03-31 | 2026-12-04 | `actor`→`user` 3,771, `timeline_event`→`issue` 3,277, `timeline_event`→`pull_request` 494 | none |
| `demilestoned` | removed from a milestone (`milestone`) | 2,869 | 2016-06-17 | 2026-11-19 | `actor`→`user` 2,851, `timeline_event`→`issue` 2,774, `timeline_event`→`pull_request` 95 | `milestone` |
| `removed_from_project_v2` | removed from a GitHub project | 579 | 2022-04-01 | 2026-11-08 | `actor`→`user` 579, `timeline_event`→`issue` 529, `timeline_event`→`pull_request` 50 | none |
| `unassigned` | an account was unassigned | 449 | 2016-06-24 | 2026-11-20 | `actor`→`user` 449, `assignee`→`user` 445, `timeline_event`→`issue` 279, `timeline_event`→`pull_request` 170 | none |
| `connected` | linked to an issue or pull request in the Development sidebar | 14 | 2021-04-28 | 2022-09-22 | `actor`→`user` 14, `timeline_event`→`issue` 7, `timeline_event`→`pull_request` 7 | none |
| `issue_type_added` | issue type set | 4 | 2026-07-03 | 2026-09-26 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `converted_from_draft` | created from a draft issue in a GitHub project | 4 | 2024-08-30 | 2024-09-11 | `timeline_event`→`issue` 4, `actor`→`user` 4 | none |
| `disconnected` | that link removed | 2 | 2022-09-20 | 2022-09-20 | `actor`→`user` 2, `timeline_event`→`issue` 1, `timeline_event`→`pull_request` 1 | none |
| `marked_as_duplicate` | marked as a duplicate | 1 | 2026-02-02 | 2026-02-02 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `parent_issue_added` | made a sub-issue of another issue | 1 | 2026-06-03 | 2026-06-03 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `parent_issue_removed` | parent issue removed | 1 | 2026-08-31 | 2026-08-31 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `sub_issue_added` | a sub-issue was added | 1 | 2026-06-03 | 2026-06-03 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |
| `sub_issue_removed` | a sub-issue was removed | 1 | 2026-08-31 | 2026-08-31 | `timeline_event`→`issue` 1, `actor`→`user` 1 | none |

### Code

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `committed` | full variant: a commit of the pull request's final commit list (timed by the commit's metadata, which can predate the push) | 14,751 | 2016-05-02 | 2026-12-04 | `timeline_event`→`pull_request` 14,751, `committer`→`user` 14,751, `timeline_event`→`commit` 14,751 | none |
| `head_ref_force_pushed` | the pull request's branch was force-pushed | 13,558 | 2016-06-29 | 2026-12-04 | `timeline_event`→`pull_request` 13,558, `actor`→`user` 13,558 | `after_sha`, `before_sha`, `commit_id` |
| `head_ref_deleted` | the pull request's branch was deleted | 1,177 | 2016-06-20 | 2026-12-04 | `timeline_event`→`pull_request` 1,177, `actor`→`user` 1,177 | none |
| `pushed` | the pull request's branch was updated, at GitHub's time, from the repository activity list (branches of the repository itself, from the date the list starts). Updates count from the branch's creation, so some come before the pull request was opened, and updates made after it closed are left out. A force-push that the timeline already has stays `head_ref_force_pushed` | 140 | 2023-03-20 | 2026-09-30 | `actor`→`user` 140, `timeline_event`→`pull_request` 140, `head`→`commit` 135 | `after_sha`, `before_sha`, `branch`, `push_type` |
| `head_ref_restored` | the branch was restored | 11 | 2017-06-30 | 2024-02-10 | `timeline_event`→`pull_request` 11, `actor`→`user` 11 | none |
| `base_ref_deleted` | the target branch was deleted | 1 | 2023-02-07 | 2023-02-07 | `timeline_event`→`pull_request` 1, `actor`→`user` 1 | none |

### Links between items

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `cross-referenced` | another issue or pull request mentioned the item (`source` link) | 21,432 | 2016-05-02 | 2026-12-04 | `actor`→`user` 21,343, `source`→`external_issue` 13,436, `timeline_event`→`issue` 12,699, `timeline_event`→`pull_request` 8,733, `source`→`pull_request` 4,744, `source`→`issue` 3,252 | none |
| `referenced` | a commit that mentions the item was pushed (`commit_id`) | 4,297 | 2016-05-06 | 2026-12-01 | `actor`→`user` 4,297, `timeline_event`→`issue` 2,857, `timeline_event`→`pull_request` 1,440, `commit`→`commit` 260 | `commit_id` |

### Coding agent

| Event type | Meaning | Events | First | Last | Links | Attributes |
|---|---|---:|---|---|---|---|
| `copilot_work_started` | GitHub's Copilot coding agent started work on the pull request | 9 | 2025-07-20 | 2026-10-28 | `actor`→`user` 9, `timeline_event`→`pull_request` 9 | none |
| `copilot_work_finished` | the agent finished | 3 | 2025-07-20 | 2025-11-20 | `timeline_event`→`pull_request` 3, `actor`→`user` 3 | none |

`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. GitHub's payload names no account for 317 `subscribed`, 202 `mentioned`, 89 `cross-referenced`, 45 `labeled`, 40 `milestoned`, 18 `demilestoned`, 15 `closed`, 7 `renamed`, 2 `unsubscribed`, 2 `unlabeled`, 1 `reopened` events, which therefore have no `actor` link.

## 7. Event-to-object qualifiers (OCEL `event_object`)

An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). `tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the events in that period and no others.

| Qualifier | Meaning | Object types | Event types | Links |
|---|---|---|---:|---:|
| `timeline_event` | the item whose timeline holds the event (an `issue` or `pull_request` object), and on `committed` events also the commit | `commit`, `issue`, `pull_request` | 49 | 460,937 |
| `actor` | the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed) | `user` | 48 | 430,697 |
| `source` | on `cross-referenced` events: the item that mentioned this one, inside the log (`issue` or `pull_request`) or outside it (`external_issue`) | `external_issue`, `issue`, `pull_request` | 1 | 21,432 |
| `committer` | on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, not a GitHub account) | `user` | 1 | 14,751 |
| `created` | on `created` events: the item itself and its author | `issue`, `pull_request`, `user` | 1 | 13,032 |
| `requested_reviewer` | on `review_requested` and `review_request_removed` events: the account asked to review | `user` | 2 | 12,983 |
| `assignee` | on `assigned` and `unassigned` events: the account assigned or unassigned | `user` | 2 | 10,998 |
| `commit` | full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit | `commit` | 1 | 260 |
| `head` | full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit | `commit` | 1 | 135 |
| `contains` | leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event merges | `commit` | | leak-safe only |

## 8. Object-to-object relations

The relations exist in two forms:

- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps only relations that hold from the moment their source exists (`created`, `committed_by`).
- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.

| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |
|---|---|---|---|---|---:|---:|---:|---|---|
| `requested_reviewer` | `pull_request` → `user` | account asked to review the pull request | `review_requested` | `review_request_removed`, while a request answered by a review ends without a row (GitHub logs no event for it), so pair the request with the reviewer's `reviewed` event | 12,334 | 12,805 | 178 | 2016-12-09 | 2026-12-04 |
| `created` | `external_issue` → `user` | author of the item in the other repository | its opening there (no event of the log) | never | 11,142 | 11,142 | 0 | 2014-07-16 | 2026-12-04 |
| `referenced_by` | `issue` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 8,928 | 8,928 | 0 | 2016-05-03 | 2026-12-04 |
| `assignee` | `pull_request` → `user` | account assigned to the item | `assigned` | `unassigned` | 8,819 | 8,854 | 170 | 2016-05-02 | 2026-12-04 |
| `created` | `pull_request` → `user` | author of the item | the item's `created` event | never | 4,949 | 4,949 | 0 | 2016-05-02 | 2026-12-04 |
| `referenced_by` | `pull_request` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 4,508 | 4,508 | 0 | 2016-05-02 | 2026-12-01 |
| `referenced_by` | `issue` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 3,179 | 3,179 | 0 | 2017-08-15 | 2026-12-04 |
| `referenced_by` | `pull_request` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 2,660 | 2,660 | 0 | 2016-08-11 | 2026-12-04 |
| `assignee` | `issue` → `user` | account assigned to the item | `assigned` | `unassigned` | 1,674 | 1,699 | 275 | 2016-05-03 | 2026-11-27 |
| `created` | `issue` → `user` | author of the item | the item's `created` event | never | 1,567 | 1,567 | 0 | 2016-05-03 | 2026-12-04 |
| `referenced_by` | `pull_request` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,565 | 1,565 | 0 | 2016-07-18 | 2026-12-02 |
| `referenced_by` | `issue` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 592 | 592 | 0 | 2016-06-28 | 2026-11-27 |
| `committed_by` | `commit` → `user` | leak-safe variant: the git identity that committed the commit (the source is the commit) | the earliest merge among the pull requests that list the commit (in the training and test logs, the earliest in that log) | never | leak-safe only | | | | |

In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no commits there). The issue a pull request resolves appears as a `cross-referenced` event of the issue, from the pull request (`source`).

## 9. Event attributes

Event attributes describe the event when it happened. They are read from the timeline event itself, except `author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed` events (from the repository activity list).

| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |
|---|---|---|---:|---:|---|
| `after_sha` | on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after (in the leak-safe variant a pseudonym) | `pushed`, `head_ref_force_pushed` | 144 | 144 |  |
| `author_association` | the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) at extraction time, not at the event | `commented`, `reviewed`, `created`, `line-commented` | 112,955 | 3 | MEMBER (46,374), CONTRIBUTOR (42,907), NONE (23,674) |
| `author_history` | the author's standing as of the event, from earlier events of the log only (added by the release, described below) | `commented`, `reviewed`, `created`, `line-commented` | 112,681 | 4 | maintainer (60,491), contributor (24,317), first-time (19,635), returning (8,238) |
| `before_sha` | on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch head before (in the leak-safe variant a pseudonym) | `pushed`, `head_ref_force_pushed` | 144 | 7 |  |
| `branch` | on `pushed`: the branch updated (`refs/heads/...`) | `pushed` | 140 | 138 | refs/heads/copilot/fix-9bbc0e47-ef75-43bc-968e-058e9fd3d12f (2), refs/heads/pacoxu-patch-1 (2), refs/heads/dependabot/go_modules/github.com/go-git/go-git/v5-5.16.5 (1), refs/heads/dependabot/go_modules/github.com/go-git/go-git/v5-5.11.0 (1), refs/heads/aojea-patch-1 (1) |
| `commit_id` | SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the merge commit, on `reviewed` the commit reviewed (in the leak-safe variant a pseudonym, see below) | `reviewed`, `head_ref_force_pushed`, `referenced`, `merged`, `closed` | 43,286 | 26,144 |  |
| `label` | name of the label added or removed | `labeled`, `unlabeled` | 65,310 | 166 | lifecycle/stale (7,100), lgtm (6,044), cncf-cla: yes (5,011), kind/kep (4,163), approved (3,830) |
| `milestone` | title of the milestone | `milestoned`, `demilestoned` | 9,540 | 44 | v1.21 (429), v1.37 (396), v1.36 (385), v1.35 (381), v1.27 (372) |
| `push_type` | on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push), or `pr_merge` and `merge_queue_merge` (another pull request merged into this branch, directly or through the merge queue) | `pushed` | 140 | 2 | branch_creation (138), push (2) |
| `review_id` | GitHub's id of the review, on `reviewed` and on the `review_dismissed` event that dismissed it | `reviewed`, `review_dismissed` | 21,648 | 21,639 | 194381881 (2), 12525373 (2), 194382092 (2), 196570875 (2), 12569002 (2) |
| `review_state` | the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later dismissal is its own `review_dismissed` event) | `reviewed` | 21,639 | 3 | commented (19,251), approved (1,865), changes_requested (523) |
| `state_reason` | why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ... | `closed`, `reopened` | 620 | 3 | not_planned (351), reopened (268), duplicate (1) |
| `title_from` | on `renamed`: the title before | `renamed` | 1,969 | 1,924 |  |
| `title_to` | on `renamed`: the title after | `renamed` | 1,969 | 1,935 |  |

PyStack't also declares `author_association` for 46 event types where GitHub gives no value, and their OCEL tables have no such column.

**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the author's standing in the repository as of the event, from earlier events of the log only: `maintainer` (acted on someone else's item with triage or write access before), `contributor` (authored a pull request merged before), `returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it shows nothing of later events. Events of the account `ghost`, which stands for every deleted account, have none. Values on `created`, `commented`, `reviewed` and `line-commented`: maintainer 60,491, contributor 24,317, first-time 19,635, returning 8,238, None 274.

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

Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the 4,949 pull requests as cases, each from its opening to its last closing (113 still open at the end of data, which are dropped):

1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training set. It drops the 240 pull requests (4.8%) open longer than 300.6 days.
2. Cases that start in the last 300.6 days before the end of data (2026-12-04), from 2026-02-07, are dropped (495): which of them will be complete is not certain. The pull requests still open at the end of data that started earlier are dropped too (0).
3. The separation time, 2024-08-19 12:21 UTC, is the start of the last 20% of the remaining cases.
4. Training: the 3,321 pull requests completed before the separation. Test: the 893 still running at the separation or started after it (50 started before it, with their earlier events in the test log).

The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes that end between the separation and the start of the end window (2024-08-19 12:21 to 2026-02-07 08:21 UTC) are evaluated.

Each log keeps only its own period and its own cases:

- **Events.** The training log holds the events before the separation (274,856), the test log those up to the end of data (239,146). Both hold the events linked to one of their cases, and the events of issues linked to no other pull request.
- **Event-to-object links** go with their events (583,699 and 497,833).
- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), kept when their source is one of the log's cases, one of their commits or one of its issues (10,821 and 4,410). A pull request outside the cases appears only in cross-references between it and a case: as the `source` of a case's `cross-referenced` event, or as the item (`timeline_event`) of a `cross-referenced` event whose source is a case (training log: 91, test log: 43). It has none of its other events and relations, so take the cases from `train.cases.csv`, not from the pull requests of the log. The dated history of every relation of its cases and issues up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` (39,092 and 22,518 rows).
- **Objects** are those the kept links reach (21,662 and 17,689), with their attribute values up to the log's end.
- **Commits** are timed at the earliest merge in the log that lists them. In the leak-safe log that merge can be of an item the split leaves out (a dropped case, or a training case for the test log), which the log does not show. Such a commit is timed at its first link in the log instead: 0 in the training log and 0 in the test log.
- **Ids.** Each log numbers its objects anew from 1, by the time of their initial row, then its events, by time, and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it leaves out. `cases.csv` gives the ids of the leak-safe log, and `train.cases.csv` and `test.cases.csv` those of each log. A log cut with `split.py window` has ids of its own too, so match its cases to `cases.csv` by `number`.
- **Checks.** split.json holds the checks of both cuts and of the two sets against the DuckDB file. The build of the package fails unless these pass, and unless the leak audit and PM4Py's OCEL 2.0 checks pass on both logs and both variants.
- **In both logs** (with other ids in each). The events of issues before the separation are in both logs, since both logs start at the beginning of the data, and so is an event that links a training case and a test case, with the objects these reach (`subscribed` 33,468, `commented` 32,335, `mentioned` 25,447, `labeled` 9,606, `unlabeled` 6,108, `cross-referenced` 5,872, `milestoned` 2,534, `project_v2_item_status_changed` 2,190, `demilestoned` 2,067, `referenced` 1,894, `added_to_project_v2` 1,407, `assigned` 1,313, `closed` 1,253, `created` 1,196, `removed_from_project_v2` 436, `renamed` 348, `reopened` 295, `unassigned` 206, `unsubscribed` 147, `comment_deleted` 8, `connected` 7, `transferred` 3, `pinned` 1, `unpinned` 1, `disconnected` 1). Objects in both: 5,138 `external_issue`, 2,817 `user`, 1,196 `issue`, 38 `pull_request`.
- **Which cases each set holds.** A case of either log closed within 300.6 days, so pull requests that stay open longer, most of them never merged, are in neither log: results on the split describe pull requests that close within that time.

**A hidden test set.** Only `train.*` holds nothing after the separation, apart from the values that `tables/leaking-fields.csv` marks kept: values at extraction of accounts, teams and the items outside the log that identify them, the account `ghost` (which shows that an account was deleted later), and closings without an actor (which can show that no reopening followed up to the extraction). Everything else shows the test period or its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their `tables/`. A challenge that withholds the test set gives participants `train.*` (with `train.cases.csv`) only. Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it (and gives ids of its own, so cases are matched by `number`). A per-case prefix that only deletes events would leave commit objects and `committed_by` rows that start at the merge.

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

`kubernetes.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives its rows again with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys). The release stores them in id order, which a new export does not.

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
the leak-safe variant does with each: it removes or replaces them, apart from a few that it keeps (the last items
below). In the full variant:

- `author_association` (on `created`, `commented`, `reviewed`, `line-commented` and `commit-commented`) is GitHub's
  value at extraction time, not at the event: a newcomer whose pull request was merged shows `CONTRIBUTOR` on it. Use `author_history`, computed as of the event, which
  both variants hold.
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

In both variants:

- Items still open at extraction are in the log, and their traces are still running (right-censored).
- User and team attribute values are current values, timed at the account creation date (teams at 1970-01-01).
- GitHub shows every deleted account as one account, `ghost` (id 10137). The events of an account deleted later link
  `ghost`, which shows the deletion from the event's time on. These events have no `author_history`, since `ghost`
  pools the histories of all deleted accounts.
- An object is known from the time of its initial row, while the OCEL `object` table lists every object without time.
  In the leak-safe variant a commit object starts at the merge that lists it, and the SHAs in event attributes
  (`commit_id`, `before_sha`, `after_sha`) are pseudonyms (`sha-1`, `sha-2`, ..., numbered in the order in which they
  first appear): equal SHAs have equal pseudonyms, but no pseudonym matches a commit object.
- If GitHub has no event for an item's closing, a `closed` event is added at the item's closing time, without an
  actor, and it is always the item's last closing. Only a few of GitHub's own closings lack an actor, so a closing
  without an actor can tell that the item is not reopened. Leave such closings out when predicting reopenings.
- Events in the same second have no reliable order, for example `merged` and `closed`.
- Event attributes describe the event when it happened. They come from the timeline event itself, except
  `author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the
  item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed`
  events (from the repository activity list).
- `pushed` events cover the branches of the repository itself (not forks), from the date the repository activity list
  starts, which is the time of the first `pushed` event. Updates count from the branch's creation, so updates made
  before the opening of a pull request are linked to it and show at their time that a pull request will be opened from
  the branch. Both variants keep them as the pull request's own branch work.
- An issue made from a draft issue in a GitHub project (`converted_from_draft`) is linked to the draft's earlier events
  in the project, such as its addition (`added_to_project_v2`), which show at their time that an issue will be opened
  from the draft. Both variants keep them as the issue's own history.

