"""Trusted tool inventory. Discovery is evidence, never a source of privileges."""

from __future__ import annotations

from eng_harness.execution.device import DeviceState, device_inputs
from eng_harness.execution.models import CapabilityDescriptor, Contract, Denied
from eng_harness.execution.spice import SpiceInput, SpiceWireResult

INPUTS: dict[str, type[Contract]] = {"spice_rc": SpiceInput, **device_inputs()}


def capability(name: str) -> CapabilityDescriptor:
    if name not in INPUTS:
        raise Denied("unknown capability")
    if name == "spice_rc":
        return CapabilityDescriptor(
            name=name,
            skill="circuit_simulation",
            server="rc-simulator",
            effect="none",
            input_schema=SpiceInput.model_json_schema(),
            output_schema=SpiceWireResult.model_json_schema(),
        )
    return CapabilityDescriptor(
        name=name,
        skill="embedded_validation",
        server="fake-device",
        effect="read-only" if name == "device_read" else "destructive",
        input_schema=INPUTS[name].model_json_schema(),
        output_schema=DeviceState.model_json_schema(),
    )


def descriptors() -> list[CapabilityDescriptor]:
    return [capability(name) for name in INPUTS]
