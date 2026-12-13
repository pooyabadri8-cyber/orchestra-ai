"""Composition root: wires ports to deterministic fakes and a lazy database connector.

Only fake model/tool adapters exist in this stage. Requesting any other adapter raises
``RealAdapterDenied`` BEFORE any client object is constructed. Building a container performs no
I/O: the database connector imports its driver and connects only when an operation asks for it.
"""
from __future__ import annotations

from dataclasses import dataclass

from orchestra.kernel.bootstrap.config import KernelConfig
from orchestra.kernel.errors import RealAdapterDenied
from orchestra.kernel.runtime.fakes import FakeModel, FakeTool, ModelPort, ToolPort

ALLOWED_ADAPTERS = ("fake",)


@dataclass(frozen=True)
class Container:
    config: KernelConfig
    model: ModelPort
    tool: ToolPort


def build_container(config: KernelConfig, *, model_adapter: str = "fake", tool_adapter: str = "fake") -> Container:
    if type(config) is not KernelConfig:
        raise TypeError("build_container requires a validated KernelConfig")
    for name, value in (("model", model_adapter), ("tool", tool_adapter)):
        if value not in ALLOWED_ADAPTERS:
            raise RealAdapterDenied(f"{name} adapter {value!r} denied: only deterministic fakes are allowed in this stage")
    seed = config.descriptor.run_id if config.descriptor else f"kernel-{config.env}"
    return Container(config=config, model=FakeModel(seed=seed), tool=FakeTool())
