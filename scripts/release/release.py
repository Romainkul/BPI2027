r"""The release package, built from a finished extraction (nothing is uploaded), in two steps; the training and test
logs (split.py) are made between them, from the leak-safe variant.

  variants  <out>/full/<name>.duckdb and <name>.ocel.sqlite (PyStack't's tables with author_history, and their OCEL 2.0
            export) and <out>/leak-safe/ the same without the fields that show something before it was known (see
            leaksafe.py); each variant's tables/object-relations-dated.csv, the dated object-to-object history keyed to
            its ids (in the leak-safe variant also the relations it leaves out of object_object, matched by key from the
            full variant). The checks (commit invariants, the renumbering keeps the content and puts ids in time order,
            every dated relation matched, re-export of each DuckDB file gives its OCEL file), the PyStack't revision and
            what each change did go to --summary.
  package   Everything around them (run `variants` and `split` first): full/promg/, each variant's tables/ keyed to its
            own ids (work items, bots, dated event-to-object links), the shared tables/ (coverage, leak-prone fields),
            DATA_DICTIONARY.md (generated from the built files), README.md, examples/, deposit.json and SHA256SUMS. Then
            the checks, written to --check: the leak audit of every file (leaksafe.audit; the leak-safe files must pass
            every check), PM4Py's OCEL 2.0 checks of both OCEL files, and the loading examples run on both.

  python -B scripts/release/release.py variants modeler/data --out modeler/release --summary modeler/results/release/variants.json
  python -B scripts/release/release.py package modeler/data --out modeler/release --variants modeler/results/release/variants.json \
      --pm-python <python with pm4py> --check modeler/results/release/release-check.json
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from common import automated, background_resources, env_without_venv

background_resources()
import duckdb
from leaksafe import LEAK_PRONE, audit, build_variants, reexport_identical

VARIANTS = ("full", "leak-safe")
OBJECT_TYPES = {
    "issue": ("An issue or a pull request of camunda/camunda-modeler. GitHub numbers both in one sequence and the "
              "timeline API returns both; `tables/work-items.csv` in each variant tells which one an item is.",
              "opening time (equals the time of its `created` event)"),
    "commit": ("A commit in the final commit list of one or more pull requests; one object per SHA. The leak-safe "
               "variant keeps the commits of merged pull requests only.",
               "full: the committer date from the commit's metadata (can predate the push); leak-safe: the earliest "
               "merge that brought it in"),
    "user": ("Either a GitHub account (key `user:<id>`: a person, a bot or an organization, attribute `type`) or a git "
             "identity that committed a commit (key `committer:<name>`, see below).",
             "GitHub accounts: account creation date, with current attribute values; git identities: 1970-01-01"),
    "team": ("A GitHub team of the camunda organization that was asked to review.", "not known: 1970-01-01"),
    "external_issue": ("An issue or pull request in another repository that mentions an item of the log "
                       "(GitHub cross-reference). Only the referencing side is in the log; its own timeline is not.",
                       "not known in this build: 1970-01-01"),
}

OBJECT_ATTRIBUTES = {
    ("issue", "number"): "number in camunda/camunda-modeler (`#number` on GitHub)",
    ("issue", "title"): "title; from a live extraction dated (the title at opening, then one change row per rename), "
                        "else the title at extraction, which the leak-safe variant then leaves out",
    ("commit", "committer_date"): "leak-safe variant: the commit's git committer date (earliest over its pull requests), "
                                  "the time the full variant gives its `committed` event",
    ("issue", "timeline_url"): "API address of the item's timeline",
    ("commit", "sha"): "commit SHA",
    ("commit", "commit_message"): "full commit message",
    ("commit", "url"): "web address of the commit",
    ("user", "id"): "GitHub account id (stable when the login changes)",
    ("user", "login"): "login at extraction time",
    ("user", "type"): "`User`, `Bot` or `Organization`; `tables/bots.csv` in each variant also flags automation accounts typed `User`",
    ("user", "url"): "web address of the account",
    ("team", "id"): "GitHub team id",
    ("team", "name"): "team name",
    ("team", "slug"): "team slug (`@camunda/slug`)",
    ("team", "privacy"): "team visibility",
    ("team", "url"): "API address of the team",
    ("external_issue", "repository"): "`owner/name` of the other repository",
    ("external_issue", "number"): "its number there",
    ("external_issue", "kind"): "`issue` or `pull_request`",
    ("external_issue", "url"): "web address",
    ("external_issue", "title"): "its title at extraction (full variant, live extraction)",
    ("external_issue", "state"): "`open` or `closed` at extraction (full variant, live extraction)",
    ("external_issue", "opened_at"): "when it was opened (live extraction)",
    ("external_issue", "closed_at"): "when it was closed, as at extraction (full variant, live extraction)",
    ("external_issue", "merged_at"): "when it was merged, as at extraction (full variant, live extraction)",
}

E2O = {
    "timeline_event": "the item whose timeline holds the event (an `issue` object); `committed` events also link the commit",
    "actor": "the account that did it; for `mentioned` and `subscribed`, the account that was mentioned or subscribed",
    "created": "on `created` events: the item itself and its author",
    "source": "on `cross-referenced` events: the item that mentioned this one, inside the log (`issue`) or outside it (`external_issue`)",
    "committer": "on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, "
                 "not a GitHub account)",
    "assignee": "on `assigned` and `unassigned` events: the account assigned or unassigned",
    "requested_reviewer": "on `review_requested` and `review_request_removed` events: the account asked to review",
    "requested_team": "on `review_requested` and `review_request_removed` events: the team asked to review",
    "contains": "leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event "
                "merges",
    "head": "full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit",
    "commit": "full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit",
}

O2O = {
    "created": ("author of the item", "the item's `created` event", "never"),
    "assignee": ("account assigned to the item", "`assigned`", "`unassigned`"),
    "requested_reviewer": ("account asked to review the pull request", "`review_requested`",
                           "`review_request_removed`; a request answered by a review ends without a row "
                           "(GitHub logs no event for that), so pair it with the reviewer's `reviewed` event"),
    "requested_team": ("team asked to review the pull request", "`review_requested`", "`review_request_removed`"),
    "referenced_by": ("the target mentioned the source item (source = item of the log, target = the mentioning item)",
                      "`cross-referenced`", "never"),
    "committed_by": ("leak-safe variant: the git identity that committed the commit (source = commit)",
                     "the earliest merge among the pull requests that list the commit (in the training and test "
                     "logs, the earliest in that log)", "never"),
}

EVENT_ATTRIBUTES = {
    "author_association": "the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) "
                          "**at extraction time**, not at the event",
    "label": "name of the label added or removed (the task board uses `backlog`, `ready`, `in progress`, `needs review`)",
    "milestone": "title of the milestone",
    "review_state": "`approved`, `commented`, `changes_requested` or `dismissed`",
    "source_issue": "web address of the mentioning item (the same item as the `source` link)",
    "commit_id": "SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the "
                 "merge commit (live extraction only)",
    "state_reason": "why an issue was closed: `completed`, `not_planned`, ... (live extraction only)",
    "author_history": "the author's standing as of the event, from earlier events of the log only (added by the release; "
                      "see below)",
    "title_from": "on `renamed`: the title before (live extraction only)",
    "title_to": "on `renamed`: the title after (live extraction only)",
    "push_type": "on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push) or `pr_merge` (another "
                 "pull request merged into this branch)",
    "branch": "on `pushed`: the branch updated (`refs/heads/...`)",
    "before_sha": "on `pushed` and on `head_ref_force_pushed` (when matched to the activity record): the branch head before",
    "after_sha": "on `pushed` and on `head_ref_force_pushed` (when matched): the branch head after",
}

EVENT_GROUPS = [
    ("Opening and closing", {
        "created": "the item was opened (made from the item itself; the timeline has no such event)",
        "closed": "closed; for a merged pull request in the same second as `merged`",
        "reopened": "reopened",
        "merged": "pull request merged",
        "ready_for_review": "draft pull request marked ready for review",
        "convert_to_draft": "pull request turned back into a draft",
        "transferred": "issue moved here from another repository",
        "locked": "conversation locked", "unlocked": "conversation unlocked",
        "pinned": "issue pinned", "unpinned": "issue unpinned"}),
    ("Conversation", {
        "commented": "a comment was posted",
        "mentioned": "an account was @mentioned (the `actor` is the account mentioned)",
        "subscribed": "an account subscribed to notifications (the `actor` is that account)",
        "unsubscribed": "an account unsubscribed",
        "comment_deleted": "a comment was deleted",
        "renamed": "the title changed"}),
    ("Review", {
        "review_requested": "a review was asked of an account or a team",
        "review_request_removed": "a review request was withdrawn",
        "reviewed": "a review was submitted (`review_state`)",
        "review_dismissed": "a review was dismissed"}),
    ("Triage, assignment and planning", {
        "labeled": "a label was added (`label`)", "unlabeled": "a label was removed (`label`)",
        "assigned": "an account was assigned", "unassigned": "an account was unassigned",
        "milestoned": "added to a milestone (`milestone`)", "demilestoned": "removed from a milestone (`milestone`)",
        "marked_as_duplicate": "marked as a duplicate", "unmarked_as_duplicate": "duplicate mark removed",
        "issue_type_added": "issue type set", "issue_type_changed": "issue type changed", "issue_type_removed": "issue type removed",
        "parent_issue_added": "made a sub-issue of another issue", "parent_issue_removed": "parent issue removed",
        "sub_issue_added": "a sub-issue was added", "sub_issue_removed": "a sub-issue was removed",
        "blocking_added": "marked as blocking another issue",
        "added_to_project_v2": "added to a GitHub project", "removed_from_project_v2": "removed from a GitHub project",
        "connected": "linked to an issue or pull request in the Development sidebar",
        "disconnected": "that link removed"}),
    ("Code", {
        "committed": "full variant: a commit of the pull request's final commit list (time from the commit's metadata, "
                     "which can predate the push)",
        "pushed": "the pull request's branch was updated, at GitHub's time (live extraction with push records; branches of "
                  "the repository itself, from March 2023); a force-push the timeline already has stays `head_ref_force_pushed`",
        "head_ref_force_pushed": "the pull request's branch was force-pushed",
        "head_ref_deleted": "the pull request's branch was deleted", "head_ref_restored": "the branch was restored",
        "base_ref_changed": "the target branch was changed",
        "base_ref_force_pushed": "the target branch was force-pushed",
        "automatic_base_change_succeeded": "GitHub retargeted the pull request after its base branch was merged",
        "auto_rebase_enabled": "auto-rebase turned on", "auto_squash_enabled": "auto-merge with squash turned on",
        "auto_merge_disabled": "auto-merge turned off",
        "added_to_stack": "added to a stack of dependent pull requests"}),
    ("Links between items", {
        "referenced": "a commit that mentions the item was pushed (`commit_id` in a live extraction)",
        "cross-referenced": "another issue or pull request mentioned the item (`source` link, `source_issue`)"}),
    ("Coding agent", {
        "copilot_work_started": "GitHub's Copilot coding agent started work on the pull request",
        "copilot_work_finished": "the agent finished", "copilot_work_finished_failure": "the agent stopped with a failure"}),
]

NATIVE_TABLES = {
    "events": "one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description`",
    "event_types": "event type names",
    "event_attributes": "attribute names per event type (`event_type_id`, `description`, `datatype`)",
    "event_attribute_values": "attribute values of events",
    "objects": "one row per object: `id`, `object_type_id`, `description` (readable key, see Identifiers)",
    "object_types": "object type names",
    "object_attributes": "attribute names per object type",
    "object_attribute_values": "attribute values of objects, with a `timestamp` (the object's `ocel_time`)",
    "event_to_object": "event-to-object links with `qualifier_id`",
    "object_to_object": "**dated** object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed",
    "relation_qualifiers": "qualifier names for both link tables",
    "event_to_object_attribute_value": "links from events to attribute values (empty in this build)",
}

CSV_FILES = {
    "<variant>/tables/work-items.csv": [
        ("ocel_object_id", "OCEL id of the `issue` object"), ("issue_number", "number in camunda/camunda-modeler"),
        ("kind_at_opening", "`issue` or `pr`: known when the item is opened"),
        ("timeline_complete", "1 if the whole timeline was recorded"),
        ("closing_event_in_log", "1 if the timeline has a `closed` event (every item is closed on GitHub; 0 for #5305 and #6088)")],
    "<variant>/tables/bots.csv": [
        ("ocel_object_id", "OCEL id of the `user` object"), ("login", "login"),
        ("github_type", "GitHub account type"),
        ("automated", "`yes` (type Bot or a curated automation account), `likely` (login pattern) or `suspected`"),
        ("reason", "why it is listed")],
    "tables/coverage.csv": [
        ("created_month", "month of opening (UTC, `YYYY-MM`)"),
        ("issues_created", "issues opened that month, open or closed"),
        ("issues_still_open", "of these, issues still open when the inventory was taken (absent from the log)"),
        ("prs_created", "pull requests opened that month"), ("prs_still_open", "of these, pull requests still open")],
    "<variant>/tables/event-objects-dated.csv": [
        ("ocel_event_id", "OCEL id of the event"), ("ocel_activity", "its event type"),
        ("ocel_time", "its time, which is the time of the link (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("ocel_object_id", "OCEL id of the object"), ("ocel_object_type", "its object type"),
        ("ocel_qualifier", "the link's qualifier, as in OCEL `event_object`")],
    "<variant>/tables/object-relations-dated.csv": [
        ("ocel_source_id", "OCEL id of the source object (an `issue`; a `commit` for `committed_by`)"),
        ("ocel_target_id", "OCEL id of the target object (`user`, `team`, `issue` or `external_issue`)"),
        ("ocel_qualifier", "relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out)"),
        ("ocel_time", "when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("change", "`added` or `removed`")],
    "tables/leak-prone-fields.csv": [
        ("where", "table, event type or object type"), ("field", "the field"),
        ("shown_before_it_was_known", "what the full variant shows before it was known"),
        ("leak_safe_variant", "what the leak-safe variant does with it")],
}

CONTENTS_PLACEHOLDER = "<contents>"

SPLIT_FILES = [
    ("train.ocel.sqlite, test.ocel.sqlite", "the training and test logs, OCEL 2.0 with the schema of the leak-safe log less "
     "the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end)"),
    ("train.object-relations-dated.csv, test.object-relations-dated.csv", "the dated history, up to each log's end, of every relation whose source is one of its cases or their commits: requests, assignments, cross-references, authors, commit authors"),
    ("train.event-objects-dated.csv, test.event-objects-dated.csv", "each log's event-to-object links with their events' times"),
    ("train.window.json, test.window.json", "the window of each log, its row counts and its checks (the counts of the whole log are in split.json only)"),
    ("cases.csv", "every candidate case and the set it went to, or why it was left out"),
    ("split.json", "the parameters of the split, counts, the items without a closing event, and all checks (including the "
                   "leak audit and PM4Py's OCEL 2.0 checks of both files)"),
]
SPLIT_CASES = [
    ("ocel_object_id", "OCEL id of the case (an `issue` object; with the default, a pull request)"),
    ("issue_number", "its number"), ("kind", "`pr` or `issue`"),
    ("opened", "opening time (UTC)"), ("closed", "last closing time (UTC)"), ("duration_days", "closed − opened, in days"),
    ("set", "`train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or "
            "`excluded: no closing event in the timeline`")]

TRAPS = """## Fields and structures to treat with care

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
"""

# author_history: the actions on someone else's item that make a maintainer, and the event types that get a value (with
# the qualifier of the account whose standing it is)
MAINTAINER_ACTIONS = ("merged", "closed", "reopened", "labeled", "unlabeled", "assigned", "unassigned", "review_requested",
                      "review_request_removed", "milestoned", "demilestoned", "marked_as_duplicate", "locked")
HISTORY_EVENTS = {"created": "created", "commented": "actor", "reviewed": "actor"}


def work_items(db, ledger, out):
    data = json.loads(gzip.decompress(Path(ledger).read_bytes()))
    kind = {i["header"]["number"]: i["header"]["kind"] for i in data["items"]}
    complete = {i["header"]["number"]: bool(i.get("timeline_complete")) for i in data["items"]}
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        rows = c.sql("""select o.id, o.description from main.objects o join main.object_types t
            on t.id=o.object_type_id where t.description='issue' order by o.id""").fetchall()
        closed = {o for (o,) in c.sql("""select distinct l.object_id from main.event_to_object l
            join main.relation_qualifiers q on q.id=l.qualifier_id and q.description='timeline_event'
            join main.events e on e.id=l.event_id join main.event_types t on t.id=e.event_type_id and t.description='closed'""").fetchall()}
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_object_id", "issue_number", "kind_at_opening", "timeline_complete", "closing_event_in_log"])
        for oid, desc in rows:
            n = int(desc.lstrip("#"))
            w.writerow([oid, n, kind[n], int(complete[n]), int(oid in closed)])
    return len(rows)


def coverage(inventory, out):
    items = json.loads(gzip.decompress(Path(inventory).read_bytes()))["items"]
    c = Counter()
    for r in items:
        m = r["created_at"][:7]
        c[(m, r["kind"], "created")] += 1
        c[(m, r["kind"], "still_open_at_inventory")] += r["state"] == "open"
    months = sorted({k[0] for k in c})
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["created_month", "issues_created", "issues_still_open", "prs_created", "prs_still_open"])
        for m in months:
            w.writerow([m, c[(m, "issue", "created")], c[(m, "issue", "still_open_at_inventory")],
                        c[(m, "pr", "created")], c[(m, "pr", "still_open_at_inventory")]])
    return len(months)


def bots(db, out):
    """Automated accounts (common.automated): GitHub type Bot, a curated list of automation accounts typed User, and name patterns."""
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        rows = c.sql("""select o.id, max(case when a.description='login' then v.attribute_value end),
                               max(case when a.description='type' then v.attribute_value end)
                        from main.objects o join main.object_types t on t.id=o.object_type_id and t.description='user'
                        left join main.object_attribute_values v on v.object_id=o.id
                        left join main.object_attributes a on a.id=v.object_attribute_id
                        group by o.id order by o.id""").fetchall()
    n = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_object_id", "login", "github_type", "automated", "reason"])
        for oid, login, typ in rows:
            flag, why = automated(login, typ)
            if flag:
                w.writerow([oid, login or "", typ, flag, why])
                n += 1
    return n


def leak_prone_fields(out):
    """The fields of the full variant that show something before it was known (leaksafe.LEAK_PRONE)."""
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["where", "field", "shown_before_it_was_known", "leak_safe_variant"])
        w.writerows(LEAK_PRONE)
    return len(LEAK_PRONE)


def dated_relations(db, out, history_from=None):
    """The dated history of object-to-object relations (review requests, team requests, assignments, creation, cross-references),
    keyed to the OCEL object IDs of `db` (OCEL 2.0 keeps these relations without time). With `history_from` (the full
    variant), the relations of each qualifier it has come from there, matched to the objects of `db` by their key
    (`objects.description`): the leak-safe variant keeps only relations that hold from the start, and has its own ids.
    Returns (rows, rows of `history_from` that did not match although both objects are in `db`, rows of `history_from`
    with an object that `db` left out)."""
    rows_of = lambda d: f"""select r.source_object_id as so, r.target_object_id as tg, q.description as q, r.timestamp as ts,
            r.qualifier_value is null as removed, r.id as k
        from {d}.main.object_to_object r join {d}.main.relation_qualifiers q on q.id = r.qualifier_id"""
    with duckdb.connect(config={"threads": 1}) as c:
        c.execute(f"attach '{Path(db).as_posix()}' as v (read_only)")
        if history_from is None:
            c.execute(f"create temp table r as {rows_of('v')}")
            unmatched = left_out = 0
        else:   # matched by key; git identities share keys (one object per e-mail, which is not stored), but have no such relations
            c.execute(f"attach '{Path(history_from).as_posix()}' as h (read_only)")
            c.execute(f"""create temp table hr as select x.*, so.description as s, tg.description as t from ({rows_of('h')}) x
                          join h.main.objects so on so.id = x.so join h.main.objects tg on tg.id = x.tg""")
            c.execute("create temp table vk as select description, min(id) as id from v.main.objects group by description having count(*) = 1")
            c.execute(f"""create temp table r as
                select vs.id as so, vt.id as tg, hr.q, hr.ts, hr.removed, hr.k from hr join vk vs on vs.description = hr.s join vk vt on vt.description = hr.t
                union all
                select * from ({rows_of('v')}) where q not in (select distinct q from hr)""")
            left_out = c.sql("""select count(*) from hr where s not in (select description from v.main.objects)
                                or t not in (select description from v.main.objects)""").fetchone()[0]
            unmatched = (c.sql("select count(*) from hr").fetchone()[0] - left_out
                         - c.sql("select count(*) from r where q in (select distinct q from hr)").fetchone()[0])
        rows = c.sql("""select cast(so as varchar), cast(tg as varchar), q, ts, case when removed then 'removed' else 'added' end
            from r order by ts, so, tg, q, k""").fetchall()
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((s, t, q, ts.strftime("%Y-%m-%d %H:%M:%S"), ch) for s, t, q, ts, ch in rows)
    return len(rows), unmatched, left_out


def author_history(ocel_sqlite):
    """{ocel event id: author_history} for the `created`, `commented` and `reviewed` events: the author's standing as of
    the event, from earlier events of the log only: `maintainer` (acted on someone else's item, MAINTAINER_ACTIONS),
    `contributor` (authored a merged pull request), `returning` (opened an issue or pull request), `first-time`."""
    s = sqlite3.connect(f"file:{Path(ocel_sqlite).as_posix()}?mode=ro", uri=True)
    users = {o for (o,) in s.execute("select ocel_id from object where ocel_type = 'user'")}
    tables = {t for (t,) in s.execute("select ocel_type_map from event_map_type")}
    author, first_open, first_merge, first_maint = {}, {}, {}, {}
    created = {}
    for e, t, o in s.execute("""select c.ocel_id, c.ocel_time, eo.ocel_object_id from event_created c
                                join event_object eo on eo.ocel_event_id = c.ocel_id and eo.ocel_qualifier = 'created'"""):
        created.setdefault(e, [t, None, None])[1 if o in users else 2] = o
    for t, user, item in created.values():
        author[item] = user
        if user:
            first_open[user] = min(first_open.get(user, t), t)
    def earliest(d, k, t):
        d[k] = min(d.get(k, t), t)
    for t, item in s.execute("""select m.ocel_time, eo.ocel_object_id from event_merged m join event_object eo
                                on eo.ocel_event_id = m.ocel_id and eo.ocel_qualifier = 'timeline_event'"""):
        if author.get(item):
            earliest(first_merge, author[item], t)
    for et in MAINTAINER_ACTIONS:
        if et not in tables:
            continue
        for t, item, actor in s.execute(f"""select x.ocel_time, i.ocel_object_id, a.ocel_object_id from 'event_{et}' x
                join event_object i on i.ocel_event_id = x.ocel_id and i.ocel_qualifier = 'timeline_event'
                join event_object a on a.ocel_event_id = x.ocel_id and a.ocel_qualifier = 'actor'"""):
            if actor != author.get(item):
                earliest(first_maint, actor, t)
    values = {}
    for et, qual in HISTORY_EVENTS.items():
        for e, t, user in s.execute(f"""select x.ocel_id, x.ocel_time, eo.ocel_object_id from 'event_{et}' x
                join event_object eo on eo.ocel_event_id = x.ocel_id and eo.ocel_qualifier = ?""", (qual,)):
            if user not in users:
                continue
            before = lambda d: d.get(user, "9999") < t
            values[e] = ("maintainer" if before(first_maint) else "contributor" if before(first_merge)
                         else "returning" if before(first_open) else "first-time")
    s.close()
    return values


def dated_event_objects(ocel_sqlite, out):
    """Every event-to-object link with the time and type of its event, as one table. OCEL 2.0 keeps the time in each
    event type's own table; this saves the join."""
    s = sqlite3.connect(f"file:{Path(ocel_sqlite).as_posix()}?mode=ro", uri=True)
    maps = [m for (m,) in s.execute("select ocel_type_map from event_map_type")]
    times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in maps)
    rows = s.execute(f"""select eo.ocel_event_id, e.ocel_type, t.ocel_time, eo.ocel_object_id, o.ocel_type, eo.ocel_qualifier
        from event_object eo join event e on e.ocel_id = eo.ocel_event_id join ({times}) t on t.ocel_id = eo.ocel_event_id
        join object o on o.ocel_id = eo.ocel_object_id
        order by t.ocel_time, cast(eo.ocel_event_id as integer), eo.ocel_qualifier, cast(eo.ocel_object_id as integer)""")
    n = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_event_id", "ocel_activity", "ocel_time", "ocel_object_id", "ocel_object_type", "ocel_qualifier"])
        for r in rows:
            w.writerow(r)
            n += 1
    s.close()
    return n


def md(cell):
    return str(cell).replace("|", "\\|")


def variant_counts(db, ocel_sqlite):
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        one = lambda sql: c.sql(sql).fetchone()[0]
        native = {"events": one("select count(*) from main.events"), "event_types": one("select count(*) from main.event_types"),
                  "objects": one("select count(*) from main.objects"), "e2o": one("select count(*) from main.event_to_object"),
                  "dated_o2o": one("select count(*) from main.object_to_object"),
                  "pushed": one("""select count(*) from main.events e join main.event_types t on t.id = e.event_type_id
                                   and t.description = 'pushed'""")}
    s = sqlite3.connect(f"file:{Path(ocel_sqlite).as_posix()}?mode=ro", uri=True)
    native["ocel_o2o"] = s.execute("select count(*) from object_object").fetchone()[0]
    native["ocel_qualifiers"] = ", ".join(f"`{q}`" for (q,) in s.execute("select distinct ocel_qualifier from object_object order by 1"))
    s.close()
    return native


def variants_section(full_db, full_ocel, safe_db, safe_ocel, report):
    """Section on the two variants: what each is for, their sizes, and every difference with its count."""
    f, l = variant_counts(full_db, full_ocel), variant_counts(safe_db, safe_ocel)
    r = report.get("leak-safe", {})
    cm = r.get("commits") or {}
    ti = r.get("titles") or {}
    rows = [("Events", f"{f['events']:,} of {f['event_types']} types", f"{l['events']:,} of {l['event_types']} types"),
            ("Objects", f"{f['objects']:,}", f"{l['objects']:,}"),
            ("Event-to-object links", f"{f['e2o']:,}", f"{l['e2o']:,}"),
            ("Object-to-object relations in the OCEL file (undated)", f"{f['ocel_o2o']:,}: {f['ocel_qualifiers']}", f"{l['ocel_o2o']:,}: {l['ocel_qualifiers']}"),
            ("Dated object-to-object rows in the DuckDB file", f"{f['dated_o2o']:,}", f"{l['dated_o2o']:,}")]
    removed = r.get("relations_removed") or {}
    survival = r.get("survival_links_removed") or {}
    extra = r.get("extraction_time_attributes_removed") or {}
    diffs = [
        ("`author_association`", f"{r.get('author_association_values_removed', 0):,} values removed; `author_history` stays in both"),
        ("Commits", f"{cm.get('committed_events_removed', 0):,} `committed` events removed; {cm.get('contains_links', 0):,} `contains` links "
                    f"on the `merged` events; {cm.get('committed_by', 0):,} `committed_by` relations; {cm.get('commits_known_at_merge', 0):,} "
                    "commit objects timed at the earliest merge that lists them, with `committer_date`. "
                    f"{cm.get('commits_only_in_pull_requests_not_merged', 0):,} commits of the {cm.get('pull_requests_not_merged', 0):,} "
                    "pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at "
                    "the last closing would tell which closings are final" if cm.get("changed") else "no `committed` events"),
        ("Items of this repository not in the log", (lambda m: f"{sum(m.get('events', {}).values()):,} `cross-referenced` events "
         f"from {m.get('objects', 0):,} of them removed, with their `external_issue` objects. The log holds the items closed at "
         "extraction, so such an item was still open then (all but two that GitHub's listing no longer holds); the type of the source object would tell "
         "the mentioning item's state at extraction" if m.get("objects") else "none")(r.get("mentions_by_items_not_in_log_removed") or {})),
        ("Reviews dismissed later", f"{r.get('dismissed_reviews_removed', 0):,} `reviewed` events with `review_state` `dismissed` removed: "
         "GitHub gives a review's state at extraction, so a review dismissed later shows `dismissed` from its submission, and "
         "the state it was submitted with was not recorded" if r.get("dismissed_reviews_removed") else "none"),
        ("Branch updates while closed", f"{r.get('pushes_while_closed_removed', 0):,} `pushed` events removed (made between a closing "
                                        "and a reopening: PyStack't assigns updates up to the last closing, so they are there only "
                                        "if the pull request is reopened later)" if f["pushed"] else
         "none in this build (`pushed` events come with a live extraction with push records)"),
        ("Relations that change over time", ("removed from the object-to-object tables (dated rows of the DuckDB file): " + ", ".join(f"`{k}` {v:,}" for k, v in sorted(removed.items()))
                                             + "; their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv`") if removed else "none"),
        ("Links that exist only if a commit survived", ", ".join(f"`{k}` {v:,}" for k, v in sorted(survival.items())) + " removed" if survival
         else "none in this build (`head` and `commit` links come with a live extraction)"),
        ("Titles", "kept with their dated history" if ti.get("title_history") else
         f"removed ({ti.get('titles_removed', 0):,} values): this build has no title history ({ti.get('renamed_events', 0):,} renames without "
         "their titles), so the titles are those at extraction"),
        ("`external_issue` values at extraction", ", ".join(f"`{k}` {v:,}" for k, v in extra.items()) + " removed" if extra
         else "none in this build (a live extraction adds title, state and closing times)"),
        ("Ids", (f"all {sum(r['ids_renumbered'].values()):,} rows " if r.get("ids_renumbered") else "all rows ")
                + "numbered anew in time order (events by time, objects by the time of their initial row), and every table "
                "stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, "
                "item by item, so that an item's ids form one block whose size reflects its whole history."),
        ("Re-export", "in both variants, `pystackt.export_to_ocel2` on the DuckDB file gives the OCEL file next to it, with the "
                      "PyStack't revision named in the README (checked at build)"),
    ]
    L = ["The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and "
         "exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The two variants have the same "
         "objects; the leak-safe variant has fewer events, links and relations, and other ids (below). To relate the two, use the "
         "objects' own keys (`number`, `sha`, `id`, `url`).", "",
         "- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including "
         "fields that show something before it was known (`tables/leak-prone-fields.csv`, and the last section). Use it for "
         "discovery, descriptive analysis and further exports.",
         "- **`leak-safe/`** removes every such field, so that a model or a time-based analysis cannot use the future through "
         "it. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.", "",
         "| | `full/` | `leak-safe/` |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows] + ["",
         "What the leak-safe variant changes:", "", "| Field | Change |", "|---|---|"] + [f"| {a} | {b} |" for a, b in diffs] + [""]
    return L


def split_section(split):
    """Section on leak-safe/split/: how it was made, and what each file holds."""
    s = json.loads((split / "split.json").read_text(encoding="utf-8"))
    c, tr, te = s["chosen"], s["train_log"]["cut"], s["test_log"]["cut"]
    kinds = lambda d: " and ".join(f"{v:,} {'PRs' if k == 'pr' else 'issues'}" for k, v in d.items()) or "none"
    un = s.get("items_without_closing_event") or {"count": {}, "items": []}
    L = ["Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with work items as cases "
         f"({'pull requests' if s['cases'] == 'pr' else s['cases']}):", "",
         f"1. The {c['trim']:.0%} longest cases are dropped: those open longer than {c['duration_cutoff_days']} days ({kinds(s['dropped_long'])}).",
         f"2. Cases that start in the last {c['duration_cutoff_days']} days before the end of data ({c['end_of_data'][:10]}), "
         f"from {c['end_window_start'][:10]}, are dropped: the log holds closed items only ({kinds(s['dropped_end_window'])}).",
         f"3. The separation time, {c['separation'][:16].replace('T', ' ')} UTC, is the start of the last {s['test_share']:.0%} of the remaining cases.",
         f"4. Training: the {kinds(s['train_cases'])} completed before the separation. Test: the {kinds(s['test_cases'])} still running "
         f"at the separation or started after it ({s['test_cases_started_before_separation']} started before it; their earlier events are in the test log).", "",
         "Each log keeps only its own period and its own cases:", "",
         f"- **Events.** Training: events before the separation ({tr['event']:,}); test: events up to the end of data ({te['event']:,}). "
         "In both, only events linked to one of the log's cases.",
         f"- **Event-to-object links** go with their events ({tr['event_object']:,} and {te['event_object']:,}).",
         f"- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), "
         f"kept when their source is one of the log's cases or one of their commits ({tr['object_object']:,} and {te['object_object']:,}). "
         "An item that only mentions a case is in the log as the `source` of a `cross-referenced` event, without its relations. The dated history of every "
         f"relation of its cases up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` "
         f"({s['train_log']['dated_relation_rows']:,} and {s['test_log']['dated_relation_rows']:,} rows).",
         f"- **Objects** are those the kept links reach ({tr['object']:,} and {te['object']:,}), with their attribute values up to the log's end.",
         "- **Commits** are timed at the earliest merge in the log that lists them. In the leak-safe log that merge can be "
         "of an item the split leaves out (a dropped case, or a training case for the test log); the log does not show it. "
         f"Re-timed: {s['train_log'].get('commits_timed_at_their_first_link_in_the_cut', 0):,} and {s['test_log'].get('commits_timed_at_their_first_link_in_the_cut', 0):,}.",
         "- **Leak audit.** split.json (`checks.leak_audit`) holds the leak audit of both logs.",
         f"- **In both logs.** An event that links a training case and a test case is in both logs ({s.get('in_both_logs', {}).get('events', 0):,}: "
         + (", ".join(f"`{k}` {v:,}" for k, v in s.get("in_both_logs", {}).get("event_types", {}).items()) or "none")
         + "), with the objects it reaches. Objects in both: "
         + (", ".join(f"{v:,} `{k}`" for k, v in s.get("in_both_logs", {}).get("objects", {}).items()) or "none") + ".",
         "- **Which cases each set holds.** A test case is one that closed within the duration cutoff and before the end of data, "
         "so the hard cases, long or still open, are not in it. Merge rate of the pull requests still open 48 h after opening: "
         + "; ".join(f"{k} {v['merged_among_open_48h']:.1%} of {v['prs_open_48h']:,}" for k, v in s.get("selection", {}).items()
                     if v.get("merged_among_open_48h") is not None) + ".", "",
         "**A hidden test set.** Only `train.*` holds nothing after the separation. Everything else shows the test period or "
         "its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, both whole variants and their "
         "`tables/`, and `tables/coverage.csv`. A challenge that withholds the test set gives participants `train.*` only. "
         "Test prefixes are cut with `split.py window` at a time (every relation and object row after it is removed); a "
         "per-case prefix that only deletes events would leave commit objects and `committed_by` rows that start at the merge.", "",
         f"Items without a closing event: {sum(un['count'].values())}"
         + ("" if not un["items"] else " (" + ", ".join(f"#{u['number']}" for u in un["items"]) + ", "
            + " and ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in sorted(un["count"].items())) + ")")
         + ". GitHub lists them as closed, but "
         "their timeline has no `closed` event, so the log does not hold their end and they cannot be cases. split.json lists "
         "them with GitHub's closing time; cases.csv lists those of the case kind.", "",
         "| File | Holds |", "|---|---|"] + [f"| `{f}` | {m} |" for f, m in SPLIT_FILES] + ["",
         "`cases.csv`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in SPLIT_CASES] + [""]
    return L


def build_dictionary(db, ocel_sqlite, out, title, traps, split=None, variants=None):
    """DATA_DICTIONARY.md, read from the full variant's files; `variants` = (leak-safe DuckDB, leak-safe OCEL, build report)
    adds the section on the two variants."""
    undocumented = []
    headings = []

    def H(text):
        headings.append(text)
        return f"## {len(headings)}. {text}"

    def meaning(table, key):
        if key in table:
            return table[key] if isinstance(table[key], str) else table[key][0]
        undocumented.append(key)
        return "(not yet described)"

    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        q = lambda sql: c.sql(sql).fetchall()
        objs = dict(q("""select t.description, count(*) from main.objects o join main.object_types t on t.id=o.object_type_id group by 1"""))
        oattrs = q("""select t.description, a.description, a.datatype, count(v.id), count(distinct v.attribute_value)
                      from main.object_attributes a join main.object_types t on t.id=a.object_type_id
                      left join main.object_attribute_values v on v.object_attribute_id=a.id group by all order by 1, 2""")
        user_keys = dict(q("""select split_part(o.description, ':', 1), count(*) from main.objects o join main.object_types t
                              on t.id=o.object_type_id and t.description='user' group by 1"""))
        committer_names = q("""select count(distinct o.description) from main.objects o where o.description like 'committer:%'""")[0][0]
        web_flow = q("""select count(*) from main.event_to_object l join main.objects o on o.id=l.object_id
                        where o.description = 'committer:GitHub'""")[0][0]
        shared_logins = q("""select v.attribute_value, count(*) from main.object_attribute_values v join main.object_attributes a
                             on a.id=v.object_attribute_id and a.description='login' group by 1 having count(*) > 1""")
        evs = {t: (n, a, b) for t, n, a, b in q("""select t.description, count(*), min(e.timestamp), max(e.timestamp) from main.events e
                                                  join main.event_types t on t.id=e.event_type_id group by 1""")}
        links = q("""select et.description, qq.description, ot.description, count(*) from main.event_to_object l
                     join main.relation_qualifiers qq on qq.id=l.qualifier_id join main.events e on e.id=l.event_id
                     join main.event_types et on et.id=e.event_type_id join main.objects o on o.id=l.object_id
                     join main.object_types ot on ot.id=o.object_type_id group by all order by 1, 4 desc""")
        no_actor = dict(q("""select et.description, count(*) from main.events e join main.event_types et on et.id=e.event_type_id
                             where not exists (select 1 from main.event_to_object l join main.relation_qualifiers qq on qq.id=l.qualifier_id
                                               where l.event_id=e.id and qq.description='actor') group by 1"""))
        eattr_filled = q("""select a.description, et.description, count(v.id), count(distinct v.attribute_value) from main.event_attributes a
                            join main.event_types et on et.id=a.event_type_id left join main.event_attribute_values v on v.event_attribute_id=a.id
                            group by all order by 1, 3 desc""")
        top_values = q("""select a.description, v.attribute_value, count(*) n from main.event_attribute_values v
                          join main.event_attributes a on a.id=v.event_attribute_id group by 1, 2
                          qualify row_number() over (partition by a.description order by n desc, v.attribute_value) <= 5 order by 1, 3 desc""")
        attr_distinct = dict(q("""select a.description, count(distinct v.attribute_value) from main.event_attribute_values v
                                   join main.event_attributes a on a.id=v.event_attribute_id group by 1"""))
        dated = q("""select qq.description, st.description, tt.description,
                       count(*) filter (where o.qualifier_value is not null), count(*) filter (where o.qualifier_value is null),
                       count(distinct (o.source_object_id, o.target_object_id)), min(o.timestamp), max(o.timestamp)
                     from main.object_to_object o join main.relation_qualifiers qq on qq.id=o.qualifier_id
                     join main.objects s on s.id=o.source_object_id join main.object_types st on st.id=s.object_type_id
                     join main.objects t on t.id=o.target_object_id join main.object_types tt on tt.id=t.object_type_id
                     group by all order by 4 desc""")
        multi_pr_commits = q("""select count(*) from (select l.object_id from main.event_to_object l
                                join main.relation_qualifiers qq on qq.id=l.qualifier_id and qq.description='timeline_event'
                                join main.objects o on o.id=l.object_id join main.object_types t on t.id=o.object_type_id and t.description='commit'
                                group by 1 having count(*) > 1)""")[0][0]
    s = sqlite3.connect(f"file:{Path(ocel_sqlite).as_posix()}?mode=ro", uri=True)
    tables = [r[0] for r in s.execute("select name from sqlite_master where type='table' order by name")]
    columns = {t: [r[1] for r in s.execute(f"pragma table_info('{t}')")] for t in tables}
    rows = {t: s.execute(f"select count(*) from '{t}'").fetchone()[0] for t in tables}
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    omap = dict(s.execute("select ocel_type, ocel_type_map from object_map_type"))
    static = dict(((qq, tt), n) for qq, tt, n in s.execute(
        """select oo.ocel_qualifier, o.ocel_type, count(*) from object_object oo join object o on o.ocel_id=oo.ocel_target_id group by 1, 2"""))
    changes = dict(s.execute(" union all ".join(
        f"select '{t}', count(*) from 'object_{m}' where ocel_changed_field is not null" for t, m in omap.items())))
    s.close()
    fixed = ["event", "object", "event_object", "object_object", "event_map_type", "object_map_type"]
    n_event_tables = sum(1 for t in tables if t.startswith("event_") and t not in fixed)
    n_object_tables = sum(1 for t in tables if t.startswith("object_") and t not in fixed)
    has_split = bool(split and (split / "split.json").exists())

    L = [f"# {title}: data dictionary", "",
         "What every file, table, column, type, qualifier and relation of this package means. Counts, value lists and "
         "table layouts were read from the files of this package when it was built: the full variant, unless a passage "
         "names the leak-safe one.", "",
         CONTENTS_PLACEHOLDER, ""]

    L += [H("Files"), "", "| File | Role |", "|---|---|",
          f"| `full/{title}.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |",
          f"| `full/{title}.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |",
          f"| `full/promg/{title}/` | PromG export of the full variant: `data/event_log.csv` and one `data/object_<type>.csv` per object type, with JSON headers in `json_files/` |",
          f"| `leak-safe/{title}.duckdb`, `leak-safe/{title}.ocel.sqlite` | the same log without the fields that show something before it was known, with ids in time order |",
          "| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `work-items.csv`, `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |",
          *([f"| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |"] if has_split else []),
          "| `tables/leak-prone-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |",
          "| `tables/coverage.csv` | created and still-open items per month |", ""]

    if variants:
        L += [H("The two variants"), ""] + variants_section(db, ocel_sqlite, *variants)

    L += [H("Identifiers"), "",
          "- The OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files "
          "of a variant (`<variant>/tables/`, and `split/` in the leak-safe one) use that variant's ids (`ocel_object_id`, "
          "`ocel_source_id`, `ocel_target_id`).",
          "- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, "
          "item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used "
          "as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of "
          "their initial row). In both variants, every table of the DuckDB and the OCEL file is stored in id order.",
          "- The DuckDB `objects.description` is a readable key: `#<number>` (issue), `sha:<SHA>` (commit), `user:<GitHub id>` or "
          "`committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). "
          "The OCEL file does not carry these keys; the attributes `number`, `sha`, `id` and `url` identify the objects there.",
          "- Issues and pull requests share one number sequence in camunda/camunda-modeler; `issue.number` is that number.",
          "- All times are UTC with second precision.", ""]

    L += [H("OCEL 2.0 tables"), "",
          f"`{title}.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys. "
          f"The full variant has {len(tables)} tables:", "", "| Table | Columns | Rows | Holds |", "|---|---|---:|---|"]
    holds = {"event": "every event and its type", "object": "every object and its type",
             "event_object": "event-to-object links (E2O) with qualifier",
             "object_object": "object-to-object relations (O2O) with qualifier, **without time**",
             "event_map_type": "event type → table-name suffix", "object_map_type": "object type → table-name suffix"}
    for t in fixed:
        L.append(f"| `{t}` | {', '.join(f'`{x}`' for x in columns[t])} | {rows[t]:,} | {holds[t]} |")
    changed = ", ".join(f"{t} {n:,}" for t, n in changes.items() if n) or "none in this build"
    L += [f"| `event_<type>` ({n_event_tables} tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |",
          f"| `object_<type>` ({n_object_tables} tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | "
          f"one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: {changed}) |", "",
          "`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced "
          "(" + (", ".join(f"`{a}` → `event_{b}`" for a, b in emap.items() if a != b) or "none") + "). "
          "Times are stored as text `YYYY-MM-DD HH:MM:SS`.", ""]

    L += [H("Object types"), "", "| Type | Objects | What one object is | `ocel_time` of its row |", "|---|---:|---|---|"]
    for t, n in sorted(objs.items(), key=lambda x: -x[1]):
        L.append(f"| `{t}` (`object_{omap.get(t, t)}`) | {n:,} | {meaning(OBJECT_TYPES, t)} | {OBJECT_TYPES.get(t, ('', '—'))[1]} |")
    notes = []
    if user_keys.get("committer"):
        notes.append(f"{user_keys['committer']} `user` objects ({committer_names} distinct names) are git identities, not GitHub accounts: "
                     "PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only "
                     f"through `committer` (full) or `committed_by` (leak-safe). They have no attributes, so their OCEL row has time 1970-01-01 and empty values. "
                     f"The same person usually also has a `user:<id>` object; the two are not linked. `committer:GitHub` "
                     f"({web_flow:,} commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or \"Update branch\" merges).")
    for login, k in shared_logins:
        notes.append(f"{k} GitHub accounts share the login `{login}` (different ids); use `id` to tell accounts apart.")
    if multi_pr_commits:
        notes.append(f"{multi_pr_commits} commits belong to more than one pull request (one object, several `committed` events; "
                     "in the leak-safe variant, one `contains` link per merged pull request).")
    L += [""] + [f"- {x}" for x in notes] + ["", "Object attributes:", "", "| Type | Attribute | Type of value | Values | Distinct | Meaning |",
                                             "|---|---|---|---:|---:|---|"]
    for t, a, d, n, k in oattrs:
        L.append(f"| `{t}` | `{a}` | {d} | {n:,} | {k:,} | {meaning(OBJECT_ATTRIBUTES, (t, a))} |")
    if variants:
        L.append(f"| `commit` | `committer_date` | timestamp | leak-safe only | | {OBJECT_ATTRIBUTES[('commit', 'committer_date')]} |")

    by_type = {}
    for et, qq, ot, n in links:
        by_type.setdefault(et, []).append(f"`{qq}`→`{ot}` {n:,}")
    attrs_by_type = {}
    for a, et, n, k in eattr_filled:
        if n:
            attrs_by_type.setdefault(et, []).append(f"`{a}`")
    L += ["", H("Event types"), "",
          "Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). "
          "The column *Links* lists every link of the type with its count; *Attributes* lists attributes with values.", ""]
    described = set()
    for group, types in EVENT_GROUPS:
        present = [t for t in types if t in evs]
        if not present:
            continue
        L += [f"### {group}", "", "| Event type | Meaning | Events | First | Last | Links | Attributes |", "|---|---|---:|---|---|---|---|"]
        for t in sorted(present, key=lambda x: -evs[x][0]):
            n, a, b = evs[t]
            described.add(t)
            L.append(f"| `{t}` | {types[t]} | {n:,} | {str(a)[:10]} | {str(b)[:10]} | {'; '.join(by_type.get(t, []))} | "
                     f"{', '.join(attrs_by_type.get(t, [])) or '—'} |")
        L.append("")
    rest = sorted(set(evs) - described, key=lambda x: -evs[x][0])
    if rest:
        undocumented += rest
        L += ["### Other", "", "| Event type | Events | First | Last | Links |", "|---|---:|---|---|---|"]
        L += [f"| `{t}` | {evs[t][0]:,} | {str(evs[t][1])[:10]} | {str(evs[t][2])[:10]} | {'; '.join(by_type.get(t, []))} |" for t in rest]
        L.append("")
    if "pushed" not in evs:
        L += ["This build has no `pushed` events: the branch updates of pull requests come with a live extraction with push "
              "records (`scripts/run.py`), from the repository's activity record.", ""]
    missing = {t: n for t, n in no_actor.items() if t not in ("created", "committed")}
    L += ["`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. "
          "GitHub's payload names no account for " + ", ".join(f"{n:,} `{t}`" for t, n in sorted(missing.items(), key=lambda x: -x[1])) +
          " events; they have no `actor` link.", ""]

    qual_counts = {}
    for et, qq, ot, n in links:
        qual_counts.setdefault(qq, [0, set(), set()])
        qual_counts[qq][0] += n
        qual_counts[qq][1].add(et)
        qual_counts[qq][2].add(ot)
    L += [H("Event-to-object qualifiers (OCEL `event_object`)"), "",
          "An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). "
          "`tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the "
          "events in that period and no others.", "",
          "| Qualifier | Meaning | Object types | Event types | Links |", "|---|---|---|---:|---:|"]
    for qq, (n, ets, ots) in sorted(qual_counts.items(), key=lambda x: -x[1][0]):
        L.append(f"| `{qq}` | {meaning(E2O, qq)} | {', '.join(f'`{o}`' for o in sorted(ots))} | {len(ets)} | {n:,} |")
    for qq in ("contains", "head", "commit"):
        if qq not in qual_counts:
            L.append(f"| `{qq}` | {E2O[qq]} | `commit` | | {'leak-safe only' if qq == 'contains' else 'none in this build'} |")

    L += ["", H("Object-to-object relations"), "",
          "The relations exist in two forms:", "",
          "- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. "
          "OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps "
          "only relations that hold from the moment their source exists (`created`, `committed_by`).",
          "- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in "
          "the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, "
          "with its time. The same history can be rebuilt from the OCEL events named below; this was checked entry by entry.", "",
          "| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |",
          "|---|---|---|---|---|---:|---:|---:|---|---|"]
    for qq, st, tt, added, removed, pairs, first, last in dated:
        _, by, rem = O2O.get(qq, ("", "?", "?"))
        L.append(f"| `{qq}` | `{st}` → `{tt}` | {meaning(O2O, qq)} | {by} | {rem} | {static.get((qq, tt), 0):,} | {added:,} | {removed:,} | "
                 f"{str(first)[:10]} | {str(last)[:10]} |")
    if variants:
        L.append(f"| `committed_by` | `commit` → `user` | {O2O['committed_by'][0]} | {O2O['committed_by'][1]} | never | leak-safe only | | | | |")
    L += ["", "In the full variant a pull request reaches its commits through its `committed` events; in the leak-safe variant a "
          "merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no "
          "commits there). The issue a pull request resolves appears as a `cross-referenced` "
          "event of the issue, from the pull request (`source`).", ""]

    L += [H("Event attributes"), "",
          "Extended attributes (all but `author_association` and `author_history`) are read from the timeline event itself and "
          "describe the event when it happened.", "", "| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |", "|---|---|---|---:|---:|---|"]
    per_attr = {}
    for a, et, n, k in eattr_filled:
        per_attr.setdefault(a, [[], 0, attr_distinct.get(a, 0), []])
        if n:
            per_attr[a][0].append(f"`{et}`")
            per_attr[a][1] += n
        else:
            per_attr[a][3].append(et)
    tops = {}
    for a, v, n in top_values:
        tops.setdefault(a, []).append(f"{md(v)} ({n:,})")
    for a, (filled, n, k, empty) in sorted(per_attr.items()):
        top = "" if a in ("source_issue", "before_sha", "after_sha", "commit_id", "title_from", "title_to") else "; ".join(tops.get(a, []))
        L.append(f"| `{a}` | {meaning(EVENT_ATTRIBUTES, a)} | {', '.join(filled)} | {n:,} | {k:,} | {top} |")
    for a, (filled, n, k, empty) in sorted(per_attr.items()):
        if empty:
            with_column = [et for et in empty if a in columns.get(f"event_{emap.get(et, et)}", [])]
            L += ["", f"PyStack't also declares `{a}` for {len(empty)} event types where GitHub gives no value"
                  + (f"; {len(with_column)} of their OCEL tables carry the empty column." if with_column else "; their OCEL tables have no such column.")]
    hist = Counter()
    with sqlite3.connect(f"file:{Path(ocel_sqlite).as_posix()}?mode=ro", uri=True) as h:
        for et in HISTORY_EVENTS:
            if "author_history" in columns.get(f"event_{et}", []):
                hist.update(dict(h.execute(f"select author_history, count(*) from 'event_{et}' group by 1")))
    if hist:
        L += ["", "**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the "
              "author's standing in the repository as of the event, from earlier events of the log only: `maintainer` (acted on "
              "someone else's item with triage or write access before), `contributor` (authored a pull request merged before), "
              "`returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it cannot reveal "
              "an outcome. Values on `created`, `commented` and `reviewed`: "
              + ", ".join(f"{k} {v:,}" for k, v in hist.most_common()) + "."]
    L += ["", "A live extraction also fills `commit_id` (`referenced`, `closed`, `merged`), `state_reason` (`closed`, `reopened`) "
          "and `title_from` and `title_to` (`renamed`).", ""]

    L += [H("Companion CSV files"), ""]
    for f, cols in CSV_FILES.items():
        L += [f"`{f}`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in cols] + [""]

    if has_split:
        L += [H("Training and test logs (`leak-safe/split/`)"), ""] + split_section(split)
    L += [H("Native DuckDB tables (Stack't format)"), "",
          f"`{title}.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL "
          "file next to it is exported from them; `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives it again "
          "with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys).", "",
          "| Table | Holds |", "|---|---|"] + [f"| `{t}` | {m} |" for t, m in NATIVE_TABLES.items()] + [""]

    L += [traps.replace("## Fields and structures to treat with care", H("Fields to treat with care"))]
    L[L.index(CONTENTS_PLACEHOLDER)] = "Contents: " + " · ".join(f"{i} {t}" for i, t in enumerate(headings, 1))
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return sorted(set(map(str, undocumented)))


def counts(db):
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        one = lambda sql: c.sql(sql).fetchone()[0]
        return {"events": one("select count(*) from main.events"), "event_types": one("select count(*) from main.event_types"),
                "objects": one("select count(*) from main.objects"), "e2o": one("select count(*) from main.event_to_object"),
                "objects_by_type": c.sql("""select t.description, count(*) from main.objects o join main.object_types t
                    on t.id=o.object_type_id group by 1 order by 2 desc""").fetchall(),
                "first": str(one("select min(timestamp) from main.events"))[:10], "last": str(one("select max(timestamp) from main.events"))[:10]}


def describe_pystackt(ps, version=None, commit=""):
    """`PyStack't <version>, commit <sha> on branch <b> [with uncommitted changes]` from a provenance record."""
    ps = ps or {}
    code = f"PyStack't {ps.get('version', version)}, commit `{(ps.get('commit') or commit or '')[:7]}`"
    if ps.get("branch"):
        code += f" on branch `{ps['branch']}`"
    if ps.get("uncommitted_src_changes_sha256"):
        code += f" with uncommitted changes (SHA-256 of the diff `{ps['uncommitted_src_changes_sha256'][:16]}`)"
    return code


def readme(out, name, manifest, inventory_observed, full, safe, has_split, exported_with=None):
    r = manifest.get("rebuild", {})
    code = describe_pystackt(r.get("pystackt") or manifest.get("pystackt_code"), manifest.get("pystackt"), manifest.get("pystackt_commit"))
    export = describe_pystackt(exported_with) if exported_with else code
    options = r.get("options") if r else manifest.get("options")
    objects = lambda c: ", ".join(f"{n:,} {t}" for t, n in c["objects_by_type"])
    lines = [
        f"# {name}: object-centric event log of camunda/camunda-modeler (BPI Challenge 2027)", "",
        "Every issue and pull request of the public GitHub repository `camunda/camunda-modeler` that was closed when the data was "
        "collected, with its full GitHub timeline, as an object-centric event log in OCEL 2.0 format and in PyStack't's Stack't format.", "",
        "## Two variants", "",
        "| | `full/` | `leak-safe/` |", "|---|---|---|",
        "| What it is | PyStack't's output, with `author_history` added | the same log without the fields that show something before it was known |",
        "| Use it for | discovery, descriptive analysis, further exports with PyStack't | prediction, analyses of what was known when, the training and test logs |",
        f"| Events | {full['events']:,} of {full['event_types']} types | {safe['events']:,} of {safe['event_types']} types |",
        f"| Objects | {objects(full)} | {objects(safe)} |",
        f"| Event-to-object links | {full['e2o']:,} | {safe['e2o']:,} |", "",
        "The leak-safe variant removes GitHub's `author_association` (a value at extraction), replaces commit events timed by git "
        "metadata with links from the merge to the final commits (commits of pull requests never merged are only in the full "
        "variant), keeps only object-to-object relations that hold from the "
        "start (the others stay dated in the events), and drops titles and other values recorded at extraction. "
        "`DATA_DICTIONARY.md` §2 lists every difference with its count; `tables/leak-prone-fields.csv` lists the fields.", "",
        "| | |", "|---|---|",
        f"| Time span | {full['first']} to {full['last']} (UTC) |",
        f"| Observation | GitHub timelines collected {manifest['started_utc'][:16]} to {manifest['finished_utc'][:16]} UTC; open items listed {inventory_observed[:16]} UTC |",
        f"| Extraction | {code}; `get_github_log` options: {options or 'defaults'} |",
        f"| Export | {export}: `export_to_ocel2` of each DuckDB file gives the OCEL file next to it (checked at build) |", "",
        "## Files", "", "| File | Contents |", "|---|---|",
        f"| `full/{name}.ocel.sqlite`, `leak-safe/{name}.ocel.sqlite` | **The event log** (OCEL 2.0 SQLite, with declared keys and one initial row per object). Opens in PM4Py, Ocelot and other OCEL 2.0 tools. |",
        f"| `full/{name}.duckdb`, `leak-safe/{name}.duckdb` | The same logs in PyStack't's Stack't tables (DuckDB), from which the OCEL files were exported (see Export above). |",
        f"| `full/promg/` | The full variant as CSV tables with JSON headers, for PromG (event knowledge graphs). |",
        *(["| `leak-safe/split/` | A training and a test log (OCEL 2.0) made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases. `DATA_DICTIONARY.md` explains it. |"] if has_split else []),
        "| `full/tables/`, `leak-safe/tables/` | Tables keyed to the OCEL ids of their variant (the ids differ between the variants): `object-relations-dated.csv` (when each review request, team request and assignment was added or removed, and when each cross-reference was made), `event-objects-dated.csv` (every event-to-object link with its event's time and type), `work-items.csv` (whether each item is an issue or a pull request, as known when it was opened), `bots.csv` (automated accounts, including some that GitHub types as `User`). |",
        "| `tables/leak-prone-fields.csv` | The fields of the full variant that show something before it was known, and what the leak-safe variant does with them. |",
        "| `tables/coverage.csv` | Items created and still open per month, to correct for the closed-only extraction. |",
        "| `DATA_DICTIONARY.md` | What every file, table, column, object and event type, qualifier and relation means, the two variants, and fields to treat with care. |",
        "| `examples/` | Loading examples (PM4Py; Python's `sqlite3`), run on both variants before release. |",
        "| `deposit.json` | Metadata for the repository deposit. |",
        "| `SHA256SUMS` | SHA-256 checksums of all files. |", "",
        "## Loading", "", "```", "pip install pm4py",
        f"python examples/load_pm4py.py leak-safe/{name}.ocel.sqlite", f"python examples/load_sql.py full/{name}.ocel.sqlite", "",
        "pip install pystackt   # the Stack't tables: explore them, or export again (see below)",
        f"python -c \"import pystackt; pystackt.export_to_ocel2('full/{name}.duckdb', 'main', 'ocel2', 'again.sqlite')\"", "```", "",
        "The export writes a copy of the log into schema `ocel2` of the DuckDB file, so run it on a copy if the file should stay "
        "as released. To get the OCEL files of this package again, use the PyStack't revision named under Export, or a release "
        "that includes its changes. PyStack't 0.1.0 exports the same events, objects and relations from these files, but "
        "without keys and without an initial row per object, so that PM4Py then reads only the objects without attributes.", "",
        "OCEL 2.0 stores object-to-object relations without time. Who was asked to review, or assigned, at a given moment can be "
        "rebuilt from the `review_requested`, `review_request_removed`, `assigned` and `unassigned` events and their links "
        "(qualifiers `requested_reviewer`, `requested_team`, `assignee`), and cross-references from the `cross-referenced` events and their `source` link. `examples/load_sql.py` shows the query. This was checked "
        "against the dated history in the DuckDB file: every entry is recovered. `tables/object-relations-dated.csv` of each variant holds the same history ready to use.", "",
        "## Reuse", "",
        "The data describe public activity on GitHub and include public account logins and commit messages. GitHub's terms govern "
        "the reuse of information collected from GitHub, including the Acceptable Use Policies on information usage "
        "(https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies). The organizers set the "
        "licence of this package at deposit.", "",
        "## Verify", "", "`sha256sum -c SHA256SUMS` (Linux, macOS, Git Bash)."]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def deposit(out, manifest, n, exported_with=None):
    r = manifest.get("rebuild", {})
    meta = {"title": "BPI Challenge 2027: object-centric event log of camunda/camunda-modeler",
            "version": "release candidate", "resource_type": "dataset",
            "description": "Object-centric event log (OCEL 2.0 and PyStack't's Stack't format) of all closed issues and pull "
                           "requests of the public GitHub repository camunda/camunda-modeler, extracted with PyStack't, for the "
                           "BPI Challenge 2027. Two variants: the full log, and a leak-safe log (with training and test logs) "
                           "that shows nothing before it was known.",
            "keywords": ["process mining", "object-centric process mining", "OCEL 2.0", "event log", "BPI Challenge", "GitHub",
                         "predictive process monitoring", "data leakage"],
            "source": "https://github.com/camunda/camunda-modeler", "observation_utc": manifest["finished_utc"], "work_items": n,
            "extraction": {"tool": "PyStack't", "pystackt": r.get("pystackt") or manifest.get("pystackt_code"),
                           "options": r.get("options") if r else manifest.get("options"), "functions": ["get_github_log"]},
            "export": {"tool": "PyStack't", "pystackt": exported_with, "functions": ["export_to_ocel2", "export_to_promg"]},
            "related": ["https://lienbosmans.github.io/pystackt/", "https://www.ocel-standard.org/"],
            "license": "to be decided by the organizers (see README, Reuse)",
            "creators": [{"name": f"<family name, given name of organizer {k}>", "affiliation": "<affiliation>",
                          "orcid": "<ORCID, optional>"} for k in (1, 2, 3)],   # Zenodo's creator format; three organizers
            "doi": "assigned by the repository at publication"}
    (out / "deposit.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def run_examples(out, name, pm_python):
    """The loading examples on the OCEL file of each variant."""
    captured = dict(capture_output=True, encoding="utf-8", errors="replace")   # not the console code page: PM4Py may print other bytes
    checks = {}
    for variant in VARIANTS:
        sqlite = str((out / variant / f"{name}.ocel.sqlite").resolve())
        r = subprocess.run([sys.executable, "-B", str(out / "examples" / "load_sql.py"), sqlite], **captured)
        checks[f"{variant}/load_sql"] = {"exit": r.returncode, "output": r.stdout.strip().splitlines(), "error": r.stderr.strip()[-500:]}
        if pm_python:
            r = subprocess.run([pm_python, "-B", str(out / "examples" / "load_pm4py.py"), sqlite], **captured, env=env_without_venv())
            checks[f"{variant}/load_pm4py"] = {"exit": r.returncode, "output": r.stdout.strip().splitlines(), "error": r.stderr.strip()[-500:]}
    return checks


def pm4py_checks(out, name, pm_python):
    """PM4Py's OCEL 2.0 relational checks and import (validate.py ocel) on the OCEL file of each variant."""
    res = {}
    for variant in VARIANTS:
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "validation.json"
            subprocess.run([pm_python, "-B", str(Path(__file__).with_name("validate.py")), "ocel", str(out / variant / f"{name}.ocel.sqlite"),
                            "--out", str(report)], check=True, env=env_without_venv())
            v = json.loads(report.read_text(encoding="utf-8"))
        res[variant] = {k: v.get(k) for k in ("pm4py", "schema_passed", "schema_failed", "stored")}
    return res


def cmd_variants(argv=None):
    p = argparse.ArgumentParser(description="Build the two variants of the release from a finished extraction.")
    p.add_argument("folder", type=Path, help="extraction folder with events.duckdb and ocel.sqlite")
    p.add_argument("--name", default="modeler")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--summary", type=Path, required=True)
    a = p.parse_args(argv)
    for stale in (f"{a.name}.duckdb", f"{a.name}.ocel.sqlite", f"{a.name}.pystackt.sqlite"):   # files of a single-variant layout
        (a.out / stale).unlink(missing_ok=True)
    for stale in ("promg", "split"):
        shutil.rmtree(a.out / stale, ignore_errors=True)
    from rebuild import pystackt_provenance   # here, not at the top: it loads PyStack't's GitHub extractor
    report = {"exported_with": pystackt_provenance()}
    report.update(build_variants(a.folder, a.out, a.name, author_history(a.folder / "ocel.sqlite")))
    checks = report["checks"]
    full_db = a.out / "full" / f"{a.name}.duckdb"
    for v in VARIANTS:
        (a.out / v / "tables").mkdir(exist_ok=True)
        n, unmatched, left_out = dated_relations(a.out / v / f"{a.name}.duckdb", a.out / v / "tables" / "object-relations-dated.csv",
                                                 history_from=full_db if v == "leak-safe" else None)
        report[v]["dated_relation_rows"] = n
        report[v]["dated_relation_rows_of_objects_left_out"] = left_out
        checks.setdefault("dated_relations_unmatched", {})[v] = unmatched
    checks["reexport_differs"] = {v: reexport_identical(a.out / v / f"{a.name}.duckdb", a.out / v / f"{a.name}.ocel.sqlite") for v in VARIANTS}
    checks["all_passed"] = (checks["commits"]["all_passed"] and checks["renumbering"]["all_passed"]
                            and not any(checks["reexport_differs"].values()) and not any(checks["dated_relations_unmatched"].values()))
    a.summary.parent.mkdir(parents=True, exist_ok=True)
    a.summary.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(report["checks"], indent=1, default=str))
    if not report["checks"]["all_passed"]:
        raise SystemExit("variant checks failed; see " + str(a.summary))


def cmd_package(argv=None):
    import pystackt
    p = argparse.ArgumentParser(description="Complete the release package around the two variants (run `variants` and `split` first).")
    p.add_argument("folder", type=Path, help="extraction folder with manifest.json, source.json.gz, inventory.json.gz")
    p.add_argument("--name", default="modeler")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--variants", type=Path, required=True, help="the summary written by `variants`")
    p.add_argument("--pm-python", help="Python with PM4Py, for PM4Py's checks and loading example")
    p.add_argument("--check", type=Path, required=True, help="JSON file for the checks")
    a = p.parse_args(argv)
    out, name = a.out, a.name
    full, safe = out / "full", out / "leak-safe"
    report = json.loads(a.variants.read_text(encoding="utf-8"))
    manifest = json.loads((a.folder / "manifest.json").read_text(encoding="utf-8"))
    inventory = json.loads(gzip.decompress((a.folder / "inventory.json.gz").read_bytes()))
    with tempfile.TemporaryDirectory() as tmp:   # the PromG export writes a schema into the DuckDB file: export from a copy
        copy = Path(tmp) / "copy.duckdb"
        shutil.copyfile(full / f"{name}.duckdb", copy)
        shutil.rmtree(full / "promg", ignore_errors=True)
        (full / "promg").mkdir()   # PyStack't's PromG export expects the parent folder to exist
        pystackt.export_to_promg(quack_db=str(copy), schema_in="main", schema_out="promg", parent_folder=str(full / "promg"), dataset_name=name)
    tables = out / "tables"
    tables.mkdir(exist_ok=True)
    for stale in ("event-objects-dated.csv", "work-items.csv", "bots.csv", "object-relations-dated.csv"):   # these are per variant
        (tables / stale).unlink(missing_ok=True)
    m = coverage(a.folder / "inventory.json.gz", tables / "coverage.csv")
    leak_prone_fields(tables / "leak-prone-fields.csv")
    for v in (full, safe):   # keyed to the variant's own ids
        (v / f"{name}.event-objects-dated.csv").unlink(missing_ok=True)
        if not (v / "tables" / "object-relations-dated.csv").exists():
            raise SystemExit(f"{v / 'tables' / 'object-relations-dated.csv'} is missing: run `variants` first")
        n = work_items(v / f"{name}.duckdb", a.folder / "source.json.gz", v / "tables" / "work-items.csv")
        bots(v / f"{name}.duckdb", v / "tables" / "bots.csv")
        dated_event_objects(v / f"{name}.ocel.sqlite", v / "tables" / "event-objects-dated.csv")
    (out / "examples").mkdir(exist_ok=True)
    for example in ("load_pm4py.py", "load_sql.py"):
        shutil.copyfile(Path(__file__).with_name("examples") / example, out / "examples" / example)
    undescribed = build_dictionary(full / f"{name}.duckdb", full / f"{name}.ocel.sqlite", out / "DATA_DICTIONARY.md", name, TRAPS,
                                   split=safe / "split", variants=(safe / f"{name}.duckdb", safe / f"{name}.ocel.sqlite", report))
    readme(out, name, manifest, inventory["summary"]["observed_utc"], counts(full / f"{name}.duckdb"), counts(safe / f"{name}.duckdb"),
           (safe / "split" / "split.json").exists(), report.get("exported_with"))
    deposit(out, manifest, n, report.get("exported_with"))
    with (out / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as f:
        for path in sorted(x for x in out.rglob("*") if x.is_file() and x.name != "SHA256SUMS"):
            with path.open("rb") as s:
                f.write(f"{hashlib.file_digest(s, 'sha256').hexdigest()}  {path.relative_to(out).as_posix()}\n")
    audit_rows = audit(out, name)
    leaks = [r for r in audit_rows if r["result"].startswith("LEAK")]
    checks = {"leak_audit": audit_rows, "leaks_in_leak_safe_files": len(leaks), "examples": run_examples(out, name, a.pm_python)}
    if a.pm_python:
        checks["pm4py"] = pm4py_checks(out, name, a.pm_python)
    failed = [k for k, v in checks["examples"].items() if v["exit"]]
    pm_failed = [k for k, v in (checks.get("pm4py") or {}).items() if v.get("schema_failed")]
    checks["passed"] = not (leaks or failed or pm_failed or undescribed)
    a.check.parent.mkdir(parents=True, exist_ok=True)
    a.check.write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"work_items": n, "coverage_months": m, "files": sorted(x.relative_to(out).as_posix() for x in out.iterdir()),
                      "leaks_in_leak_safe_files": [f"{r['file']}: {r['check']}" for r in leaks], "example_failures": failed,
                      "pm4py_failures": pm_failed, "dictionary_undescribed": undescribed}, indent=1))
    if not checks["passed"]:
        raise SystemExit(f"release checks failed; see {a.check}")


COMMANDS = {"variants": cmd_variants, "package": cmd_package}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
