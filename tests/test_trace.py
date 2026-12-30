import pytest
from opentelemetry import trace as otel
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from receipts import search, trace


@pytest.fixture(scope="session")
def _provider():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    otel.set_tracer_provider(provider)
    return exporter


@pytest.fixture
def spans(_provider):
    _provider.clear()
    return _provider


def test_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("RECEIPTS_TRACE", raising=False)
    assert trace.start() is False


@pytest.mark.parametrize(
    "address",
    ["https://app.phoenix.arize.com/v1/traces", "http://10.0.0.4:6006", "http://localhost.evil.com"],
)
def test_only_this_machine(monkeypatch, address) -> None:
    monkeypatch.setenv("RECEIPTS_TRACE", "1")
    monkeypatch.setenv("RECEIPTS_TRACE_ENDPOINT", address)
    with pytest.raises(ValueError, match="stay on this machine"):
        trace.start()


def test_a_key_is_never_saved(monkeypatch, spans) -> None:
    monkeypatch.setenv("SOME_API_KEY", "abcdefgh12345")
    with pytest.raises(RuntimeError):
        with trace.step("x", "LLM", a="it is abcdefgh12345", b={"k": "sk-ant-aaaaaaaaaaaa"}):
            raise RuntimeError("failed with abcdefgh12345")
    (span,) = spans.get_finished_spans()
    saved = span.to_json()
    assert "abcdefgh12345" not in saved and "sk-ant" not in saved and "[hidden]" in saved


def test_a_search_leaves_its_fragments_and_scores(conn, add, spans) -> None:
    add("hill", "The hill is 336 meters high.")
    search.search(conn, "how high is the hill")
    (span,) = spans.get_finished_spans()
    assert span.attributes["openinference.span.kind"] == "RETRIEVER"
    assert span.attributes["retrieval.documents.0.document.id"].startswith("hill:p1:")
    assert span.attributes["retrieval.documents.0.document.score"] > 0
