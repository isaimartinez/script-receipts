"""Optional traces, to see each step. Off by default, and nothing else depends on them.

They use OpenTelemetry with the names of OpenInference, so any program that reads those can show them.
They only go to this machine, and no value with a key is ever saved.
"""

import ipaddress
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from typing import Any
from urllib.parse import urlsplit

from openinference.semconv.trace import SpanAttributes
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

DEFAULT_ENDPOINT = "http://127.0.0.1:6006/v1/traces"
HIDDEN = "[hidden]"
KEY = re.compile(r"sk-[A-Za-z0-9_\-]{8,}|Bearer\s+\S+", re.IGNORECASE)


def is_local(endpoint: str) -> bool:
    host = urlsplit(endpoint).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def start() -> bool:
    """Turns the traces on if RECEIPTS_TRACE=1. Returns whether they are on."""
    if os.environ.get("RECEIPTS_TRACE") != "1":
        return False
    endpoint = os.environ.get("RECEIPTS_TRACE_ENDPOINT") or DEFAULT_ENDPOINT
    if not is_local(endpoint):
        raise ValueError("the traces stay on this machine: RECEIPTS_TRACE_ENDPOINT has to be local")
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        raise RuntimeError('the traces need the extra "trace"') from None
    provider = TracerProvider(resource=Resource({"service.name": "script-receipts"}))
    # No headers from the environment: OTEL_EXPORTER_OTLP_HEADERS could carry a key.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, headers={})))
    trace.set_tracer_provider(provider)
    return True


def stop() -> None:
    """Sends what is left. Without it, a short command would end before."""
    shutdown = getattr(trace.get_tracer_provider(), "shutdown", None)
    if shutdown:
        shutdown()


def clean(value: str) -> str:
    for name, secret in os.environ.items():
        if len(secret) >= 8 and re.search(r"KEY|TOKEN|SECRET|PASSWORD", name):
            value = value.replace(secret, HIDDEN)
    return KEY.sub(HIDDEN, value)


def put(span: Span, attributes: Mapping[str, Any]) -> None:
    for name, value in attributes.items():
        if value is None:
            continue
        if not isinstance(value, str | bool | int | float):
            value = json.dumps(value, ensure_ascii=False, default=str)
        span.set_attribute(name, clean(value) if isinstance(value, str) else value)


@contextmanager
def step(name: str, kind: str, **values: Any) -> Iterator[Span]:
    """`kind` is one of OpenInference: CHAIN, RETRIEVER, LLM, EVALUATOR."""
    tracer = trace.get_tracer("receipts")
    with tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        put(span, {SpanAttributes.OPENINFERENCE_SPAN_KIND: kind, **values})
        try:
            yield span
        except Exception as error:
            span.set_status(Status(StatusCode.ERROR, clean(f"{type(error).__name__}: {error}")))
            raise


_kept: ContextVar[list[dict[str, Any]] | None] = ContextVar("kept", default=None)


@contextmanager
def recorded() -> Iterator[Callable[[], list[dict[str, Any]]]]:
    """Keeps the steps of what runs inside, in memory. The test uses them to say why something failed."""
    _keep_here()
    spans: list[dict[str, Any]] = []
    token = _kept.set(spans)
    try:
        yield lambda: spans
    finally:
        _kept.reset(token)


@cache
def _keep_here() -> None:
    try:
        from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
    except ImportError:
        raise RuntimeError('the test needs the extra "trace"') from None

    class Keep(SpanProcessor):
        def on_end(self, span: ReadableSpan) -> None:
            spans = _kept.get()
            if spans is not None:
                took = ((span.end_time or 0) - (span.start_time or 0)) / 1e9
                spans.append({"name": span.name, "seconds": took, "attributes": dict(span.attributes or {})})

    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(Keep())
