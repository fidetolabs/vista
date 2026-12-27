"""The pipeline view: the graph is Qanat's, and the watcher keeps out of the way.

Skipped where the author's Qanat project is absent, like the rest of the Qanat
suite, so a clean machine does not quietly assert nothing.
"""
from pathlib import Path

import pytest

PROJECT = Path("/Users/swsong/fidetolabs/qanat-check")
pytestmark = pytest.mark.skipif(
    not (PROJECT / "qanat.yaml").exists(), reason="no local Qanat project to read"
)


@pytest.fixture(scope="module")
def source():
    from vista.adapters.qanat import pipeline

    return pipeline(str(PROJECT), poll=0.0, rounds=1)


def test_the_nodes_and_edges_are_the_projects_own_words(source):
    shape = source.shape()
    declared = {d.id for d in source.project.definitions}
    assert {n["id"] for n in shape["nodes"]} == declared, "a node Vista invented"

    writes = {n["id"]: set(n["writes"]) for n in shape["nodes"]}
    reads = {n["id"]: set(n["reads"]) for n in shape["nodes"]}
    for edge in shape["edges"]:
        # Every edge is one definition's output being another's input, and both
        # ends say so themselves.
        assert edge["table"] in writes[edge["from"]]
        assert edge["table"] in reads[edge["to"]]
    assert shape["edges"], "this project chains; an empty graph would be wrong"


def test_each_node_is_placed_in_the_stage_it_writes_to(source):
    stages = {s["id"] for s in source.shape()["stages"]}
    for node in source.shape()["nodes"]:
        assert node["stage"] in stages
        if node["writes"]:
            assert node["writes"][0].startswith(node["stage"] + ".")


def test_the_row_counts_are_the_tables_own(source):
    from qanat.store import Store

    store = Store(source.project.store_url(source.root))
    counts = source._counts(store)
    assert set(counts) == set(source.project.tables())
    # The empty-predicate bug read as "every table is empty" through a whole
    # real ingest, so this asserts the project is not silently all zeros.
    assert any(v > 0 for v in counts.values())
    one = next(ref for ref, v in counts.items() if v > 0)
    assert counts[one] == len(store.rows(one))


def test_a_step_per_definition_carrying_what_it_last_wrote(source):
    steps = list(source.steps())
    assert {s.item for s in steps} == {d.id for d in source.project.definitions}
    assert all(s.view == "pipeline" for s in steps)
    assert all(s.ref.startswith("qanat:definition:") for s in steps)
    written = {s.item: s.values["rows"] for s in steps}
    assert written["parse_facts"] > 0 and written["filings"] > 0


def test_the_run_log_is_read_by_a_child_that_exits(source, tmp_path):
    """A watcher that attaches the log in its own process never lets go, and
    the next real pass is refused -- that killed two live ingests.

    So the read happens in a child, and the proof is that a writer can take the
    file straight afterwards. Done on a COPY, because the author's own project
    is usually held by a running Qanat.
    """
    import shutil
    import subprocess
    import sys

    import duckdb

    meta = Path(source.project.store_url(source.root)) / "meta.duckdb"
    if not meta.exists():
        pytest.skip("this project has no run log yet")
    (tmp_path / "tables").mkdir()
    shutil.copy(meta, tmp_path / "meta.duckdb")

    done = subprocess.run(
        [sys.executable, "-m", "vista.adapters.qanat_log", str(tmp_path), "5"],
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr[-400:]
    assert '"executions"' in done.stdout

    # The child is gone, so the lock is gone with it.
    con = duckdb.connect()
    con.execute(f"ATTACH '{tmp_path / 'meta.duckdb'}' AS probe")
    con.execute("DETACH probe")
    con.close()

    # And the adapter really does go through that child rather than attaching
    # the log itself -- which is the whole point, not an implementation detail.
    spawned = []
    real = subprocess.run

    def watch(command, **kw):
        spawned.append(command)
        return real(command, **kw)

    subprocess.run = watch
    try:
        source._read_log(3)
    finally:
        subprocess.run = real
    assert spawned and "vista.adapters.qanat_log" in spawned[0], spawned


def test_a_failure_once_read_is_not_redrawn_as_waiting():
    """It flickered red, grey, red, grey.

    The log is read rarely on purpose, and on every other round the status fell
    back to the row count -- which for a definition that wrote nothing says
    "waiting". An absence must not undo what the log already said.
    """
    from vista.adapters.qanat import pipeline

    source = pipeline(str(PROJECT), poll=0.0, rounds=14)
    calls = {"n": 0}
    failed = {"status": "failed", "rows_out": 0, "attempt": 1}

    def once(limit=40):
        calls["n"] += 1
        return {"last": {"prices": failed}} if calls["n"] == 1 else {"last": {}}

    source._read_log = once
    seen = [s.state["status"] for s in source.steps() if s.item == "prices"]
    assert calls["n"] >= 1, "the log was never consulted at all"
    assert -1.0 in seen, "the failure never reached the page"
    assert seen[seen.index(-1.0):] == [-1.0], f"the failure was undone: {seen}"


def test_the_log_lines_are_qanats_own_rows(source):
    log = source.log(5)
    if log.get("held"):
        pytest.skip("a pass is running and holds the log")
    for line in log["lines"]:
        assert set(line) == {"at", "definition", "status", "rows", "seconds", "targets", "error"}
        assert line["status"] in {"ok", "failed", "skipped", "running"}
