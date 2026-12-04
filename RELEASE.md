# The release: how the logs were extracted, their two variants, and how they were checked

*This document is for anyone who uses the packages. It explains how the logs were extracted, what each variant holds, every way in which the full log shows something before it was known, what the leak-safe variant does about it, and how each claim was checked. The numbers come from the packages built from these extractions (`scripts/run.py <log>/data --mode existing`).*

## 1. What is in a package

Each log is released twice, and each variant comes in two formats: a DuckDB file in PyStack't's Stack't format, which PyStack't can load and export again, and the OCEL 2.0 file exported from it by PyStack't. The full variant is PyStack't's output with one added attribute, `author_history` (the author's standing as of each event), and serves discovery, description and further exports. The leak-safe variant is the same log without anything that shows something before it was known, and serves prediction, any analysis of what was known when, and the training and test logs.

| | Camunda Modeler, `full/` | Camunda Modeler, `leak-safe/` | Kubernetes, `full/` | Kubernetes, `leak-safe/` |
|---|---:|---:|---:|---:|
| Events | 130,323 | 124,329 | 443,332 | 429,849 |
| Objects | 15,034 | 13,611 | 38,099 | 34,144 |
| Event-to-object links | 287,633 | 271,360 | 945,054 | 913,783 |
| Object-to-object rows in the OCEL file (undated) | 24,882 | 12,636 | 61,865 | 27,085 |

The ids of the full variant are PyStack't's, in extraction order, and those of the leak-safe variant are numbered anew in time order. The leak-safe variant also holds `split/`, a training and a test log made by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases (§6). Each variant has its own `tables/` keyed to its own ids: work items, bots, the dated history of every object-to-object relation, and every event-to-object link with its time. The package's `DATA_DICTIONARY.md` lists every type, attribute and qualifier with counts, and every difference between the variants.

## 2. How the logs were extracted

The logs were extracted live with a changed PyStack't, on branch `extraction-speed-and-richer-events` of [`repos/pystackt`](repos/pystackt) (commit `f605a26`, with 38 offline tests). The changes send fewer requests, keep more of each event (labels, review states as submitted, cross-reference sources, milestones, dated titles, branch updates), handle deleted accounts, make one commit object per commit, link cross-references, and give an OCEL 2.0 export that tools load.

| | Camunda Modeler | Kubernetes enhancements |
|---|---|---|
| Collected | 3 December 2026, 17:26 to 19:31 UTC, 1.18 s per item | 4 December 2026, 07:18 to 09:35 UTC, 1.25 s per item |
| Items | 6,336 (3,554 issues and 2,782 pull requests), 619 of them open | 6,513 (1,565 issues and 4,948 pull requests), 432 of them open |
| Skipped after an error | none | none |
| Branch updates | 2,958 `pushed` events on 1,515 of the 1,580 pull requests opened since the list starts | 140 `pushed` events on 138 of the 2,087 pull requests opened since the list starts |

Every item is extracted in any state, so that open items are part of the log. GitHub's issue listing leaves out some items that it returns when asked by number (2 in the Camunda Modeler and 20 in Kubernetes when they were extracted), so every number missing from the listing is requested. The log is built directly from this extraction. Every GitHub response that PyStack't reads is also recorded, with the fields it uses, in `<log>/data/source.json.gz`, and the integrity check compares every item's events with it (§5). The run, the PyStack't commit and PyStack't's summary are in `<log>/data/manifest.json`. The time an extraction takes is set by GitHub's response times (0.7 to 2.2 s per request) and by its limit of 5,000 requests per hour, not by the local CPU.

Four limits remain:

- **Branch updates** come from GitHub's repository activity list, which starts on 7 March 2023 for the Camunda Modeler and on 20 March 2023 for Kubernetes, and covers only the repository's own branches. Pull requests from forks and older ones get no `pushed` events. The leak-safe variant does not need them, since it links the commits of a merged pull request from its merge.
- **Timeline reviews leave out inline-only comment replies**, so review counts per pull request are lower than those of GitHub's review list (89 against 131 on 40 pull requests of the Camunda Modeler, checked on 1 December 2026). Whether and when the person asked answered is almost unaffected: one first review was missing on those 40 pull requests.
- **Account attributes** (`login`, `type`, `url`) are values at extraction, as GitHub keeps no history of them (§4).
- **Other links between items** are events without the other item. PyStack't links cross-references to the item that made them, but `connected` and `disconnected` (an issue and a pull request linked in GitHub's development panel), sub-issue and parent-issue events, blocking events and duplicate marks keep only the event, and issue-type events keep no type name. They are rare: 201 events in the Camunda Modeler log and 23 in the Kubernetes log.

## 3. What 'leak' means here

A field leaks when it shows, at some time, something that was not known at that time: a value recorded at extraction but stamped earlier, an event or link whose presence depends on what happened later, or an order or id that reflects the item's future. Any analysis that cuts the log at a moment, such as a prediction at 48 hours or a training log ending at a date, inherits such a field as information from the future. The full variant keeps these fields and lists them in `tables/leaking-fields.csv`, and the leak-safe variant removes each one.

## 4. The leaks, their evidence, and what the leak-safe variant does

The evidence is from the Camunda Modeler log.

| # | Where | What it shows too early | Evidence | Leak-safe variant |
|---|---|---|---|---|
| 1 | `author_association` on `created`, `commented`, `reviewed` | GitHub's value at extraction: a newcomer whose pull request was merged shows `CONTRIBUTOR` on that pull request | of the pull requests whose author shows `NONE`, 2% were merged, against 32% of first pull requests by their history | removed, while `author_history` (computed as of each event from earlier events) stays in both |
| 2 | `committed` events and the times of commit objects | git metadata: a commit can be dated before the push, and rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start | 2,656 `committed` events on 1,596 pull requests (57% of those with commits) are dated before the pull request was opened, up to 811 days | `committed` events removed. A merged pull request is linked to its commits from its `merged` event (`contains`), the commit objects start there, and the git date stays as the attribute `committer_date`. The commits of pull requests never merged are only in the full variant, because a commit list shown at a closing would tell a final closing from one that is reopened later |
| 3 | the OCEL `object_object` table | OCEL 2.0 has no time on these relations, so every review request, assignment and cross-reference ever made looks as if it held from the start | 27,525 dated rows, 1,948 of them removals, become 24,882 undated triples, and the dated history recovered from the events matches the DuckDB history entry for entry | only `created` and `committed_by`, which hold from the start, stay. The dated history is in the events and in `tables/object-relations-dated.csv` |
| 4 | links from `pushed` (`head`) and `referenced` (`commit`) events to commit objects | the link exists only when the commit survived into a final commit list, so its absence tells that the branch was rewritten later | 1,235 `head` and 1,500 `commit` links | links removed, while the SHAs stay as attributes (`after_sha`, `before_sha`, `commit_id`) |
| 5 | `external_issue` `title`, `state`, `closed_at`, `merged_at` | values at extraction of items outside the log | `title` 1,862, `state` 1,862, `closed_at` 1,754, `merged_at` 1,220 values | removed |
| 6 | export copies inside the DuckDB file | PyStack't leaves its OCEL and PromG export schemas in the file | none needed | not shipped in either variant |
| 7 | ids and the stored order of rows | PyStack't numbers every row from one counter while it works through the items one by one, so the ids of an item form one block whose size is its whole history | rank correlation 0.982 between the gap to the next item's first event id and the item's number of events | every row numbered anew in time order, and every table of the DuckDB and the OCEL file stored in id order |

PyStack't records three other values as they were known, so they need no fix. Titles are dated by their renames, review states are those at submission (GitHub shows a review dismissed later as `dismissed`, and the later `review_dismissed` event carries the earlier state), and branch updates made after a pull request closed are not assigned to it. The leak audit (§5) checks that each stays so.

Two kinds of values are kept on purpose, in both variants:

- **Account attributes** (`login`, `type`, `url`) are current values. We found no outcome information in them: none of the 924 GitHub accounts lacks attributes, and the login `Copilot` belongs to two ids.
- **Branch updates before the opening** of a pull request are branch work that is known once the pull request exists.

## 5. How the claims were checked

| Check | What it proves | Result |
|---|---|---|
| Integrity (`validate.py integrity`) | ids unique within and across tables, no dangling reference, no missing time, the OCEL file holds exactly the events, objects and links of the DuckDB file, and every item's events match the recorded payloads (activity and time) | passed |
| Dated history (`validate.py history`) | the dated history of review requests, assignments and cross-references, recovered from the OCEL events and their links, equals the DuckDB history entry by entry | all recovered: 25,663 dated rows in the Camunda Modeler, 51,851 in Kubernetes |
| Commit links (`checks.commits` of the variants step) | the leak-safe `contains` links equal the full variant's (pull request, commit) pairs of merged pull requests, `committed_by` equals the full variant's committers, commit attributes are timed at the first merge, and every event type other than `committed` is unchanged | passed |
| Renumbering (`checks.renumbering`) | a fingerprint of the content that does not depend on ids (objects with their attribute histories, events with their attributes and links, relations, each object's links) is the same before and after, and no event or object has an id above that of a later one | passed: same content, 0 events and 0 objects out of time order |
| Dated relations (`checks.dated_relations_unmatched`) | every dated relation of the full variant reaches the leak-safe table | 0 unmatched |
| Leak audit (`leaksafe.py audit`) | one check per leak of §4, plus titles without their history, review states shown as `dismissed`, branch updates made while closed, commits timed before any event links them, and closings whose links differ by whether they are final, on every OCEL and DuckDB file of the package, the training and test logs included | 0 findings in the leak-safe files, and every finding in the full variant a listed one |
| PM4Py 2.7.11.12 | the 24 OCEL 2.0 relational checks and a strict import of both variants and both split logs, whose events, event-to-object links, objects and object-to-object relations must equal the stored rows, less the objects that no event links to and their relations (PM4Py's importer leaves these out) | all pass. Left out by PM4Py's importer: full/modeler.ocel.sqlite: 44 objects and 46 relations, leak-safe/modeler.ocel.sqlite: 92 objects and 4,484 relations, full/kubernetes.ocel.sqlite: 1,084 objects and 1,142 relations, leak-safe/kubernetes.ocel.sqlite: 1,828 objects and 10,573 relations |
| Loading examples | the package's SQL and PM4Py examples on both variants | all run |

## 6. The training and test logs

The leak-safe variant's `split/` is made by `scripts/release/split.py split`, following Weytjens and De Weerdt (2022) with pull requests as cases. A case runs from its opening to its last closing. The paper's code ends a case at its last event, but 99% of the Modeler's pull requests have later events, such as a branch deletion or a cross-reference years later. A pull request still open at the end of the log runs to the log's last event.

| Step | Rule | Camunda Modeler | Kubernetes |
|---|---|---|---|
| 1 | drop the longest cases, at most 5% of them, at the cutoff that gives the largest training set | 96 of 2,782 pull requests (3.5%), open longer than 34.1 days | 246 of 4,948 pull requests (5.0%), open longer than 300.3 days |
| 2 | drop the cases that start in the end window, the last period before the end of data as long as the cutoff, since 'we cannot be 100% certain which cases are completed', and the pull requests still open | 44 (end window from 30 October 2026 to 3 December 2026), and 29 open | 494 (end window from 6 February 2026 to 4 December 2026), and 119 open |
| 3 | separation time: the start of the last 20% of the remaining cases | 26 September 2025, 09:27 UTC | 16 August 2024, 15:24 UTC |
| 4 | training: the cases completed before the separation, test: the cases still running at the separation or started after it, from their start | 2,110 and 532 (3 of them started before the separation) | 3,316 and 892 (50 of them started before the separation) |

| | Modeler, training log | Modeler, test log | Kubernetes, training log | Kubernetes, test log |
|---|---:|---:|---:|---:|
| Events | 36,026 | 12,564 | 145,223 | 43,272 |
| Objects | 6,927 | 1,917 | 14,796 | 4,668 |
| Event-to-object links | 83,447 | 28,414 | 317,444 | 95,081 |
| Object-to-object rows | 5,421 | 1,475 | 9,511 | 2,839 |

Each log holds the events linked to its own cases within its own period: the training log up to the separation, and the test log up to the end of data, so that every outcome can be read from it. As in the paper, only test prefixes that end between the separation and the start of the end window are evaluated, since earlier prefixes would miss the training cases still running and later ones the cases that start in the end window. Each log also holds the relations of its cases and their commits, and the objects these reach, with attribute values up to the log's end. The checks of both cuts, in `split.json`, and the leak audit pass for both logs. The package's `DATA_DICTIONARY.md` (§11) gives the details.

Three properties of the split matter for its use:

- **Events in both logs.** An event that links a training case and a test case, a cross-reference between them, is in both logs, with the objects it reaches. Objects that both periods use are in both logs, each with its values up to that log's end. In the Camunda Modeler, 44 objects and no events are in both logs, in Kubernetes 625 objects and 11 events (`in_both_logs` in `split.json`).
- **The cases each set holds.** A case of either log closed within the cutoff, so the pull requests that stay open longer, mostly abandoned, are in neither log. Results on the split describe pull requests that close within that time.
- **What shows the test period.** Only `train.*` and `train.cases.csv` hold nothing after the separation. The test log, `cases.csv`, `split.json` and both whole variants with their tables show the test period or its outcomes. Test prefixes for any time are cut with `split.py window`, since deleting events alone would leave commit objects that start at the merge.

## 7. Reproduce

```bash
# variants, training and test logs, package and its checks (offline)
python -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results --pm-python <python with pm4py>
python -B scripts/run.py kubernetes/data --mode existing --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python <python with pm4py>
# a new live extraction (needs a GitHub token), followed by the same steps
python -B scripts/run.py <new folder> --mode live --repo camunda/camunda-modeler --name modeler --release <release folder> --results <results folder> --pm-python <python with pm4py>
```
