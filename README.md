# metaMelanomaTrials

Melanoma treatment evidence, an interactive treatment map, study tables,
meta-analysis and sample-size planning.

## Run locally

```sh
git clone https://github.com/YushuShi/metaMelanomaTrials.git
cd metaMelanomaTrials
python app.py
```

Open http://127.0.0.1:5021/. Python 3.11+ is required. Reviewing the saved
website needs no API key, sign-in, Node installation or paid model requests.
Use `python app.py --port 5022` if port 5021 is occupied.

The application opens on **Treatment map**. Related treatments appear together
on radial branches. **Studies** uses a precomputed index for filtering and sorting,
and provides searchable
comparators/interventions, endpoints, advanced filters and CSV downloads.
Comparison views support forest plots, funnel plots, sensitivity analysis and
trial planning when eligible evidence is available. Independent cohorts determine
the model: one individual estimate, two fixed-effect, three or more REML
random-effects. Related publications are consolidated before pooling.

## Share a view

Choose **Copy link** to share a tab’s filters, trial search, analysis choices,
and planning inputs. On Studies, it sits below **View analysis**. On the other
tabs, it’s at the upper right. The address bar also updates automatically.
Existing tab addresses such as `#analysis` (Studies) and `#treatment-map`
continue to work. The `view` query parameter carries a versioned selection,
including any trial search text. Opening a link leaves the recipient’s saved
preferences unchanged. Results come from the evidence available on the receiving
site. Share the hosted site’s address with collaborators, since `127.0.0.1`
refers to each person’s own computer.

## Saved evidence

Screening decisions as of 2026-12-18 are counted by report.
A completed screen can still have an unclear decision. Reports from the
same trial can appear separately. These counts measure screening progress
and do not imply paired quantitative extraction for every report.

| Stage | Finished | Retained | Unclear | Excluded |
| --- | ---: | ---: | ---: | ---: |
| R2 abstract | 13,109 | 10,213 | 695 | 2,201 |
| R3 full text | 3,108 | 3,037 | 4 | 67 |

The saved data incorporate Astra adjudication. Cases awaiting human review
use the provisional ChatGPT result. See **About** for review details.

## Full-text availability

The [retrieval summary](release/retrieval_status.json) covers a separate queue of 5,748 records.
As of 2026-12-19, 291 full texts and 58 supplement files were obtained.
Of 5,274 English-language records with a PMID, 4,983 still lacked a full text.
Retrieval alone does not add R3 decisions or change the estimates.
Only aggregate counts from this retrieval queue are published.

## Saved files

Large result JSON files are stored as deterministic `.json.gz` files. The Python
server transparently serves their original URLs with gzip encoding. Decompressed
bytes match the original scientific files. `release/public_snapshot.json` records
both compressed and original checksums. Do not edit compressed artifacts by hand.

The research pipeline is in `src/metamelanoma`, with schemas, prompts, scientific
configuration, source normalization and tests included. The public snapshot supports
local evidence review. Restarting screening requires the owner's separate original
source corpus, accounting databases, approved plans and private credentials.
`python app.py` never starts those jobs. Do not use `--refresh` without the private
research workspace.

Raw article downloads, complete request/response histories, accounting databases,
credentials and local evidence backups are not distributed. Source identifiers,
citations and selected evidence passages remain in the saved website results.
Third-party articles and excerpts retain their original publishers' rights.

## Development

```sh
python -m pip install -e .
python scripts/unpack_public_snapshot.py
PYTHONPATH=src python -m unittest discover -s tests/current
node --test website/tests/*.cjs
```

Some integration/audit tests require the private original-source workspace and
are therefore unavailable from a public clone. Offline unit checks use fixtures.
See `docs/TREATMENT_MAP.md`, `docs/TREATMENT_NORMALIZATION.md` and
`website/DATA_CONTRACT.md` for the analysis and display contracts.
