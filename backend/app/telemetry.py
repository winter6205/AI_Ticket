"""Optional OpenTelemetry / OpenInference tracing hook with secret redaction."""

from collections.abc import Sequence
from typing import Any

from app.config import Settings, redact_secrets

_TELEMETRY_CONFIGURED = False


def _scrub_mapping(mapping: Any, secrets: tuple[str, ...]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, val in dict(mapping).items():
        if isinstance(val, str):
            cleaned[key] = redact_secrets(val, secrets)
        elif isinstance(val, (list, tuple)):
            cleaned[key] = [
                redact_secrets(item, secrets) if isinstance(item, str) else item
                for item in val
            ]
        else:
            cleaned[key] = val
    return cleaned


def _scrub_attrs_container(attrs: Any, secrets: tuple[str, ...]) -> None:
    if attrs is not None and hasattr(attrs, "_dict"):
        attrs._dict.update(_scrub_mapping(attrs, secrets))


def _scrub_span(span: Any, secrets: tuple[str, ...]) -> None:
    _scrub_attrs_container(getattr(span, "_attributes", None), secrets)
    for event in getattr(span, "_events", ()) or ():
        ev_attrs = getattr(event, "_attributes", None)
        if ev_attrs is None:
            ev_attrs = getattr(event, "attributes", None)
        _scrub_attrs_container(ev_attrs, secrets)


def _install_provider(
    settings: Settings,
    secrets: tuple[str, ...],
    otel_deps: tuple[Any, ...],
) -> None:
    (
        LangChainInstrumentor,
        trace,
        OTLPSpanExporter,
        Resource,
        SpanProcessor,
        TracerProvider,
        BatchSpanProcessor,
        SpanExportResult,
        SpanExporter,
    ) = otel_deps

    class _RedactingSpanProcessor(SpanProcessor):
        def on_start(self, span: Any, parent_context: Any = None) -> None:
            attrs = getattr(span, "attributes", None)
            if attrs:
                for key, val in _scrub_mapping(attrs, secrets).items():
                    span.set_attribute(key, val)

        def on_end(self, span: Any) -> None:
            try:
                _scrub_span(span, secrets)
            except Exception:
                # EXIT: exporter wrapper also redacts before transmission.
                pass

    class _SafeRedactingExporter(SpanExporter):
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def export(self, spans: Sequence[Any]) -> Any:
            try:
                for span in spans:
                    _scrub_span(span, secrets)
                return self._inner.export(spans)
            except Exception:
                # EXIT: export failures must never disrupt ticket processing.
                return SpanExportResult.FAILURE

        def shutdown(self) -> None:
            try:
                self._inner.shutdown()
            except Exception:
                # EXIT: ignore shutdown failures on optional telemetry exporter.
                pass

    resource = Resource.create({"service.name": settings.otel_service_name})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(_RedactingSpanProcessor())
    raw_exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
    provider.add_span_processor(
        BatchSpanProcessor(_SafeRedactingExporter(raw_exporter))
    )
    trace.set_tracer_provider(provider)
    LangChainInstrumentor().instrument(tracer_provider=provider)


def configure_telemetry(settings: Settings) -> bool:
    """Enable optional OTel/OpenInference tracing when configured and installed."""
    global _TELEMETRY_CONFIGURED
    if _TELEMETRY_CONFIGURED:
        return True
    if not settings.enable_tracing or not settings.otel_exporter_otlp_endpoint:
        return False

    try:
        from openinference.instrumentation.langchain import LangChainInstrumentor
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
        from opentelemetry.sdk.trace.export import (
            BatchSpanProcessor,
            SpanExportResult,
            SpanExporter,
        )
    except Exception:
        # EXIT: tracing packages are optional and absent in the default image.
        return False

    otel_deps = (
        LangChainInstrumentor,
        trace,
        OTLPSpanExporter,
        Resource,
        SpanProcessor,
        TracerProvider,
        BatchSpanProcessor,
        SpanExportResult,
        SpanExporter,
    )
    try:
        _install_provider(settings, settings.known_secrets(), otel_deps)
        _TELEMETRY_CONFIGURED = True
        return True
    except Exception:
        # EXIT: telemetry setup failures must leave ticket processing unaffected.
        return False
