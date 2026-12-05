"""The release package, built in two steps from a finished extraction (nothing is uploaded). The training and test
logs (split.py) are made between the two steps, from the leak-safe variant.

  variants  <out>/full/<name>.duckdb and <name>.ocel.sqlite hold PyStack't's tables with author_history and their OCEL 2.0
            export. <out>/leak-safe/ holds the same with the fields that show something before it was known removed
            or replaced (see leaksafe.py). Each variant gets tables/object-relations-dated.csv, the dated
            object-to-object history keyed to its ids (in the leak-safe variant also the relations it leaves out of
            object_object, recovered from its events). The checks (commit links, the events removed before an item's
            opening, a renumbering that keeps the content and puts ids in time order, the OCEL files against their
            DuckDB files, every recovered relation found in the full variant), the PyStack't revision and what each
            change did go to --summary.
  package   Everything around the variants (run `variants` and `split` first): each variant's tables/ keyed to its own
            ids (bots, dated event-to-object links, also of the training and test logs), the
            shared tables/leaking-fields.csv, DATA_DICTIONARY.md (generated from the built files), README.md (what a
            download of the package holds: provenance, loading and reuse), examples/, deposit.json and SHA256SUMS. Then
            the checks, written to --check: the leak audit of every file (leaksafe.audit, which the leak-safe files must
            pass), PM4Py's OCEL 2.0 checks of the four OCEL files, and the loading examples run on both variants.

  python -B scripts/release/release.py variants modeler/data --name modeler --out modeler/release --summary modeler/results/release/variants.json
  python -B scripts/release/release.py package modeler/data --name modeler --out modeler/release --variants modeler/results/release/variants.json \\
      --pm-python <python with pm4py> --check modeler/results/release/release-check.json
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from common import (ITEM_TYPES, OWN_ITEM, RELATION_ADDS, RELATION_REMOVALS, RELATION_TARGETS, automated, background_resources,
                    connect_duckdb, env_without_venv, event_times, open_ocel, sql_in, type_tables)

background_resources()
from leaksafe import HISTORY_EVENTS, LEAKING_FIELDS, SHA_ATTRIBUTES, audit, build_variants
from split import failed_checks

VARIANTS = ("full", "leak-safe")
OBJECT_TYPES = {
    "issue": ("An issue of the repository, in any state. Issues and pull requests share one sequence of numbers.",
              "opening time (equals the time of its `created` event), and in the leak-safe variant, for an issue transferred "
              "from another repository, the transfer"),
    "pull_request": ("A pull request of the repository, in any state. GitHub's REST API gives a pull request as an issue "
                     "with a `pull_request` field, so the two share one sequence of numbers.",
                     "opening time (equals the time of its `created` event), and in the training and test logs, for a "
                     "pull request outside the cases, its first link there"),
    "commit": ("A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe "
               "variant keeps the commits of merged pull requests only.",
               "in the full variant the committer date from the commit's metadata, which can predate the push, and in "
               "the leak-safe variant the earliest merge that brought it in"),
    "user": ("Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git "
             "identity that committed a commit (key `committer:<name>`, see below).",
             "in the full variant the account creation date for a GitHub account, with current attribute values, and "
             "1970-01-01 for a git identity, and in the leak-safe variant its first link (the creation date is the attribute "
             "`created_at`)"),
    "team": ("A GitHub team of the repository's organisation that was asked to review.",
             "in the full variant not known (1970-01-01), and in the leak-safe variant its first link"),
    "external_issue": ("An issue or pull request outside the log (in another repository, or one of this repository that "
                       "is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing "
                       "side is in the log, not its own timeline.",
                       "in the full variant its opening time (`opened_at`), and in the leak-safe variant its first link"),
}

OBJECT_ATTRIBUTES = {
    ("issue", "number"): "number in the repository (`#number` on GitHub)",
    ("issue", "title"): "title, dated: the title at opening, then one change row per rename",
    ("pull_request", "number"): "number in the repository (`#number` on GitHub)",
    ("pull_request", "title"): "title, dated: the title at opening, then one change row per rename",
    ("pull_request", "timeline_url"): "API address of the item's timeline",
    ("commit", "committer_date"): "leak-safe variant: the commit's git committer date (the earliest over its pull requests), "
                                  "which the full variant gives its `committed` event",
    ("issue", "timeline_url"): "API address of the item's timeline",
    ("commit", "sha"): "commit SHA",
    ("commit", "commit_message"): "full commit message",
    ("commit", "url"): "web address of the commit",
    ("user", "id"): "GitHub account id (stable when the login changes)",
    ("user", "login"): "login at extraction time",
    ("user", "type"): "`User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`)",
    ("user", "url"): "web address of the account",
    ("user", "created_at"): "leak-safe variant: the account's creation date, which the full variant gives as the time of "
                            "the account's row (empty for git identities and for accounts whose date GitHub does not give)",
    ("team", "id"): "GitHub team id",
    ("team", "name"): "team name",
    ("team", "slug"): "team slug (`@<organisation>/<slug>`)",
    ("team", "privacy"): "team visibility",
    ("team", "url"): "web page of the team",
    ("external_issue", "repository"): "`owner/name` of the other repository",
    ("external_issue", "number"): "its number there",
    ("external_issue", "kind"): "`issue` or `pull_request`",
    ("external_issue", "url"): "web address",
    ("external_issue", "title"): "its title at extraction (full variant)",
    ("external_issue", "state"): "`open` or `closed` at extraction (full variant)",
    ("external_issue", "opened_at"): "when it was opened",
    ("external_issue", "closed_at"): "when it was closed, as at extraction (full variant)",
    ("external_issue", "merged_at"): "when it was merged, as at extraction (full variant)",
}

E2O = {
    "timeline_event": "the item whose timeline holds the event (an `issue` or `pull_request` object), and on `committed` events also the commit",
    "actor": "the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed)",
    "created": "on `created` events: the item itself and its author",
    "source": "on `cross-referenced` events: the item that mentioned this one, inside the log (`issue` or `pull_request`) or outside it (`external_issue`)",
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
    ("created", "external_issue"): ("author of the item in the other repository", "its opening there (no event of the log)", "never"),
    "assignee": ("account assigned to the item", "`assigned`", "`unassigned`"),
    "requested_reviewer": ("account asked to review the pull request", "`review_requested`",
                           "`review_request_removed`, while a request answered by a review ends without a row (GitHub logs "
                           "no event for it), so pair the request with the reviewer's `reviewed` event"),
    "requested_team": ("team asked to review the pull request", "`review_requested`", "`review_request_removed`"),
    "referenced_by": ("the target mentioned the source item (the source is an item of the log, the target the mentioning item)",
                      "`cross-referenced`", "never"),
    "committed_by": ("leak-safe variant: the git identity that committed the commit (the source is the commit)",
                     "the earliest merge among the pull requests that list the commit (in the training and test "
                     "logs, the earliest in that log)", "never"),
}

EVENT_ATTRIBUTES = {
    "author_association": "the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) "
                          "at extraction time, not at the event",
    "label": "name of the label added or removed",
    "milestone": "title of the milestone",
    "review_state": "the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later "
                    "dismissal is its own `review_dismissed` event)",
    "commit_id": "SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the "
                 "merge commit, on `reviewed` the commit reviewed (in the leak-safe variant a pseudonym, see below)",
    "review_id": "GitHub's id of the review, on `reviewed` and on the `review_dismissed` event that dismissed it",
    "inferred_from": "full variant, on `closed`: `closed_at` for a closing that GitHub has no event for, added at the "
                     "item's closing time without an actor",
    "state_reason": "why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ...",
    "author_history": "the author's standing as of the event, from earlier events of the log only (added by the release, "
                      "described below)",
    "title_from": "on `renamed`: the title before",
    "title_to": "on `renamed`: the title after",
    "push_type": "on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push), or `pr_merge` and "
                 "`merge_queue_merge` (another pull request merged into this branch, directly or through the merge queue)",
    "branch": "on `pushed`: the branch updated (`refs/heads/...`)",
    "before_sha": "on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch "
                  "head before (in the leak-safe variant a pseudonym)",
    "after_sha": "on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after (in the leak-safe variant a pseudonym)",
}

EVENT_GROUPS = [
    ("Opening and closing", {
        "created": "the item was opened (made from the item itself, since the timeline has no such event)",
        "closed": "closed, for a merged pull request in the same second as `merged`",
        "reopened": "reopened",
        "merged": "pull request merged",
        "ready_for_review": "draft pull request marked ready for review",
        "convert_to_draft": "pull request turned back into a draft",
        "transferred": "issue moved here from another repository",
        "locked": "conversation locked", "unlocked": "conversation unlocked",
        "pinned": "issue pinned", "unpinned": "issue unpinned", "user_blocked": "an account was blocked from the organisation"}),
    ("Conversation", {
        "commented": "a comment was posted",
        "mentioned": "an account was @mentioned (the `actor` is the account mentioned)",
        "subscribed": "an account subscribed to notifications (the `actor` is that account)",
        "unsubscribed": "an account unsubscribed",
        "comment_deleted": "a comment was deleted",
        "issue_comment_pinned": "a comment was pinned above the conversation", "issue_comment_unpinned": "a pinned comment was unpinned",
        "renamed": "the title changed"}),
    ("Review", {
        "review_requested": "a review was asked of an account or a team",
        "review_request_removed": "a review request was withdrawn",
        "reviewed": "a review was submitted (`review_state`)",
        "review_dismissed": "a review was dismissed",
        "line-commented": "a comment on a line of the pull request's diff (one event per comment, with its author)",
        "commit-commented": "a comment on a commit of the pull request (one event per comment, with its author)"}),
    ("Triage, assignment and planning", {
        "labeled": "a label was added (`label`)", "unlabeled": "a label was removed (`label`)",
        "assigned": "an account was assigned", "unassigned": "an account was unassigned",
        "milestoned": "added to a milestone (`milestone`)", "demilestoned": "removed from a milestone (`milestone`)",
        "marked_as_duplicate": "marked as a duplicate", "unmarked_as_duplicate": "duplicate mark removed",
        "issue_type_added": "issue type set", "issue_type_changed": "issue type changed", "issue_type_removed": "issue type removed",
        "issue_field_added": "a value set in a custom issue field", "issue_field_changed": "a value of a custom issue field changed",
        "issue_field_removed": "a value of a custom issue field removed",
        "parent_issue_added": "made a sub-issue of another issue", "parent_issue_removed": "parent issue removed",
        "sub_issue_added": "a sub-issue was added", "sub_issue_removed": "a sub-issue was removed",
        "blocking_added": "marked as blocking another issue", "blocking_removed": "no longer marked as blocking another issue",
        "blocked_by_added": "marked as blocked by another issue", "blocked_by_removed": "no longer marked as blocked by another issue",
        "added_to_project_v2": "added to a GitHub project", "removed_from_project_v2": "removed from a GitHub project",
        "project_v2_item_status_changed": "its status in a GitHub project changed",
        "added_to_project": "added to a classic GitHub project board", "removed_from_project": "removed from a classic project board",
        "moved_columns_in_project": "moved to another column of a classic project board",
        "converted_note_to_issue": "created from a note on a classic project board",
        "converted_from_draft": "created from a draft issue in a GitHub project",
        "converted_to_discussion": "converted into a GitHub discussion",
        "connected": "linked to an issue or pull request in the Development sidebar",
        "disconnected": "that link removed"}),
    ("Code", {
        "committed": "full variant: a commit of the pull request's final commit list (timed by the commit's metadata, "
                     "which can predate the push)",
        "pushed": "the pull request's branch was updated, at GitHub's time, from the repository activity list (branches "
                  "of the repository itself, from the date the list starts). Updates count from the branch's creation, so "
                  "some come before the pull request was opened (the leak-safe variant leaves these out), and updates "
                  "made after it closed are left out. A "
                  "force-push that the timeline already has stays `head_ref_force_pushed`",
        "head_ref_force_pushed": "the pull request's branch was force-pushed",
        "head_ref_deleted": "the pull request's branch was deleted", "head_ref_restored": "the branch was restored",
        "base_ref_changed": "the target branch was changed",
        "base_ref_force_pushed": "the target branch was force-pushed",
        "automatic_base_change_succeeded": "GitHub retargeted the pull request after its base branch was merged",
        "auto_rebase_enabled": "auto-rebase turned on", "auto_squash_enabled": "auto-merge with squash turned on",
        "auto_merge_enabled": "auto-merge turned on", "auto_merge_disabled": "auto-merge turned off",
        "added_to_merge_queue": "added to the merge queue", "removed_from_merge_queue": "removed from the merge queue",
        "base_ref_deleted": "the target branch was deleted",
        "deployed": "deployed to an environment", "deployment_environment_changed": "the deployment environment changed",
        "added_to_stack": "added to a stack of dependent pull requests"}),
    ("Links between items", {
        "referenced": "a commit that mentions the item was pushed (`commit_id`)",
        "cross-referenced": "another issue or pull request mentioned the item (`source` link)"}),
    ("Coding agent", {
        "copilot_work_started": "GitHub's Copilot coding agent started work on the pull request",
        "copilot_work_finished": "the agent finished", "copilot_work_finished_failure": "the agent stopped with a failure"}),
]

NATIVE_TABLES = {
    "events": "one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description`",
    "event_types": "event type names",
    "event_attributes": "attribute names per event type (`event_type_id`, `description`, `datatype`)",
    "event_attribute_values": "attribute values of events",
    "objects": "one row per object: `id`, `object_type_id`, `description` (a readable key, see Identifiers)",
    "object_types": "object type names",
    "object_attributes": "attribute names per object type",
    "object_attribute_values": "attribute values of objects, with a `timestamp` (the object's `ocel_time`)",
    "event_to_object": "event-to-object links with `qualifier_id`",
    "object_to_object": "dated object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed",
    "relation_qualifiers": "qualifier names for both link tables",
    "event_to_object_attribute_value": "links from events to attribute values (PyStack't writes none)",
}

CSV_FILES = {
    "<variant>/tables/bots.csv": [
        ("ocel_object_id", "OCEL id of the `user` object"), ("login", "login"),
        ("github_type", "GitHub account type"),
        ("automated", "`yes` (type Bot or a listed automation account), `likely` (login pattern) or `suspected`"),
        ("reason", "why it is listed")],
    "<variant>/tables/event-objects-dated.csv": [
        ("ocel_event_id", "OCEL id of the event"), ("ocel_activity", "its event type"),
        ("ocel_time", "its time, which is the time of the link (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("ocel_object_id", "OCEL id of the object"), ("ocel_object_type", "its object type"),
        ("ocel_qualifier", "the link's qualifier, as in OCEL `event_object`")],
    "<variant>/tables/object-relations-dated.csv": [
        ("ocel_source_id", "OCEL id of the source object (an `issue` or `pull_request`, a `commit` for `committed_by`, an "
                           "`external_issue` for its `created`)"),
        ("ocel_target_id", "OCEL id of the target object (`user`, `team`, `issue`, `pull_request` or `external_issue`)"),
        ("ocel_qualifier", "relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out)"),
        ("ocel_time", "when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("change", "`added` or `removed`")],
    "tables/leaking-fields.csv": [
        ("where", "table, event type or object type"), ("field", "the field"),
        ("shown_before_it_was_known", "what the full variant shows before it was known"),
        ("leak_safe_variant", "what the leak-safe variant does with it")],
}

CONTENTS_PLACEHOLDER = "<contents>"

SPLIT_FILES = [
    ("train.ocel.sqlite, test.ocel.sqlite", "the training and test logs in OCEL 2.0, with the schema of the leak-safe log less "
     "the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end)"),
    ("train.object-relations-dated.csv, test.object-relations-dated.csv", "the dated history, up to each log's end, of every relation whose source is one of its cases, their commits or its issues: requests, assignments, cross-references, authors and committers"),
    ("train.event-objects-dated.csv, test.event-objects-dated.csv", "each log's event-to-object links with their events' times"),
    ("train.window.json, test.window.json", "the period of each log, its row counts and its checks (the counts of the whole log, and the types it lacks because they first occur later, are in split.json only)"),
    ("cases.csv", "every candidate case and the set it went to, or why it was left out (it shows the test cases' outcomes)"),
    ("train.cases.csv, test.cases.csv", "the cases of each log, with their ids in that log (the training cases hold nothing after the separation time)"),
    ("split.json", "the parameters of the split (with the training set size for each number of longest cases dropped), "
                   "counts and the checks of both cuts"),
]
SPLIT_CASES = [
    ("ocel_object_id", "OCEL id of the case (a `pull_request` object) in the leak-safe log, and in `train.cases.csv` and `test.cases.csv` its id in that log"),
    ("number", "its number"),
    ("opened", "opening time (UTC)"), ("closed", "last closing time (UTC), empty if open at the end of the data"),
    ("duration_days", "closed − opened, in days (to the end of the log if open)"),
    ("set", "`train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or "
            "`dropped: open at the end of data`")]

CARE = """## Fields and structures to treat with care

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
"""

def bots(db, out):
    """Automated accounts (common.automated): GitHub type Bot, a curated list of automation accounts typed User, and name patterns."""
    with connect_duckdb(db, read_only=True) as c:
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


def leaking_fields(out):
    """The fields of the full variant that show something before it was known (leaksafe.LEAKING_FIELDS)."""
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["where", "field", "shown_before_it_was_known", "leak_safe_variant"])
        w.writerows(LEAKING_FIELDS)
    return len(LEAKING_FIELDS)


def dated_relations(db, out, full=None):
    """The dated history of object-to-object relations (review requests, team requests, assignments, creation, cross-references),
    keyed to the OCEL object ids of `db` (OCEL 2.0 keeps these relations without time). The full variant holds it in
    `object_to_object`. The leak-safe variant holds there only the relations that hold from the start (`created`,
    `committed_by`), so the others are recovered from its events and their links (RELATION_TARGETS), as `validate.py
    history` recovers them from an OCEL file. `full` (the full variant's DuckDB file) then checks each recovered row,
    matched by the keys of its objects (`objects.description`), against the full variant's rows. Returns (rows,
    recovered rows that the full variant lacks)."""
    rows_of = lambda d: f"""select r.source_object_id as so, r.target_object_id as tg, q.description as q, r.timestamp as ts,
            r.qualifier_value is null as removed, r.id as k
        from {d}.main.object_to_object r join {d}.main.relation_qualifiers q on q.id = r.qualifier_id"""
    targets = {k: v for k, v in RELATION_TARGETS.items() if k != "created"}   # `created` holds from the start
    recovered = f"""select i.object_id as so, x.object_id as tg, case qx.description {" ".join(f"when '{k}' then '{v}'" for k, v in targets.items())}
            end as q, e.timestamp as ts, et.description in {sql_in(RELATION_REMOVALS)} as removed, x.id as k
        from v.main.events e
        join v.main.event_types et on et.id = e.event_type_id and et.description in {sql_in(RELATION_ADDS + RELATION_REMOVALS)}
        join v.main.event_to_object i on i.event_id = e.id
        join v.main.relation_qualifiers qi on qi.id = i.qualifier_id and qi.description in {sql_in(OWN_ITEM)}
        join v.main.objects io on io.id = i.object_id
        join v.main.object_types it on it.id = io.object_type_id and it.description in {sql_in(ITEM_TYPES)}
        join v.main.event_to_object x on x.event_id = e.id and x.object_id <> i.object_id
        join v.main.relation_qualifiers qx on qx.id = x.qualifier_id and qx.description in {sql_in(targets)}"""
    with connect_duckdb() as c:
        c.execute(f"attach '{Path(db).as_posix()}' as v (read_only)")
        c.execute(f"create temp table r as {rows_of('v')}")
        missing = 0
        if full is not None:
            c.execute(f"attach '{Path(full).as_posix()}' as h (read_only)")
            c.execute(f"create temp table e as {recovered}")
            key = lambda d, t: f"""select s.description as s, g.description as g, x.q, x.ts, x.removed from {t} x
                join {d}.main.objects s on s.id = x.so join {d}.main.objects g on g.id = x.tg"""
            missing = c.sql(f"""select count(*) from ({key('v', 'e')} except all {key('h', f"({rows_of('h')})")})""").fetchone()[0]
            c.execute("insert into r select * from e")
        rows = c.sql("""select cast(so as varchar), cast(tg as varchar), q, ts, case when removed then 'removed' else 'added' end
            from r order by ts, so, tg, q, k""").fetchall()
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((s, t, q, ts.strftime("%Y-%m-%d %H:%M:%S"), ch) for s, t, q, ts, ch in rows)
    return len(rows), missing


def dated_event_objects(ocel_sqlite, out):
    """Every event-to-object link with the time and type of its event, as one table, which saves the join with the table
    of each event type that OCEL 2.0 keeps the time in."""
    s = open_ocel(ocel_sqlite)
    rows = s.execute(f"""select eo.ocel_event_id, e.ocel_type, t.ocel_time, eo.ocel_object_id, o.ocel_type, eo.ocel_qualifier
        from event_object eo join event e on e.ocel_id = eo.ocel_event_id
        join ({event_times(type_tables(s, "event").values())}) t on t.ocel_id = eo.ocel_event_id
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


def variants_section(full_db, full_ocel, safe_db, safe_ocel, report):
    """Section on the two variants: what each is for, their sizes, and every difference with its count."""
    f, l = counts(full_db, full_ocel), counts(safe_db, safe_ocel)
    r = report["leak-safe"]
    cm, cc = r["commits"], report["checks"]["commits"]["counts"]   # fix 2, and the commits that stay after fixes 6 to 8
    rows = [("Events", f"{f['events']:,} of {f['event_types']} types", f"{l['events']:,} of {l['event_types']} types"),
            ("Objects", f"{f['objects']:,}", f"{l['objects']:,}"),
            ("Event-to-object links", f"{f['e2o']:,}", f"{l['e2o']:,}"),
            ("Object-to-object relations in the OCEL file (undated)", f"{f['ocel_o2o']:,}: {f['ocel_qualifiers']}", f"{l['ocel_o2o']:,}: {l['ocel_qualifiers']}"),
            ("Dated object-to-object rows in the DuckDB file", f"{f['dated_o2o']:,}", f"{l['dated_o2o']:,}")]
    removed, surviving = r["relations_removed"], r["links_to_surviving_commits_removed"]
    extra, shas = r["extraction_time_attributes_removed"], r["shas_in_event_attributes_replaced"]
    early, gone, first = r["events_before_opening_removed"], r["deleted_accounts_removed"], r["objects_at_first_link"]
    listed = lambda d: ", ".join(f"`{k}` {v:,}" for k, v in d.items())
    diffs = [
        ("`author_association`", f"{r['author_association_values_removed']:,} values removed, while `author_history` stays, "
                                 "computed from the earlier events that the leak-safe variant keeps"),
        ("Commits", f"{cm['committed_events_removed']:,} `committed` events removed. In their place, {cc['contains_links']:,} `contains` links "
                    f"on the `merged` events, {cc['committed_by']:,} `committed_by` relations and {cc['commits']:,} "
                    "commit objects that start at the earliest merge that lists them, with `committer_date`. "
                    f"{cm['commits_only_in_pull_requests_not_merged']:,} commits of the {cm['pull_requests_not_merged']:,} "
                    "pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at "
                    "the last closing would tell which closings are final"
                    + (f". {cm['commits_known_at_merge'] - cc['commits']:,} more went with the merges of the pull requests that "
                       "`ghost` opened (below)" if cm["commits_known_at_merge"] > cc["commits"] else "")),
        ("Relations that change over time", ("removed from the object-to-object tables (dated rows of the DuckDB file): " + ", ".join(f"`{k}` {v:,}" for k, v in sorted(removed.items()))
                                             + ". Their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv`") if removed else "none"),
        ("Links that exist only if a commit survived", ", ".join(f"`{k}` {v:,}" for k, v in sorted(surviving.items())) + " removed"),
        ("SHAs in event attributes", f"{shas['values']:,} values (`commit_id`, `before_sha`, `after_sha`) of {shas['shas']:,} "
                                     "SHAs replaced by pseudonyms (`sha-1`, `sha-2`, ..., in the order in which they first appear), which "
                                     "keep equal SHAs equal but match no commit object"),
        ("Values at extraction", ", ".join(f"`{k}` {v:,}" for k, v in extra.items()) + " removed"),
        ("Events before the opening of an item they link", (listed(early) + " removed: branch updates made before their pull "
                                                            "request was opened, the events of a draft issue before the issue "
                                                            "made from it was opened, and the events of a transferred item and "
                                                            "its cross-references before the transfer")
                                                           if early else "none"),
        ("Deleted accounts (`ghost`)", (f"{sum(gone['events'].values()):,} events removed ({listed(gone['events'])}): those that "
                                        "link the account `ghost` or an object it created, and the other events of the assignments "
                                        f"and review requests these start or end. Objects removed: {listed(gone['objects'])}")
                                       if gone["objects"] else "not in the log"),
        ("Objects that nothing links any more", f"{listed(r['orphans_removed']['objects'])} removed, with "
                                                f"{r['orphans_removed']['relations']:,} relations: the commits above that no merge "
                                                "lists, and the accounts, git identities and items outside the log that only "
                                                "removed events, commits or items linked"),
        ("Object times", f"every object starts at its first link, with the value that each attribute has then: "
                         f"{listed(first['objects_moved'])} moved there ({first['values_replaced']:,} earlier attribute "
                         f"value{'' if first['values_replaced'] == 1 else 's'} left out), and {first['relations_moved']:,} relations moved to the later of their objects' first links. Every account has "
                         f"`created_at`, its creation date ({first['accounts_with_creation_date']:,}, empty for "
                         f"{first['accounts_without_creation_date']:,}: git identities and accounts whose date GitHub does not give)"),
        ("Ids", f"all {sum(r['ids_renumbered'].values()):,} rows "
                "numbered anew in time order (events by time, ties by a hash of their item's key, objects by the time of their "
                "initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the "
                "ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole "
                "history."),
        ("Export", "in both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next to it, with the "
                   "PyStack't revision named in the README, and its rows then stored in id order (a new export holds the same "
                   "rows, not necessarily in that order)"),
    ]
    L = ["The package holds the log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and "
         "exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer "
         "events, objects (no commits of pull requests never merged, no account `ghost` and nothing it created), links and "
         "relations, other times for objects, and other ids (below). To relate the two, use the "
         "objects' own keys (`number`, `sha`, `id`, `url`).", "",
         "- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including "
         "fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for "
         "discovery, descriptive analysis and further exports.",
         "- **`leak-safe/`** removes or replaces these fields, so that a model or a time-based analysis cannot use the future "
         "through them. It keeps two kinds of values, the account and team values and the events without an actor, which "
         "`tables/leaking-fields.csv` marks `kept` with the reason. Use it for prediction "
         "and any analysis of what was known when. The training and test logs are made from it.", "",
         "| | `full/` | `leak-safe/` |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows] + ["",
         "What the leak-safe variant changes:", "", "| Field | Change |", "|---|---|"] + [f"| {a} | {b} |" for a, b in diffs] + [""]
    return L


def split_section(split):
    """Section on leak-safe/split/: how it was made, and what each file holds."""
    s = json.loads((split / "split.json").read_text(encoding="utf-8"))
    c, tr, te = s["chosen"], s["train_log"]["cut"], s["test_log"]["cut"]
    sep, ws = (c[k][:16].replace("T", " ") for k in ("separation", "end_window_start"))
    L = ["Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the "
         f"{s['cases_total']:,} pull requests as cases, each from its opening to its last closing "
         f"({s['open_at_end_of_data']:,} still open at the end of data, which are dropped):", "",
         f"1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training "
         f"set. It drops the {s['dropped_long']:,} pull requests ({s['dropped_long'] / s['cases_total']:.1%}) open longer than {c['duration_cutoff_days']} days.",
         f"2. Cases that start in the last {c['duration_cutoff_days']} days before the end of data ({c['end_of_data'][:10]}), "
         f"from {c['end_window_start'][:10]}, are dropped ({s['dropped_end_window']:,}): which of them will be complete is not certain. "
         f"The pull requests still open at the end of data that started earlier are dropped too ({s['dropped_open']:,}).",
         f"3. The separation time, {sep} UTC, is the start of the last {s['test_share']:.0%} of the remaining cases.",
         f"4. Training: the {s['train_cases']:,} pull requests completed before the separation. Test: the {s['test_cases']:,} still "
         f"running at the separation or started after it ({s['test_cases_started_before_separation']:,} started before it, "
         "with their earlier events in the test log).", "",
         f"The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes "
         f"that end between the separation and the start of the end window ({sep} to {ws} UTC) are evaluated.", "",
         "Each log keeps only its own period and its own cases:", "",
         f"- **Events.** The training log holds the events before the separation ({tr['event']:,}), the test log those up to the end "
         f"of data ({te['event']:,}). Both hold the events linked to one of their cases, and the events of issues linked to no "
         "other pull request.",
         f"- **Event-to-object links** go with their events ({tr['event_object']:,} and {te['event_object']:,}).",
         f"- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), "
         f"kept when their source is one of the log's cases, one of their commits or one of its issues ({tr['object_object']:,} and {te['object_object']:,}). "
         "A pull request outside the cases appears only in cross-references between it and a case: as the `source` of a "
         "case's `cross-referenced` event, or as the item (`timeline_event`) of a `cross-referenced` event whose source is a "
         f"case (training log: {s['train_log']['cross_references_on_other_pull_requests']:,}, test log: "
         f"{s['test_log']['cross_references_on_other_pull_requests']:,}). It has none of its other events and "
         "relations, so take the cases from `train.cases.csv`, not from the pull requests of the log. The dated history of every "
         f"relation of its cases and issues up to its end, requests and assignments included, is in `<log>.object-relations-dated.csv` "
         f"({s['train_log']['dated_relation_rows']:,} and {s['test_log']['dated_relation_rows']:,} rows).",
         f"- **Objects** are those the kept links reach ({tr['object']:,} and {te['object']:,}), with their attribute values up to the log's end.",
         "- **Object times.** Every object of the leak-safe log starts at its first link there, which can be an event of an "
         "item the split leaves out (a dropped case, or a training case for the test log): a commit merged first in another "
         "pull request, or an account active first in another item. A pull request outside the cases starts at its opening, "
         "while the log keeps only its cross-references with a case. Each log times every such object at its first link in "
         "the log instead, with the value that each attribute has then, and no dated relation before its two objects (training log: "
         + (", ".join(f"{v:,} `{k}`" for k, v in s["train_log"]["objects_timed_at_their_first_link_in_the_cut"].items()) or "none")
         + ", test log: "
         + (", ".join(f"{v:,} `{k}`" for k, v in s["test_log"]["objects_timed_at_their_first_link_in_the_cut"].items()) or "none")
         + ").",
         "- **Ids.** Each log numbers its objects anew from 1, by the time of their initial row, then its events, by time, "
         "and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it leaves out. "
         "`cases.csv` gives the ids of the leak-safe log, and `train.cases.csv` and `test.cases.csv` those of each log. A "
         "log cut with `split.py window` has ids of its own too, so match its cases to `cases.csv` by `number`.",
         "- **Checks.** split.json holds the checks of both cuts and of the two sets against the DuckDB file. The build of "
         "the package fails unless these pass, and unless the leak audit and PM4Py's OCEL 2.0 checks pass on both logs and "
         "both variants.",
         "- **In both logs** (with other ids in each). The events of issues before the separation are in both logs, since "
         "both logs start at the beginning of the data, and so is an event that links a training case and a test case, with "
         "the objects these reach ("
         + (", ".join(f"`{k}` {v:,}" for k, v in s["in_both_logs"]["event_types"].items()) or "none in this split")
         + "). Objects in both: "
         + (", ".join(f"{v:,} `{k}`" for k, v in s["in_both_logs"]["objects"].items()) or "none") + ".",
         f"- **Which cases each set holds.** A case of either log closed within {c['duration_cutoff_days']} days, so pull "
         "requests that stay open longer, most of them never merged, are in neither log: results on the split describe pull requests "
         "that close within that time.", "",
         "**A hidden test set.** Only `train.*` holds nothing after the separation, apart from the values that "
         "`tables/leaking-fields.csv` marks kept: values at extraction of accounts, teams and the items outside the log that "
         "identify them, and events without an actor "
         "(a closing without one can show that no reopening followed up to the extraction). Everything else shows the test period or its "
         "outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their "
         "`tables/`. A challenge that withholds the test set gives participants `train.*` (with `train.cases.csv`) only. "
         "Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it (and "
         "gives ids of its own, so cases are matched by `number`). A per-case prefix that only deletes events would leave "
         "objects and relations that start after it, such as commits, which start at their merge.", "",
         "| File | Holds |", "|---|---|"] + [f"| `{f}` | {m} |" for f, m in SPLIT_FILES] + ["",
         "`cases.csv`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in SPLIT_CASES] + [""]
    return L


def build_dictionary(db, ocel_sqlite, out, title, care, split, variants):
    """DATA_DICTIONARY.md, read from the full variant's files, with the section on the two variants from `variants` =
    (leak-safe DuckDB, leak-safe OCEL, build report) and the one on the training and test logs from the folder `split`."""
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

    with connect_duckdb(db, read_only=True) as c:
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
        inferred = q("""select count(*) from main.event_attribute_values v join main.event_attributes a on a.id=v.event_attribute_id
                        where a.description='inferred_from'""")[0][0]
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
    s = open_ocel(ocel_sqlite)
    tables = [r[0] for r in s.execute("select name from sqlite_master where type='table' order by name")]
    columns = {t: [r[1] for r in s.execute(f"pragma table_info('{t}')")] for t in tables}
    rows = {t: s.execute(f"select count(*) from '{t}'").fetchone()[0] for t in tables}
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    static = dict(((qq, st, tt), n) for qq, st, tt, n in s.execute(
        """select oo.ocel_qualifier, a.ocel_type, b.ocel_type, count(*) from object_object oo join object a on a.ocel_id=oo.ocel_source_id
           join object b on b.ocel_id=oo.ocel_target_id group by 1, 2, 3"""))
    changes = dict(s.execute(" union all ".join(
        f"select '{t}', count(*) from 'object_{m}' where ocel_changed_field is not null" for t, m in omap.items())))
    s.close()
    fixed = ["event", "object", "event_object", "object_object", "event_map_type", "object_map_type"]
    n_event_tables = sum(1 for t in tables if t.startswith("event_") and t not in fixed)
    n_object_tables = sum(1 for t in tables if t.startswith("object_") and t not in fixed)

    L = [f"# {title}: data dictionary", "",
         "What every file, table, column, type, qualifier and relation of this package means. Counts, value lists and "
         "table layouts were read from the files of this package when it was built: the full variant, unless a passage "
         "names the leak-safe one.", "",
         CONTENTS_PLACEHOLDER, ""]

    L += [H("Files"), "", "| File | Role |", "|---|---|",
          f"| `full/{title}.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |",
          f"| `full/{title}.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |",
          f"| `leak-safe/{title}.duckdb`, `leak-safe/{title}.ocel.sqlite` | the same log with the fields that show something before it was known removed or replaced (apart from those `tables/leaking-fields.csv` marks kept), with ids in time order |",
          "| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |",
          "| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |",
          "| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |", ""]

    L += [H("The two variants"), ""] + variants_section(db, ocel_sqlite, *variants)

    L += [H("Identifiers"), "",
          "- In each variant, the OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files "
          "of a variant (`<variant>/tables/`) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`), "
          "and those of `leak-safe/split/` the ids of their log, except `cases.csv`, which uses the leak-safe log's.",
          "- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, "
          "item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used "
          "as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of "
          "their initial row). The training and test logs number their objects anew from 1 and then their events, each in "
          "time order. In every file, every table is stored in id order.",
          "- The DuckDB `objects.description` is a readable key: `#<number>` (issue or pull request), `sha:<SHA>` (commit), `user:<GitHub id>` or "
          "`committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). "
          "The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.",
          "- Issues and pull requests share one number sequence in the repository, and `number` of an `issue` or `pull_request` is that number.",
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
    changed = ", ".join(f"{t} {n:,}" for t, n in changes.items() if n) or "none"
    L += [f"| `event_<type>` ({n_event_tables} tables) | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | | one row per event of the type |",
          f"| `object_<type>` ({n_object_tables} tables) | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | | "
          f"one initial row per object (`ocel_changed_field` empty), then one row per attribute change (changes: {changed}) |", "",
          "`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced "
          "(" + (", ".join(f"`{a}` → `event_{b}`" for a, b in emap.items() if a != b) or "none") + "). "
          "Times are stored as text `YYYY-MM-DD HH:MM:SS`.", ""]

    L += [H("Object types"), "", "| Type | Objects | What one object is | `ocel_time` of its row |", "|---|---:|---|---|"]
    for t, n in sorted(objs.items(), key=lambda x: -x[1]):
        L.append(f"| `{t}` (`object_{omap.get(t, t)}`) | {n:,} | {meaning(OBJECT_TYPES, t)} | {OBJECT_TYPES.get(t, ('', 'not described'))[1]} |")
    notes = []
    if user_keys.get("committer"):
        notes.append(f"{user_keys['committer']} `user` objects ({committer_names} distinct names) are git identities, not GitHub accounts: "
                     "PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only "
                     f"through `committer` (full) or `committed_by` (leak-safe). In the full variant they have no attributes, so their OCEL row has time 1970-01-01 "
                     "and empty values. In the leak-safe variant their row is timed at the first merge of one of their commits, with an empty `created_at`. "
                     f"The same person usually also has a `user:<id>` object, and the two are not linked. `committer:GitHub` "
                     f"({web_flow:,} commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or merges with the button 'Update branch').")
    for login, k in shared_logins:
        notes.append(f"{k} GitHub accounts with different ids share the login `{login}`: use `id` to tell accounts apart.")
    if multi_pr_commits:
        notes.append(f"{multi_pr_commits} commits belong to more than one pull request (one object with several `committed` events, and "
                     "in the leak-safe variant, one `contains` link per merged pull request).")
    L += [""] + [f"- {x}" for x in notes] + ["", "Object attributes:", "", "| Type | Attribute | Type of value | Values | Distinct | Meaning |",
                                             "|---|---|---|---:|---:|---|"]
    for t, a, d, n, k in oattrs:
        L.append(f"| `{t}` | `{a}` | {d} | {n:,} | {k:,} | {meaning(OBJECT_ATTRIBUTES, (t, a))} |")
    if variants:
        L += [f"| `{t}` | `{a}` | timestamp | leak-safe only | | {OBJECT_ATTRIBUTES[(t, a)]} |"
              for t, a in (("commit", "committer_date"), ("user", "created_at"))]

    by_type = {}
    for et, qq, ot, n in links:
        by_type.setdefault(et, []).append(f"`{qq}`→`{ot}` {n:,}")
    attrs_by_type = {}
    for a, et, n, k in eattr_filled:
        if n:
            attrs_by_type.setdefault(et, []).append(f"`{a}`")
    L += ["", H("Event types"), "",
          "Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). "
          "The column *Links* lists every link of the type with its count, and *Attributes* the attributes with values.", ""]
    described = set()
    for group, types in EVENT_GROUPS:
        present = [t for t in types if t in evs]
        if not present:
            continue
        L += [f"### {group}", "", "| Event type | Meaning | Events | First | Last | Links | Attributes |", "|---|---|---:|---|---|---|---|"]
        for t in sorted(present, key=lambda x: -evs[x][0]):
            n, a, b = evs[t]
            described.add(t)
            L.append(f"| `{t}` | {types[t]} | {n:,} | {str(a)[:10]} | {str(b)[:10]} | {', '.join(by_type.get(t, []))} | "
                     f"{', '.join(attrs_by_type.get(t, [])) or 'none'} |")
        L.append("")
    rest = sorted(set(evs) - described, key=lambda x: -evs[x][0])
    if rest:
        undocumented += rest
        L += ["### Other", "", "| Event type | Events | First | Last | Links |", "|---|---:|---|---|---|"]
        L += [f"| `{t}` | {evs[t][0]:,} | {str(evs[t][1])[:10]} | {str(evs[t][2])[:10]} | {', '.join(by_type.get(t, []))} |" for t in rest]
        L.append("")
    missing = {t: n for t, n in no_actor.items() if t not in ("created", "committed")}
    if inferred:   # the closings added from the item's state at extraction, which GitHub has no event for
        missing["closed"] -= inferred
    named = ", ".join(f"{n:,} `{t}`" for t, n in sorted(missing.items(), key=lambda x: -x[1]) if n)
    L += ["`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`."
          + (f" GitHub's payload names no account for {named} events, which therefore have no `actor` link." if named else "")
          + (f" The {inferred:,} closings added from the item's state at extraction (`inferred_from`) have no `actor` link "
             "either." if inferred else ""), ""]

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
    if variants:
        L.append(f"| `contains` | {E2O['contains']} | `commit` | | leak-safe only |")

    L += ["", H("Object-to-object relations"), "",
          "The relations exist in two forms:", "",
          "- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. "
          "OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps "
          "only relations that hold from the moment their source exists (`created`, `committed_by`).",
          "- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in "
          "the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, "
          "with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.", "",
          "| Qualifier | Source → target | Meaning | Added by | Removed by | OCEL pairs | Dated additions | Dated removals | First | Last |",
          "|---|---|---|---|---|---:|---:|---:|---|---|"]
    for qq, st, tt, added, removed, pairs, first, last in dated:
        key = (qq, st) if (qq, st) in O2O else qq   # a meaning of its own for some source types
        _, by, rem = O2O.get(key, ("", "?", "?"))
        L.append(f"| `{qq}` | `{st}` → `{tt}` | {meaning(O2O, key)} | {by} | {rem} | {static.get((qq, st, tt), 0):,} | {added:,} | {removed:,} | "
                 f"{str(first)[:10]} | {str(last)[:10]} |")
    if variants:
        L.append(f"| `committed_by` | `commit` → `user` | {O2O['committed_by'][0]} | {O2O['committed_by'][1]} | never | leak-safe only | | | | |")
    L += ["", "In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a "
          "merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no "
          "commits there). The issue a pull request resolves appears as a `cross-referenced` "
          "event of the issue, from the pull request (`source`).", ""]

    L += [H("Event attributes"), "",
          "Event attributes describe the event when it happened. They are read from the timeline event itself, except "
          "`author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the "
          "item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed` "
          "events (from the repository activity list).", "", "| Attribute | Meaning | Filled on | Values | Distinct | Most frequent |", "|---|---|---|---:|---:|---|"]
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
        top = "" if a in SHA_ATTRIBUTES + ("title_from", "title_to") else ", ".join(tops.get(a, []))
        L.append(f"| `{a}` | {meaning(EVENT_ATTRIBUTES, a)} | {', '.join(filled)} | {n:,} | {k:,} | {top} |")
    for a, (filled, n, k, empty) in sorted(per_attr.items()):
        if empty:
            with_column = [et for et in empty if a in columns.get(f"event_{emap.get(et, et)}", [])]
            L += ["", f"PyStack't also declares `{a}` for {len(empty)} event types where GitHub gives no value"
                  + (f", and {len(with_column)} of their OCEL tables carry the empty column." if with_column else ", and their OCEL tables have no such column.")]
    hist, hist_types = Counter(), [et for et in HISTORY_EVENTS if "author_history" in columns.get(f"event_{emap.get(et, et)}", [])]
    with closing(open_ocel(ocel_sqlite)) as h:
        for et in hist_types:
            hist.update(dict(h.execute(f"select author_history, count(*) from 'event_{emap[et]}' group by 1")))
    if hist:
        L += ["", "**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the "
              "author's standing in the repository as of the event, from earlier events of the variant's log only, so that it "
              "differs between the variants where the leak-safe variant removes events: `maintainer` (acted on "
              "someone else's item with triage or write access before), `contributor` (authored a pull request merged before), "
              "`returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it shows nothing "
              "of later events. Events of the account `ghost`, which stands for every deleted account, have none. Values on " + ", ".join(f"`{et}`" for et in hist_types[:-1]) + (" and " if len(hist_types) > 1 else "")
              + f"`{hist_types[-1]}`: " + ", ".join(f"{k} {v:,}" for k, v in hist.most_common()) + "."]
    L.append("")

    L += [H("Companion CSV files"), ""]
    for f, cols in CSV_FILES.items():
        L += [f"`{f}`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in cols] + [""]

    L += [H("Training and test logs (`leak-safe/split/`)"), ""] + split_section(split)
    L += [H("Native DuckDB tables (Stack't format)"), "",
          f"`{title}.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL "
          "file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives its rows "
          "again with the PyStack't revision named in the README (0.1.0 writes no initial object rows and no keys). The release "
          "stores them in id order, which a new export does not.", "",
          "| Table | Holds |", "|---|---|"] + [f"| `{t}` | {m} |" for t, m in NATIVE_TABLES.items()] + [""]

    L += [care.replace("## Fields and structures to treat with care", H("Fields to treat with care"))]
    L[L.index(CONTENTS_PLACEHOLDER)] = "Contents: " + " · ".join(f"{i} {t}" for i, t in enumerate(headings, 1))
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return sorted(set(map(str, undocumented)))


def counts(db, ocel_sqlite):
    """Sizes of a variant: its DuckDB file and its OCEL file."""
    with connect_duckdb(db, read_only=True) as c:
        one = lambda sql: c.sql(sql).fetchone()[0]
        out = {"events": one("select count(*) from main.events"), "event_types": one("select count(*) from main.event_types"),
               "objects": one("select count(*) from main.objects"), "e2o": one("select count(*) from main.event_to_object"),
               "dated_o2o": one("select count(*) from main.object_to_object"),
               "objects_by_type": c.sql("""select t.description, count(*) from main.objects o join main.object_types t
                   on t.id=o.object_type_id group by 1 order by 2 desc""").fetchall(),
               "first": str(one("select min(timestamp) from main.events"))[:10], "last": str(one("select max(timestamp) from main.events"))[:10]}
    s = open_ocel(ocel_sqlite)
    out["ocel_o2o"] = s.execute("select count(*) from object_object").fetchone()[0]
    out["ocel_qualifiers"] = ", ".join(f"`{q}`" for (q,) in s.execute("select distinct ocel_qualifier from object_object order by 1"))
    s.close()
    return out


def describe_pystackt(ps):
    """`PyStack't <version>, commit <sha> on branch <b> [with uncommitted changes]` from a provenance record."""
    code = f"PyStack't {ps['version']}, commit `{ps['commit'][:7]}` on branch `{ps['branch']}`"
    if ps.get("uncommitted_src_changes_sha256"):
        code += f" with uncommitted changes (SHA-256 of the diff `{ps['uncommitted_src_changes_sha256'][:16]}`)"
    return code


def readme(out, name, manifest, full, safe, exported_with):
    """README.md of the package: what a download holds, where it comes from, how to load it, reuse and verification."""
    repo = manifest["repo"]
    objects = lambda c: ", ".join(f"{n:,} {t}" for t, n in c["objects_by_type"])
    start, end = (manifest[k][:16].replace("T", " ") for k in ("started_utc", "finished_utc"))
    options = " and ".join(f"`{k}={v}`" for k, v in manifest["options"].items())
    lines = [
        f"# {name}: object-centric event log of {repo} (BPI Challenge 2027)", "",
        f"Every issue and pull request of the public GitHub repository `{repo}`, in any state, with its full GitHub timeline "
        "and the updates of pull request branches, as an object-centric event log in OCEL 2.0 format and in PyStack't's Stack't format.", "",
        "## Two variants", "",
        "| | `full/` | `leak-safe/` |", "|---|---|---|",
        "| What it is | PyStack't's output, with `author_history` added | the same log with the fields that show something before it was known removed or replaced, apart from two kinds of values that it keeps and lists |",
        "| Use it for | discovery, descriptive analysis, further exports with PyStack't | prediction, analyses of what was known when, the training and test logs |",
        f"| Events | {full['events']:,} of {full['event_types']} types | {safe['events']:,} of {safe['event_types']} types |",
        f"| Objects | {objects(full)} | {objects(safe)} |",
        f"| Event-to-object links | {full['e2o']:,} | {safe['e2o']:,} |", "",
        "The leak-safe variant removes these fields of the full variant, which show something before it was known: GitHub's `author_association` (a value "
        "at extraction), commit events dated by git (a merged pull request is linked to its final commits from its merge "
        "instead, and the commits of pull requests never merged are only in the full variant), object-to-object relations that "
        "change over time (they stay dated in the events), links that exist only for commits that survived, values at "
        "extraction (the title, state, closing and merge times of items outside the log, and the mark on closings that GitHub "
        "has no event for), events that link an item before its opening (branch updates, the events of draft issues and "
        "the events of transferred items before the transfer), and the account `ghost` that stands for deleted accounts, with "
        "its events and the items it created. Every object starts at its first link, the SHAs in its event attributes are "
        "pseudonyms, and it numbers events and objects anew in time order. It keeps two such kinds of fields: events "
        "without an actor, and the values at extraction of accounts, teams and the items outside the log that identify "
        "them. `tables/leaking-fields.csv` "
        "lists all these fields, and `DATA_DICTIONARY.md` §2 every difference with its count.", "",
        "| | |", "|---|---|",
        f"| Time span | {full['first']} to {full['last']} (UTC) |",
        f"| Observation | GitHub timelines collected {start} to {end[11:] if end[:10] == start[:10] else end} UTC |",
        f"| Extraction | {describe_pystackt(manifest['pystackt'])}, `get_github_log` with {options} |",
        f"| Export | {describe_pystackt(exported_with)}: each OCEL file is `export_to_ocel2` of the DuckDB file next to it, with its rows then stored in id order |", "",
        "## Files", "", "| File | Contents |", "|---|---|",
        f"| `full/{name}.ocel.sqlite`, `leak-safe/{name}.ocel.sqlite` | **The event log** (OCEL 2.0 SQLite, with declared keys and one initial row per object), which PM4Py, Ocelot and other OCEL 2.0 tools open. PM4Py's importer leaves out the objects that no event links to, with their object-to-object relations: accounts that only authored items outside the log and, in the leak-safe variant, the git identities of commits (`committed_by`). The SQLite and DuckDB files hold them. |",
        f"| `full/{name}.duckdb`, `leak-safe/{name}.duckdb` | The same logs in PyStack't's Stack't tables (DuckDB), from which the OCEL files were exported (see Export above). |",
        "| `leak-safe/split/` | A training and a test log (OCEL 2.0) made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases. `DATA_DICTIONARY.md` explains it. |",
        "| `full/tables/`, `leak-safe/tables/` | Tables keyed to the OCEL ids of their variant (the ids differ between the variants): `object-relations-dated.csv` (when each review request, team request and assignment was added or removed, and when each cross-reference was made), `event-objects-dated.csv` (every event-to-object link with its event's time and type), `bots.csv` (automated accounts, including some that GitHub types as `User`). |",
        "| `tables/leaking-fields.csv` | The fields of the full variant that show something before it was known, and what the leak-safe variant does with them. |",
        "| `DATA_DICTIONARY.md` | What every file, table, column, object and event type, qualifier and relation means, the two variants, and fields to treat with care. |",
        "| `examples/` | Loading examples with PM4Py and with Python's `sqlite3`, run on both variants by the build, which fails if one fails. |",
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
        "recovered from the `review_requested`, `review_request_removed`, `assigned` and `unassigned` events and their links "
        "(qualifiers `requested_reviewer`, `requested_team`, `assignee`), and cross-references from the `cross-referenced` events and their `source` link. `examples/load_sql.py` shows the query. This was checked "
        "against the dated history in the DuckDB file: every entry of the log's items is recovered. `tables/object-relations-dated.csv` of each variant holds the same history ready to use.", "",
        "## Reuse", "",
        "The data describe public activity on GitHub and include public account logins and commit messages. GitHub's terms govern "
        "the reuse of information collected from GitHub, including the Acceptable Use Policies on information usage "
        "(https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies). The organisers set the "
        "licence of this package at deposit.", "",
        "## Verify", "", "`sha256sum -c SHA256SUMS` (Linux, macOS, Git Bash)."]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def deposit(out, manifest, items, exported_with):
    repo = manifest["repo"]
    meta = {"title": f"BPI Challenge 2027: object-centric event log of {repo}",
            "version": "release candidate", "resource_type": "dataset",
            "description": f"Object-centric event log (OCEL 2.0 and PyStack't's Stack't format) of all issues and pull requests "
                           f"of the public GitHub repository {repo}, in any state, extracted with PyStack't, for the BPI Challenge "
                           "2027. Two variants: the full log, and a leak-safe log (with training and test logs) without the "
                           "fields that show something before it was known, apart from two kinds of values that it keeps and lists.",
            "keywords": ["process mining", "object-centric process mining", "OCEL 2.0", "event log", "BPI Challenge", "GitHub",
                         "predictive process monitoring", "data leakage"],
            "source": f"https://github.com/{repo}", "observation_utc": manifest["finished_utc"], **items,
            "extraction": {"tool": "PyStack't", "pystackt": manifest["pystackt"], "options": manifest["options"],
                           "functions": ["get_github_log"]},
            "export": {"tool": "PyStack't", "pystackt": exported_with, "functions": ["export_to_ocel2"]},
            "related": ["https://lienbosmans.github.io/pystackt/", "https://www.ocel-standard.org/"],
            "license": "to be decided by the organisers (see README, Reuse)",
            "creators": [{"name": f"<family name, given name of organiser {k}>", "affiliation": "<affiliation>",
                          "orcid": "<ORCID, optional>"} for k in (1, 2, 3)],   # Zenodo's creator format, for the three organisers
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
        r = subprocess.run([pm_python, "-B", str(out / "examples" / "load_pm4py.py"), sqlite], **captured, env=env_without_venv())
        checks[f"{variant}/load_pm4py"] = {"exit": r.returncode, "output": r.stdout.strip().splitlines(), "error": r.stderr.strip()[-500:]}
    return checks


def pm4py_checks(out, name, pm_python):
    """PM4Py's OCEL 2.0 relational checks and import (validate.py ocel) on the OCEL file of each variant and of the
    training and test logs."""
    res = {}
    for path in [out / v / f"{name}.ocel.sqlite" for v in VARIANTS] + sorted((out / "leak-safe" / "split").glob("*.ocel.sqlite")):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "validation.json"
            subprocess.run([pm_python, "-B", str(Path(__file__).with_name("validate.py")), "ocel", str(path), "--out", str(report)],
                           check=True, env=env_without_venv())
            v = json.loads(report.read_text(encoding="utf-8"))
        res[path.relative_to(out).as_posix()] = {k: v.get(k) for k in ("pm4py", "passed", "schema_failed", "stored", "objects_without_event_links",
                                                                        "relations_of_objects_without_event_links", "strict_import")}
    return res


def cmd_variants(argv=None):
    p = argparse.ArgumentParser(description="Build the two variants of the release from a finished extraction.")
    p.add_argument("folder", type=Path, help="extraction folder with events.duckdb, ocel.sqlite and manifest.json")
    p.add_argument("--name", required=True, help="file name stem of the package")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--summary", type=Path, required=True)
    a = p.parse_args(argv)
    from record import OPTIONS, pystackt_provenance   # here, not at the top: it loads PyStack't's GitHub extractor
    options = json.loads((a.folder / "manifest.json").read_text(encoding="utf-8"))["options"]
    if options != OPTIONS:   # the leak-safe variant relies on it: open items present, and branch updates instead of git dates
        raise SystemExit(f"{a.folder} was extracted with {options}, but the release needs an extraction with {OPTIONS}")
    for old in ("full", "leak-safe", "tables"):   # a new build: nothing of an earlier one stays (split/ included)
        shutil.rmtree(a.out / old, ignore_errors=True)
    report = {"exported_with": pystackt_provenance()}
    report.update(build_variants(a.folder, a.out, a.name))
    checks = report["checks"]
    full_db = a.out / "full" / f"{a.name}.duckdb"
    for v in VARIANTS:
        (a.out / v / "tables").mkdir(exist_ok=True)
        n, missing = dated_relations(a.out / v / f"{a.name}.duckdb", a.out / v / "tables" / "object-relations-dated.csv",
                                     full=full_db if v == "leak-safe" else None)
        report[v]["dated_relation_rows"] = n
        if v == "leak-safe":   # the full variant's rows are its own
            checks["dated_relations_not_in_the_full_variant"] = missing
    checks["all_passed"] = (checks["commits"]["all_passed"] and checks["before_opening"]["equal"]
                            and checks["renumbering"]["all_passed"]
                            and all(e["equal"] for e in checks["export"].values())
                            and not checks["dated_relations_not_in_the_full_variant"])
    a.summary.parent.mkdir(parents=True, exist_ok=True)
    a.summary.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(report["checks"], indent=1, default=str))
    if not report["checks"]["all_passed"]:
        raise SystemExit("variant checks failed: see " + str(a.summary))


def cmd_package(argv=None):
    p = argparse.ArgumentParser(description="Complete the release package around the two variants (run `variants` and `split` first).")
    p.add_argument("folder", type=Path, help="extraction folder with manifest.json")
    p.add_argument("--name", required=True, help="file name stem of the package")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--variants", type=Path, required=True, help="the summary written by `variants`")
    p.add_argument("--pm-python", required=True, help="Python with PM4Py, for PM4Py's checks and loading example")
    p.add_argument("--check", type=Path, required=True, help="JSON file for the checks")
    a = p.parse_args(argv)
    out, name = a.out, a.name
    full, safe = out / "full", out / "leak-safe"
    report = json.loads(a.variants.read_text(encoding="utf-8"))
    manifest = json.loads((a.folder / "manifest.json").read_text(encoding="utf-8"))
    tables = out / "tables"
    tables.mkdir(exist_ok=True)
    leaking_fields(tables / "leaking-fields.csv")
    split_json = safe / "split" / "split.json"
    for needed, step in ((full / "tables" / "object-relations-dated.csv", "variants"),
                         (safe / "tables" / "object-relations-dated.csv", "variants"), (split_json, "split")):
        if not needed.exists():
            raise SystemExit(f"{needed} is missing: run `{step}` first")
    for v in (full, safe):   # keyed to the variant's own ids
        bots(v / f"{name}.duckdb", v / "tables" / "bots.csv")
        dated_event_objects(v / f"{name}.ocel.sqlite", v / "tables" / "event-objects-dated.csv")
    for part in ("train", "test"):
        dated_event_objects(safe / "split" / f"{part}.ocel.sqlite", safe / "split" / f"{part}.event-objects-dated.csv")
    (out / "examples").mkdir(exist_ok=True)
    for example in ("load_pm4py.py", "load_sql.py"):
        shutil.copyfile(Path(__file__).with_name("examples") / example, out / "examples" / example)
    undescribed = build_dictionary(full / f"{name}.duckdb", full / f"{name}.ocel.sqlite", out / "DATA_DICTIONARY.md", name, CARE,
                                   split=safe / "split", variants=(safe / f"{name}.duckdb", safe / f"{name}.ocel.sqlite", report))
    full_counts = counts(full / f"{name}.duckdb", full / f"{name}.ocel.sqlite")
    readme(out, name, manifest, full_counts, counts(safe / f"{name}.duckdb", safe / f"{name}.ocel.sqlite"), report["exported_with"])
    items = {f"{t}s": n for t, n in full_counts["objects_by_type"] if t in ITEM_TYPES}
    deposit(out, manifest, items, report["exported_with"])
    with (out / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as f:
        for path in sorted(x for x in out.rglob("*") if x.is_file() and x.name != "SHA256SUMS"):
            with path.open("rb") as s:
                f.write(f"{hashlib.file_digest(s, 'sha256').hexdigest()}  {path.relative_to(out).as_posix()}\n")
    audit_rows = audit(out, name)
    leaks = [r for r in audit_rows if r["result"].startswith("LEAK")]
    checks = {"leak_audit": audit_rows, "leaks_in_leak_safe_files": len(leaks), "examples": run_examples(out, name, a.pm_python),
              "pm4py": pm4py_checks(out, name, a.pm_python)}
    failed = [k for k, v in checks["examples"].items() if v["exit"]]
    pm_failed = [k for k, v in checks["pm4py"].items() if not v.get("passed")]
    checks["dictionary_undescribed"] = undescribed
    # the checks of the earlier steps, which wrote their files before they failed
    checks["earlier_steps_failed"] = ((["variants"] if not report["checks"]["all_passed"] else [])
                                      + failed_checks(json.loads(split_json.read_text(encoding="utf-8"))["checks"], "split."))
    checks["passed"] = not (leaks or failed or pm_failed or undescribed or checks["earlier_steps_failed"])
    a.check.parent.mkdir(parents=True, exist_ok=True)
    a.check.write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**items, "files": sorted(x.relative_to(out).as_posix() for x in out.iterdir()),
                      "leaks_in_leak_safe_files": [f"{r['file']}: {r['check']}" for r in leaks], "example_failures": failed,
                      "pm4py_failures": pm_failed, "dictionary_undescribed": undescribed,
                      "earlier_steps_failed": checks["earlier_steps_failed"]}, indent=1))
    if not checks["passed"]:
        raise SystemExit(f"release checks failed: see {a.check}")


COMMANDS = {"variants": cmd_variants, "package": cmd_package}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
