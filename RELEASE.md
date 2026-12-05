# The release: how the logs were extracted, their two variants, and how they were checked

*This document is for anyone who uses the packages. It explains how the logs were extracted, what each variant holds, every way in which the full log shows something before it was known, what the leak-safe variant does about it, and how each claim was checked. The numbers come from the packages built from these extractions (`scripts/run.py <log>/data --mode existing`).*

## 1. What is in a package

Each log is released twice, and each variant comes in two formats: a DuckDB file in PyStack't's Stack't format, which PyStack't can load and export again, and the OCEL 2.0 file exported from it by PyStack't. The full variant is PyStack't's output with one added attribute, `author_history` (the author's standing as of each event), and serves discovery, description and further exports. The leak-safe variant is the same log with the fields that show something before it was known removed or replaced, apart from a few that it keeps and lists (§4), and serves prediction, any analysis of what was known when, and the training and test logs.

| | Camunda Modeler, `full/` | Camunda Modeler, `leak-safe/` | Kubernetes, `full/` | Kubernetes, `leak-safe/` |
|---|---:|---:|---:|---:|
| Events | 130,384 | 124,389 | 452,702 | 437,951 |
| Objects | 15,045 | 13,620 | 39,555 | 34,408 |
| Event-to-object links | 287,769 | 271,492 | 965,225 | 930,172 |
| Object-to-object rows in the OCEL file (undated) | 24,904 | 12,644 | 61,917 | 27,202 |

The ids of the full variant are PyStack't's, in extraction order, and those of the leak-safe variant are numbered anew in time order. The leak-safe variant also holds `split/`, a training and a test log made by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases (§6), each numbering its objects and events anew from 1. Issues and pull requests are objects of two types, `issue` and `pull_request`. Each variant has its own `tables/` keyed to its own ids: bots, the dated history of every object-to-object relation, and every event-to-object link with its time. The package's `DATA_DICTIONARY.md` lists every type, attribute and qualifier with counts, and every difference between the variants.

## 2. How the logs were extracted

The logs were extracted live with a changed PyStack't, on branch `extraction-speed-and-richer-events` of [`repos/pystackt`](repos/pystackt) (commit `57e3858`, with 65 offline tests). The changes send fewer requests, keep more of each event (labels, review states as submitted, cross-reference sources, milestones, dated titles, branch updates), handle deleted accounts, make one commit object per commit, keep issues and pull requests apart as two object types, link cross-references, complete the timelines that GitHub cuts, and give an OCEL 2.0 export that tools load.

| | Camunda Modeler | Kubernetes enhancements |
|---|---|---|
| Collected | 4 December 2026, 21:39 to 22:58 UTC, 0.74 s per item | 4 December 2026, 22:58 UTC, to 5 December 2026, 01:36 UTC, 1.45 s per item |
| Items | 6,338 (3,554 issues and 2,784 pull requests), 618 of them open | 6,516 (1,567 issues and 4,949 pull requests), 435 of them open |
| Skipped after an error | none | none |
| Branch updates | 2,959 `pushed` events on 1,516 of the 1,582 pull requests opened since the list starts | 140 `pushed` events on 138 of the 2,088 pull requests opened since the list starts |
| Timelines completed past GitHub's limit | none (0 items with at least 200 listed issue events checked) | 74 items, 8,034 events added, and 1,267 commits past the 250 listed on 3 pull requests |
| Closings added from GitHub's closing time | 2 | 0 |

Every item is extracted in any state, so that open items are part of the log. GitHub's issue listing leaves out some items that it returns when asked by number (2 in the Camunda Modeler and 20 in Kubernetes in the extractions of 3 and 4 December 2026, before these), so every number missing from the listing is requested. The log is built directly from this extraction. Every GitHub response that PyStack't reads is also recorded, with the fields it uses, in `<log>/data/source.json.gz`, and the integrity check compares every item's events with it (§5). The run, the PyStack't commit and PyStack't's summary are in `<log>/data/manifest.json`. The time an extraction takes is set by GitHub's response times (0.7 to 2.2 s per request) and by its limit of 5,000 requests per hour, not by the local CPU.

GitHub lists at most 310 issue events per item (labels, mentions, subscriptions, closings and the like, while comments, reviews and cross-references are listed in full). PyStack't completes the timeline of every item with at least 200 listed issue events from GraphQL's timeline filtered by event type, and adds the events that the listing lacks at their place in time, from REST by id or, for mentions and subscriptions, from GraphQL. GitHub also lists at most 250 commits of a pull request, so a pull request whose timeline lists 250 gets the others from the comparison of its base and head. GitHub also shows a few items as closed whose timeline ends open. Such an item gets a `closed` event at GitHub's closing time, without an actor, marked `inferred_from` in the full variant. The type of an item is read at extraction. GitHub can turn an issue into a pull request, which would make it a `pull_request` from its opening, but pull request ids, which come from one sequence, show that no pull request of either repository was made that way.

Four limits remain:

- **Branch updates** come from GitHub's repository activity list, which starts on 7 March 2023 for the Camunda Modeler and on 20 March 2023 for Kubernetes, and covers only the repository's own branches. Pull requests from forks and older ones get no `pushed` events. The leak-safe variant does not need them, since it links the commits of a merged pull request from its merge.
- **Timeline reviews leave out inline-only comment replies**, so review counts per pull request are lower than those of GitHub's review list (89 against 131 on 40 pull requests of the Camunda Modeler, checked on 1 December 2026). Whether and when the person asked answered is almost unaffected: one first review was missing on those 40 pull requests.
- **Account and team attributes** (`login`, `type`, `url`, and a team's `name`, `slug`, `privacy`) are values at extraction, as GitHub keeps no history of them (§4).
- **Other links between items** are events without the other item. PyStack't links cross-references to the item that made them, but `connected` and `disconnected` (an issue and a pull request linked in GitHub's development panel), sub-issue and parent-issue events, blocking events and duplicate marks keep only the event, and issue-type events keep no type name. They are rare: 201 events in the Camunda Modeler log and 25 in the Kubernetes log.

## 3. What 'leak' means here

A field leaks when it shows, at some time, something that was not known at that time: a value recorded at extraction but stamped earlier, an event or link whose presence depends on what happened later, or an order or id that reflects the item's future. Any analysis that cuts the log at a moment, such as a prediction at 48 hours or a training log ending at a date, inherits such a field as information from the future. The full variant keeps these fields and lists them in `tables/leaking-fields.csv`, and the leak-safe variant removes or replaces each one, apart from the few it keeps (end of §4).

## 4. The leaks, their evidence, and what the leak-safe variant does

The evidence is from the Camunda Modeler log.

| # | Where | What it shows too early | Evidence | Leak-safe variant |
|---|---|---|---|---|
| 1 | `author_association` on `created`, `commented`, `reviewed` | GitHub's value at extraction: a newcomer whose pull request was merged shows `CONTRIBUTOR` on that pull request | of the pull requests whose author shows `NONE`, 2% were merged, against 32% of first pull requests by their history | removed, while `author_history` (computed as of each event from earlier events) stays in both |
| 2 | `committed` events and the times of commit objects | git metadata: a commit can be dated before the push, and rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start | 2,657 `committed` events on 1,597 pull requests (57% of those with commits) are dated before the pull request was opened, up to 811 days | `committed` events removed. A merged pull request is linked to its commits from its `merged` event (`contains`), the commit objects start there, and the git date stays as the attribute `committer_date`. The commits of pull requests never merged are only in the full variant, because a commit list shown at a closing would tell a final closing from one that is reopened later |
| 3 | the OCEL `object_object` table | OCEL 2.0 has no time on these relations, so every review request, assignment and cross-reference ever made looks as if it held from the start | 27,547 dated rows, 1,948 of them removals, become 24,904 undated triples, and the dated history recovered from the events matches the DuckDB history entry for entry | only `created` and `committed_by`, which hold from the start, stay. The dated history is in the events and in `tables/object-relations-dated.csv` |
| 4 | links from `pushed` (`head`) and `referenced` (`commit`) events to commit objects, and the SHAs in event attributes (`commit_id`, `before_sha`, `after_sha`) | the link exists only when the commit survived into a final commit list, and a SHA matches a commit object only then, so either tells that the branch was not rewritten later | 1,236 `head` and 1,500 `commit` links, and 32,297 SHA values of 17,455 commits | links removed, and the SHAs replaced by pseudonyms (`sha-1`, `sha-2`, ..., numbered in the order in which they first appear), which keep equal SHAs equal but match no commit object |
| 5 | `external_issue` `title`, `state`, `closed_at`, `merged_at`, and `inferred_from` on `closed` | values at extraction: of items outside the log, and the mark of a closing added from the item's state at extraction, which is always the item's last closing | `title` 1,868, `state` 1,868, `closed_at` 1,760, `merged_at` 1,224, `inferred_from` 2 values | removed |
| 6 | export copy inside the DuckDB file | PyStack't leaves its OCEL export schema in the file | none needed | not shipped in either variant |
| 7 | ids and the stored order of rows | PyStack't numbers every row from one counter while it works through the items one by one, so the ids of an item form one block whose size is its whole history | rank correlation 0.981 between the gap to the next item's first event id and the item's number of events | every row numbered anew in time order, and every table of the DuckDB and the OCEL file stored in id order |

PyStack't records three other values as they were known, so they need no fix. Titles are dated by their renames, review states are those at submission (GitHub shows a review dismissed later as `dismissed`, and the later `review_dismissed` event carries the earlier state), and branch updates made after a pull request closed are not assigned to it. The leak audit (§5) checks that each stays so.

Five kinds of values are kept on purpose, in both variants. `tables/leaking-fields.csv` marks them `kept`, and the leak audit counts them:

- **Account and team attributes** (`login`, `type`, `url`, and a team's `name`, `slug`, `privacy`) are current values, and so are the `repository`, `number` and `url` that identify an `external_issue`. We found no outcome information in them: none of the 925 GitHub accounts lacks attributes, and the login `Copilot` belongs to two ids.
- **Branch updates before the opening** of a pull request. Updates count from the branch's creation, so an update made before the pull request was opened is linked to it, which shows at the update's time that a pull request will be opened from the branch. They are kept as the pull request's own branch work: 1,987 of the 2,959 `pushed` events in the Camunda Modeler, 88 of the 140 `pushed` events in Kubernetes.
- **Events of a draft issue before the opening** of the issue made from it. An issue can be made from a draft issue in a GitHub project (`converted_from_draft`), and the draft's earlier events in the project, such as its addition (`added_to_project_v2`), are linked to the issue, which shows at their time that an issue will be opened from the draft. They are kept as the issue's own history: none in the Camunda Modeler, 4 `added_to_project_v2` in Kubernetes.
- **The account `ghost`** (id 10137), which GitHub shows for every deleted account. The events of an account deleted later link it from their time on, which shows the deletion. The events stay, since they happened, but have no `author_history`, because `ghost` pools the histories of all deleted accounts: 355 `actor`, 10 `created` links in the Camunda Modeler, 222 `actor`, 96 `created` links in Kubernetes.
- **Closings without an actor.** A closing that GitHub has no event for is added at the item's closing time, without an actor (2 in the Camunda Modeler, 0 in Kubernetes), and is always the item's last closing. Only a few of GitHub's own closings lack an actor, so a closing without an actor can tell that the item is not reopened: 4 of 4 closings without an actor are final, against 97% of all closings in the Camunda Modeler, 13 of 15 closings without an actor are final, against 91% of all closings in Kubernetes. They are kept, since the items were closed then. Leave them out when predicting reopenings.

## 5. How the claims were checked

| Check | What it proves | Result |
|---|---|---|
| Integrity (`validate.py integrity`) | ids unique within and across tables, no dangling reference, no missing time, the OCEL file holds exactly the events, objects and links of the DuckDB file, every item's events match the recorded payloads (activity and time), and every item's object type matches GitHub's | passed |
| Dated history (`validate.py history`) | the dated history of review requests, assignments and cross-references, recovered from the OCEL events and their links, equals the DuckDB history entry by entry | all recovered: 25,679 dated rows in the Camunda Modeler, 51,929 in Kubernetes |
| Commit links (`checks.commits` of the variants step) | the leak-safe `contains` links equal the full variant's (pull request, commit) pairs of merged pull requests, `committed_by` equals the full variant's committers, commit attributes are timed at the first merge, and every event type other than `committed` is unchanged | passed |
| Renumbering (`checks.renumbering`) | a fingerprint of the content that does not depend on ids (objects with their attribute histories, events with their attributes and links, relations, each object's links) is the same before and after, and no event or object has an id above that of a later one | passed: same content, 0 events and 0 objects out of time order |
| Export (`checks.export`) | each OCEL file holds as many events, objects, distinct event-to-object and object-to-object triples, and event attribute values as the DuckDB file it was exported from | passed: the same counts on both sides |
| Dated relations (`checks.dated_relations_unmatched`) | every dated relation of the full variant reaches the leak-safe table | 0 unmatched |
| Leak audit (`leaksafe.py audit`) | one check per leak of §4, SHAs in event attributes and closings added at extraction included, plus titles without their history, review states shown as `dismissed`, branch updates made while closed, commits timed before any event links them, closings whose links differ by whether they are final, events linked to their item before its opening (other than branch updates and the events of a draft issue) and SHAs in the columns that only the DuckDB files have, on every OCEL and DuckDB file of the package, the training and test logs included, and the counts of the values kept on purpose | 0 findings in the leak-safe files, and every finding in the full variant a listed one |
| Split (the checks in `split.json`) | in each cut: every event within its period, no item opened and no object row at or after its end, the relations equal those active in the period, no commit timed before its first link, the events of other pull requests only cross-references with a case, ids and stored order in time order, keys and integrity. And the two sets against the DuckDB file: each case listed once, every training case closed for the last time before the separation, every test case at or after it | passed |
| PM4Py 2.7.11.12 | the 24 OCEL 2.0 relational checks and a strict import of both variants and both split logs, whose events, event-to-object links, objects and object-to-object relations must equal the stored rows, less the objects that no event links to and their relations (PM4Py's importer leaves these out) | all pass. Left out by PM4Py's importer: full/modeler.ocel.sqlite: 44 objects and 46 relations, leak-safe/modeler.ocel.sqlite: 92 objects and 4,484 relations, full/kubernetes.ocel.sqlite: 1,083 objects and 1,141 relations, leak-safe/kubernetes.ocel.sqlite: 1,838 objects and 10,685 relations |
| Loading examples | the package's SQL and PM4Py examples on both variants | all run |

## 6. The training and test logs

The leak-safe variant's `split/` is made by `scripts/release/split.py split`, following Weytjens and De Weerdt (2022) with pull requests as cases. A case runs from its opening to its last closing. The paper's code ends a case at its last event, but 99% of the Modeler's pull requests have later events, such as a branch deletion or a cross-reference years later. A pull request still open at the end of the log runs to the log's last event.

| Step | Rule | Camunda Modeler | Kubernetes |
|---|---|---|---|
| 1 | drop the longest cases, at most 5% of them, at the cutoff that gives the largest training set | 94 of 2,784 pull requests (3.4%), open longer than 35.0 days | 240 of 4,949 pull requests (4.8%), open longer than 300.6 days |
| 2 | drop the cases that start in the end window, the last period before the end of data as long as the cutoff, since 'we cannot be 100% certain which cases are completed', and the pull requests still open | 45 (end window from 30 October 2026 to 4 December 2026), and 0 still open (the 29 open at the end of data are among the cases dropped) | 495 (end window from 7 February 2026 to 4 December 2026), and 0 still open (the 113 open at the end of data are among the cases dropped) |
| 3 | separation time: the start of the last 20% of the remaining cases | 26 September 2025, 13:30 UTC | 19 August 2024, 12:21 UTC |
| 4 | training: the cases completed before the separation, test: the cases still running at the separation or started after it, from their start | 2,113 and 532 (3 of them started before the separation) | 3,321 and 893 (50 of them started before the separation) |

| | Modeler, training log | Modeler, test log | Kubernetes, training log | Kubernetes, test log |
|---|---:|---:|---:|---:|
| Events | 95,426 | 83,795 | 274,856 | 239,146 |
| Objects | 10,749 | 7,654 | 21,662 | 17,689 |
| Event-to-object links | 208,191 | 178,063 | 583,699 | 497,833 |
| Object-to-object rows | 8,525 | 5,030 | 10,821 | 4,410 |

Each log holds the events linked to its own cases within its own period: the training log up to the separation, and the test log up to the end of data, so that every outcome can be read from it. Each log also holds, as context, the events of issues that link no other pull request, since the paper's logs have one object type. A pull request outside the cases appears only in a cross-reference between it and a case, as its `source` or as the item it is recorded on, so take the cases from `train.cases.csv`, not from the pull requests of the log. Each log numbers its objects anew from 1, then its events, both in time order, and its SHA pseudonyms, so that neither says anything of the rows it leaves out (`train.cases.csv` and `test.cases.csv` give each log's cases with their ids). As in the paper, only test prefixes that end between the separation and the start of the end window are evaluated, since earlier prefixes would miss the training cases still running and later ones the cases that start in the end window. Each log also holds the relations of its cases, their commits and its issues, and the objects these reach, with attribute values up to the log's end. The checks of both cuts, in `split.json`, and the leak audit pass for both logs. The package's `DATA_DICTIONARY.md` (§11) gives the details.

Three properties of the split matter for its use:

- **Events in both logs.** Both logs start at the beginning of the data, so the events of issues before the separation are in both. So is an event that links a training case and a test case, a cross-reference between them, with the objects it reaches. Objects that both periods use are in both logs, each with its values up to that log's end. In the Camunda Modeler, 5,159 objects and 59,359 events are in both logs, in Kubernetes 9,189 objects and 128,143 events (`in_both_logs` in `split.json`).
- **The cases each set holds.** A case of either log closed within the cutoff, so the pull requests that stay open longer, most of them never merged, are in neither log. Results on the split describe pull requests that close within that time.
- **What shows the test period.** Only `train.*` holds nothing after the separation, apart from the values kept on purpose (§4): values at extraction of accounts, teams and the items outside the log that identify them, the account `ghost`, and closings without an actor. The test log, `cases.csv`, `split.json` and both whole variants with their tables show the test period or its outcomes. Test prefixes for any time are cut with `split.py window`, since deleting events alone would leave commit objects that start at the merge. Each cut numbers its rows anew, so its cases are matched to `cases.csv` by `number`.

## 7. Reproduce

```bash
# variants, training and test logs, package and its checks (offline)
python -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results --pm-python <python with pm4py>
python -B scripts/run.py kubernetes/data --mode existing --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python <python with pm4py>
# a new live extraction (needs a GitHub token), followed by the same steps
python -B scripts/run.py <new folder> --mode live --repo camunda/camunda-modeler --name modeler --release <release folder> --results <results folder> --pm-python <python with pm4py>
```
