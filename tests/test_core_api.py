"""The resolver and the read API: one shape, six reads, and no page's endpoint.

The test that matters most here is the navigation one: a client that has never
heard of Qanat, Lemma or Vela walks from a call to the filing it read and the
chart it produced, using nothing but the relations the resolver handed back.
That is the author's "click straight to that exact page", checked without a
browser.
"""
import json

import pytest
from starlette.testclient import TestClient

from vista.core.address import mint
from vista.core.api import app, routes
from vista.core.gateway import Gateway
from vista.core.ingest import Ingest
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import KEYED_BY, Event, Record
from vista.core.resolver import Resolver


@pytest.fixture()
def world(tmp_path):
    """One record with a real-shaped run in it, and the whole read side over it."""
    record = Record(tmp_path / "record.sqlite3")
    ingest = Ingest(record, run="r1")
    for line in (
        {"server": "lemma", "phase": "analysis", "tools": ["kalman_filter", "pca_project"]},
        {"server": "qanat", "phase": "ingestion", "tools": ["read_section"]},
        {"server": "qanat", "tool": "read_section", "call": 1, "status": "finished",
         "at": "09:30:00", "ref": "qanat:section/0000320193-24-000123/7"},
        {"server": "lemma", "tool": "kalman_filter", "call": 2, "status": "running",
         "at": "09:31:02", "progress": 0.4},
        {"server": "lemma", "tool": "kalman_filter", "call": 2, "status": "finished",
         "at": "09:31:08", "ref": "vela:chart/7"},
    ):
        ingest.feed(json.dumps(line))

    drawn = tmp_path / "chart-7.svg"
    drawn.write_text("<svg><!-- drawn by vela --></svg>")
    record.append(Event("vela", mint("chart", chart=7), "drawn", {"path": str(drawn)}))
    record.append(Event(
        "qanat", mint("metric", project="apple-run", metric="gross_margin"), "metric",
        {"project": "apple-run"},
        relations=((KEYED_BY, "qanat:filing/0000320193-24-000123"),),
    ))

    activity, lineage, artifacts = Activity(record), Lineage(record), Artifacts(record)
    resolver = Resolver(record, activity, lineage, artifacts)
    resolver.refresh()
    gateway = Gateway(artifacts)
    yield record, resolver, gateway
    record.close()


@pytest.fixture()
def client(world):
    record, resolver, gateway = world
    with TestClient(app(record, resolver, gateway)) as made:
        yield made


# ------------------------------------------------------------- the one shape


def test_every_kind_comes_back_in_the_same_shape(world):
    """One shape means one renderer, which is why no page needs a second one."""
    _, resolver, _ = world
    keys = None
    for address in (
        "vista:call/r1/lemma/kalman_filter/2",
        "vista:tool/lemma/pca_project",
        "vista:server/qanat",
        "qanat:section/0000320193-24-000123/7",
        "vela:chart/7",
        "qanat:metric/apple-run/gross_margin",
    ):
        answer = resolver.resolve(address)
        shape = {"identity", "kind", "owner", "known", "status",
                 "source", "at", "attributes", "relations", "artifact"}
        assert shape <= set(answer), f"{address} came back a different shape"
        keys = keys or shape


def test_an_unknown_address_says_so_and_echoes_it_back(world):
    _, resolver, _ = world
    answer = resolver.resolve("vela:chart/999")
    assert answer["known"] is False
    assert answer["identity"] == "vela:chart/999"
    assert answer["status"] is None
    assert answer["relations"] == []


def test_something_that_is_not_an_address_is_not_an_error_page(world):
    _, resolver, _ = world
    answer = resolver.resolve("chart 7")
    assert answer["known"] is False
    assert "why" in answer


def test_the_status_and_the_words_are_always_the_sources(world):
    _, resolver, _ = world
    answer = resolver.resolve("vista:call/r1/lemma/kalman_filter/2")
    assert answer["status"] == "finished"
    assert answer["source"] == "lemma"
    assert answer["at"] == "09:31:08"
    assert answer["attributes"]["said_by"] == "lemma"
    assert answer["elapsed"] == 6.0
    assert answer["elapsed_by"] == "lemma"


# ------------------------------------------------------------- navigation


def test_a_client_that_knows_no_tool_walks_call_to_filing_to_chart(world):
    """A5. The whole UX rule, checked with no browser and no tool knowledge."""
    _, resolver, _ = world

    call = resolver.resolve("vista:call/r1/lemma/kalman_filter/2")
    produced = [r for r in call["relations"] if r["edge"] == "produced"]
    assert produced, "a call that produced a chart did not say so"
    chart = resolver.resolve(produced[0]["address"])
    assert chart["kind"] == "chart"
    assert chart["artifact"]["owner"] == "vela"

    # And back the other way: the chart knows what produced it.
    back = [r for r in chart["relations"] if r["direction"] == "in"]
    assert back[0]["address"] == "vista:call/r1/lemma/kalman_filter/2"

    reading = resolver.resolve("vista:call/r1/qanat/read_section/1")
    section = [r for r in reading["relations"] if r["edge"] == "read"][0]
    assert resolver.resolve(section["address"])["kind"] == "section"


def test_a_relation_is_an_address_and_never_a_label(world):
    _, resolver, _ = world
    for relation in resolver.resolve("vista:call/r1/lemma/kalman_filter/2")["relations"]:
        assert ":" in relation["address"] and "/" in relation["address"]
        assert resolver.resolve(relation["address"])["identity"] == relation["address"]


# ------------------------------------------------------------- the six reads


def test_there_are_six_reads_and_no_page_has_one_of_its_own(world):
    """The rule this module exists for. A seventh route is the design failing."""
    record, resolver, gateway = world
    paths = [r.path for r in routes(record, resolver, gateway)]
    assert paths == [
        "/api/live",
        "/api/resolve/{address:path}",
        "/api/graph",
        "/api/search",
        "/api/content/{address:path}",
        "/api/log",
    ]


def test_resolve_answers_over_http_with_the_address_whole(client):
    got = client.get("/api/resolve/vista:call/r1/lemma/kalman_filter/2")
    assert got.status_code == 200
    assert got.json()["identity"] == "vista:call/r1/lemma/kalman_filter/2"


def test_graph_is_bounded_and_refuses_a_root_that_is_not_an_address(client):
    deep = client.get("/api/graph", params={"root": "qanat:filing/0000320193-24-000123",
                                            "depth": 2})
    assert deep.status_code == 200
    assert {n["kind"] for n in deep.json()["nodes"]} >= {"filing", "metric"}

    assert client.get("/api/graph").status_code == 400
    assert client.get("/api/graph", params={"root": "a filing"}).status_code == 400


def test_search_returns_addresses_rather_than_rows(client):
    found = client.get("/api/search", params={"q": "kalman"}).json()["found"]
    assert found
    # Enriching one read is not adding a seventh: a row still names an address
    # and says nothing a resolve would contradict.
    assert set(found[0]) == {"address", "kind", "owner", "openable", "title",
                             # Where the KIND sits on the rail, and where this
                             # THING sits among the things that feed it -- both
                             # out of the edges the sources wrote, so a list of
                             # tables can be drawn in the order the work runs
                             # without a page deciding anything.
                             "stage", "after"}


def test_content_comes_from_the_owner_and_says_who_drew_it(client):
    got = client.get("/api/content/vela:chart/7").json()
    assert got["owner"] == "vela"
    assert got["media"] == "svg"
    assert "drawn by vela" in got["body"]


def test_an_unreachable_artifact_is_not_a_blank_document(client):
    got = client.get("/api/content/qanat:section/0000320193-24-000123/7")
    assert got.status_code == 502
    assert got.json()["reachable"] is False
    assert got.json()["why"]


def test_the_log_is_the_raw_record_for_digging(client):
    body = client.get("/api/log", params={"prefix": "vista:call", "limit": 10}).json()
    assert body["count"] >= len(body["events"])
    assert all(e["subject"].startswith("vista:call") for e in body["events"])
    assert {"seq", "at", "source", "subject", "kind", "fields", "relations"} == set(
        body["events"][0]
    )


def test_a_late_subscriber_replays_the_run_from_its_start(client):
    """A8's other half: joining mid-run is a replay, not a gap."""
    with client.stream("GET", "/api/live", params={"after": 0}) as live:
        seen = []
        for line in live.iter_lines():
            if line.startswith("data:"):
                seen.append(json.loads(line[5:]))
            if len(seen) >= 4:
                break
    assert seen[0]["after"] == 0          # the opening message
    assert seen[1]["subject"].startswith("vista:run/")
    assert [s.get("seq") for s in seen[1:]] == [1, 2, 3]


def test_the_live_stream_can_be_narrowed_to_one_address_prefix(client):
    with client.stream("GET", "/api/live",
                       params={"after": 0, "prefix": "vista:call/r1/lemma"}) as live:
        seen = []
        for line in live.iter_lines():
            if line.startswith("data:"):
                payload = json.loads(line[5:])
                if "subject" in payload:
                    seen.append(payload)
            if len(seen) >= 2:
                break
    assert all(s["subject"].startswith("vista:call/r1/lemma") for s in seen)


# ----------------------------------------------------------- the wrapper


def test_the_pages_are_one_document_and_one_script(client):
    """A sixth page must add no route. The wrapper is assets, not endpoints."""
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for asset in ("core.css", "core.js"):
        assert client.get(f"/static/core/{asset}").status_code == 200
    assert client.get("/static/core/../../cli.py").status_code in (404, 400)


def test_the_wrapper_knows_no_tool(client):
    """Rule 1 of the wrapper, checked on the shipped file rather than claimed.

    The word `qanat` anywhere in the page -- even as an address prefix it asks
    for -- is knowledge that belongs to the record, and it is a page that must
    be edited the day a fourth source arrives. The page may name Vista's own
    kinds, because those are the shape of the answer rather than a source.
    """
    import re

    script = client.get("/static/core/core.js").text
    # Comments may name them -- that is the file explaining the rule to the
    # next reader. The CODE may not, with ONE exception: four pages owned by
    # three tools means `financials` is Qanat's page and cannot pretend
    # otherwise, so the names live in a single declaration and nowhere else.
    code = re.sub(r"/\*.*?\*/", "", script, flags=re.S)
    code = re.sub(r"^\s*//.*$", "", code, flags=re.M)
    declaration = re.search(r"const PAGE_OWNER = \{[^}]*\};", code)
    assert declaration, "the one place a tool may be named is gone"
    rest = code.replace(declaration.group(0), "")
    for tool in ("qanat", "lemma", "vela"):
        assert tool not in rest.lower(), (
            f"the wrapper names {tool} outside PAGE_OWNER"
        )
    assert "vela" not in declaration.group(0), (
        "Vela has no page of its own: it is how the other three draw"
    )
    assert "api/resolve" in script and "api/graph" in script


def test_search_says_what_can_be_opened_so_the_page_need_not_guess(client):
    found = client.get("/api/search", params={"q": "", "limit": 600}).json()["found"]
    assert found, "an empty query must list everything, or no page can open cold"
    assert set(found[0]) == {"address", "kind", "owner", "openable", "title",
                             # Where the KIND sits on the rail, and where this
                             # THING sits among the things that feed it -- both
                             # out of the edges the sources wrote, so a list of
                             # tables can be drawn in the order the work runs
                             # without a page deciding anything.
                             "stage", "after"}
    openable = {f["address"] for f in found if f["openable"]}
    assert "vela:chart/7" in openable
    assert "vista:server/qanat" not in openable


def test_having_an_owner_is_not_being_openable(client):
    """A metric's owner is Qanat; Vista still cannot ask Qanat for one.

    Reported from the pages: table and metric pages showed a red `not
    reachable` where content should be, because the artifact projection knows
    the OWNER of a kind while only the gateway knows whether that kind can be
    ASKED FOR. The two must agree before a reader is offered a door.
    """
    metric = client.get("/api/resolve/qanat:metric/apple-run/gross_margin").json()
    assert metric["artifact"] is not None
    assert metric["artifact"]["owner"] == "qanat"
    assert metric["artifact"]["openable"] is False
    found = client.get("/api/search", params={"q": "gross_margin"}).json()["found"]
    assert found[0]["openable"] is False
    chart = client.get("/api/resolve/vela:chart/7").json()
    assert chart["artifact"]["openable"] is True


def test_the_wrapper_calls_six_reads_and_no_seventh(client):
    script = client.get("/static/core/core.js").text
    called = sorted({
        line.split("/api/")[1].split("?")[0].split("$")[0].split("`")[0].strip("/")
        for line in script.splitlines() if "/api/" in line
    })
    assert set(called) <= {"live", "resolve", "graph", "search", "content", "log"}


# ------------------------------------------------------- what it may not do


def test_the_resolver_fetches_nothing(world):
    """Resolving a chart says it is openable; it does not open it."""
    _, resolver, gateway = world
    answer = resolver.resolve("vela:chart/7")
    assert gateway.fetches == 0
    assert "body" not in answer
    assert answer["artifact"] == {"owner": "vela", "kind": "chart", "openable": True,
                                 "mentioned_by": ["vista:call/r1/lemma/kalman_filter/2"]}

def test_the_catalog_is_served_beside_the_script_and_not_as_a_read(client):
    """A document saying what may be drawn is an asset, not a seventh read.

    It sits where `core.js` sits, because it is the same kind of thing: the
    page described to itself. Serving it from `/api/` would make the next
    widget ask for an endpoint of its own.
    """
    got = client.get("/static/core/catalog.json")
    assert got.status_code == 200
    assert got.headers["content-type"].startswith("application/json")
    said = got.json()
    assert "Thing" in said["catalog"] and "Lineage" in said["catalog"]
    # And the reads it names are the six this module serves, by the same names.
    assert set(said["reads"]) <= {"resolve", "graph", "search", "content", "log", "live"}
    assert client.get("/static/core/not-an-asset.json").status_code == 404
