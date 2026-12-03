"""Rebuild the log offline (no API calls) from its recorded GitHub payloads with the PyStack't in repos/pystackt, and
record the code that did it. This module also holds the recording and the replay that extract.py uses.

  python -B scripts/extraction/rebuild.py modeler/data

Reads <folder>/source.json.gz (the recorded payloads) and <folder>/manifest.json. Writes <folder>/events.duckdb
(Stack't tables) and <folder>/ocel.sqlite (OCEL 2.0 export), and records the run under "rebuild" in the manifest: the
PyStack't commit and branch, a SHA-256 of any uncommitted changes (so that the exact code is identifiable) and the
SHA-256 of the recorded payloads. Existing output files are refused, to be moved away first.

The record holds, of every GitHub response that PyStack't reads, the fields its mapping uses, so that a replay gives the
same tables: each item's header (number, kind, state, opening, closing and merge times) and issue fields, the mapped
fields of its timeline events, the account profiles, the head branches of the pull requests and the repository activity
list. Committer e-mail addresses are replaced by keys, since the mapping uses them only to tell committers apart. Items
that the extraction skipped after an error are listed and left out of a replay, as they are of the extraction.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction")]   # scripts/ and this folder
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
OPTIONS = {"only_closed": False, "push_records": True}   # every extraction: the items in every state, with branch updates
PROFILE = ("id", "login", "html_url", "type", "created_at")
TEAM = ("id", "name", "slug", "html_url", "privacy")
SOURCE = ("html_url", "number", "title", "state", "created_at", "closed_at")   # the item that made a cross-reference


def pick(data, keys):
    return {key: data[key] for key in keys if key in data}


def item_header(data):
    return dict(pick(data, ("number", "created_at", "closed_at", "state")),
                kind="pr" if data.get("pull_request") else "issue", merged_at=(data.get("pull_request") or {}).get("merged_at"))


def event_fields(raw, aliases):
    """The fields of a timeline event that PyStack't's mapping reads, in GitHub's shape."""
    kind = raw.get("event")
    fields = pick(raw, ("event", "created_at", "author_association", "commit_id", "state_reason"))
    if kind == "committed":
        fields.update(pick(raw, ("sha", "message", "html_url")))
        committer = pick(raw.get("committer") or {}, ("date", "name", "email"))
        if committer.get("email") is not None:
            committer["email"] = aliases.setdefault(committer["email"], f"key-{len(aliases)}")
        fields["committer"] = committer
    if kind == "reviewed":
        fields.update(pick(raw, ("id", "submitted_at", "state")))
        if raw.get("user"):
            fields["user"] = pick(raw["user"], PROFILE)
    for key in ("actor", "assignee", "requested_reviewer"):
        if raw.get(key):
            fields[key] = pick(raw[key], PROFILE)
    if raw.get("requested_team"):
        fields["requested_team"] = pick(raw["requested_team"], TEAM)
    if raw.get("label"):
        fields["label"] = pick(raw["label"], ("name",))
    if raw.get("milestone"):
        fields["milestone"] = pick(raw["milestone"], ("title",))
    if raw.get("rename"):
        fields["rename"] = pick(raw["rename"], ("from", "to"))
    if raw.get("dismissed_review"):
        fields["dismissed_review"] = pick(raw["dismissed_review"], ("review_id", "state"))
    source = (raw.get("source") or {}).get("issue")
    if source:
        kept = pick(source, SOURCE)
        if source.get("user"):
            kept["user"] = pick(source["user"], PROFILE)
        if source.get("pull_request"):
            kept["pull_request"] = pick(source["pull_request"], ("merged_at",))
        if source.get("repository"):
            kept["repository"] = pick(source["repository"], ("full_name",))
        fields["source"] = {"issue": kept}
    return fields


def capture(db, snapshot, repo, limit):
    """Run get_github_log on `repo` (owner/name) and record in `snapshot` the fields of every GitHub response that it
    reads. Returns PyStack't's summary."""
    owner, name = repo.split("/")
    get_issues, get_events, get_profile = extractor._get_issues, extractor._get_events, mapper._get_user_data
    get_heads, get_activity = extractor._get_pull_heads, extractor._get_repository_activity
    data = {"repository": repo, "limit": limit, "started_utc": datetime.now(timezone.utc).isoformat(), "items": [], "profiles": {}}
    by_number, aliases = {}, {}

    def issues(repo_object, maximum, only_closed):
        pages, estimate = get_issues(repo_object, maximum, only_closed)
        data["estimate"] = estimate

        def stream():
            for issue in pages:
                raw = listing_payload(issue)   # the listing payload: raw_data would request every issue again
                fields = pick(raw, ("number", "title", "timeline_url", "created_at", "author_association"))
                fields["user"] = pick(raw["user"], PROFILE)
                by_number[raw["number"]] = item = dict(header=item_header(raw), issue=fields, timeline=[])
                data["items"].append(item)
                yield issue

        return stream(), estimate

    def timeline(issue):
        item = by_number[issue.number]
        for event in get_events(issue):
            item["timeline"].append(event_fields(event.raw_data, aliases))
            yield event
        item["timeline_complete"] = True

    def profile(uid, credential):
        raw = get_profile(uid, credential)
        data["profiles"][str(uid)] = pick(raw, PROFILE) if raw is not None else None
        return raw

    def heads(repo_object):
        result = get_heads(repo_object)   # number -> head branch, head repository, opening, closing
        data["pull_heads"] = [dict(number=number, **head) for number, head in sorted(result.items())]
        return result

    def activity(repo_object):
        result = get_activity(repo_object)
        data["activity"] = [dict(record, actor=pick(record["actor"], PROFILE) if record.get("actor") else None) for record in result]
        return result

    with ExitStack() as stack:
        for module, attribute, wrapper in ((extractor, "_get_issues", issues), (extractor, "_get_events", timeline),
                                           (mapper, "_get_user_data", profile), (extractor, "_get_pull_heads", heads),
                                           (extractor, "_get_repository_activity", activity)):
            stack.enter_context(patch.object(module, attribute, wrapper))
        summary = pystackt.get_github_log(github_token(), owner, name, limit, save_after_num_issues=10**9, quack_db=str(db), **OPTIONS)

    data["skipped"] = {str(number): error for number, error in summary["skipped"].items()}
    unrecorded = {str(i["header"]["number"]) for i in data["items"] if not i.get("timeline_complete")} - set(data["skipped"])
    if not data["items"] or unrecorded:
        raise RuntimeError(f"timelines not recorded to the end although their items were mapped: {sorted(unrecorded)}")
    data["finished_utc"] = datetime.now(timezone.utc).isoformat()
    snapshot.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode(), mtime=0))
    return summary


def read_snapshot(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def replay(db, data):
    """Rebuild a log offline from its recorded payloads. Only the calls to GitHub are replaced: PyStack't still makes
    every id, row and table. A profile missing from the record (an account whose lookup failed) behaves like a deleted
    account."""
    items = [SimpleNamespace(raw_data=i["issue"], timeline=i["timeline"]) for i in data["items"]
             if str(i["header"]["number"]) not in data["skipped"]]
    heads = {h["number"]: {k: v for k, v in h.items() if k != "number"} for h in data["pull_heads"]}
    owner, name = data["repository"].split("/")
    with ExitStack() as stack:
        for attribute, fake in (("_connect_to_github_repo", lambda *args: None), ("_get_pull_heads", lambda repo: dict(heads)),
                                ("_get_repository_activity", lambda repo: [dict(r) for r in data["activity"]]),
                                ("_get_issues", lambda *args: (items, data["estimate"])),
                                ("_get_events", lambda item: (SimpleNamespace(raw_data=e) for e in item.timeline))):
            stack.enter_context(patch.object(extractor, attribute, fake))
        stack.enter_context(patch.object(mapper, "_get_user_data", lambda uid, _: data["profiles"].get(str(uid))))
        return pystackt.get_github_log("offline", owner, name, data["limit"], save_after_num_issues=10**9, quack_db=str(db), **OPTIONS)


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
    p = argparse.ArgumentParser(description="Rebuild the log offline from the folder's recorded payloads with the PyStack't in "
                                            "repos/pystackt, and record provenance in its manifest.")
    p.add_argument("folder", type=Path)
    a = p.parse_args(argv)
    db, lite, record_path = a.folder / "events.duckdb", a.folder / "ocel.sqlite", a.folder / "source.json.gz"
    manifest_path = a.folder / "manifest.json"
    record = read_snapshot(record_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if db.exists() or lite.exists():
        raise SystemExit(f"{db} or {lite} exists: move it away first")
    started = time.monotonic()
    with resilient_duckdb():
        replay(db.resolve(), record)
        export(db.resolve(), lite.resolve())
    manifest["rebuild"] = {
        "rebuilt_utc": datetime.now(timezone.utc).isoformat(), "seconds": round(time.monotonic() - started, 1),
        "output_sha256": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (db, lite)},
        "method": "offline replay of source.json.gz through get_github_log, then export_to_ocel2",
        "pystackt": pystackt_provenance(), "options": OPTIONS,
        "recorded_payloads_sha256": hashlib.sha256(record_path.read_bytes()).hexdigest(), "items_recorded": len(record["items"])}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["rebuild"], indent=1))


if __name__ == "__main__":
    cmd_rebuild()
