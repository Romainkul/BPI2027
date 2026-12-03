# BPI Challenge 2027: Humans, bots and AI in open-source development

*Draft call text, modelled on earlier BPI Challenge pages.*

## The challenge

Many process miners have drawn a BPMN diagram in the Camunda Modeler. This year's challenge turns the lens around: participants mine the process that builds the modeler.

The main dataset is an object-centric event log of the public GitHub repository [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler), the open-source desktop modeler for BPMN, DMN and Forms. It covers eleven years of issues and pull requests, from September 2015 to November 2026. That work is shared among people, review teams, dependency-update bots, a project-board bot and, since May 2025, an AI code reviewer. Many of its bugs are fixed in the libraries the Modeler embeds.

A second log, built the same way, covers [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements), where features of Kubernetes are proposed, reviewed and tracked through its releases. It lets participants test whether what they find in one project holds in another.

Both logs were extracted with [PyStack’t](https://lienbosmans.github.io/pystackt/) and are delivered in OCEL 2.0. Many questions can be approached case by case. The most interesting ones need the objects that connect cases: one reviewer is waited on in several pull requests at once, a team request is answered by whoever covers for the team, an issue waits for the pull requests that fix it, and a person's history carries across their contributions.

Submissions follow the workshop's rules: an English report in Springer LNCS/LNBIP format, submitted through the workshop's EasyChair track. The three best teams present their work at the workshop and compete for the BPI Challenge award. [BPI 2027 workshop](https://bpi-workshop.github.io/)

## The data

### Camunda Modeler

| | |
|---|---|
| Source | GitHub timelines of `camunda/camunda-modeler`: every issue and pull request closed on 1 December 2026, extracted with PyStack’t (`get_github_log`, then `export_to_ocel2`) with the extended event attributes |
| Work items | 5,707: 2,958 issues and 2,749 pull requests, created 2015-09-18 to 2026-11-27 |
| Events | 119,161 events of 57 types, such as `created`, `labeled`, `assigned`, `commented`, `review_requested`, `reviewed`, `head_ref_force_pushed`, `merged`, `closed`, `reopened` and `copilot_work_started` |
| Event attributes | label names (on `labeled`, `unlabeled`), review outcomes (`approved`, `changes_requested`, `commented`, `dismissed`), the issue or pull request that a cross-reference comes from (also in other repositories), milestone titles, and the author's standing in the repository as of each event (`author_history`; the full variant also has GitHub's `author_association`, a value at extraction) |
| Objects | 5,707 `issue` (an issue or a pull request), 848 `user` (people, bots and AI accounts, with GitHub account type), 3 `team`, 5,702 `commit` (one per commit, linked to every pull request that contains it), and 1,851 `external_issue` (an issue or pull request in another repository, or one not in the log, that references an item of the log) |
| Relations | 261,572 event-to-object links, qualified as `actor`, `committer`, `assignee`, `requested_reviewer`, `requested_team`, `created`, `timeline_event` and `source` (the item that made a cross-reference). In the leak-safe variant, a merged pull request is linked to its commits from its `merged` event (`contains`) instead; commits of pull requests that were never merged are only in the full variant. The dated history of review requests, assignments and cross-references, including removals, is in `object-relations-dated.csv` and can also be rebuilt from the events. |

### Kubernetes enhancements

Being extracted with the same code, with the items in every state; its numbers follow when the log is built.

### Files

Each log comes as one package with the same layout (`modeler.*` for the Camunda Modeler):

- `full/` and `leak-safe/`: the log twice. Each variant is an OCEL 2.0 file (`modeler.ocel.sqlite`, with declared keys and one initial row per object; it opens completely in PM4Py, Ocelot and other OCEL 2.0 tools) and the PyStack’t DuckDB file it was exported from (`modeler.duckdb`, with the dated history of requests and assignments; it can be loaded and exported again with PyStack’t).
  - `full/` keeps everything that was extracted, including the fields that show something before it was known (see below). Use it for discovery and description.
  - `leak-safe/` removes those fields and numbers events and objects in time order (the full variant's ids follow the extraction, item by item, and so reveal how much happens to an item). Use it for prediction and for any analysis of what was known when.
  - Each variant has its own `tables/`, keyed to its own ids: `work-items.csv` (whether each item is an issue or a pull request, as known at opening), `bots.csv` (automated accounts, including a few that GitHub types as `User`), `object-relations-dated.csv` (when each review request, team request and assignment was added or removed; OCEL 2.0 keeps these relations without time) and `event-objects-dated.csv` (every event-to-object link with its time).
- `leak-safe/split/`: a training and a test log made from the leak-safe variant by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases.
- `full/promg/`: the full variant for PromG (event knowledge graphs).
- `tables/coverage.csv`: created and still-open items per month.
- `tables/leak-prone-fields.csv`: the fields of the full variant that show something before it was known, and what the leak-safe variant does with each.
- `DATA_DICTIONARY.md`, `README.md` (provenance, reuse, loading examples), `SHA256SUMS`.

### Things to know before analysing

- **Closed items only.** Items still open on 1 December 2026 are absent: 593 issues and 23 pull requests. Durations and outcomes are therefore conditional on closure. `coverage.csv` gives what is needed to correct issue durations for censoring.
- **People, bots and AI.** Combine `bots.csv` with the `type` attribute of `user` objects. The AI reviewer (`Copilot`) is a user that is requested as a reviewer and then submits a review. Its first review was on 28 May 2025.
- **Not included.** CI results, releases, and the text of comments and reviews.
- **Time.** Timestamps are UTC with one-second precision.
  - 35% of events share their second with another event of the same item, such as `merged` and `closed`; their order is arbitrary.
  - Commits carry their own dates in the full variant. In 52% of pull requests, some commits are dated before the pull request was opened.
- **Fields that encode the future.** The full variant keeps them; the leak-safe variant removes them (`tables/leak-prone-fields.csv`).
  - `author_association` is GitHub's value when the data was downloaded, not when the event happened.
  - Commit timestamps come from commits that may have been rewritten after the fact.
  - `issue.title` is the title when the data was downloaded.
  - The OCEL `object_object` table lists every request or assignment ever made, without dates.
  - Ids follow the extraction, item by item: the ids of an item form one block whose size reflects its whole history.
  - A review that was dismissed later shows the state `dismissed` from the moment it was submitted.
  - Items of the Modeler repository that were still open on 1 December 2026 appear as `external_issue` objects when they mention an item of the log, so their type tells that they stayed open.

  None of these may be used to predict outcomes: use the leak-safe variant for prediction. [`RELEASE.md`](RELEASE.md) explains every difference between the two variants, with its evidence.

## Questions

The questions are stated for the Camunda Modeler log. Findings that also hold, or fail, on the Kubernetes log are welcome. Reports should state the population, time window and number of cases behind every finding.

**1. Where does a change wait, and what changed when an AI reviewer joined?**
For pull requests opened by people, describe where the time between opening and merge (or abandonment) goes: waiting for a first human review, review rounds and requested changes, and the step from approval to merge. How do pull requests opened by dependency bots or AI agents differ? The team added an AI reviewer in May 2025, and it now reviews almost every pull request. In 2026 the team also changed whom it asks: named requests to people almost disappeared, and requests to the AI reviewer and to a team took their place. What changed in the human review process, and how sure can you be that the AI reviewer is the reason?

**2. People have queues, clocks and teams.**
A review request names a person or a team, and the same person is often asked on several open pull requests at once.

- How many requests are already waiting for a person when they are asked again?
- Does that queue change whether, and how fast, they answer?
- In what order do people work through their requests, and what happens to a request that is not answered soon?
- Does a request wait for the requested person's working hours? Show it within persons, not only across them.
- When does a colleague answer instead?
- Who actually answers for each team, and how stable is that group over the years?
- When several people are asked, does the merge wait for all of them or for any one?

Compute at least one of your measures three ways: from a log flattened on pull requests, from a log flattened on people, and from the object-centric log. Explain the differences.

**3. Follow the work across objects.**

- **What do the links reveal?** Take the issues and look at each twice: first alone, then together with the pull requests and other work items linked to it, here and in other repositories. How often does a step or a handoff between people, teams or components become visible only through the links? Show how process models discovered from issues alone, from pull requests alone, and from the object-centric log differ.
- **Closed is not abandoned.** Many pull requests closed without merge continue in another one: through the same commits, through a newer pull request by the same author, or through a newer dependency update. Separate rejection, abandonment and replacement.
- **The task board.** A bot moves most items across a board kept in labels (*backlog → ready → in progress → needs review*). Where does work queue, and do requested changes explain the moves back?

**4. When is a software fix finished?**
A fix has been merged. Is the work done? In the Camunda Modeler, one fix can close several reported problems, and a problem can reopen later.

- **From report to fix.** Issues and pull requests are linked many to many through cross-references: an issue can need several pull requests, and a pull request can address several issues. Where does an issue's time go before, during and after the work on it? What does a log that sees only pull requests miss?
- **Fixed elsewhere.** Many bugs are fixed in a library that the Modeler embeds; the cross-references point to pull requests in those repositories. How long does such a fix take to reach the Modeler, compared with a fix in the Modeler itself?

**5. Predict at two levels.**

- (a) For a pull request still open 48 hours after creation, will it be merged?
- (b) When a person is asked to review, will that person review within 24 hours?

Report average precision, calibration and an uncertainty interval against a prevalence baseline and a model using only the case's own history. Show for which task information from other objects improves the prediction, and explain why. Examples of such information are the author's earlier pull requests, or the requested person's queue, responsiveness and working hours.

Protocol, which every submission must follow:

- **Split.** Use the package's training and test logs (`leak-safe/split/`), made by the unbiased split of Weytjens and De Weerdt (2022). Train on the training log: its cases all completed before the separation time, 13 August 2025 13:46 UTC, and it holds nothing after it. Evaluate on the cases of the test log: for task (a), its pull requests still open 48 hours after opening; for task (b), the review requests made on them. The split leaves out the pull requests that stayed open longer than 58.5 days (the longest 2%, most of them abandoned), so the results describe pull requests that close within that time. Random or cross-validated splits are not accepted: in this log they share people between training and test and raise scores.
- **Features.** Use only what is known at the moment of prediction, including what is known about other objects at that moment. In the leak-safe variant every value is timed when it became known, apart from account attributes such as the login, which are current values; cutting it at the moment of prediction keeps what was known then. Do not use the order of events that share a second, or the fields listed under "Fields that encode the future".
- **Results.** Report results separately for 2025 and 2026, because the way reviews are requested changed in 2026.
- **Labels.** "Closed without merge" includes pull requests that a newer one replaced, for example dependency-bot updates. Keep the label as defined; you may analyse these subtypes in addition.

**6. Anything else.**
Other insights are welcome. Examples:

- how contributors progress from reporting issues to reviewing, and whether a newcomer's first experience predicts whether they return;
- how concentrated reviewing is;
- whose action ends each wait: people, bots or the AI reviewer;
- the issue backlog, with closed-only censoring corrected;
- eleven years of process drift.
