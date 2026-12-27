"""Exact runtime FastAPI route reconciliation and ASGI attachment."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from pathlib import Path
from types import CodeType
from typing import Any

from stateguard.contracts.common import NormalControlId, RuntimeSessionId
from stateguard.discovery.contracts import SourceIndexArtifact
from stateguard.graph.contracts import CheckoutRequestTransport

from .asgi import CorrelationASGIWrapper, ExactRouteASGIWrapper
from .contracts import (
    AcknowledgementRuntimeTarget,
    IngressRuntimeBinding,
    RuntimeCapabilityReasonCode,
)
from .instrumentation import (
    ObservationCollector,
    TraceCodeDescriptor,
    compile_symbol_descriptor,
    descriptor_matches_code,
)
from .planning import RuntimeTargetPlan


@dataclass(frozen=True)
class _LiveRoute:
    """One served path. `view` has the effective path; `route` is the object that runs."""

    view: Any
    route: Any
    included: bool


@dataclass(frozen=True)
class RouteAttachment:
    binding: IngressRuntimeBinding
    attached: bool
    reason: RuntimeCapabilityReasonCode


@dataclass(frozen=True)
class RouteAttachmentResult:
    app: Any
    attachments: tuple[RouteAttachment, ...]


def _endpoint_code(route: Any) -> CodeType | None:
    endpoint = getattr(route, "endpoint", None)
    if endpoint is None:
        return None
    try:
        endpoint = inspect.unwrap(endpoint)
    except (TypeError, ValueError):
        return None
    code = getattr(endpoint, "__code__", None)
    return code if isinstance(code, CodeType) else None


def _live_routes(app: Any) -> tuple[_LiveRoute, ...]:
    """List served routes in match order, including those behind included routers.

    Newer FastAPI versions keep an included router as one nested entry and rebuild its
    routes per request. Older versions copy the routes into the application.
    """

    routes = tuple(getattr(app, "routes", ()))
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:
        return tuple(_LiveRoute(view=item, route=item, included=False) for item in routes)
    result: list[_LiveRoute] = []
    for item in routes:
        for context in iter_route_contexts([item]):
            original = context.original_route
            result.append(_LiveRoute(view=context, route=original, included=original is not item))
    return tuple(result)


def _route_candidates(
    live_routes: tuple[_LiveRoute, ...],
    binding: IngressRuntimeBinding,
    descriptor: TraceCodeDescriptor,
    repository_root: Path,
) -> list[_LiveRoute]:
    result: list[_LiveRoute] = []
    for live in live_routes:
        if not _serves(live, binding):
            continue
        code = _endpoint_code(live.route)
        if code is not None and descriptor_matches_code(descriptor, code, repository_root):
            result.append(live)
    return result


def _serves(live: _LiveRoute, binding: IngressRuntimeBinding) -> bool:
    methods = {str(item).upper() for item in (getattr(live.view, "methods", None) or ())}
    return getattr(live.view, "path", None) == binding.effective_path and binding.method in methods


def _route_is_shadowed(
    live_routes: tuple[_LiveRoute, ...],
    selected: _LiveRoute,
    binding: IngressRuntimeBinding,
) -> bool:
    """Use runtime route order to detect an earlier identical method/path registration."""

    for candidate in live_routes:
        if candidate is selected:
            return False
        if _serves(candidate, binding):
            return True
    return False


def _field_is_required(field: Any) -> bool:
    required = getattr(field, "required", None)
    if isinstance(required, bool):
        return required
    field_info = getattr(field, "field_info", None)
    is_required = getattr(field_info, "is_required", None)
    if callable(is_required):
        try:
            return bool(is_required())
        except (TypeError, ValueError):
            return True
    return True


def _dependency_needs_input(dependant: Any) -> bool:
    """A dependency the framework can satisfy alone does not change the request."""

    groups = ("path_params", "query_params", "header_params", "cookie_params", "body_params")
    if any(_field_is_required(item) for group in groups for item in getattr(dependant, group, ())):
        return True
    return any(
        _dependency_needs_input(item) for item in tuple(getattr(dependant, "dependencies", ()))
    )


def _single_model_fields(route: Any, body_fields: tuple[Any, ...]) -> dict[str, Any] | None:
    """Fields of a request model that is the whole JSON body."""

    if len(body_fields) != 1 or getattr(route, "_embed_body_fields", False):
        return None
    annotation = getattr(getattr(body_fields[0], "field_info", None), "annotation", None)
    fields = getattr(annotation, "model_fields", None)
    if not isinstance(fields, dict):
        return None
    return {str(item.validation_alias or item.alias or name): item for name, item in fields.items()}


def _checkout_binding_matches(route: Any, binding: IngressRuntimeBinding) -> bool:
    checkout = binding.checkout_request_binding
    if checkout is None:
        return True
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return False
    expected = {item.request_name for item in checkout.fields}
    query_fields = tuple(getattr(dependant, "query_params", ()))
    query = {str(getattr(item, "alias", "")) for item in query_fields}
    body_fields = tuple(getattr(dependant, "body_params", ()))
    model_fields = _single_model_fields(route, body_fields)
    if model_fields is not None:
        return (
            checkout.transport == CheckoutRequestTransport.JSON
            and expected <= set(model_fields)
            and not any(
                item.is_required() for name, item in model_fields.items() if name not in expected
            )
            and not any(_field_is_required(item) for item in query_fields)
            and not any(
                _field_is_required(item)
                for group in ("header_params", "cookie_params", "path_params")
                for item in getattr(dependant, group, ())
            )
            and not any(
                _dependency_needs_input(item) for item in getattr(dependant, "dependencies", ())
            )
        )
    body = {str(getattr(item, "alias", "")) for item in body_fields}
    unsupported_fields = tuple(
        item
        for group in ("header_params", "cookie_params", "path_params")
        for item in tuple(getattr(dependant, group, ()))
    )
    if any(_field_is_required(item) for item in unsupported_fields):
        return False
    if any(_dependency_needs_input(item) for item in getattr(dependant, "dependencies", ())):
        return False
    uncontrolled_required = {
        str(getattr(item, "alias", ""))
        for item in (*query_fields, *body_fields)
        if _field_is_required(item) and str(getattr(item, "alias", "")) not in expected
    }
    if uncontrolled_required:
        return False
    if checkout.transport == CheckoutRequestTransport.QUERY:
        return expected <= query
    if body:
        if not expected <= body:
            return False
        media_types = {
            str(getattr(getattr(item, "field_info", None), "media_type", ""))
            for item in body_fields
            if getattr(item, "alias", None) in expected
        }
        if checkout.transport == CheckoutRequestTransport.FORM_URLENCODED:
            return any("form-urlencoded" in value for value in media_types)
        return not any("form-urlencoded" in value for value in media_types)
    # A Request.json()/Request.form() route has no FastAPI dependency fields; exact
    # endpoint code reconciliation remains the live authority for that bounded shape.
    return checkout.transport in {
        CheckoutRequestTransport.JSON,
        CheckoutRequestTransport.FORM_URLENCODED,
    }


def attach_exact_routes(
    app: Any,
    *,
    repository_root: Path,
    source_index: SourceIndexArtifact,
    plan: RuntimeTargetPlan,
    session_id: RuntimeSessionId,
    collector: ObservationCollector,
) -> RouteAttachmentResult:
    controls_by_ingress: dict[str, list[NormalControlId]] = {}
    for customer_target in plan.customer_values:
        controls_by_ingress.setdefault(customer_target.ingress.ingress_node_id, []).append(
            customer_target.normal_control_id
        )
    acknowledgements_by_ingress: dict[str, list[AcknowledgementRuntimeTarget]] = {}
    for acknowledgement_target in plan.acknowledgements:
        acknowledgements_by_ingress.setdefault(
            acknowledgement_target.ingress.ingress_node_id, []
        ).append(acknowledgement_target)

    live_routes = _live_routes(app)
    attachments: list[RouteAttachment] = []
    claimed_routes: set[int] = set()
    for binding in plan.ingresses:
        try:
            descriptor = compile_symbol_descriptor(
                repository_root,
                source_index,
                binding.ingress_symbol_id,
            )
        except ValueError:
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.TARGET_CODE_MISMATCH,
                )
            )
            continue
        candidates = _route_candidates(live_routes, binding, descriptor, repository_root)
        if not candidates:
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.RUNTIME_ROUTE_NOT_FOUND,
                )
            )
            continue
        # A router included twice serves two paths with one route object, so its requests
        # could not be told apart.
        served_paths = sum(item.route is candidates[0].route for item in live_routes)
        if len(candidates) != 1 or served_paths != 1 or id(candidates[0].route) in claimed_routes:
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.RUNTIME_ROUTE_AMBIGUOUS,
                )
            )
            continue
        selected = candidates[0]
        route = selected.route
        if _route_is_shadowed(live_routes, selected, binding):
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.RUNTIME_ROUTE_SHADOWED,
                )
            )
            continue
        if not _checkout_binding_matches(selected.view, binding):
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.CHECKOUT_REQUEST_BINDING_UNRESOLVED,
                )
            )
            continue
        controls = controls_by_ingress.get(binding.ingress_node_id, [])
        normal_control = controls[0] if len(controls) == 1 else None
        # An included route builds its handler per request, so only `handle` is stable.
        attribute = "handle" if selected.included else "app"
        route_app = getattr(route, attribute, None)
        if not callable(route_app):
            attachments.append(
                RouteAttachment(
                    binding=binding,
                    attached=False,
                    reason=RuntimeCapabilityReasonCode.RUNTIME_ROUTE_NOT_FOUND,
                )
            )
            continue
        wrapper = ExactRouteASGIWrapper(
            route_app,
            session_id=session_id,
            ingress=binding,
            normal_control_id=normal_control,
            acknowledgements=tuple(acknowledgements_by_ingress.get(binding.ingress_node_id, ())),
            collector=collector,
        )
        setattr(route, attribute, wrapper)
        claimed_routes.add(id(route))
        attachments.append(
            RouteAttachment(
                binding=binding,
                attached=True,
                reason=RuntimeCapabilityReasonCode.AVAILABLE,
            )
        )
    return RouteAttachmentResult(
        app=CorrelationASGIWrapper(app),
        attachments=tuple(attachments),
    )
