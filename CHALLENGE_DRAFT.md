# BPI Challenge 2027: Humans, bots and AI in open-source development

*Draft call text, modelled on earlier BPI Challenge pages.*

## The challenge

Many process miners have drawn a BPMN diagram in the Camunda Modeler. This year's challenge turns the lens around: participants mine the process that builds the modeler.

The main dataset is an object-centric event log of the public GitHub repository [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler), the open-source desktop modeler for BPMN, DMN and Forms. It covers more than eleven years of issues and pull requests, from September 2015 to December 2026. The work is shared among people, review teams, dependency-update bots, a project-board bot and, since May 2025, an AI code reviewer. Many of its bugs are fixed in the libraries that the Modeler embeds.

A second log, built the same way, covers [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements), where features of Kubernetes are proposed, reviewed and tracked through its releases. It lets participants test whether what they find in one project holds in another.

Both logs were extracted with [PyStack't](https://lienbosmans.github.io/pystackt/) and are delivered in OCEL 2.0. Many questions can be approached case by case, but the most interesting ones need the objects that connect cases. One reviewer is waited on in several pull requests at once, a team request is answered by whoever covers for the team, an issue waits for the pull requests that fix it, and a person's history carries across their contributions.

Submissions follow the workshop's rules: an English report in Springer LNCS or LNBIP format, submitted through the workshop's EasyChair track. The three best teams present their work at the [BPI 2027 workshop](https://bpi-workshop.github.io/) and compete for the BPI Challenge award.

## The data

### Camunda Modeler

| | |
|---|---|
| Source | the GitHub timelines of `camunda/camunda-modeler`: every issue and pull request in any state on 4 December 2026, extracted with PyStack't (`get_github_log`, then `export_to_ocel2`), with the updates of pull request branches from GitHub's repository activity list |
| Items | 6,338: 3,554 issues and 2,784 pull requests, created 18 September 2015 to 4 December 2026, of which 618 were still open |
| Events | 130,384 events of 61 types, such as `created`, `labeled`, `assigned`, `commented`, `review_requested`, `reviewed`, `pushed`, `merged`, `closed`, `reopened` and `copilot_work_started` |
| Event attributes | label names, review outcomes as submitted (`approved`, `changes_requested`, `commented`), the issue or pull request that a cross-reference comes from (also in other repositories), milestone titles, the titles before and after a rename, branch updates, and the author's standing in the repository as of each event (`author_history`) |
| Objects | 5,810 `commit` (one per commit, linked to every pull request that contains it), 3,554 `issue`, 2,784 `pull_request`, 1,868 `external_issue` (an issue or pull request outside the log that mentions an item of the log), 1,026 `user` (people, bots and AI accounts, and git identities), 3 `team` |
| Relations | 287,769 event-to-object links, qualified as `actor`, `committer`, `assignee`, `requested_reviewer`, `requested_team`, `created`, `timeline_event` and `source` (the item that made a cross-reference). In the leak-safe variant, a merged pull request is linked to its commits from its `merged` event (`contains`) instead, and the commits of pull requests never merged are only in the full variant. The dated history of review requests, assignments and cross-references, removals included, is in `object-relations-dated.csv` and can also be recovered from the events. |

### Kubernetes enhancements

| | |
|---|---|
| Source | the GitHub timelines of `kubernetes/enhancements`: every issue and pull request in any state on 4 December 2026, extracted the same way |
| Items | 6,516: 1,567 issues and 4,949 pull requests, created 2 May 2016 to 4 December 2026, of which 435 were still open |
| Events | 452,702 events of 50 types |
| Objects | 14,276 `commit` (one per commit, linked to every pull request that contains it), 11,142 `external_issue` (an issue or pull request outside the log that mentions an item of the log), 7,621 `user` (people, bots and AI accounts, and git identities), 4,949 `pull_request`, 1,567 `issue` |

### Files

Each log comes as one package with the same layout (`modeler.*` for the Camunda Modeler, `kubernetes.*` for Kubernetes):

- `full/` and `leak-safe/` hold the log twice. Each variant is an OCEL 2.0 file (`modeler.ocel.sqlite`, with declared keys and one initial row per object, which PM4Py, Ocelot and other OCEL 2.0 tools open, although PM4Py leaves out the objects that no event links to) and the PyStack't DuckDB file it was exported from (`modeler.duckdb`, with the dated history of requests and assignments, which PyStack't can load and export again).
  - `full/` keeps everything that was extracted, including the fields that show something before it was known (see below). Use it for discovery and description.
  - `leak-safe/` removes or replaces those fields, apart from a few that it keeps and lists, and numbers events and objects in time order, since the full variant's ids follow the extraction item by item and so reveal how much happens to an item. Use it for prediction and for any analysis of what was known when.
  - Issues and pull requests are objects of two types, `issue` and `pull_request`.
  - Each variant has its own `tables/`, keyed to its own ids. `bots.csv` lists the automated accounts, including a few that GitHub types as `User`. `object-relations-dated.csv` gives when each review request, team request and assignment was added or removed, since OCEL 2.0 keeps these relations without time. `event-objects-dated.csv` lists every event-to-object link with its time.
- `leak-safe/split/` holds a training and a test log made from the leak-safe variant by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases.
- `tables/leaking-fields.csv` lists the fields of the full variant that show something before it was known, and what the leak-safe variant does with each.
- `DATA_DICTIONARY.md`, `README.md` (provenance, reuse, loading examples) and `SHA256SUMS` complete the package.

### Things to know before analysing

- **Open items.** The logs hold the items that were still open at extraction, whose traces are still running (right-censored). Durations and outcomes of recent items are therefore incomplete.
- **People, bots and AI.** Combine `bots.csv` with the `type` attribute of `user` objects. The AI reviewer (`Copilot`) is a user that is requested as a reviewer and then submits a review. Its first review in the Modeler was on 28 May 2025.
- **Not included.** CI results, releases, and the text of comments and reviews.
- **Time.** Timestamps are UTC with one-second precision.
  - 35% of events share their second with another event of the same item, such as `merged` and `closed`, and their order is arbitrary.
  - Commits carry their own dates in the full variant. In 57% of the pull requests with commits, some commits are dated before the pull request was opened. `pushed` events give GitHub's time of each update of a pull request's branch, for the repository's own branches since GitHub's activity list starts (7 March 2023).
- **Fields that leak.** The full variant keeps them, and the leak-safe variant removes or replaces them, apart from a few that it keeps (`tables/leaking-fields.csv`).
  - `author_association` is GitHub's value when the data was downloaded, not when the event happened.
  - Commit timestamps come from commits that may have been rewritten after the fact.
  - The OCEL `object_object` table lists every request or assignment ever made, without dates.
  - Ids follow the extraction, item by item, so the ids of an item form one block whose size reflects its whole history.

  None of these may be used to predict outcomes: use the leak-safe variant for prediction. [`RELEASE.md`](RELEASE.md) explains every difference between the two variants, with its evidence.

## Questions

The questions are stated for the Camunda Modeler log. Findings that also hold, or fail, on the Kubernetes log are welcome. Reports should state the population, time window and number of cases behind every finding.

**1. Where does a change wait, and what changed when an AI reviewer joined?**
For pull requests opened by people, describe where the time between opening and merge (or abandonment) goes: waiting for a first human review, review rounds and requested changes, and the step from approval to merge. How do pull requests opened by dependency bots or AI agents differ? The team added an AI reviewer in May 2025, and it now reviews almost every pull request. In 2026 the team also changed whom it asks: named requests to people almost disappeared, and requests to the AI reviewer and to a team took their place. What changed in the human review process, and how sure can you be that the AI reviewer is the reason?

**2. Review requests, queues and working hours.**
A review request names a person or a team, and the same person is often asked on several open pull requests at once.

- How many requests are already waiting for a person when they are asked again?
- Does that queue change whether, and how fast, they answer?
- In what order do people work through their requests, and what happens to a request that is not answered soon?
- Does a request wait for the requested person's working hours? Show it within persons, not only across them.
- When does a colleague answer instead?
- Who actually answers for each team, and how stable is that group over the years?
- When several people are asked, does the merge wait for all of them or for any one?

Compute at least one of your measures three ways: from a log flattened on pull requests, from a log flattened on people, and from the object-centric log. Explain the differences.

**3. Work across objects.**

- **Links between items.** Take the issues and look at each twice: first alone, then together with the pull requests and other items linked to it, here and in other repositories. How often does a step or a handover of work between people, teams or components become visible only through the links? Show how process models discovered from issues alone, from pull requests alone, and from the object-centric log differ.
- **Pull requests closed without merge.** Many of them continue in another pull request: through the same commits, through a newer pull request by the same author, or through a newer dependency update. Separate rejection, abandonment and replacement.
- **The task board.** A bot moves most items across a board kept in labels (*backlog → ready → in progress → needs review*). Where does work queue, and do requested changes explain the moves back?

**4. When is a software fix finished?**
A fix has been merged. Is the work done? In the Camunda Modeler, one fix can close several reported problems, and a problem can reopen later.

- **From report to fix.** Issues and pull requests are linked many to many through cross-references: an issue can need several pull requests, and a pull request can address several issues. Where does an issue's time go before, during and after the work on it? What does a log that sees only pull requests miss?
- **Fixes in embedded libraries.** Many bugs are fixed in a library that the Modeler embeds, and the cross-references point to pull requests in those repositories. How long does such a fix take to reach the Modeler, against a fix in the Modeler itself?

**5. Prediction at two levels.**

- (a) For a pull request still open 48 hours after creation, will it be merged?
- (b) When a person is asked to review, will that person review within 24 hours?

Report average precision, calibration and an uncertainty interval against a prevalence baseline and a model that uses only the case's own history. Show for which task information from other objects improves the prediction, and explain why. Examples of such information are the author's earlier pull requests, or the requested person's queue, responsiveness and working hours.

Every submission follows these rules:

- **Split.** Use the package's training and test logs (`leak-safe/split/`), made by the unbiased split of Weytjens and De Weerdt (2022). Train on the training log, whose cases all completed before the separation time, 26 September 2025, 13:30 UTC, and which holds nothing after it apart from the values that `tables/leaking-fields.csv` marks kept. Evaluate on the test log, at the prediction moments between the separation time and the start of its end window, 30 October 2026, 21:04 UTC: for task (a), its pull requests still open 48 hours after opening whose 48th hour falls in that period, and for task (b), the review requests made in that period on its pull requests. The test log runs to the end of the data, so that every outcome can be read from it. The split leaves out the pull requests open longer than 35.0 days (the longest 3.4%, most of them never merged), so the results describe pull requests that close within that time. Random or cross-validated splits are not accepted, because in this log they share people between training and test and raise scores.
- **Features.** Use only what is known at the moment of prediction, including what is known about other objects at that moment. In the leak-safe variant every value is timed when it became known, apart from account attributes such as the login, which are current values, and the few other values that `tables/leaking-fields.csv` marks as kept: branch updates made before a pull request was opened, the events of a draft issue in a GitHub project before the issue made from it was opened, the account `ghost` that stands for deleted accounts, and closings without an actor, which include the closings added from an item's state at extraction, always final. Cutting it at the moment of prediction therefore keeps what was known then. Do not use the order of events that share a second, or the fields listed under 'Fields that leak'.
- **Results.** Report results separately for 2025 and 2026, because the way reviews are requested changed in 2026.
- **Labels.** The label 'closed without merge' includes pull requests that a newer one replaced, for example dependency-bot updates. Keep the label as defined, and analyse these subtypes in addition if you wish.

**6. Other analyses.**
Other insights are welcome, for example:

- how contributors progress from reporting issues to reviewing, and whether a newcomer's first experience predicts whether they return,
- how concentrated reviewing is,
- whose action ends each wait: people, bots or the AI reviewer,
- the issue backlog, with its open items,
- eleven years of process drift.
