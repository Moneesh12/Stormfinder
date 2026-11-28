import json

from stormfinder.config import load_config
from stormfinder.topology import (
    Topology,
    build_from_dependencies,
    build_from_spans,
    parse_v3_traces,
    proxy_ports,
)

CFG = load_config()


def res(service, instance=None):
    attrs = [{"key": "service.name", "value": {"stringValue": service}}]
    if instance:
        attrs.append({"key": "service.instance.id", "value": {"stringValue": instance}})
    return {"attributes": attrs}


def span(sid, parent, url=None):
    s = {"traceId": "t1", "spanId": sid, "kind": 2}
    if parent:
        s["parentSpanId"] = parent
    if url:
        s["attributes"] = [{"key": "http.url", "value": {"stringValue": url}}]
    return s


# One payment trace in the same OTLP shape Jaeger v3 returns.
FIXTURE = json.dumps({"result": {"resourceSpans": [
    {"resource": res("gateway", "gateway"), "scopeSpans": [{"spans": [
        span("g0", None), span("g1", "g0", "http://auth:8001/verify"),
        span("g2", "g0", "http://payments:8002/execute")]}]},
    {"resource": res("auth", "auth"), "scopeSpans": [{"spans": [span("a0", "g1")]}]},
    {"resource": res("payments", "payments"), "scopeSpans": [{"spans": [
        span("p0", "g2"), span("p1", "p0", "http://toxiproxy:8101/quote?pair=DC-EUR"),
        span("p2", "p0", "http://toxiproxy:8103/entries")]}]},
    {"resource": res("fx", "fx-1"), "scopeSpans": [{"spans": [span("f0", "p1")]}]},
    {"resource": res("ledger", "ledger"), "scopeSpans": [{"spans": [span("l0", "p2")]}]},
]}})  # fmt: skip


def test_parse_and_build_from_trace_spans():
    spans = parse_v3_traces(FIXTURE)
    assert len(spans) == 9
    topo = build_from_spans(spans, CFG, proxy_ports())
    assert set(topo.graph.edges) == {("gateway", "auth"), ("gateway", "payments"),
                                     ("payments", "fx"), ("payments", "ledger")}  # fmt: skip
    assert topo.graph.edges["payments", "fx"]["proxies"] == {"fx1"}
    assert topo.proxy_instance["fx1"] == "fx-1"
    assert topo.proxy_instance["fx2"] == "fx-2"  # filled from stormfinder.yaml (no traffic seen)
    assert topo.node_for_target("fx2") == "fx"
    assert topo.node_for_target("ledger") == "ledger"
    assert topo.node_for_target("journey") == "gateway"
    assert topo.journey_nodes() == {"gateway", "auth", "payments", "fx", "ledger"}


def test_build_from_dependencies_and_round_trip():
    deps = [{"parent": "gateway", "child": "payments", "callCount": 5},
            {"parent": "payments", "child": "fx", "callCount": 5}]  # fmt: skip
    topo = build_from_dependencies(deps, CFG)
    back = Topology.from_dict(json.loads(json.dumps(topo.to_dict())))
    assert set(back.graph.edges) == set(topo.graph.edges)
    assert back.group_of("fx-2") == "fx"
    assert back.bounded_concurrency == ("fx", "ledger")


def test_proxy_ports_come_from_toxiproxy_config():
    assert proxy_ports() == {8101: "fx1", 8102: "fx2", 8103: "ledger"}
