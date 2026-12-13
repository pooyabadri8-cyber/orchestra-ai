"""Stable typed errors. ``code`` values and exit codes are part of the CLI contract; messages never
contain secrets or full connection strings."""
from __future__ import annotations

# CLI exit codes (stable)
EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_CONFIG = 2
EXIT_DEGRADED = 3
EXIT_IDENTITY = 4
EXIT_MIGRATION = 5
EXIT_DEPENDENCY = 6
EXIT_INVENTORY = 7
EXIT_USAGE = 64


class KernelError(Exception):
    code = "KERNEL_ERROR"
    exit_code = EXIT_INTERNAL

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


class ConfigError(KernelError):
    code = "CONFIG_INVALID"
    exit_code = EXIT_CONFIG


class ConfigMissing(ConfigError):
    code = "CONFIG_MISSING"


class ConfigContradictory(ConfigError):
    code = "CONFIG_CONTRADICTORY"


class ProductionLikeTarget(ConfigError):
    code = "CONFIG_PRODUCTION_LIKE"


class SideEffectsEnabled(ConfigError):
    code = "SIDE_EFFECTS_ENABLED"


class AmbientEnvironmentRejected(ConfigError):
    code = "AMBIENT_ENV_REJECTED"


class DescriptorUntrusted(ConfigError):
    code = "DESCRIPTOR_UNTRUSTED"


class InvalidValue(KernelError, ValueError):
    code = "INVALID_VALUE"
    exit_code = EXIT_USAGE


class IdentityMismatch(KernelError):
    code = "IDENTITY_MISMATCH"
    exit_code = EXIT_IDENTITY


class IdentityUnknown(IdentityMismatch):
    code = "IDENTITY_UNKNOWN"


class MutationDenied(KernelError):
    code = "MUTATION_DENIED"
    exit_code = EXIT_IDENTITY


class ReconnectDenied(MutationDenied):
    code = "RECONNECT_DENIED"


class RealAdapterDenied(KernelError):
    code = "REAL_ADAPTER_DENIED"
    exit_code = EXIT_CONFIG


class UnsupportedOperation(KernelError):
    code = "UNSUPPORTED_OPERATION"
    exit_code = EXIT_USAGE


class DependencyUnavailable(KernelError):
    code = "DEPENDENCY_UNAVAILABLE"
    exit_code = EXIT_DEPENDENCY


class DatabaseUnavailable(KernelError):
    code = "DATABASE_UNAVAILABLE"
    exit_code = EXIT_DEGRADED


class MigrationFailed(KernelError):
    code = "MIGRATION_FAILED"
    exit_code = EXIT_MIGRATION


class InventoryUnexpected(MigrationFailed):
    code = "INVENTORY_UNEXPECTED"
    exit_code = EXIT_INVENTORY
