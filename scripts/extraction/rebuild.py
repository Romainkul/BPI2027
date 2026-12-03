"""Rebuild the log offline (no API calls) from its ledger of GitHub payloads with the PyStack't in repos/pystackt, and
record provenance; also the ledger capture and replay that extract.py uses.

  python -B scripts/extraction/rebuild.py modeler/data

Reads <folder>/source.json.gz (the ledger) and <folder>/manifest.json. Writes <folder>/events.duckdb (Stack't tables)
and <folder>/ocel.sqlite (OCEL 2.0 export), and records the run under "rebuild" in the manifest: the PyStack't commit
and branch, a SHA-256 of any uncommitted changes (so the exact code is identifiable), the options, the ledger's SHA-256
and the items left out. Existing output files are refused; move them away first. Items whose timeline the ledger did
not record to the end are left out (see replay); a live extraction with the same code includes them.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import patch

from common import background_resources, github_token, resilient_duckdb
import pystackt
import pystackt.extractors.github as extractor
import pystackt.extractors.github.map_data as mapper
from pystackt.extractors.github.get_data import _get_issue_data as listing_payload

ROOT = Path(__file__).resolve().parents[2]
OWNER, REPO = "camunda", "camunda-modeler"
PROFILE = ("id", "login", "html_url", "type", "created_at")
TEAM = ("id", "name", "slug", "html_url", "privacy")


def pick(data, keys):
    return {key: data[key] for key in keys if key in data}


def item_header(data):
    return dict(pick(data, ("number", "created_at", "closed_at", "state")),
                kind="pr" if data.get("pull_request") else "issue")


def capture(db, snapshot, limit, *, owner=OWNER, repo_name=REPO, checkpoint=5000, study=False, options=None):
    """Run get_github_log and record every payload it consumes in the ledger `snapshot`. `options` are passed on to
    get_github_log."""
    token = github_token()
    get_issues = extractor._get_issues
    get_events = extractor._get_events
    get_profile = mapper._get_user_data
    get_heads = extractor._get_pull_heads
    get_activity = extractor._get_repository_activity
    data = {"repository": f"{owner}/{repo_name}", "limit": limit,
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "items": [], "profiles": {}, "frame": []}
    by_number = {}
    aliases = {}
    repository = None

    def issues(repo, maximum, only_closed=True):
        nonlocal repository
        repository = repo
        pages, estimate = get_issues(repo, maximum, only_closed)
        data["estimate"] = estimate

        def stream():
            for issue in pages:
                raw = issue.raw_data
                fields = pick(raw, ("number", "title", "timeline_url", "created_at", "author_association"))
                fields["user"] = pick(raw["user"], PROFILE)
                item = dict(header=item_header(raw), issue=fields, timeline=[])
                if study:
                    item["header"].update(merged_at=(raw.get("pull_request") or {}).get("merged_at"),
                                          opener_type=raw["user"].get("type"))
                data["items"].append(item)
                by_number[issue.number] = item
                yield issue

        return stream(), estimate

    def timeline(issue):
        for event in get_events(issue):
            raw = event.raw_data
            fields = pick(raw, ("event", "created_at", "submitted_at", "author_association",
                                "sha", "message", "html_url", "id"))
            if study:
                # The fields PyStack't's extended event attributes read, in GitHub's own shape, so that a replay
                # reproduces them (older ledgers stored flattened names; native() converts those).
                if raw.get("label"):
                    fields["label"] = {"name": raw["label"].get("name")}
                if raw.get("state") and raw.get("event") == "reviewed":
                    fields["state"] = raw["state"]
                if raw.get("source"):
                    # the referencing item: enough to rebuild PyStack't's external_issue objects offline
                    src = raw["source"].get("issue") or {}
                    kept = pick(src, ("html_url", "number", "title", "state", "created_at", "closed_at"))
                    if src.get("user"):
                        kept["user"] = pick(src["user"], PROFILE)
                    if src.get("pull_request"):
                        kept["pull_request"] = pick(src["pull_request"], ("merged_at",))
                    if src.get("repository"):
                        kept["repository"] = pick(src["repository"], ("full_name",))
                    fields["source"] = {"issue": kept}
                if raw.get("milestone"):
                    fields["milestone"] = {"title": raw["milestone"].get("title")}
                if raw.get("rename"):
                    fields["rename"] = pick(raw["rename"], ("from", "to"))   # renamed: the titles before and after
                for key in ("commit_id", "state_reason"):
                    if raw.get(key) is not None:
                        fields[key] = raw[key]
            for key in ("actor", "user", "assignee", "requested_reviewer", "requested_team"):
                if raw.get(key) is not None:
                    fields[key] = pick(raw[key], TEAM if key == "requested_team" else PROFILE)
            if raw.get("committer") is not None:
                committer = pick(raw["committer"], ("date", "name", "email"))
                if committer.get("email") is not None:
                    # The mapper uses this string only as an equality key.
                    committer["email"] = aliases.setdefault(committer["email"], f"key-{len(aliases)}")
                fields["committer"] = committer
            by_number[issue.number]["timeline"].append(fields)
            yield event
        by_number[issue.number]["timeline_complete"] = True

    def profile(uid, credential):
        raw = get_profile(uid, credential)
        data["profiles"][str(uid)] = pick(raw, PROFILE) if raw is not None else None
        return raw

    def heads(repo):
        # number -> head branch, head repository, opening, closing (push_records only); a list, since JSON keys are text
        result = get_heads(repo)
        data["pull_heads"] = [dict(number=number, **head) for number, head in sorted(result.items())]
        return result

    def activity(repo):
        # the repository's activity record (push_records only); the actor is kept as a profile summary
        result = get_activity(repo)
        data["activity"] = [dict(record, actor=pick(record["actor"], PROFILE) if record.get("actor") else None)
                            for record in result]
        return result

    with ExitStack() as stack:
        for module, name, wrapper in ((extractor, "_get_issues", issues), (extractor, "_get_events", timeline),
                                      (mapper, "_get_user_data", profile), (extractor, "_get_pull_heads", heads),
                                      (extractor, "_get_repository_activity", activity)):
            stack.enter_context(patch.object(module, name, wrapper))
        pystackt.get_github_log(token, owner, repo_name, limit, save_after_num_issues=checkpoint, quack_db=str(db), **(options or {}))

    if not data["items"] or (not study and not all(i.get("timeline_complete") for i in data["items"])):
        raise RuntimeError("Incomplete traversal. Inspect upstream skip messages before recording a fixture.")
    dates = [i["header"]["created_at"] for i in data["items"]]
    lo, hi = min(dates), max(dates)
    for issue in repository.get_issues(state="all", sort="created", direction="desc"):
        row = item_header(listing_payload(issue))   # the listing payload: raw_data would re-fetch every issue
        if row["created_at"] < lo:
            break
        if row["created_at"] <= hi:
            data["frame"].append(row)
    data["finished_utc"] = datetime.now(timezone.utc).isoformat()
    snapshot.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode(), mtime=0))


def read_snapshot(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def native(event):
    """Ledger event in GitHub's payload shape (older ledgers stored a few fields flattened)."""
    e = dict(event)
    if "label_name" in e:
        e["label"] = {"name": e.pop("label_name")}
    if "review_state" in e:
        state = e.pop("review_state")
        if e.get("event") == "reviewed":
            e["state"] = state
    if "source_issue_url" in e:
        e["source"] = {"issue": {"html_url": e.pop("source_issue_url")}}
    if "milestone_title" in e:
        e["milestone"] = {"title": e.pop("milestone_title")}
    return e


def replay(db, data, save_after_num_issues=5000, options=None):
    """Rebuild a log offline from a ledger. Replaces the API boundary only: PyStack't still generates every ID,
    row and table. `options` are passed on to get_github_log. A profile missing from the ledger (an account whose
    lookup failed during capture) behaves like a deleted account."""
    # Items whose timeline was not recorded to the end (capture stopped inside them) are left out: replaying them
    # would recreate a truncated trace.
    items = [SimpleNamespace(raw_data=i["issue"], timeline=[native(e) for e in i["timeline"]])
             for i in data["items"] if i.get("timeline_complete")]
    heads = {h["number"]: {k: v for k, v in h.items() if k != "number"} for h in data.get("pull_heads", [])}
    if (options or {}).get("push_records") and "activity" not in data:
        raise SystemExit("push_records needs a ledger captured with push_records (it has no activity record)")
    with ExitStack() as stack:
        stack.enter_context(patch.object(extractor, "_connect_to_github_repo", lambda *args: None))
        stack.enter_context(patch.object(extractor, "_get_pull_heads", lambda repo: dict(heads)))
        stack.enter_context(patch.object(extractor, "_get_repository_activity", lambda repo: [dict(r) for r in data.get("activity", [])]))
        stack.enter_context(patch.object(extractor, "_get_issues", lambda *args: (items, data["estimate"])))
        stack.enter_context(patch.object(extractor, "_get_events", lambda i: (SimpleNamespace(raw_data=e) for e in i.timeline)))
        stack.enter_context(patch.object(mapper, "_get_user_data", lambda uid, _: data["profiles"].get(str(uid))))
        owner, name = data.get("repository", f"{OWNER}/{REPO}").split("/")
        pystackt.get_github_log("offline", owner, name, data["limit"],
                               save_after_num_issues=save_after_num_issues, quack_db=str(db), **(options or {}))


def export(db, sqlite):
    pystackt.create_statistics_views(str(db), "main", "statistics")
    pystackt.export_to_ocel2(str(db), "main", "ocel2", str(sqlite))


def pystackt_provenance():
    git = lambda *a: subprocess.check_output(["git", "-C", str(ROOT / "repos" / "pystackt"), *a])   # bytes: the diff is UTF-8
    diff = git("diff", "HEAD", "--", "src", ":!*.pyc")   # compiled files are not code
    return {"version": importlib.metadata.version("pystackt"), "commit": git("rev-parse", "HEAD").decode().strip(),
            "branch": git("rev-parse", "--abbrev-ref", "HEAD").decode().strip(),
            "uncommitted_src_changes_sha256": hashlib.sha256(diff).hexdigest() if diff else None}


def cmd_rebuild(argv=None):
    background_resources()
    p = argparse.ArgumentParser(description="Rebuild the log offline from the folder's ledger with the PyStack't in "
                                            "repos/pystackt, and record provenance in its manifest.")
    p.add_argument("folder", type=Path)
    p.add_argument("--options", help="get_github_log options as JSON (default: the options of the capture, from the "
                                      "manifest, without prefetch_workers; PyStack't's defaults for a manifest without them)")
    p.add_argument("--record-only", action="store_true", help="only write the manifest record for existing output files")
    a = p.parse_args(argv)
    db, lite, ledger_path = a.folder / "events.duckdb", a.folder / "ocel.sqlite", a.folder / "source.json.gz"
    manifest_path = a.folder / "manifest.json"
    ledger = read_snapshot(ledger_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    captured = manifest.get("options") or {}
    options = json.loads(a.options) if a.options is not None else {k: v for k, v in captured.items() if k != "prefetch_workers"}
    started = time.monotonic()
    if not a.record_only:
        if db.exists() or lite.exists():
            raise SystemExit(f"{db} or {lite} exists; move it away first")
        with resilient_duckdb():
            replay(db.resolve(), ledger, save_after_num_issues=10**9, options=options)
            export(db.resolve(), lite.resolve())
    manifest["rebuild"] = {
        "rebuilt_utc": datetime.now(timezone.utc).isoformat(), "seconds": None if a.record_only else round(time.monotonic() - started, 1),
        "record_written_separately": a.record_only,
        "output_sha256": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (db, lite)},
        "method": "offline replay of source.json.gz through get_github_log, then export_to_ocel2",
        "pystackt": pystackt_provenance(), "options": options or "defaults",
        "ledger_sha256": hashlib.sha256(ledger_path.read_bytes()).hexdigest(),
        "items_in_ledger": len(ledger["items"]),
        "items_left_out": [i["header"]["number"] for i in ledger["items"] if not i.get("timeline_complete")],
        "reason_left_out": "timeline not recorded to the end during capture (the 0.1.0 extractor stopped at an account that returns 404)"}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["rebuild"], indent=1))


if __name__ == "__main__":
    cmd_rebuild()
