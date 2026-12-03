"""Read a log into per-item traces: either an extraction folder (events.duckdb, ocel.sqlite, source.json.gz) or a
variant of the release package (`full/` or `leak-safe/`: <name>.duckdb and <name>.ocel.sqlite), whose item headers
(kind, GitHub's opening and closing times) and listing of open items come from the extraction folder it was built from
(--extraction). All datetimes are UTC."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path

import duckdb


def dt(value):
    if not value:
        return None
    parsed=datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed=parsed.astimezone(timezone.utc)
    return parsed.replace(tzinfo=None)


@dataclass
class Event:
    id: int
    time: datetime
    activity: str
    links: dict = field(default_factory=lambda:defaultdict(set))

    def agents(self):
        return self.links["actor"] | self.links["committer"] | self.links["creator"]


@dataclass
class LogFiles:
    db: Path           # the Stack't DuckDB file
    ocel: Path         # its OCEL 2.0 export
    extraction: Path   # the extraction folder: source.json.gz (item headers), inventory.json.gz, manifest.json
    variant: str       # "extraction", or the release variant's folder name ("full", "leak-safe")


def log_files(folder, extraction=None):
    """The files of a log: an extraction folder, or a release variant with the extraction folder it was built from."""
    folder = Path(folder)
    if (folder/"events.duckdb").exists():
        return LogFiles(folder/"events.duckdb", folder/"ocel.sqlite", folder, "extraction")
    dbs = sorted(folder.glob("*.duckdb"))
    if len(dbs)==1 and dbs[0].with_suffix(".ocel.sqlite").exists():
        if extraction is None or not (Path(extraction)/"source.json.gz").exists():
            raise SystemExit(f"{folder} is a release variant: give --extraction, the extraction folder it was built from "
                             "(its ledger holds the item headers)")
        return LogFiles(dbs[0], dbs[0].with_suffix(".ocel.sqlite"), Path(extraction), folder.name)
    raise SystemExit(f"{folder}: neither an extraction folder (events.duckdb) nor a release variant (<name>.duckdb, <name>.ocel.sqlite)")


def add_log_arguments(parser):
    parser.add_argument("folder", type=Path, help="extraction folder, or a release variant (modeler/release/full or leak-safe)")
    parser.add_argument("--extraction", type=Path, help="the extraction folder a release variant was built from (default: modeler/data)")


class Study:
    def __init__(self, folder, *, extraction=None):
        folder = Path(folder)
        self.folder = folder
        self.files = log_files(folder, extraction or ("modeler/data" if not (folder/"events.duckdb").exists() else None))
        self.db, self.sqlite = self.files.db, self.files.ocel
        self.source = json.loads(gzip.decompress((self.files.extraction/"source.json.gz").read_bytes()))
        self.items = {i["header"]["number"]:i for i in self.source["items"]}
        self.traces = {n:[] for n in self.items}
        self.accounts = {}
        self.objects = {}
        with duckdb.connect(str(self.db),read_only=True,config={"threads":1}) as c:
            self.accounts.update(c.sql("""select v.object_id,v.attribute_value from main.object_attribute_values v
                join main.object_attributes f on f.id=v.object_attribute_id and f.description='type'
                join main.object_types t on t.id=f.object_type_id and t.description='user'""").fetchall())
            self.objects = {i:(t,d) for i,t,d in c.sql("""select o.id,t.description,o.description from main.objects o
                join main.object_types t on t.id=o.object_type_id""").fetchall()}
            self.events = {i:Event(i,time,a) for i,time,a in c.sql("""select e.id,e.timestamp,t.description from
                main.events e join main.event_types t on t.id=e.event_type_id""").fetchall()}
            anchors = defaultdict(set)
            for eid,oid,qual in c.sql("""select l.event_id,l.object_id,q.description from main.event_to_object l
                    join main.relation_qualifiers q on q.id=l.qualifier_id order by l.id""").fetchall():
                if eid not in self.events or oid not in self.objects:
                    continue
                event = self.events[eid]
                typ, desc = self.objects[oid]
                if typ=="issue" and qual!="source":
                    # an event belongs to the item it is recorded on; a `source` link (the item that made a
                    # cross-reference) is a relation to another item, not membership of its trace
                    anchors[eid].add(int(desc.lstrip("#")))
                else:
                    role = "creator" if event.activity=="created" and qual=="created" and typ=="user" else qual
                    event.links[role].add(oid)
            for eid,numbers in anchors.items():
                for n in numbers:
                    self.traces[n].append(self.events[eid])
        for rows in self.traces.values():
            rows.sort(key=lambda e:(e.time or datetime.min,e.id))
        self.complete = {n for n,i in self.items.items() if i.get("timeline_complete") and self.traces[n]}

    def header(self, n):
        return self.items[n]["header"]

    def actor_type(self, obj):
        return self.accounts.get(obj,"unknown")

    def bot(self, event):
        return any(self.actor_type(a)=="Bot" for a in event.agents())

    def opener(self, n):
        for event in self.traces[n]:
            if event.activity=="created":
                return next(iter(event.links["creator"]),None)
        return None


def distribution(values):
    import statistics
    return {"n":len(values),"median":statistics.median(values) if values else None,
            "p90":sorted(values)[max(0,(len(values)*9+9)//10-1)] if values else None}


def source_activity(event):
    name = event.get("event")
    if name=="committed":
        stamp = (event.get("committer") or {}).get("date")
    elif name=="reviewed":
        stamp = event.get("submitted_at")
    else:
        stamp = event.get("created_at")
    return name, dt(stamp)


def review_matching(study, numbers, *, exclude_bots=False):
    """One named target per request. A later request to that target starts a new episode."""
    starts = any_review = matching = 0
    generic_wait, exact_wait, disagreements = [], [], []
    for n in numbers:
        if exclude_bots and study.actor_type(study.opener(n))=="Bot":
            continue
        rows = study.traces[n]
        for req in rows:
            if req.activity!="review_requested" or not req.time or (exclude_bots and study.bot(req)):
                continue
            for target in req.links["requested_reviewer"]:
                if study.actor_type(target)!="User":
                    continue
                starts += 1
                later = [e for e in rows if e.time and e.time>req.time]
                limit = min((e.time for e in later if e.activity in ("closed","merged") or
                             (e.activity in ("review_requested","review_request_removed") and target in e.links["requested_reviewer"])),
                            default=datetime.max)
                reviews = [e for e in later if e.time<limit and e.activity=="reviewed" and (not exclude_bots or not study.bot(e))]
                qualified = [e for e in reviews if target in e.links["actor"]]
                if reviews:
                    any_review+=1
                    generic_wait.append((reviews[0].time-req.time).total_seconds()/3600)
                if qualified:
                    matching+=1
                    exact_wait.append((qualified[0].time-req.time).total_seconds()/3600)
                if reviews and (not qualified or reviews[0].time!=qualified[0].time):
                    disagreements.append({"number":n,"request_id":req.id,"target":target,
                        "first_review_id":reviews[0].id,"matched_review_id":qualified[0].id if qualified else None})
    return {"human_target_episodes":starts,"any_review_in_window":any_review,"target_review_in_window":matching,
            "different_first_time_or_unmatched":len(disagreements),"examples":disagreements[:3],
            "any_wait_hours":distribution(generic_wait),"matched_wait_hours":distribution(exact_wait)}
