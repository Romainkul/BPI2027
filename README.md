# BPI Challenge 2027: object-centric event logs of Camunda Modeler and Kubernetes

This repository holds the BPI Challenge 2027 datasets and the code that builds them: object-centric event logs of two public GitHub repositories, [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler) and [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements). Both are extracted with [PyStack’t](https://lienbosmans.github.io/pystackt/), with changes for richer events, a fully loadable OCEL export and a faster extraction, and delivered in OCEL 2.0 and as PyStack’t's DuckDB tables.

| Log | Folder | State |
|---|---|---|
| Camunda Modeler | `modeler/` | Released: start with its [README](modeler/release/README.md) and [data dictionary](modeler/release/DATA_DICTIONARY.md) |
| Kubernetes enhancements | `kubernetes/` | Being extracted; it will follow the same layout |

## Layout of a log

| Path | Contents |
|---|---|
| `<log>/release/` | The dataset as people will download it: `full/` and `leak-safe/`, each a PyStack’t DuckDB file and its OCEL 2.0 export (the full variant keeps every field and a PromG export; the leak-safe one removes every field that shows something before it was known, numbers events and objects in time order, and holds `split/`, the training and test logs by the split of Weytjens and De Weerdt); each variant's `tables/` keyed to its own ids (work items, bots, dated relations and links) and shared `tables/` (coverage, leak-prone fields); `DATA_DICTIONARY.md`, a README with provenance, reuse terms and tested loading examples, `deposit.json` and `SHA256SUMS` |
| `<log>/data/` | The extraction the release is built from. `events.duckdb`: PyStack’t's native tables. `ocel.sqlite`: the OCEL 2.0 export. `source.json.gz`: the GitHub payloads it was built from. `inventory.json.gz`: all issues and PRs, open and closed. `manifest.json`: the extraction run and the build (PyStack’t code and options). `logs/`. |

Shared by both logs:

| Path | Contents |
|---|---|
| `scripts/` | `run.py` (one command from GitHub to the release package), `extraction/` (from GitHub to a log), `release/` (validation, the two variants, training and test logs, package), shared helpers ([index](scripts/README.md)) |
| `repos/` | Git submodule: PyStack’t (installed editable; branch `extraction-speed-and-richer-events` of the fork [`Romainkul/pystackt`](https://github.com/Romainkul/pystackt/tree/extraction-speed-and-richer-events); `upstream` is `LienBosmans/pystackt`) |

## Rebuild

```powershell
$py = ".\.venv\Scripts\python.exe"; $pm = "<python with pm4py==2.7.11.12>"   # Python 3.12, requirements.txt + editable repos/pystackt
& $py -B scripts/run.py modeler/data --mode existing --pm-python $pm   # validation, the two variants, training and test logs, package
```

`scripts/run.py` also extracts anew (`--mode live`, about 2 hours for the Modeler) or rebuilds the log from its ledger (`--mode rebuild`, about 10 minutes) before validating and building the package; `--steps` reruns chosen steps. [`scripts/README.md`](scripts/README.md) shows the options for another repository. Check results and the run's log go to `<log>/results/`, which is not tracked. A GitHub token is read from `GITHUB_TOKEN` or the GitHub CLI login and is never written to disk.

The data files are stored with Git LFS (`*.duckdb`, `*.sqlite`, `*.json.gz` and the release's CSVs; see `.gitattributes`). Run `git lfs install` once after cloning.
