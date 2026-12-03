"""Validation of an extraction folder (events.duckdb, ocel.sqlite, source.json.gz, manifest.json). Each command writes
a JSON report to --out (`all`: a folder of them).

  all        The checks below, one process at a time: integrity.json, audit.json (skipped with --offline),
             ocel-validation.json (of <folder>/ocel.sqlite, in the Python given with --pm-python) and
             ocel-history-check.json.
  integrity  Internal integrity, reconciliation with the source ledger, process paths, actor roles and OCEL transfer.
  ocel       PM4Py's OCEL 2.0 checks of a PyStack't SQLite export, and what PM4Py actually opens.
  history    Does the OCEL 2.0 file still tell who was assigned or asked to review when? OCEL 2.0 has no dated
             object-to-object relations, so the export keeps each (issue, person, qualifier) once; the DuckDB file keeps
             the dated history in `object_to_object` (an addition, or a removal with qualifier_value NULL). This
             rebuilds that history from the OCEL file's events and their links (`created`, `review_requested`,
             `review_request_removed`, `assigned`, `unassigned`, and `cross-referenced` with its `source` link, which
             gives `referenced_by`) and compares it with the DuckDB history entry by entry.
  audit      (live) Re-fetch a stratified sample via GitHub REST and compare it with the native rows.
  checks     (live, sequential REST reads) `reviews`: for sampled PRs, the `reviewed` timeline events (what PyStack't
             maps) against `GET /pulls/{n}/reviews`, with the reviews missing from the timeline classified.
             `outcomes`: for every PR the log labels "closed without a recorded merge", `GET /pulls/{n}` (merged flag)
             and the `closed` timeline event (commit_id): really unmerged, or closed by a pushed commit?

  python -B scripts/release/validate.py all modeler/data --out modeler/results/validation --pm-python <python with pm4py>
  python -B scripts/release/validate.py history modeler/data --out modeler/results/validation/ocel-history-check.json

`python -B scripts/release/validate.py <command> --help` gives each command's arguments.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
from importlib.metadata import version
from itertools import groupby
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import time
import warnings

from common import background_resources, env_without_venv, github_token

background_resources()
try:   # the PM4Py environment (command `ocel`) lacks the study packages
    import duckdb
    import requests
    from logdata import distribution, dt, review_matching, source_activity, Study
except ImportError:
    pass
try:   # and the study environment lacks PM4Py
    from pm4py.objects.ocel.importer.sqlite.variants import ocel20
    from pm4py.objects.ocel.validation import ocel20_rel_validation
except ImportError:
    pass

MILESTONES={"created","ready_for_review","review_requested","reviewed","merged","closed","reopened"}   # integrity: the activities of a path
REMOVE = {"review_request_removed", "unassigned"}   # history: the event types that remove a relation
# event-to-object qualifier of the related object -> object-to-object qualifier in the dated history
TARGETS = {"created": "created", "requested_reviewer": "requested_reviewer", "requested_team": "requested_team",
           "assignee": "assignee", "source": "referenced_by"}
OWN_ITEM = {"timeline_event", "created"}   # qualifiers that link an event to the item it is recorded on


def validate(folder, out, pm_python, live_audit=True):
    """Command `all`: each check in its own process; PM4Py's checks only with `pm_python`."""
    manifest = json.loads((folder/"manifest.json").read_text())
    if manifest["status"] != "complete":
        raise ValueError(f"{folder} holds no finished extraction")
    out.mkdir(parents=True, exist_ok=True)

    def run(script, inputs, output, python=sys.executable):
        env = env_without_venv() if python != sys.executable else None
        subprocess.run([python, "-B", str(Path(__file__).resolve()), script, *map(str, inputs), "--out", str(out/output)], check=True, env=env)

    run("integrity", [folder], "integrity.json")
    if live_audit:
        run("audit", [folder], "audit.json")
    if pm_python:
        run("ocel", [folder/"ocel.sqlite"], "ocel-validation.json", pm_python)
        report = out/"ocel-validation.json"
        validation = json.loads(report.read_text(encoding="utf-8"))
        with (folder/"ocel.sqlite").open("rb") as f:
            validation["sqlite_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
        report.write_text(json.dumps(validation, indent=2)+"\n", encoding="utf-8")
    run("history", [folder], "ocel-history-check.json")


# integrity
def has_ordered_loop(groups, pattern):
    """Only strictly increasing timestamp groups can advance the pattern."""
    next_step=iter(pattern)
    needed=next(next_step)
    for group in groups:
        if needed in group:
            needed=next(next_step,None)
            if needed is None:
                return True
    return False


def integrity(study):
    with duckdb.connect(str(study.db),read_only=True,config={"threads":1}) as c:
        def q(sql):
            return c.sql(sql).fetchall()
        names = [name for name, in q("select table_name from information_schema.tables where table_schema='main' and table_type='BASE TABLE'")]
        counts = {name:q(f"select count(*) from main.{name}")[0][0] for name in names}
        stats = {"event_total":q("select sum(event_count) from statistics.event_stats")[0][0],
                 "object_total":q("select sum(object_count) from statistics.object_stats")[0][0]}
        duplicates = {name:q(f"select count(*)-count(distinct id) from main.{name}")[0][0] for name in names}
        global_ids=" union all ".join(f"select id from main.{name}" for name in names)
        global_duplicate_ids=q(f"select count(*)-count(distinct id) from ({global_ids}) ids")[0][0]
        refs = {
            "events":{"event_type_id":"event_types"}, "objects":{"object_type_id":"object_types"},
            "event_to_object":{"event_id":"events","object_id":"objects","qualifier_id":"relation_qualifiers"},
            "object_to_object":{"source_object_id":"objects","target_object_id":"objects","qualifier_id":"relation_qualifiers"},
            "event_attributes":{"event_type_id":"event_types"}, "object_attributes":{"object_type_id":"object_types"},
            "event_attribute_values":{"event_id":"events","event_attribute_id":"event_attributes"},
            "object_attribute_values":{"object_id":"objects","object_attribute_id":"object_attributes"},
            "event_to_object_attribute_value":{"event_id":"events","object_attribute_value_id":"object_attribute_values","qualifier_id":"relation_qualifiers"}}
        orphans = {f"{t}.{col}":q(f"select count(*) from main.{t} l left join main.{target} r on l.{col}=r.id where r.id is null")[0][0]
                   for t,cols in refs.items() for col,target in cols.items()}
        native_e2o = Counter(q("""select cast(l.event_id as varchar),cast(l.object_id as varchar),q.description
            from main.event_to_object l join main.relation_qualifiers q on q.id=l.qualifier_id"""))
        native_o2o = set(q("""select cast(l.source_object_id as varchar),cast(l.target_object_id as varchar),q.description
            from main.object_to_object l join main.relation_qualifiers q on q.id=l.qualifier_id"""))
        missing_times={t:q(f"select count(*) from main.{t} where timestamp is null")[0][0]
                       for t in ("events","object_to_object","object_attribute_values")}
        removals=q("select count(*) from main.object_to_object where qualifier_value is null")[0][0]
    with closing(sqlite3.connect(study.sqlite.resolve().as_uri()+"?mode=ro",uri=True)) as lite:
        e2o=Counter(lite.execute("select ocel_event_id,ocel_object_id,ocel_qualifier from event_object"))
        o2o=Counter(lite.execute("select ocel_source_id,ocel_target_id,ocel_qualifier from object_object"))
        by_type={}
        exported_events={}
        for base in ("event","object"):
            for typ,suffix in lite.execute(f"select ocel_type,ocel_type_map from {base}_map_type"):
                table='"'+(base+"_"+suffix).replace('"','""')+'"'
                base_ids=Counter(r[0] for r in lite.execute(f"select ocel_id from {base} where ocel_type=?",(typ,)))
                typed=Counter(r[0] for r in lite.execute(f"select ocel_id from {table}"))
                by_type[f"{base}_{suffix}"] = (base_ids==typed if base=="event" else set(base_ids)==set(typed))
                if base=="event":
                    exported_events.update({str(eid):(typ,dt(ts)) for eid,ts in lite.execute(f"select ocel_id,ocel_time from {table}")})
        exp={t:lite.execute(f"select count(*) from {t}").fetchone()[0] for t in ("event","object","event_object","object_object")}
        ids={t:{r[0] for r in lite.execute(f"select ocel_id from {t}")} for t in ("event","object")}
        transfer={"counts":exp,"integrity":lite.execute("pragma integrity_check").fetchone()[0],
                  "event_ids_equal":ids["event"]==set(map(str,study.events)),
                  "event_activity_time_by_id_equal":exported_events=={str(e.id):(e.activity,e.time) for e in study.events.values()},
                  "object_ids_equal":ids["object"]==set(map(str,study.objects)),
                  "e2o_values_multiplicity_equal":native_e2o==e2o, "o2o_distinct_triples_equal":Counter(native_o2o)==o2o,
                  "duplicate_e2o_triples":e2o.total()-len(e2o),"time_history_rows_collapsed":counts["object_to_object"]-len(native_o2o),
                  "removal_rows":removals,"typed_tables_disagree":[t for t,ok in by_type.items() if not ok],
                  "dangling_e2o":sum(v for (e,o,_),v in e2o.items() if e not in ids["event"] or o not in ids["object"]),
                  "dangling_o2o":sum(v for (a,b,_),v in o2o.items() if a not in ids["object"] or b not in ids["object"])}
    return {"native_counts":counts,"statistics_views":stats,"duplicate_or_null_ids":duplicates,
            "duplicate_or_null_across_native_id_space":global_duplicate_ids,"dangling_refs":orphans,
            "missing_timestamps":missing_times,"sqlite":transfer}


def process(study, numbers, remove_bots=False):
    activities, paths, agents, timeline_groups=Counter(),Counter(),Counter(),0
    account_items, role_objects=defaultdict(set),defaultdict(set)
    participant_items,acting_items=defaultdict(set),defaultdict(set)
    reviewer_items, team_items, sha_items=defaultdict(set),defaultdict(set),defaultdict(set)
    mixes=Counter(); bot_activities=Counter()
    repeat_reviews=reopens=reviews_and_commit=items=prs=0
    repeated_user_reviews=0
    rereview_after_commit=reclosed_after_reopen=0
    closure_hours, review_hours, trace_lengths=[],[],[]
    for n in numbers:
        if remove_bots and study.actor_type(study.opener(n))=="Bot":
            continue
        rows = [e for e in study.traces[n] if not remove_bots or not study.bot(e)]
        if not rows:
            continue
        items+=1
        is_pr=study.header(n)["kind"]=="pr"
        prs+=is_pr
        trace_lengths.append(len(rows))
        activities.update(e.activity for e in rows)
        kinds=Counter(e.activity for e in rows)
        repeat_reviews+=kinds["reviewed"]>1
        reopens+=kinds["reopened"]>0
        reviews_and_commit+=kinds["reviewed"]>0 and kinds["committed"]>0
        created=dt(study.header(n)["created_at"])
        closed=dt(study.header(n)["closed_at"])
        if closed:
            closure_hours.append((closed-created).total_seconds()/3600)
        human=[e.time for e in rows if e.time and e.time>=created and e.activity=="reviewed" and
               any(study.actor_type(a)=="User" for a in e.links["actor"])]
        if human and is_pr:
            review_hours.append((min(human)-created).total_seconds()/3600)
            repeated_user_reviews+=len(human)>1
        has_bot=any(study.bot(e) for e in rows)
        has_user=any(study.actor_type(a)=="User" for e in rows for a in e.agents())
        mixes["mixed" if has_bot and has_user else "user_without_known_bot" if has_user else
              "bot_without_known_user" if has_bot else "unknown_only"]+=1
        bot_activities.update(e.activity for e in rows if study.bot(e))
        seq=[]; observed_groups=[]
        for when,g in groupby(rows,key=lambda e:e.time):
            group=list(g)
            timeline_groups+=len(group)>1
            if when and created<=when and (not closed or when<=closed):
                group_activities={e.activity for e in group}
                if any(e.activity=="reviewed" and any(study.actor_type(a)=="User" for a in e.links["actor"]) for e in group):
                    group_activities.add("known_user_review")
                observed_groups.append(group_activities)
            keep=sorted(e.activity for e in group if e.activity in MILESTONES)
            if keep:
                seq.append("+".join(keep))
        paths[" > ".join(seq) or "(no retained milestone)"]+=1
        rereview_after_commit+=is_pr and has_ordered_loop(observed_groups,("known_user_review","committed","known_user_review"))
        reclosed_after_reopen+=has_ordered_loop(observed_groups,("closed","reopened","closed"))
        for e in rows:
            who={study.actor_type(a) for a in e.agents()}
            agents["Bot" if "Bot" in who else "User" if "User" in who else "unknown"]+=1
            for role,objects in e.links.items():
                for o in objects:
                    if remove_bots and study.actor_type(o)=="Bot":
                        continue
                    typ,desc=study.objects[o]
                    role_objects[role+"."+typ].add(o)
                    if typ=="user" and role!="creator":
                        account_items[o].add(n)
                    if typ=="user":
                        participant_items[o].add(n)
                        if role in ("actor","creator","committer"):
                            acting_items[o].add(n)
                    if typ=="user" and e.activity=="reviewed" and role=="actor":
                        reviewer_items[o].add(n)
                    if typ=="team" and role=="requested_team":
                        team_items[o].add(n)
                    if typ=="commit":
                        sha_items[desc].add(n)
    by_proxy={typ:sum(study.actor_type(o)==typ for o in account_items) for typ in ("User","Bot","unknown")}
    def coverage(groups):
        shared=[ns for ns in groups.values() if len(ns)>1]
        return {"distinct":len(groups),"shared_by_multiple_items":len(shared),
                "items_covered":len(set().union(*groups.values())),"items_covered_by_shared":len(set().union(*shared))}
    return {"items":items,"prs":prs,"events":activities.total(),"activity":dict(activities.most_common()),
            "event_agent":dict(agents),"distinct_paths":len(paths),"top_paths":paths.most_common(5),
            "items_repeated_reviews":repeat_reviews,"items_reopened":reopens,"items_with_review_and_commit":reviews_and_commit,
            "items_repeated_user_reviews":repeated_user_reviews,"item_agent_mix":dict(mixes),
            "prs_user_review_commit_user_review":rereview_after_commit,"items_closed_reopened_closed":reclosed_after_reopen,
            "activities_with_known_bot_agent":dict(bot_activities.most_common()),
            "tied_timestamp_groups":timeline_groups,"trace_length":distribution(trace_lengths),"closure_hours":distribution(closure_hours),
            "first_user_review_hours":distribution(review_hours),"distinct_noncreator_accounts":by_proxy,
            "shared_noncreator_user_accounts":sum(len(ns)>=2 and study.actor_type(o)=="User" for o,ns in account_items.items()),
            "items_with_shared_noncreator_user":len(set().union(*(ns for o,ns in account_items.items() if len(ns)>1 and study.actor_type(o)=="User"))),
            "participants_all_roles":{typ:coverage({o:ns for o,ns in participant_items.items() if study.actor_type(o)==typ})
                                      for typ in ("User","Bot","unknown")},
            "acting_accounts":{typ:coverage({o:ns for o,ns in acting_items.items() if study.actor_type(o)==typ})
                               for typ in ("User","Bot","unknown")},
            "actual_reviewers":{typ:coverage({o:ns for o,ns in reviewer_items.items() if study.actor_type(o)==typ})
                                for typ in ("User","Bot","unknown")},
            "requested_teams":coverage(team_items),"commit_shas":coverage(sha_items),
            "distinct_objects_by_role":{k:len(v) for k,v in sorted(role_objects.items())}}


def metrics(study):
    nums=sorted(study.complete,key=lambda n:study.header(n)["created_at"])
    src=Counter(); unmapped=Counter(); discrepancies=[]
    for n in study.items:
        expected=Counter({("created",dt(study.header(n)["created_at"])):1})
        for raw in study.items[n]["timeline"]:
            a,ts=source_activity(raw)
            src[str(a)]+=1
            if a and ts and a!="line-commented":
                expected[a,ts]+=1
            else:
                unmapped[str(a)]+=1
        actual=Counter((e.activity,e.time) for e in study.traces[n])
        if expected!=actual:
            discrepancies.append(n)
    bounds=lambda key:[fn(i["header"][key] for i in study.items.values() if i["header"].get(key)) for fn in (min,max)]
    anchors=Counter(e.id for rows in study.traces.values() for e in rows)
    return {"repository":study.source["repository"],"source_items":len(study.items),"complete":len(nums),
        "partial_numbers":sorted(set(study.items)-study.complete),"source_timeline":dict(src),
        "unmapped_by_design_or_missing_time":dict(unmapped),"mismatched_item_activity_times":discrepancies,
        "created_bounds":bounds("created_at"),"closed_bounds":bounds("closed_at"),
        "frame":dict(Counter(i["kind"]+"_"+i["state"] for i in study.source["frame"])),
        "objects_by_type":dict(Counter(typ for typ,_ in study.objects.values())),
        "issue_anchors_per_event":dict(Counter(anchors[eid] for eid in study.events)),
        "integrity":integrity(study),"all":process(study,nums),"without_known_bots":process(study,nums,True),
        "older_half":process(study,nums[:len(nums)//2]),"newer_half":process(study,nums[len(nums)//2:]),
        "half_split_at":study.header(nums[len(nums)//2])["created_at"],
        "request_matching":review_matching(study,[n for n in nums if study.header(n)["kind"]=="pr"]),
        "request_matching_without_known_bots":review_matching(study,[n for n in nums if study.header(n)["kind"]=="pr"],exclude_bots=True)}


# ocel
def ocel_validation(path):
    passed, failed = ocel20_rel_validation.apply(str(path))
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        counts = {t: db.execute("select count(*) from " + t).fetchone()[0]
                  for t in ("event", "object", "event_object", "object_object")}
        types = dict(db.execute("select ocel_type, count(*) from object group by ocel_type"))
        stored_objects=set(db.execute("select ocel_id,ocel_type from object"))
        stored_e2o=Counter(db.execute("select ocel_event_id,ocel_object_id,ocel_qualifier from event_object"))
        stored_o2o=Counter(db.execute("select ocel_source_id,ocel_target_id,ocel_qualifier from object_object"))
        declared_times = Counter()
        missing_times = Counter()
        for base in ("event","object"):
            for suffix, in db.execute(f"select ocel_type_map from {base}_map_type").fetchall():
                t='"'+(base+"_"+suffix).replace('"','""')+'"'
                cols={c[1]:c[2] for c in db.execute(f"pragma table_info({t})")}
                declared_times[cols.get("ocel_time","(absent)")] += 1
                missing_times[base] += db.execute(f"select count(*) from {t} where ocel_time is null").fetchone()[0]
    report = {"pm4py": version("pm4py"), "sqlite": sqlite3.sqlite_version,
              "schema_passed": passed, "schema_failed": failed, "stored": counts,
              "objects_by_type": types, "typed_timestamp_declarations": dict(declared_times),
              "typed_null_timestamps": dict(missing_times)}
    for strict in (True, False):
        key = "strict" if strict else "permissive"
        try:
            with warnings.catch_warnings(record=True) as messages:
                warnings.simplefilter("always")
                log = ocel20.apply(str(path), parameters={"validation": True, "except_if_invalid": strict})
            report[key] = {"opened": True, "events": len(log.events), "objects": len(log.objects),
                           "e2o": len(log.relations), "o2o": len(log.o2o), "object_changes": len(log.object_changes),
                           "objects_by_type": dict(Counter(log.objects[log.object_type_column])),
                           "warning_types": sorted({m.category.__name__ for m in messages})}
            report[key]["graph_counts_equal"] = all(report[key][metric] == counts[table]
                      for metric,table in (("events","event"),("objects","object"),("e2o","event_object"),("o2o","object_object")))
            report[key]["object_ids_and_types_equal"] = set(log.objects[[log.object_id_column,log.object_type_column]].itertuples(index=False,name=None))==stored_objects
            report[key]["qualified_e2o_equal"] = Counter(log.relations[[log.event_id_column,log.object_id_column,log.qualifier]].itertuples(index=False,name=None))==stored_e2o
            o2o=Counter(log.o2o[[log.object_id_column,log.object_id_column+"_2",log.qualifier]].itertuples(index=False,name=None)) if len(log.o2o) else Counter()
            report[key]["qualified_o2o_equal"] = o2o==stored_o2o
            break
        except Exception as exc:
            report[key] = {"opened": False, "error": str(exc)}
    return report


# history
def from_duckdb(db):
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        rows = c.sql("""select o.source_object_id, o.target_object_id, q.description, o.timestamp, o.qualifier_value is null
            from main.object_to_object o join main.relation_qualifiers q on q.id = o.qualifier_id""").fetchall()
    return Counter((str(s), str(t), q, ts.strftime("%Y-%m-%d %H:%M:%S"), "remove" if removed else "add") for s, t, q, ts, removed in rows)


def from_ocel(sqlite):
    with closing(sqlite3.connect(Path(sqlite).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        types = dict(db.execute("select ocel_type, ocel_type_map from event_map_type"))
        object_type = dict(db.execute("select ocel_id, ocel_type from object"))
        out = Counter()
        for event_type in ("created", "review_requested", "review_request_removed", "assigned", "unassigned", "cross-referenced"):
            if event_type not in types:
                continue
            times = dict(db.execute(f'select ocel_id, ocel_time from "event_{types[event_type]}"'))
            links = db.execute("""select eo.ocel_event_id, eo.ocel_object_id, eo.ocel_qualifier from event_object eo
                join event e on e.ocel_id = eo.ocel_event_id where e.ocel_type = ?""", (event_type,)).fetchall()
            by_event = {}
            for eid, oid, q in links:
                by_event.setdefault(eid, []).append((oid, q))
            for eid, objs in by_event.items():
                issue = next((o for o, q in objs if q in OWN_ITEM and object_type[o] == "issue"), None)
                for oid, q in objs:
                    if q in TARGETS and oid != issue:
                        action = "remove" if event_type in REMOVE else "add"
                        out[(issue, oid, TARGETS[q], str(times[eid])[:19], action)] += 1
    return out


def check(folder, sqlite=None):
    native = from_duckdb(Path(folder) / "events.duckdb")
    rebuilt = from_ocel(sqlite or Path(folder) / "ocel.sqlite")
    missing, extra = native - rebuilt, rebuilt - native
    return {"native_dated_rows": sum(native.values()), "rebuilt_from_ocel_events": sum(rebuilt.values()),
            "by_qualifier_and_action": dict(Counter(f"{k[2]} {k[4]}" for k in native.elements())),
            "missing_from_ocel": sum(missing.values()), "only_in_ocel": sum(extra.values()),
            "examples_missing": [list(k) for k in list(missing)[:3]], "examples_extra": [list(k) for k in list(extra)[:3]],
            "recoverable": not missing and not extra}


# audit
def strata(study,n):
    head=study.header(n); acts={e.get("event") for e in study.items[n]["timeline"]}
    labels=["issue" if head["kind"]=="issue" else "merged_pr" if (head.get("merged_at") or "merged" in acts) else "unmerged_pr"]
    if "reviewed" in acts: labels.append("reviewed")
    if "reopened" in acts: labels.append("reopened")
    if any(study.bot(e) for e in study.traces[n]): labels.append("bot_activity")
    if "cross-referenced" in acts: labels.append("cross_reference")
    if n not in study.complete: labels.append("partial")
    return labels


def select(study,count):
    rng=random.Random(2027)
    numbers=sorted(study.items); rng.shuffle(numbers)
    buckets={k:[n for n in numbers if k in strata(study,n)] for k in
             ("partial","reopened","unmerged_pr","issue","merged_pr","reviewed","bot_activity","cross_reference")}
    chosen=[]
    while len(chosen)<min(count,len(numbers)):
        before=len(chosen)
        for candidates in buckets.values():
            candidate=next((n for n in candidates if n not in chosen),None)
            if candidate is not None and len(chosen)<count:
                chosen.append(candidate)
        if before==len(chosen): break
    return chosen,{k:len(v) for k,v in buckets.items()}


def response(session,url):
    for i in range(4):
        resp=session.get(url,timeout=(8,40))
        if resp.status_code not in (429,500,502,503,504) or i==3:
            resp.raise_for_status()
            return resp
        time.sleep(int(resp.headers.get("Retry-After",2**i)))


def fields_in_source(raw):
    f=Counter()
    for e in raw:
        if (e.get("label") or {}).get("name"): f["label_name"]+=1
        if e.get("event")=="reviewed" and e.get("state"): f["review_state"]+=1
        if ((e.get("source") or {}).get("issue") or {}).get("html_url"): f["cross_reference_target"]+=1
        if (e.get("milestone") or {}).get("title"): f["milestone_title"]+=1
    return dict(f)


def role_keys(raw):
    """Source keys that PyStack't intends to preserve; leave unresolved commit identities unscored."""
    for e in raw:
        a,t=source_activity(e)
        if not t or not a or a=="line-commented": continue
        actors=[("actor",e.get("user") if a=="reviewed" else e.get("actor"))] if a!="committed" else []
        if a in ("assigned","unassigned"): actors.append(("assignee",e.get("assignee")))
        if a in ("review_requested","review_request_removed"):
            actors.extend((k,e.get(k)) for k in ("requested_team","requested_reviewer"))
        for role,actor in actors:
            if actor and actor.get("id") is not None:
                yield a,t,role,("team:" if role=="requested_team" else "user:")+str(actor["id"])
        if a=="committed" and e.get("sha"):
            yield a,t,"commit","sha:"+e["sha"]


def audit(study,count):
    chosen,pool=select(study,count)
    token=github_token()
    repo=study.source["repository"]; out=[]
    with requests.Session() as session:
        session.headers.update({"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
                                "X-GitHub-Api-Version":"2022-11-28","User-Agent":"BPI-2027-readonly-source-audit"})
        root=f"https://api.github.com/repos/{repo}"
        releases=response(session,f"{root}/releases?per_page=1").json()
        release_sample={key:releases[0].get(key) for key in ("id","tag_name","published_at","html_url")} if releases else None
        for n in chosen:
            head=response(session,f"{root}/issues/{n}").json()
            pr=head.get("pull_request")
            fullpr=response(session,f"{root}/pulls/{n}").json() if pr else None
            raw=[]
            url=f"{root}/issues/{n}/timeline?per_page=100"
            pages=0
            while url:
                res=response(session,url); raw.extend(res.json()); pages+=1
                url=res.links.get("next",{}).get("url")
            live=Counter(source_activity(e) for e in raw)
            frozen=Counter(source_activity(e) for e in study.items[n]["timeline"])
            expected=Counter({("created",dt(head["created_at"])):1})
            unsupported=Counter()
            for (a,t),num in live.items():
                if a and a!="line-commented" and t: expected[a,t]+=num
                else: unsupported[str(a)]+=num
            actual=Counter((e.activity,e.time) for e in study.traces[n])
            target=Counter(role_keys(raw)); observed=Counter()
            for event in study.traces[n]:
                for role,objects in event.links.items():
                    for o in objects:
                        typ,desc=study.objects[o]
                        if event.activity=="committed" and typ=="commit":
                            observed[event.activity,event.time,"commit",desc]+=1
                        elif role in ("actor","requested_team","requested_reviewer","assignee"):
                            observed[event.activity,event.time,role,desc]+=1
            merged=fullpr.get("merged_at") if fullpr else None
            extras=fields_in_source(raw)
            opener=study.objects.get(study.opener(n),(None,None))[1]
            head_user=(head.get("user") or {}).get("id")
            row={"number":n,"url":head["html_url"],"strata":strata(study,n),"kind":"pr" if pr else "issue",
                 "kind_agrees":study.header(n)["kind"]==("pr" if pr else "issue"),
                 "created_at_agrees":study.header(n)["created_at"]==head["created_at"],
                 "closed_at_agrees":study.header(n).get("closed_at")==head.get("closed_at"),
                 "creator_agrees":opener=="user:"+str(head_user) if head_user is not None else None,
                 "closed_at":head.get("closed_at"),"merged_at":merged,"pages":pages,"live_timeline":len(raw),
                 "frozen_timeline":frozen.total(),"mapped_events":actual.total(),"unsupported":dict(unsupported),
                 "live_minus_frozen":(live-frozen).total(),"frozen_minus_live":(frozen-live).total(),
                 "missing_expected_events":(expected-actual).total(),"extra_mapped_events":(actual-expected).total(),
                 "verified_role_instances":(target & observed).total(),"missing_expected_roles":(target-observed).total(),
                 "extra_mapped_roles":(observed-target).total(),"source_only_fields":extras,
                 "merged_marker_agrees":(bool(merged)==any(a=="merged" for a,_ in actual)) if pr else None}
            if fullpr and sum("check_runs_on_current_head" in r for r in out)<3:
                try:
                    checks=response(session,f"{root}/commits/{fullpr['head']['sha']}/check-runs?per_page=1").json()
                    row["check_runs_on_current_head"]=checks["total_count"]
                    if checks.get("check_runs"):
                        row["check_run_example"]={k:checks["check_runs"][0].get(k) for k in ("id","status","conclusion")}
                except requests.HTTPError as error:
                    row["check_runs_on_current_head"]=None
                    row["checks_http_status"]=error.response.status_code
            out.append(row)
    return {"repository":repo,"audited_utc":datetime.now(timezone.utc).isoformat(),
            "release_endpoint_sample":release_sample,"stratum_population":pool,"rows":out}


# checks
def session():
    token = github_token()
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    return s


def pages(s, url):
    out = []
    while url:
        r = s.get(url, timeout=(8, 40))
        r.raise_for_status()
        out += r.json()
        url = r.links.get("next", {}).get("url")
    return out


def load(folder):
    d = json.loads(gzip.decompress((Path(folder) / "source.json.gz").read_bytes()))
    return d["repository"], [i for i in d["items"] if i.get("timeline_complete")]


def check_reviews(folder, n, seed):
    repo, items = load(folder)
    prs = [i for i in items if i["header"]["kind"] == "pr" and any(e.get("event") == "reviewed" for e in i["timeline"])]
    random.Random(seed).shuffle(prs)
    s = session()
    rows, missing = [], Counter()
    for it in prs[:n]:
        num = it["header"]["number"]
        tl = {e["id"] for e in it["timeline"] if e.get("event") == "reviewed" and e.get("id")}
        api = pages(s, f"https://api.github.com/repos/{repo}/pulls/{num}/reviews?per_page=100")
        absent = [r for r in api if r["id"] not in tl]
        author = it["issue"]["user"].get("id")
        for r in absent:
            kind = "pending" if r["state"] == "PENDING" else ("inline-only comment (empty body)" if r["state"] == "COMMENTED" and not (r.get("body") or "").strip() else r["state"].lower())
            missing[kind] += 1
            missing["by PR author" if (r.get("user") or {}).get("id") == author else "by someone else"] += 1
        firsts = {}
        for r in api:
            uid = (r.get("user") or {}).get("id")
            if uid != author and r.get("submitted_at"):
                firsts.setdefault(uid, r)
                if r["submitted_at"] < firsts[uid]["submitted_at"]:
                    firsts[uid] = r
        missing["non-author first reviews absent from timeline"] += sum(1 for r in firsts.values() if r["id"] not in tl)
        rows.append({"number": num, "timeline_reviewed": len(tl), "reviews_endpoint": len(api), "absent_from_timeline": len(absent)})
    return {"repository": repo, "sampled_prs": len(rows), "timeline_reviewed": sum(r["timeline_reviewed"] for r in rows),
            "reviews_endpoint": sum(r["reviews_endpoint"] for r in rows), "absent_by_kind": dict(missing), "rows": rows}


def check_outcomes(folder, limit):
    repo, items = load(folder)
    unmerged = [i for i in items if i["header"]["kind"] == "pr" and not any(e.get("event") == "merged" for e in i["timeline"])]
    s = session()
    res = Counter()
    examples = []
    for it in unmerged[:limit]:
        num = it["header"]["number"]
        pr = s.get(f"https://api.github.com/repos/{repo}/pulls/{num}", timeout=(8, 40)).json()
        tl = pages(s, f"https://api.github.com/repos/{repo}/issues/{num}/timeline?per_page=100")
        closed_by_commit = [e for e in tl if e.get("event") == "closed" and e.get("commit_id")]
        if pr.get("merged"):
            k = "merged according to /pulls (no merged event in log)"
        elif closed_by_commit:
            k = "closed by a pushed commit (effectively merged)"
        else:
            k = "truly closed unmerged"
        res[k] += 1
        if k != "truly closed unmerged" and len(examples) < 5:
            examples.append({"number": num, "url": f"https://github.com/{repo}/pull/{num}", "kind": k})
    return {"repository": repo, "checked_unmerged_prs": sum(res.values()), "classes": dict(res), "examples": examples}


def cmd_all(argv=None):
    parser = argparse.ArgumentParser(description="Validate a finished extraction, one check at a time.")
    parser.add_argument("folder", type=Path, help="extraction folder (events.duckdb, ocel.sqlite, source.json.gz, manifest.json)")
    parser.add_argument("--out", type=Path, required=True, help="results folder")
    parser.add_argument("--pm-python", help="Python with PM4Py; without it PM4Py's OCEL 2.0 checks are skipped")
    parser.add_argument("--offline", action="store_true", help="Leave the dated live GitHub audit untouched")
    args = parser.parse_args(argv)
    validate(args.folder, args.out, args.pm_python, not args.offline)


def cmd_integrity(argv=None):
    p=argparse.ArgumentParser(description="Integrity, reconciliation with the ledger, process paths, actor roles and OCEL transfer.")
    p.add_argument("folder",type=Path); p.add_argument("--out",type=Path,required=True); a=p.parse_args(argv)
    a.out.write_text(json.dumps(metrics(Study(a.folder)),indent=2)+"\n",encoding="utf-8")


def cmd_ocel(argv=None):
    parser = argparse.ArgumentParser(description="PM4Py's OCEL 2.0 checks of a PyStack't SQLite export, and what PM4Py opens.")
    parser.add_argument("sqlite", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.sqlite.is_file():
        parser.error("SQLite export does not exist")
    args.out.write_text(json.dumps(ocel_validation(args.sqlite), indent=2) + "\n", encoding="utf-8")


def cmd_history(argv=None):
    p = argparse.ArgumentParser(description="Does the OCEL 2.0 file still tell who was assigned or asked to review when?")
    p.add_argument("folder", type=Path, help="extraction folder with events.duckdb and ocel.sqlite")
    p.add_argument("--sqlite", type=Path, help="OCEL file (default: <folder>/ocel.sqlite)")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    result = check(a.folder, a.sqlite)
    a.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


def cmd_audit(argv=None):
    p=argparse.ArgumentParser(description="Re-fetch a stratified sample via GitHub REST and compare it with the native rows.")
    p.add_argument("folder",type=Path); p.add_argument("--out",type=Path,required=True); p.add_argument("--count",type=int,default=30)
    a=p.parse_args(argv)
    a.out.write_text(json.dumps(audit(Study(a.folder),a.count),indent=2)+"\n",encoding="utf-8")


def cmd_checks(argv=None):
    p = argparse.ArgumentParser(description="Targeted checks against GitHub of the review and outcome definitions.")
    p.add_argument("check", choices=["reviews", "outcomes"])
    p.add_argument("folder", type=Path)
    p.add_argument("--n", type=int, default=30)
    p.add_argument("--seed", type=int, default=2027)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    r = check_reviews(a.folder, a.n, a.seed) if a.check == "reviews" else check_outcomes(a.folder, a.n)
    a.out.write_text(json.dumps(r, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "rows"}, indent=2))


COMMANDS = {"all": cmd_all, "integrity": cmd_integrity, "ocel": cmd_ocel, "history": cmd_history, "audit": cmd_audit, "checks": cmd_checks}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
