"""Write OpenLineage events for the whole pipeline, and a lineage graph, from the artifacts of the last run.

Usage:  python lineage/emit_lineage.py   (after `dbt build` and `dbt docs generate --target-path target/docs`)

Outputs
  governance/lineage/openlineage_events.jsonl   one START + one COMPLETE RunEvent per job (OpenLineage spec)
  docs/lineage.md                               the same graph as a mermaid diagram + a job table

Where the lineage comes from
  * dbt models, seeds and tests: target/manifest.json (depends_on), with column schemas from target/docs/catalog.json
    and test outcomes from target/run_results.json. Nothing is typed in twice, so the graph cannot drift
    from the dbt code.
  * Python steps (download, load, profiling, Great Expectations, accuracy checks, Splink, Presidio, salt):
    declared below in SCRIPT_JOBS, one entry per script with the tables it reads and writes.

Why a file and not Marquez: Marquez needs Docker (Postgres + API), and Docker is off on this machine.
OpenLineage's FileTransport writes the same events Marquez would receive, so pointing the client at an
HTTP transport later sends this exact history to any OpenLineage backend (Marquez, DataHub, OpenMetadata).

Events are emitted after the run from its artifacts (not live from inside each step); event times are the
times recorded by those artifacts where they exist.
"""
import csv
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from openlineage.client import OpenLineageClient
from openlineage.client.event_v2 import InputDataset, Job, OutputDataset, Run, RunEvent, RunState
from openlineage.client.facet_v2 import (
    data_quality_assertions_dataset,
    documentation_job,
    schema_dataset,
    source_code_location_job,
)
from openlineage.client.transport.file import FileConfig, FileTransport

REPO = Path(__file__).resolve().parent.parent
TARGET = REPO / "dbt" / "target"
OUT = REPO / "governance" / "lineage" / "openlineage_events.jsonl"
DOC = REPO / "docs" / "lineage.md"

JOB_NS = "open-payments-governance"
WH = "duckdb://open_payments"        # dataset namespace for warehouse tables (name = schema.table)
FILES = "file://data/raw"            # downloaded files, relative to the data folder (no local paths)
PRODUCER = "https://github.com/nadaYossef/open-payments-governance/lineage/emit_lineage.py"

# Python steps: (job name, script, what it does, inputs, outputs). Inputs/outputs: (namespace, name).
SCRIPT_JOBS = [
    ("download_sources", "ingest/download_sources.py", "Download, CRC-check and register the source files",
     [("https://download.cms.gov", "openpayments/PGYR2025_P06302026_06032026.zip"),
      ("https://download.cms.gov", "nppes/NPPES_Data_Dissemination_November_2026_V2.zip")],
     [(FILES, "PGYR2025_P06302026_06032026.zip"), (FILES, "NPPES_Data_Dissemination_November_2026_V2.zip")]),
    ("load_raw", "ingest/load_raw.py", "Load the files as text into raw.* with load ids",
     [(FILES, "PGYR2025_P06302026_06032026.zip"), (FILES, "NPPES_Data_Dissemination_November_2026_V2.zip")],
     [(WH, "raw.op_general_payments"), (WH, "raw.nppes_providers"), (WH, "raw._load_log")]),
    ("profile_raw", "ingest/profile_raw.py", "Profile every raw column against the CMS data dictionary",
     [(WH, "raw.op_general_payments")], []),
    ("init_key_salt", "privacy/init_key_salt.py", "Create the secret salt for recipient pseudonyms (once)",
     [], [(WH, "restricted._key_salt")]),
    ("great_expectations", "quality/run_expectations.py", "Column expectations on the staging tables",
     [(WH, "staging.stg_general_payments"), (WH, "staging.stg_nppes_providers")], []),
    ("accuracy_checks", "quality/accuracy_checks.py", "NPI accuracy against the NPPES registry",
     [(WH, "marts.rpt_npi_validation")], []),
    ("match_missing_npi", "matching/match_missing_npi.py", "Splink: suggest NPIs for individuals reported without one",
     [(WH, "staging.stg_general_payments"), (WH, "staging.stg_nppes_providers")],
     [(WH, "governance.npi_match_suggestions")]),
    ("scan_free_text", "privacy/scan_free_text.py", "Presidio: find and redact personal data in free text",
     [(WH, "staging.stg_general_payments")],
     [(WH, "governance.free_text_findings"), (WH, "governance.free_text_redacted")]),
]
# Python steps that run after dbt staging; listed so the mermaid graph shows them in order.


def relation(node: dict) -> str:
    return f"{node['schema']}.{node.get('alias') or node['name']}"


def schema_facet(cat_node: dict | None):
    if not cat_node:
        return {}
    cols = sorted(cat_node["columns"].values(), key=lambda c: c["index"])
    return {"schema": schema_dataset.SchemaDatasetFacet(fields=[
        schema_dataset.SchemaDatasetFacetFields(name=c["name"], type=c["type"], ordinal_position=c["index"])
        for c in cols])}


def gx_assertions() -> dict[str, list]:
    """Great Expectations results, as OpenLineage data-quality assertions per table."""
    path = REPO / "governance" / "quality_results.json"
    out: dict[str, list] = {}
    if path.exists():
        for r in json.loads(path.read_text(encoding="utf-8"))["results"]:
            out.setdefault(r["table"], []).append(data_quality_assertions_dataset.Assertion(
                assertion=r["expectation"], success=bool(r["success"]), column=r.get("column")))
    return out


def main() -> None:
    manifest = json.loads((TARGET / "manifest.json").read_text(encoding="utf-8"))
    cat_path = TARGET / "docs" / "catalog.json"          # dbt docs generate --target-path target/docs
    catalog = json.loads(cat_path.read_text(encoding="utf-8")) if cat_path.exists() else {}
    results = json.loads((TARGET / "run_results.json").read_text(encoding="utf-8"))
    if results.get("args", {}).get("which") != "build":
        raise SystemExit("dbt/target/run_results.json is not from `dbt build`; build first, then "
                         "`dbt docs generate --target-path target/docs` so the docs do not overwrite it")
    cat_nodes = {**catalog.get("nodes", {}), **catalog.get("sources", {})}
    status = {r["unique_id"]: r for r in results["results"]}
    dbt_time = results["metadata"]["generated_at"]

    names = {}                                   # unique_id -> schema.table
    for uid, n in {**manifest["nodes"], **manifest["sources"]}.items():
        if n["resource_type"] in ("model", "seed", "source", "snapshot"):
            names[uid] = relation(n) if n["resource_type"] != "source" else f"{n['schema']}.{n['identifier']}"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.unlink(missing_ok=True)
    client = OpenLineageClient(transport=FileTransport(FileConfig(log_file_path=str(OUT), append=True)))
    edges: list[tuple[str, str, str]] = []       # (from dataset, job, to dataset) for the graph
    jobs_table = []

    def emit(job: str, doc: str, code: str, inputs, outputs, when: str, ok: bool = True) -> None:
        run = Run(runId=str(uuid.uuid4()))
        j = Job(namespace=JOB_NS, name=job, facets={
            "documentation": documentation_job.DocumentationJobFacet(description=doc),
            "sourceCodeLocation": source_code_location_job.SourceCodeLocationJobFacet(
                type="git", url="https://github.com/nadaYossef/open-payments-governance", path=code)})
        for state in (RunState.START, RunState.COMPLETE if ok else RunState.FAIL):
            client.emit(RunEvent(eventType=state, eventTime=when, run=run, job=j,
                                 inputs=inputs, outputs=outputs, producer=PRODUCER))
        label = lambda d: f"{d.namespace.removeprefix('https://')}/{d.name}" if d.namespace.startswith("http") else d.name
        for i in inputs or [None]:
            for o in outputs or [None]:
                edges.append((label(i) if i else "", job, label(o) if o else ""))
        jobs_table.append((job, code, len(inputs), len(outputs), "COMPLETE" if ok else "FAIL"))

    now = datetime.now(timezone.utc).isoformat()
    gx = gx_assertions()
    dbt_stages = {"staging", "marts", "restricted", "shared"}

    # 1. Python steps that feed dbt (download, load, salt), then dbt, then the steps that read dbt output.
    def script(entry):
        job, code, doc, ins, outs = entry
        inputs = [InputDataset(namespace=ns, name=nm, inputFacets=(
            {"dataQualityAssertions": data_quality_assertions_dataset.DataQualityAssertionsDatasetFacet(
                assertions=gx[nm])} if job == "great_expectations" and nm in gx else {})) for ns, nm in ins]
        outputs = [OutputDataset(namespace=ns, name=nm) for ns, nm in outs]
        emit(job, doc, code, inputs, outputs, now)

    for entry in SCRIPT_JOBS[:4]:
        script(entry)

    # 2. dbt models and seeds: one job each, inputs from depends_on.
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] not in ("model", "seed"):
            continue
        ins = [InputDataset(namespace=WH, name=names[d], facets=schema_facet(cat_nodes.get(d)))
               for d in n["depends_on"].get("nodes", []) if d in names]
        out = [OutputDataset(namespace=WH, name=names[uid], facets=schema_facet(cat_nodes.get(uid)))]
        r = status.get(uid, {})
        emit(f"dbt.{n['name']}", n.get("description") or f"dbt {n['resource_type']}",
             n["original_file_path"].replace("\\", "/"), ins, out,
             r.get("timing", [{}])[-1].get("completed_at") or dbt_time, r.get("status", "success") != "error")

    # 3. dbt tests: one job, every tested table as an input carrying its assertions.
    by_table: dict[str, list] = {}
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] != "test" or uid not in status:
            continue
        meta = n.get("test_metadata") or {}
        tested = [d for d in n["depends_on"]["nodes"] if d in names and not d.startswith("seed.")]
        for d in tested[:1]:
            by_table.setdefault(names[d], []).append(data_quality_assertions_dataset.Assertion(
                assertion=meta.get("name") or n["name"], success=status[uid]["status"] == "pass",
                column=n.get("column_name"), severity=n["config"].get("severity", "error").lower(), name=n["name"]))
    emit("dbt.test", "All dbt data tests (schema, unit and singular tests)", "dbt/tests",
         [InputDataset(namespace=WH, name=t, inputFacets={"dataQualityAssertions":
             data_quality_assertions_dataset.DataQualityAssertionsDatasetFacet(assertions=a)})
          for t, a in sorted(by_table.items())], [], dbt_time)

    for entry in SCRIPT_JOBS[4:]:
        script(entry)

    write_doc(edges, jobs_table, by_table)
    print(f"{len(jobs_table)} jobs, {2 * len(jobs_table)} events -> {OUT.relative_to(REPO)}; graph -> {DOC.relative_to(REPO)}")


def write_doc(edges, jobs_table, by_table) -> None:
    ids: dict[str, str] = {}

    def nid(label: str) -> str:
        return ids.setdefault(label, f"n{len(ids)}")

    tier = lambda name: name.split(".")[0] if "." in name and not name.endswith(".zip") else "files"
    datasets = sorted({d for a, _, b in edges for d in (a, b) if d})
    lines = ["flowchart LR"]
    for t in ["files", "raw", "reference", "staging", "marts", "restricted", "governance", "shared"]:
        members = [d for d in datasets if tier(d) == t or (t == "files" and tier(d) not in
                   {"raw", "reference", "staging", "marts", "restricted", "governance", "shared"})]
        if members:
            lines.append(f"  subgraph {t}")
            lines += [f'    {nid(d)}["{d}"]' for d in members]
            lines.append("  end")
    seen = set()
    for a, job, b in edges:
        if a and b and (a, b) not in seen:
            seen.add((a, b))
            short = job.removeprefix("dbt.")
            lines.append(f"  {nid(a)} -->|{short}| {nid(b)}" if not job.startswith("dbt.") else f"  {nid(a)} --> {nid(b)}")
    lines.append("  classDef restricted fill:#eee,stroke:#900;")
    restricted = [nid(d) for d in datasets if tier(d) == "restricted"]
    if restricted:
        lines.append(f"  class {','.join(restricted)} restricted;")

    checks = "\n".join(f"| `{t}` | {len(a)} | {sum(not x.success for x in a)} |" for t, a in sorted(by_table.items()))
    jobs = "\n".join(f"| `{j}` | `{c}` | {i} | {o} | {s} |" for j, c, i, o, s in jobs_table)
    DOC.write_text(f"""# Lineage

Generated by `lineage/emit_lineage.py` from the dbt manifest, the dbt run results and the declared inputs and
outputs of each Python step. Do not edit by hand. The same graph is stored as OpenLineage events (one START and
one COMPLETE per job) in `governance/lineage/openlineage_events.jsonl`. Those are the events a lineage server
such as Marquez or DataHub would receive; replaying the file into one needs only a different transport.

Arrows labelled with a script name are Python steps; unlabelled arrows are dbt models. `restricted` (red border)
is for the data team only; `shared` is the only schema meant for consumers.

```mermaid
{chr(10).join(lines)}
```

## Tests recorded per table (dbt)

| Table | Assertions | Failed or warned |
|---|---|---|
{checks}

## Jobs

| Job | Code | Inputs | Outputs | Last state |
|---|---|---|---|---|
{jobs}
""", encoding="utf-8")


if __name__ == "__main__":
    main()
