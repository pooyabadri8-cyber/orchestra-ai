"""Explicit environment construction. The child environment is built from constants and harness
paths only; no value is ever copied from the parent environment. Only the *names* of removed
secret-like parent variables are reported, never their values."""
from __future__ import annotations

import re

SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"
BASE_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "TZ", "ORCHESTRA_HARNESS_MODE", "ORCHESTRA_HARNESS_RUN_ID")
# Extra keys a specific probe may receive. Values are harness-generated, never parent-derived.
OPTIONAL_KEYS = ("PGPASSFILE", "PGCONNECT_TIMEOUT")
ALLOWED_KEYS = frozenset(BASE_KEYS + OPTIONAL_KEYS)
# kernel-foundation mode only: the fixed Kernel probe additionally receives exactly these keys (values
# are harness constants plus the scratch passfile path); nothing else, never a DSN or provider key.
KERNEL_PROBE_KEYS = ("ORCHESTRA_KERNEL_ENV", "ORCHESTRA_KERNEL_SIDE_EFFECTS", "ORCHESTRA_KERNEL_TARGET_DESCRIPTOR", "PGPASSFILE")
KERNEL_PROBE_VALUES = {"ORCHESTRA_KERNEL_ENV": "test", "ORCHESTRA_KERNEL_SIDE_EFFECTS": "disabled",
                       "ORCHESTRA_KERNEL_TARGET_DESCRIPTOR": "/harness/trust/kernel/descriptor.json"}

_SECRET_NAME = re.compile(
    r"(KEY|TOKEN|SECRET|PASSW|PWD|CREDENTIAL|AUTH|COOKIE|SESSION|DSN|DATABASE_URL|PRIVATE|CERT|PROXY|SIGNING)",
    re.IGNORECASE,
)
_SECRET_PREFIX = (
    "ANTHROPIC_", "OPENAI_", "CLAUDE_", "AWS_", "AZURE_", "GOOGLE_", "GCLOUD_", "GCP_", "GITHUB_", "GH_",
    "GITLAB_", "SSH_", "GPG_", "TELEGRAM", "BALE", "INSTAGRAM", "META_", "ORCHESTRA_", "PG", "MYSQL",
    "REDIS", "DOCKER_", "KUBE", "NPM_", "PYPI_", "TWINE_", "HF_", "HUGGING", "SLACK_", "STRIPE_",
)


def is_secret_like(name: str) -> bool:
    upper = name.upper()
    if upper in ("PWD", "OLDPWD"):  # shell working-directory variables, not passwords
        return False
    return bool(_SECRET_NAME.search(upper)) or upper.startswith(_SECRET_PREFIX)


def removed_names(parent_env) -> dict:
    """Names (only) of parent variables that are not passed on. Values are never touched."""
    names = sorted(parent_env.keys())
    secret = [n for n in names if is_secret_like(n)]
    return {"secret_like_removed": secret, "removed_total": len(names), "values_recorded": False}


def build_child_env(*, home: str, tmpdir: str, mode: str, run_id: str, extra: dict | None = None) -> dict:
    env = {
        "PATH": SAFE_PATH,
        "HOME": home,
        "TMPDIR": tmpdir,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "ORCHESTRA_HARNESS_MODE": "isolated",
        "ORCHESTRA_HARNESS_RUN_ID": run_id,
    }
    if mode not in ("self-test", "postgres-smoke", "kernel-foundation", "preflight"):
        raise ValueError(f"unknown mode {mode!r}")
    for k, v in (extra or {}).items():
        if k not in OPTIONAL_KEYS:
            raise ValueError(f"environment key {k!r} is not allowlisted")
        env[k] = str(v)
    violations = validate_child_env(env)
    if violations:
        raise ValueError(f"constructed environment violates policy: {violations}")
    return env


def validate_child_env(env) -> list[str]:
    out = []
    for k in env:
        if k not in ALLOWED_KEYS:
            kind = "secret-like, not allowlisted" if is_secret_like(k) else "not allowlisted"
            out.append(f"{kind}: {k}")
    if env.get("PATH") not in (None, SAFE_PATH):
        out.append("PATH differs from the fixed safe PATH")
    return out


def kernel_probe_env_violations(extra: dict) -> list[str]:
    """The extra environment of the fixed Kernel probe: exactly KERNEL_PROBE_KEYS, fixed values, and a
    PGPASSFILE inside the scratch tmpfs."""
    out = []
    if set(extra) != set(KERNEL_PROBE_KEYS):
        out.append(f"kernel probe keys differ: {sorted(set(extra) ^ set(KERNEL_PROBE_KEYS))}")
    for k, v in KERNEL_PROBE_VALUES.items():
        if extra.get(k) != v:
            out.append(f"kernel probe value differs for {k}")
    pf = extra.get("PGPASSFILE", "")
    if not (pf.startswith("/harness/scratch/") and "/.." not in pf and "//" not in pf):
        out.append("PGPASSFILE outside the scratch tmpfs")
    return out
