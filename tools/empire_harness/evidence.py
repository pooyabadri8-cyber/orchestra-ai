"""Run receipts (schema v5; v1-v4 historical): construction, strict validation, SHA-256 manifests and verification.

Layout of one run's evidence directory (parent-owned, mode 0700, written only after the isolated
process tree has exited):

    receipt.json          machine-readable receipt (schema v2, see receipt_policy.py)
    receipt.json.sha256   "<sha256>  receipt.json"
    summary.txt           human-readable summary
    files/...             evidence files; exactly the mode-specific inventory, each hashed in receipt.json
    SHA256SUMS            sha256sum-compatible manifest of every other regular file

Hashes give integrity only — not authenticity and not an independent runtime attestation.
Schema v1 receipts (Stage 01B-1) are still integrity-checked read-only but are never acceptance-eligible.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from empire_harness import receipt_policy as rp
from empire_harness.receipt_semantics import semantic_errors
from empire_harness.common import EVIDENCE_TOTAL_CAP, sha256_bytes, sha256_file

STATUS_VALUES = rp.STATUS_VALUES
NS_RE = re.compile(r"^(mnt|net|pid|ipc):\[\d+\]$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")

REQUIRED_FIELDS = {
    "schema_version": int, "run_id": str, "mode": str, "fault_injection": (str, type(None)),
    "started_utc": str, "finished_utc": str, "repository": dict, "harness": dict, "versions": dict,
    "namespaces": dict, "parent_mount_table": dict, "child_mount_table": dict, "mount_propagation": dict,
    "protected_paths": dict, "visible_fuse_mounts": list, "writable_mount_inventory": list, "identity": dict,
    "seccomp": dict, "network": dict, "environment": dict, "commands": list, "postgres_smoke": dict,
    "cleanup": dict, "checks": dict, "evidence_files": dict, "overall_status": str, "limitations": list,
    "child_exit": dict, "resources": dict, "ipc": dict, "provenance": dict, "fd_hygiene": dict, "output_bounds": dict,
}
_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"postgres(ql)?(\+\w+)?://[^\s:@/]+:[^\s@/]+@", re.IGNORECASE),
    re.compile(r"SCRAM-SHA-256\$"),
)


class ReceiptError(ValueError):
    pass


class DuplicateKey(ValueError):
    pass


def _no_dupes(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise DuplicateKey(f"duplicate JSON key {k!r}")
        seen[k] = v
    return seen


def loads_strict(raw: bytes | str):
    return json.loads(raw, object_pairs_hook=_no_dupes)


def _safe_rel(rel) -> bool:
    if not isinstance(rel, str) or not rel:
        return False
    p = Path(rel)
    return not p.is_absolute() and ".." not in p.parts and rel == p.as_posix() and "\\" not in rel and "\0" not in rel


def _typecheck(receipt: dict) -> list[str]:
    errors = []
    for name, typ in REQUIRED_FIELDS.items():
        if name not in receipt:
            errors.append(f"missing field: {name}")
            continue
        v = receipt[name]
        types = typ if isinstance(typ, tuple) else (typ,)
        if not isinstance(v, types) or (int in types and isinstance(v, bool)):
            errors.append(f"field {name} has type {type(v).__name__}")
    return errors


def validate_receipt(receipt) -> list[str]:
    """Strict, mode-aware validation of a current (v5) receipt. Returns the list of errors (empty == valid)."""
    if not isinstance(receipt, dict):
        return ["receipt is not a JSON object"]
    errors = _typecheck(receipt)
    if errors:
        return errors
    if rp.schema_kind(receipt["schema_version"]) != "current":
        return [f"unsupported schema_version {receipt['schema_version']!r}"]
    if not isinstance(receipt.get("harness"), dict) or receipt["harness"].get("version") not in rp.V5_PRODUCER_VERSIONS \
            or type(receipt["harness"].get("version")) is not str:
        # v5 is only produced by harness 0.4.1/0.4.2: a v4 receipt cannot be promoted by editing schema_version
        return [f"schema {rp.SCHEMA_VERSION} receipt not produced by harness {' or '.join(rp.V5_PRODUCER_VERSIONS)}"]
    mode, fault, status = receipt["mode"], receipt["fault_injection"], receipt["overall_status"]
    if mode not in rp.MODES:
        errors.append(f"unknown mode {mode!r}")
        return errors
    if not rp.valid_fault(fault):
        errors.append(f"unknown fault {fault!r}")
        return errors
    # kernel-foundation (0.5.3 since R3): mode-specific contract; its receipts never pass as another mode and
    # another mode's receipt never carries a kernel_foundation section
    if mode == rp.KERNEL_MODE:
        if receipt["harness"]["version"] not in rp.KERNEL_MODE_PRODUCER_VERSIONS:
            errors.append(f"kernel-foundation receipt not produced by harness {' or '.join(rp.KERNEL_MODE_PRODUCER_VERSIONS)}")
            return errors
        if fault is not None:
            errors.append("kernel-foundation receipts never carry a fault injection")
            return errors
        kfs = receipt.get("kernel_foundation")
        if not isinstance(kfs, dict) or kfs.get("contract") != "kernel-foundation-mode/1":
            errors.append("kernel_foundation section missing or of another contract")
            return errors
        if receipt.get("postgres_smoke") != {"status": "NOT_RUN_IN_THIS_MODE"}:
            errors.append("kernel-foundation receipt carries a postgres_smoke result")
    elif "kernel_foundation" in receipt:
        errors.append(f"{mode} receipt carries a kernel_foundation section")
        return errors
    if status not in rp.STATUS_VALUES:
        errors.append(f"invalid overall_status {status!r}")
    checks = receipt["checks"]
    for k, v in checks.items():
        if not isinstance(v, bool):
            errors.append(f"check {k} is not boolean")
    required = rp.required_checks(mode, fault, receipt["harness"]["version"])
    missing = [k for k in required if k not in checks]
    if missing:
        errors.append(f"required checks missing: {missing}")
    failing = [k for k in required if checks.get(k) is not True]
    # status consistency
    exit_code = receipt["child_exit"].get("code")
    if fault is None:
        if status == "FAILED_CLOSED_AS_EXPECTED":
            errors.append("FAILED_CLOSED_AS_EXPECTED is only valid for a fault-injection run")
        if status == "PASS":
            if failing:
                errors.append(f"PASS with failing/missing required checks: {failing}")
            if not all(v is True for v in checks.values()):
                errors.append("PASS while some recorded check is not true")
            if exit_code != 0:
                errors.append(f"PASS with child exit code {exit_code}")
    else:
        if status == "PASS":
            errors.append("a fault-injection run can never be PASS")
        if status == "FAILED_CLOSED_AS_EXPECTED":
            if failing:
                errors.append(f"FAILED_CLOSED_AS_EXPECTED with failing/missing checks: {failing}")
            if exit_code != rp.expected_exit(fault):
                errors.append(f"fault {fault} expected child exit {rp.expected_exit(fault)}, got {exit_code}")
            if receipt["commands"] and any("probe" in c for c in receipt["commands"]):
                errors.append("fault-injection run recorded probe commands")
    if (status == "FAIL" and failing == [] and not missing and exit_code == rp.expected_exit(fault)
            and all(v is True for v in checks.values())):
        errors.append("FAIL recorded although every required check passed (contradictory)")
    # namespace evidence
    ns = receipt["namespaces"]
    pb, pa = ns.get("parent_before"), ns.get("parent_after")
    if not isinstance(pb, dict) or not isinstance(pa, dict) or set(pb) != {"mnt", "net", "pid", "ipc"}:
        errors.append("parent namespace evidence incomplete")
    else:
        if any(not NS_RE.match(str(v)) for v in list(pb.values()) + list(pa.values())):
            errors.append("malformed namespace id")
        if status in ("PASS", "FAILED_CLOSED_AS_EXPECTED") and pb != pa:
            errors.append("parent namespaces changed but run not FAIL")
        ch = ns.get("child") or {}
        if fault is None and status == "PASS":
            if set(ch) != {"mnt", "net", "pid", "ipc"} or any(not NS_RE.match(str(v)) for v in ch.values()):
                errors.append("child namespace evidence incomplete/malformed")
            elif any(ch[k] == pb[k] for k in ch):
                errors.append("child namespace equals parent namespace")
    # proof sections
    if fault is None and status == "PASS":
        for sec in rp.PROOF_SECTIONS_MAIN:
            if not receipt.get(sec):
                errors.append(f"proof section {sec} empty")
        res = receipt["resources"]
        if not (isinstance(res.get("effective_limits"), dict) and res["effective_limits"].get("matches_requested") is True):
            errors.append("resource proof: effective cgroup limits missing")
        if not (isinstance(res.get("calibration"), dict) and res["calibration"].get("ok") is True):
            errors.append("resource proof: kernel enforcement calibration missing")
        if mode == "self-test" and not (receipt["ipc"].get("child_negative_controls") and receipt["ipc"].get("parent_positive_before", {}).get("ok")):
            errors.append("IPC proof missing")
        if mode == rp.KERNEL_MODE:
            kfs = receipt["kernel_foundation"]
            if kfs.get("status") != "PASS" or not (kfs.get("tests") or {}).get("collected"):
                errors.append("kernel proof: test results missing")
        if mode == "postgres-smoke":
            pg = receipt["postgres_smoke"]
            sessions = ((pg.get("provision") or {}).get("sessions") or [])
            if len(sessions) < 2 or not all(s.get("bootstrap_identity") and s.get("close_rc") == 0 for s in sessions):
                errors.append("DB proof: provisioner bootstrap-identity sessions missing")
    # evidence inventory
    files = receipt["evidence_files"]
    for rel, digest in files.items():
        if not _safe_rel(rel) or not rel.startswith("files/"):
            errors.append(f"unsafe evidence path {rel!r}")
        if not SHA_RE.match(str(digest)):
            errors.append(f"bad sha256 for {rel}")
    req, opt = rp.inventory(mode, fault)
    keys = set(files)
    if req - keys:
        errors.append(f"required evidence files missing: {sorted(req - keys)}")
    if keys - req - opt:
        errors.append(f"unexpected evidence files: {sorted(keys - req - opt)}")
    return errors


def scan_for_secrets(text: str) -> list[str]:
    return [p.pattern for p in _SECRET_VALUE_PATTERNS if p.search(text)]


def redact(text: str, secrets) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "[REDACTED]")
    return text


class EvidenceWriter:
    """Writes evidence files into a parent-owned directory, tracks hashes and the total size."""

    def __init__(self, directory: str, secrets=(), total_cap: int = EVIDENCE_TOTAL_CAP):
        self.dir = Path(directory)
        self.files: dict[str, str] = {}
        self._secrets = [s for s in secrets if s]
        self.total = 0
        self.total_cap = total_cap

    def add(self, rel: str, content) -> str:
        if not _safe_rel(rel) or not rel.startswith("files/"):
            raise ReceiptError(f"bad evidence path {rel!r}")
        if rel in self.files:
            raise ReceiptError(f"duplicate evidence path {rel!r}")
        if isinstance(content, (dict, list)):
            content = json.dumps(content, indent=1, sort_keys=True, default=str)
        if isinstance(content, str):
            content = redact(content, self._secrets)
            hits = scan_for_secrets(content)
            if hits:
                raise ReceiptError(f"possible secret in evidence {rel}: {hits}")
            content = content.encode()
        self.total += len(content)
        if self.total > self.total_cap:
            raise ReceiptError(f"evidence exceeds total cap of {self.total_cap} bytes (required evidence would be lost)")
        path = self.dir / rel
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        digest = sha256_bytes(content)
        self.files[rel] = digest
        return digest

    def finalize(self, receipt: dict, summary: str, *, validate: bool = True) -> Path:
        receipt = dict(receipt)
        receipt["evidence_files"] = dict(sorted(self.files.items()))
        if validate:
            errors = validate_receipt(receipt)
            if not errors:
                errors = semantic_errors(receipt, lambda rel: (self.dir / rel).read_bytes() if rel in self.files else None)
            if errors:
                raise ReceiptError(f"receipt failed validation: {errors}")
        data = json.dumps(receipt, indent=1, sort_keys=True, default=str)
        hits = scan_for_secrets(data)
        if hits:
            raise ReceiptError(f"possible secret in receipt: {hits}")
        rpath = self.dir / "receipt.json"
        _write_new(rpath, data.encode())
        _write_new(self.dir / "receipt.json.sha256", f"{sha256_bytes(data.encode())}  receipt.json\n".encode())
        _write_new(self.dir / "summary.txt", summary.encode())
        lines = []
        for p in sorted(self.dir.rglob("*")):
            if p.is_file() and p.name != "SHA256SUMS":
                lines.append(f"{sha256_file(p)}  {p.relative_to(self.dir).as_posix()}")
        _write_new(self.dir / "SHA256SUMS", ("\n".join(lines) + "\n").encode())
        return rpath


def _write_new(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def _walk_evidence(base: Path) -> tuple[set, list]:
    """All regular files under ``base`` (relative POSIX paths) plus problems (links, specials)."""
    found, problems = set(), []
    for root, dirs, fnames in os.walk(base, followlinks=False):
        for d in list(dirs):
            p = Path(root) / d
            if p.is_symlink():
                problems.append(f"symlinked directory {p.relative_to(base).as_posix()}")
                dirs.remove(d)
        for f in fnames:
            p = Path(root) / f
            st = os.lstat(p)
            rel = p.relative_to(base).as_posix()
            if stat.S_ISLNK(st.st_mode):
                problems.append(f"symlink {rel}")
            elif not stat.S_ISREG(st.st_mode):
                problems.append(f"non-regular file {rel}")
            else:
                found.add(rel)
    return found, problems


def verify_receipt(path: str) -> dict:
    """Independent-from-runtime verification: schema, receipt hash, exact inventory, every hash,
    SHA256SUMS coverage, and status/check consistency. Never raises; malformed input -> errors."""
    report = {"receipt": str(path), "errors": [], "verified_files": 0, "schema_version": None,
              "acceptance_eligible": False, "historical": False}
    receipt = None
    try:
        rpath = Path(path)
        base = rpath.parent
        if rpath.is_symlink() or not rpath.is_file():
            raise ReceiptError("receipt path is not a regular file")
        raw = rpath.read_bytes()
        receipt = loads_strict(raw)
        if not isinstance(receipt, dict):
            raise ReceiptError("receipt is not a JSON object")
        report["schema_version"] = receipt.get("schema_version")
        if rp.schema_kind(receipt.get("schema_version")) == "historical":
            report["historical"] = True  # integrity is still verified below; never acceptance
        else:
            report["errors"] += validate_receipt(receipt)
        side = base / "receipt.json.sha256"
        if side.is_symlink() or not side.is_file():
            report["errors"].append("receipt.json.sha256 missing or not a regular file")
        else:
            parts = side.read_text().split()
            if len(parts) != 2 or parts[1] != "receipt.json" or parts[0] != sha256_bytes(raw):
                report["errors"].append("receipt.json hash does not match receipt.json.sha256")
        files = receipt.get("evidence_files")
        if not isinstance(files, dict):
            report["errors"].append("evidence_files missing")
            files = {}
        on_disk, problems = _walk_evidence(base)
        report["errors"] += problems
        expected = set(files) | set(rp.SIDECARS) if not report["historical"] else set(files) | {"receipt.json", "receipt.json.sha256", "summary.txt", "SHA256SUMS"}
        if on_disk != expected:
            if on_disk - expected:
                report["errors"].append(f"unexpected files in evidence directory: {sorted(on_disk - expected)}")
            if expected - on_disk:
                report["errors"].append(f"missing files: {sorted(expected - on_disk)}")
        for rel, digest in files.items():
            if not _safe_rel(rel):
                report["errors"].append(f"unsafe path {rel!r}")
                continue
            f = base / rel
            if f.is_symlink() or not f.is_file():
                continue  # already reported as missing/problem
            if sha256_file(f) != digest:
                report["errors"].append(f"hash mismatch {rel}")
            else:
                report["verified_files"] += 1
        sums = base / "SHA256SUMS"
        if sums.is_file() and not sums.is_symlink():
            seen = set()
            for line in sums.read_text().splitlines():
                digest, sep, rel = line.partition("  ")
                if not sep or not SHA_RE.match(digest) or not _safe_rel(rel):
                    report["errors"].append(f"malformed SHA256SUMS line {line[:80]!r}")
                    continue
                if rel in seen:
                    report["errors"].append(f"duplicate SHA256SUMS entry {rel}")
                seen.add(rel)
                f = base / rel
                if not f.is_file() or f.is_symlink() or sha256_file(f) != digest:
                    report["errors"].append(f"SHA256SUMS mismatch {rel}")
            if seen != on_disk - {"SHA256SUMS"}:
                report["errors"].append("SHA256SUMS does not cover exactly the evidence directory")
        else:
            report["errors"].append("SHA256SUMS missing")
        if not report["historical"]:
            def read(rel, _files=files, _base=base):
                if rel not in _files or not _safe_rel(rel):
                    return None
                f = _base / rel
                if f.is_symlink() or not f.is_file():
                    return None
                return f.read_bytes()
            sem = semantic_errors(receipt, read) if not validate_receipt(receipt) else []
            report["semantic_errors"] = sem
            report["errors"] += sem
        report["overall_status"] = receipt.get("overall_status")
        report["mode"] = receipt.get("mode")
        report["fault_injection"] = receipt.get("fault_injection")
    except Exception as exc:  # noqa: BLE001 - INV-16: never raise, never accept malformed input
        report["errors"].append(f"cannot verify: {type(exc).__name__}: {exc}")
    report["integrity_ok"] = not report["errors"]
    report["acceptance_eligible"] = (not report["historical"] and report["integrity_ok"]
                                     and report.get("overall_status") in ("PASS", "FAILED_CLOSED_AS_EXPECTED"))
    report["ok"] = report["integrity_ok"] and not report["historical"]
    # 01B-2B-R1: only receipts from a producer that records the full probe terminal-state contract may count
    # as FRESH qualification evidence; earlier v5 receipts keep their own acceptance result (no reclassification)
    report["fresh_qualification_eligible"] = (report["acceptance_eligible"] and isinstance(receipt, dict)
                                              and isinstance(receipt.get("harness"), dict)
                                              and receipt["harness"].get("version") in rp.FRESH_QUALIFICATION_PRODUCERS)
    return report
