# BPI Challenge 2027: object-centric event logs of Camunda Modeler and Kubernetes

This repository holds the BPI Challenge 2027 datasets and the code that builds them: object-centric event logs of two public GitHub repositories, [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler) and [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements). Both are extracted with [PyStack’t](https://lienbosmans.github.io/pystackt/), with changes for richer events, a fully loadable OCEL export and a faster extraction, and delivered in OCEL 2.0 and as PyStack’t's DuckDB tables.

- [`CHALLENGE_DRAFT.md`](CHALLENGE_DRAFT.md): the draft call, with the questions and the prediction protocol.
- [`RELEASE.md`](RELEASE.md): how the Camunda Modeler log was extracted, what its two variants hold, every leak the leak-safe variant removes, and how it was all checked.

| Log | Folder | State |
|---|---|---|
| Camunda Modeler | `modeler/` | Built: its [README](modeler/release/README.md) and [data dictionary](modeler/release/DATA_DICTIONARY.md) |
| Kubernetes enhancements | `kubernetes/` | Being extracted; it will follow the same layout |

## Layout

| Path | Contents |
|---|---|
| `<log>/release/` | The dataset as people will download it: `full/` and `leak-safe/`, each a PyStack’t DuckDB file and its OCEL 2.0 export (the full variant keeps every field and a PromG export; the leak-safe one removes every field that shows something before it was known, numbers events and objects in time order, and holds `split/`, the training and test logs by the split of Weytjens and De Weerdt); each variant's `tables/` keyed to its own ids (work items, bots, dated relations and links) and shared `tables/` (coverage, leak-prone fields); `DATA_DICTIONARY.md`, a README with provenance, reuse terms and tested loading examples, `deposit.json` and `SHA256SUMS` |
| `<log>/data/` | The extraction the release is built from. `events.duckdb`: PyStack’t's native tables. `ocel.sqlite`: the OCEL 2.0 export. `source.json.gz`: the ledger of the GitHub payloads it was built from (the fields PyStack’t reads). `manifest.json`: the extraction run (PyStack’t code, options and its summary). `logs/`. |
| `scripts/` | From a GitHub repository to the release package (below) |
| `repos/` | Git submodule: PyStack’t (installed editable; branch `extraction-speed-and-richer-events` of the fork [`Romainkul/pystackt`](https://github.com/Romainkul/pystackt/tree/extraction-speed-and-richer-events); `upstream` is `LienBosmans/pystackt`) |

The data files are stored with Git LFS (`*.duckdb`, `*.sqlite`, `*.json.gz` and the release's CSVs; see `.gitattributes`). Run `git lfs install` once after cloning.

## Scripts

The scripts extract any public GitHub repository with PyStack’t, check the log, and build a release in two variants with training and test logs. `scripts/run.py` does it in one command: it builds the event log (live: every item in any state, with the push records of the repository's activity record; offline from the ledger; or an existing folder), validates it, then builds the two variants, splits the leak-safe one and completes the package (steps `log`, `validate`, `variants`, `split`, `package`).

```powershell
$py = ".\.venv\Scripts\python.exe"; $pm = "<python with pm4py==2.7.11.12>"   # Python 3.12, requirements.txt + editable repos/pystackt
# a package from an extraction (offline)
& $py -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results --pm-python $pm
# a repository extracted live
& $py -B scripts/run.py kubernetes/data --mode live --repo kubernetes/enhancements --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python $pm
```

`--mode live` extracts anew (about 2 hours per log), `--mode rebuild` replays the ledger with the current PyStack’t (minutes), and `--steps "name;name"` reruns chosen steps. The run's log and the check results go to `--results` (not tracked). Live steps read a GitHub token from `GITHUB_TOKEN` or the GitHub CLI login and never write it to disk. Every script lowers its own priority to idle (Windows) and uses one thread for NumPy and DuckDB, so it can share the machine with CPU-bound jobs; steps that need PM4Py run in the Python given with `--pm-python`. Scripts with several commands list them when run without arguments.

| Script | Purpose |
|---|---|
| `extraction/extract.py` (**live**) | PyStack’t's `get_github_log` from `repos/pystackt` into a new folder: every item in any state, with push records. It writes `events.duckdb`, `ocel.sqlite`, the ledger (`source.json.gz`) and a manifest with the exact PyStack’t code and PyStack’t's summary (skipped items, push record counts). |
| `extraction/rebuild.py` | Rebuilds `events.duckdb` and `ocel.sqlite` offline from the ledger with the current PyStack’t, and records provenance in the manifest. It also holds the ledger capture and replay that `extract.py` uses: the ledger keeps the fields of each GitHub response that PyStack’t's mapping reads, so a replay gives the same tables. |
| `release/validate.py` | `all` runs `integrity` (ids, references and times of the tables, their transfer into the OCEL file, and the log against the ledger item by item), `history` (the dated history of relations rebuilt from the OCEL events) and the live `audit` of a stratified 30-item sample (unless `--offline`); the first two fail on any failed check. `ocel`: PM4Py's OCEL 2.0 checks of one file. `reviews` (**live**): how many reviews the timeline lacks. |
| `release/leaksafe.py` | The two variants, built in the DuckDB file and then exported with PyStack’t: `full` (PyStack’t's output plus `author_history`) and `leak-safe` (every leak of [RELEASE.md §4](RELEASE.md#4-the-leaks-their-evidence-and-what-the-leak-safe-variant-does) removed, ids renumbered in time order and every table stored in id order). `audit`: every known leak in a release folder. |
| `release/split.py` | `split`: training and test logs by the unbiased split of Weytjens and De Weerdt (2022), made from the leak-safe variant, with pull requests as cases ([RELEASE.md §6](RELEASE.md#6-the-training-and-test-logs)); it fails on any failed check. `window`: the same cut for any period. |
| `release/release.py` | `variants`: builds both variants (only from an extraction in every state with push records), checks the commit invariants and that the renumbering keeps the content, writes each variant's dated relations, records the PyStack’t revision. `package`: everything around them (the PromG export of the full variant, the tables, `DATA_DICTIONARY.md` generated from the files, the package's README for those who download it, deposit metadata, checksums), then the leak audit and PM4Py's checks of the four OCEL files, and the loading examples in `examples/` on both variants. |
| `common.py`, `logdata.py` | Shared: idle priority and one thread, the DuckDB retry, which accounts are automated, the token lookup and the step runner; loading a log into per-item traces (an extraction folder, or a release variant with `--extraction`, the folder it was built from). |
