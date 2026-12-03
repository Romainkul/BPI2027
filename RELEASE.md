# The release: how the Camunda Modeler log was extracted, its two variants, and how they were checked

*For anyone who uses the package. It explains what each variant holds, how the log was extracted, every way in which
the full log shows something before it was known, what the leak-safe variant does about it, and how each claim was
checked. Built from the extraction of 1 December 2026 (`modeler/data`) by `scripts/run.py modeler/data --mode
existing`; the numbers below are from that build.*

## 1. What is in the package

The log is released twice, and each variant comes in two formats: a DuckDB file in PyStack't's Stack't format (it can
be loaded and exported again with PyStack't) and the OCEL 2.0 file exported from it by PyStack't.

| | `full/` | `leak-safe/` |
|---|---|---|
| What it is | PyStack't's output, with one added attribute (`author_history`, the author's standing as of each event) | the same log without anything that shows something before it was known |
| Use it for | discovery, description, further exports with PyStack't | prediction, any analysis of what was known when, and the training and test logs |
| Events | 119,161 of 57 types | 113,081 of 56 types |
| Objects | 14,111 | 12,664 |
| Event-to-object links | 261,572 | 247,780 |
| Object-to-object rows in the OCEL file (undated) | 21,630 | 10,133 (only relations that hold from the start) |
| Ids | PyStack't's, in extraction order | numbered anew in time order |

The leak-safe variant also holds `split/`: a training and a test log made by the unbiased split of Weytjens and De
Weerdt (2022), with pull requests as cases (§6).

Each variant has its own `tables/` keyed to its own ids (work items, bots, the dated history of every
object-to-object relation, and every event-to-object link with its time). The package's `DATA_DICTIONARY.md` lists every
type, attribute and qualifier with counts, and every difference between the variants.

## 2. How the log was extracted

The log was extracted with PyStack't and a set of changes: fewer requests, richer events, robust handling of deleted
accounts, one commit object per commit, linked cross-references, push records, title histories, and an OCEL 2.0 export
that tools load completely. The changes are on branch `extraction-speed-and-richer-events` of
[`repos/pystackt`](repos/pystackt) (head `0d01dbb`, with 37 offline tests).

| Step | When | How |
|---|---|---|
| Collect | 1 December 2026, 14:53–16:34 UTC | PyStack't 0.1.0 behind a faster API boundary (a wrapper whose speed-ups are now part of the changed PyStack't), on every item closed at that time: 5,708 items in 6,023 s, 1.06 s per item, where unmodified 0.1.0 needs about 3.3 s. Every GitHub payload used is kept in a ledger, `modeler/data/source.json.gz`, with the run record in `modeler/data/manifest.json`. |
| Build | 2 December 2026 | The ledger replayed offline through the changed PyStack't, then `export_to_ocel2` ([`rebuild.py`](scripts/extraction/rebuild.py)). The manifest records the PyStack't commit. #4452 is left out: an account deleted from GitHub stopped 0.1.0 halfway through its timeline. |

**The changes do not alter the log.** Replayed with the new options off, the ledger gives every one of the 5,707
complete items exactly as PyStack't 0.1.0 does, in every event, timestamp, linked object, qualifier and attribute. Live
on the 60 newest closed items (2 December 2026), the changed code returned the same traces as 0.1.0 with 62 requests
instead of 150. Replaying the ledger with the later commits gives the same native tables and the same OCEL contents.
The push records and title histories were checked on a live sample (§5). The extraction waits on GitHub's response
times (0.7–2.2 s per request), not on the rate limit or the local CPU.

Limits of this build:

- **What only a live extraction records.** The ledger of 1 December was collected with 0.1.0's requests, so this build
  has no `pushed` events (GitHub's time of each branch update), no title histories, no `commit_id` and `state_reason`
  on closings, and no values on `external_issue` objects; #4452 is missing. A live extraction with the changed
  PyStack't (`scripts/run.py <new folder> --mode live`, about 2 hours) records all of them.
- **Push records cover the repository's own branches from 7 March 2023**, when GitHub's activity record starts. Pull
  requests from forks (10 of 221 among the 300 most recent items) and older ones get no push times. The leak-safe
  variant does not need them: it links the commits of a merged pull request from its merge.
- **Timeline reviews leave out inline-only comment replies**, so review counts per pull request are lower than those of
  the reviews endpoint (89 against 131 on 40 pull requests). Whether and when the person asked answered is almost
  unaffected (one first review missing on 40 pull requests).
- **GitHub's issue listing skips two closed issues**, #2970 and #5868, in every state, although it returns them when
  asked by number (checked on 3 December 2026; the other 36 numbers it skips are deleted, inaccessible or moved to other
  repositories). PyStack't reads items from the listing, so they appear only as `external_issue` objects.

## 3. What "leak" means here

A field leaks when it shows, at some time, something that was not known at that time: a value recorded at extraction
but stamped earlier, an event or link whose presence depends on what happened later, or an order or id that reflects
the item's future. Any analysis that cuts the log at a moment (a prediction at 48 hours, a training log ending at a
date) inherits such a field as information from the future. The full variant keeps these fields and labels them
(`tables/leak-prone-fields.csv`); the leak-safe variant removes each one.

## 4. The leaks, their evidence, and what the leak-safe variant does

| # | Where | What it shows too early | Evidence | Leak-safe variant |
|---|---|---|---|---|
| 1 | `author_association` on `created`, `commented`, `reviewed` | GitHub's value at extraction: a newcomer whose pull request was merged shows `CONTRIBUTOR` on that pull request | of the pull requests whose author shows `NONE`, 2% were merged, against 34% of real first pull requests; it adds 0.05–0.10 AP to the merge task | removed; `author_history` (computed as of each event from earlier events) stays in both |
| 2 | `committed` events and the commit objects' times | git metadata: a commit can be dated before the push, and rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start | 2,467 `committed` events on 1,436 pull requests (52%) are dated before the pull request was opened, up to 811 days; "commits by 48 h" is the strongest leaking feature of the merge task (AP 0.46 → 0.66) | `committed` events removed; a merged pull request is linked to its commits from its `merged` event (`contains`), the commit objects start there, and the git date stays as the attribute `committer_date` |
| 2b | the commit list attached to a closing | a closing can be followed by a reopening; a commit list shown only at the last closing tells which closings are final | an earlier build linked the commits of all 2,746 pull requests with commits from their last closing; 17 of them were closed more than once, so on those a closing without commits was always followed by a reopening. In this build no link differs between final closings and closings followed by a reopening | commits only at merges (a merge cannot be undone); the 1,276 commits of the 417 pull requests never merged are only in the full variant |
| 3 | the OCEL `object_object` table | OCEL 2.0 has no time on these relations, so every review request, assignment and cross-reference ever made looks as if it held from the start | 24,146 dated rows (1,845 removals) become 21,630 static triples; the dated history rebuilt from the events matches the DuckDB history entry for entry | only `created` and `committed_by` (true from the start) stay; the dated history is in the events and in `tables/object-relations-dated.csv` |
| 4 | links from `pushed` (`head`) and `referenced` (`commit`) events to commit objects | the link exists only when the commit survived into a final commit list, so its absence tells that the branch was rewritten later | on the live sample of 300 items: 139 `head` and 62 `commit` links; 61 commits that a force-push replaced are still referenced on GitHub and are not in `develop` | links removed; the SHAs stay as attributes (`after_sha`, `before_sha`, `commit_id`) |
| 5 | `issue.title` | without a title history, the title at extraction, stamped from the opening | 14% of pull requests merged later were renamed after 48 h, against 7% of abandoned ones | removed in this build; with the title histories of a live extraction, the variant keeps every title with its date |
| 6 | `external_issue` `title`, `state`, `closed_at`, `merged_at` | values at extraction of items in other repositories | filled only by a live extraction | removed |
| 7 | export copies inside the DuckDB file | PyStack't leaves its OCEL and PromG export schemas in the file | — | not shipped in either variant |
| 8 | ids and the stored order of rows | PyStack't numbers every row from one counter while it works through the items one by one, so the ids of an item form one block whose size is its whole history | rank correlation 0.96 between the gap to the next item's first event id and the item's number of events | every row numbered anew in time order, and every table of the DuckDB and the OCEL file stored in id order |
| 9 | `pushed` events made while the pull request was closed | PyStack't assigns a branch's updates up to the pull request's last closing, so an update between a closing and a reopening is there only if it is reopened later | 1 on the live sample (none in this build, which has no push records) | removed |
| 10 | `external_issue` objects of `camunda/camunda-modeler` itself | the log holds the items closed at extraction, so an item of the repository that mentions a log item but is not in the log was still open: the type of the `source` tells the mentioning item's state at extraction | 119 objects with 186 cross-references; 117 of them were open on 1 December; the other 2 are the issues GitHub's listing skips (§2) | the cross-references and objects removed |
| 11 | `review_state` `dismissed` | GitHub gives a review's state at extraction, so a review dismissed later shows `dismissed` from its submission | 16 reviews on 15 pull requests (14 merged), dismissed 0.01 to 629 h later; the state at submission was not recorded, and an empty value would mark the later dismissal just the same | the 16 reviews removed, and with them the answers they gave: 5 of the 4,131 review requests of prediction task (b) were answered within 24 h only by such a review, and count as not answered in the leak-safe variant (outcomes can be taken from the full variant) |

Kept on purpose, in both variants:

- **Account attributes** (`login`, `type`, `url`) are current values. We found no outcome information in them: none of
  the 752 accounts lacks attributes, every profile was found, the login `Copilot` belongs to two ids, and the one
  deleted-account placeholder (`ghost`, an account deleted before extraction) opened no pull request; it is the actor
  of 333 assignments in 2018–2019, 21 comments and 10 issues.
- **Branch updates before the opening** of a pull request: branch work that is known once the pull request exists.
- **The population.** The log holds the items closed at extraction. An item's presence therefore tells that it closed
  by 1 December 2026, and a log cut at an earlier time still holds only items that closed later. This is a property of
  the extraction, documented with `tables/coverage.csv`; the split handles it with its end window (§6). An extraction
  with the open items as well (`--include-open`) removes it.

## 5. How the claims were checked

| Check | What it proves | Result |
|---|---|---|
| Commit invariants (`checks.commits` of the variants step) | the leak-safe commit links equal the full variant's (pull request, commit) pairs of merged pull requests; `committed_by` equals the full variant's committers; commit attributes are timed at the first merge; every other event type is unchanged, and the removed events (pushes while closed, dismissed reviews, cross-references from items not in the log) are exactly those found again in the full variant | all passed |
| Renumbering (`checks.renumbering`) | a fingerprint of the content that does not depend on ids (objects with attribute histories, events with attributes and links, relations, each object's links) is the same before and after; no event and no object has an id above that of a later one | passed; 0 and 0 out of order |
| Re-export (`checks.reexport_differs`) | `pystackt.export_to_ocel2` on each released DuckDB file gives the OCEL file next to it, table by table | identical, both variants |
| Dated relations (`checks.dated_relations_unmatched`) | every dated relation of the full variant reaches the leak-safe table, unless one of its objects was removed (186 rows, the cross-references of fix 10) | 0 unmatched |
| Leak audit (`leaksafe.py audit`) | one check per leak of §4, plus closings whose links differ by whether they are final, run on every OCEL and DuckDB file of the package, the training and test logs included | 0 findings in the leak-safe files; every finding in the full variant is a labelled one |
| PM4Py 2.7.11.12 | the 24 OCEL 2.0 relational checks and a strict import, of both variants and both split logs | all pass; every object and link loads |
| Loading examples | the package's SQL and PM4Py examples on both variants | all run |
| Live sample with push records | on the 300 most recent items, extracted live on 3 December 2026 with the push records and rebuilt from its ledger with the committed PyStack't (`0d01dbb`): the title histories, the branch updates, the force-pushes and the variants built from it | 42 items renamed 55 times, 0 problems in the title chains; 471 `pushed` events, 1 of them while its pull request was closed; 421 of the 421 force-pushes on pull requests the record covers match an activity record; for all 210 pull requests with updates, the last update is the final head; both variants pass every check of this table, and the audit finds nothing in the leak-safe one |
| Referenced commits | whether GitHub keeps a `referenced` event after its commit was rewritten away (it does: the event is not a survival signal, the `commit` link is) | of 530 `referenced` events on the live sample, 62 point to a commit in a final commit list and 61 to a commit that a force-push replaced; GitHub still lists those 61, and none is in `develop` (asked on 3 December 2026) |
| Accounts and closings | that account values carry no outcome (§4, kept on purpose), and that no link of a closing differs by whether the item is reopened later | as stated in §4; no such link in either variant |
| Open items | an extraction in every state (`--include-open`) of the 300 most recent items, 3 December 2026: 54 open items (33 issues, 21 pull requests) through both variants, the leak audit and the split | each open item is an ordinary `issue` object without a `closed` event; no item of the repository in that range is an `external_issue`; every check passes, and the split lists the 54 items without using them as cases |
| Independent review | a second model, given read access to the package and none of our conclusions, looked for leaks with its own queries (19 scripts, on the build before fixes 2b, 9–11) | its findings are fixes 2b, 10 and 11, the split's schema and metadata (§6), and the row order of the OCEL files (now stored in id order); it confirmed the rest clean |

## 6. The training and test logs

Made from the leak-safe variant by `scripts/release/split.py split`, with pull requests as cases (`split/split.json`):

1. The 2% longest cases are dropped: open longer than 58.5 days (54 pull requests).
2. Cases that start in the last 58.5 days before the end of data are dropped, because the log holds closed items only
   (79).
3. The separation time, 2025-08-13 13:46:10 UTC, is the start of the last 20% of the remaining cases.
4. Training: the 2,087 pull requests completed before the separation. Test: the 529 still running at the separation or
   started after it (5 started before it; their earlier events are in the test log).

| | Training log | Test log |
|---|---:|---:|
| Events | 34,274 | 11,404 |
| Objects | 6,844 | 1,915 |
| Event-to-object links | 79,778 | 26,074 |
| Object-to-object rows | 5,373 | 1,488 |

Each log holds the events linked to its own cases, within its own period; the relations whose source is one of its
cases or their commits; and the objects those reach, with attribute values up to the log's end. Commits are timed at
their first link in the log. The schema of each log names only the event types, object types and attributes that have
data in it: the training log's schema would otherwise list 22 event types without events in it, 11 of which first occur
after the separation (such as `auto_squash_enabled`). Every check of the window (no event, object row or relation at or
after the end; commits not timed before their first link; every dated relation between objects of the log; foreign
keys; integrity) and the leak audit pass for both.

Three things to know:

- **One event is in both logs**: a cross-reference made on 13 August 2025 on a training case by a test case that was
  opened before the separation. The test case's object is therefore in the training log too, with its opening values.
  Objects that both periods use are in both logs, each with its values up to that log's end: 32 accounts, 3 teams and
  15 issues (`split.json`, `in_both_logs`).
- **The method selects the test set.** A test case closed within 58.5 days and before the end of data, so pull
  requests that stay open longer are in neither log. They are mostly abandoned: among pull requests still open 48 h
  after opening, 80.6% of training cases and 76.8% of test cases were merged, against 20.4% of those dropped as too
  long. Results on the split describe pull requests that close within 58.5 days.
- **Only `train.*` holds nothing after the separation.** The test log, `cases.csv` (closing times), `split.json`, both
  whole variants with their tables, and `tables/coverage.csv` all show the test period or its outcomes. Test prefixes
  for any time are cut with `split.py window`; deleting events alone would leave commit objects that start at the
  merge.

## 7. Reproduce

```bash
# variants, training and test logs, package and its checks (offline; about 4 minutes)
python -B scripts/run.py modeler/data --mode existing --steps "variants;split;package" --pm-python <python with pm4py>
# the leak audit alone
python -B scripts/release/leaksafe.py audit modeler/release
```

The check results go to `modeler/results/`. The live sample, referenced commits, accounts and closings, and the open
items of §5 were checked once, with a script that is not part of the repository.
