"""Resolve and confirm the optional merchant function that counts delivered value."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from stateguard.contracts.common import Sha256Digest, SymbolId
from stateguard.contracts.config import (
    ConfirmedEffectProbeConfig,
    HumanResolutionBasis,
    StateGuardConfig,
)
from stateguard.discovery.contracts import SourceIndexArtifact, SymbolKind, SymbolRecord
from stateguard.discovery.service import discover_and_index_project
from stateguard.runtime.worker import EffectProbePlan
from stateguard.workspace.config import load_config
from stateguard.workspace.config_edit import write_effect_probe_confirmation


class InvalidEffectProbeError(ValueError):
    """The selected symbol cannot serve as an effect probe."""


@dataclass(frozen=True)
class EffectProbeState:
    """``plan`` runs the probe. ``stale`` means it changed since it was confirmed."""

    plan: EffectProbePlan | None = None
    stale: bool = False


def _probe_plan(source_index: SourceIndexArtifact, symbol: SymbolRecord) -> EffectProbePlan | None:
    if symbol.kind not in {SymbolKind.FUNCTION, SymbolKind.ASYNC_FUNCTION}:
        return None
    module = next(
        (
            item
            for item in source_index.symbols
            if item.source_file_id == symbol.source_file_id and item.kind == SymbolKind.MODULE
        ),
        None,
    )
    if module is None:
        return None
    name = symbol.qualified_name.removeprefix(f"{module.qualified_name}.")
    if "." in name:
        return None
    return EffectProbePlan(module_name=module.qualified_name, function_name=name)


def _source_fingerprint(source_index: SourceIndexArtifact, symbol: SymbolRecord) -> Sha256Digest:
    return next(
        item.content_fingerprint
        for item in source_index.indexed_files
        if item.file_id == symbol.source_file_id
    )


def resolve_effect_probe(
    config: StateGuardConfig, source_index: SourceIndexArtifact
) -> EffectProbeState:
    probe = config.semantics.effect_probe if config.semantics is not None else None
    if probe is None:
        return EffectProbeState()
    symbol = next(
        (item for item in source_index.symbols if item.symbol_id == probe.symbol_id), None
    )
    if symbol is None or _source_fingerprint(source_index, symbol) != probe.source_fingerprint:
        return EffectProbeState(stale=True)
    plan = _probe_plan(source_index, symbol)
    return EffectProbeState(plan=plan, stale=plan is None)


def confirm_effect_probe(repository_root: Path, config_path: Path, selector: str) -> SymbolId:
    """Record one human-chosen module-level function as the effect probe."""

    config = load_config(config_path)
    source_index = discover_and_index_project(repository_root, config).source_index
    matches = tuple(
        item for item in source_index.symbols if selector in {item.symbol_id, item.qualified_name}
    )
    if len(matches) != 1 or _probe_plan(source_index, matches[0]) is None:
        raise InvalidEffectProbeError("effect probe must be one module-level function")
    symbol = matches[0]
    value = config.semantics.customer_value if config.semantics is not None else None
    if value is not None and value.symbol_id == symbol.symbol_id:
        raise InvalidEffectProbeError("the customer-value function cannot measure itself")
    write_effect_probe_confirmation(
        config_path,
        ConfirmedEffectProbeConfig(
            symbol_id=symbol.symbol_id,
            source_fingerprint=_source_fingerprint(source_index, symbol),
            basis=HumanResolutionBasis.MANUAL_SELECTION,
        ),
    )
    return symbol.symbol_id
