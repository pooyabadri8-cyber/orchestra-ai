"""Trusted runner reference (Stage 01B-2B-R2, harness 0.5.5). PURE DATA; RUNNER-DEPENDENT values observed
read-only on the qualified development runner (distinct from the fixed wheel data in the kernel lock). Pinned by
SHA-256 in kernel_bootstrap.py and independently in independent_verifier.py. A different runner needs a reviewed
new reference; this file never adapts itself.
"""

RUNNER_REFERENCE_CONTRACT = "runner-trust-reference/1"
LIBPQ_PATH = '/usr/lib/x86_64-linux-gnu/libpq.so.5.16'
LIBPQ_SONAME_LINK = "/usr/lib/x86_64-linux-gnu/libpq.so.5"
LIBPQ_SHA256 = 'b4ba0da9e51354cf40a599e787f0942c98fc268cf29b51806c62770d8f2a2a71'
LIBPQ_SIZE = 354488
LIBPQ_DEV_MAJOR_MINOR = 'fe:00'
LIBPQ_INODE = 208625
LIBPQ_VERSION_NUM = 160015
LIBPQ_PACKAGE = 'libpq5 16.15-0ubuntu0.24.04.1'
PSYCOPG_VERSION = "3.3.9"
PSYCOPG_PQ_IMPL = "python"
