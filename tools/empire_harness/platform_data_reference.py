"""Trusted CPython platform-data reference (Stage 01B-2B-R3, harness 0.5.6). PURE DATA; RUNNER-DEPENDENT values
observed read-only on the reviewed development runner from a clean isolated interpreter (-I -S -B, empty
environment). Pinned by SHA-256 in kernel_bootstrap.py and independently in independent_verifier.py. It records
runner IDENTITY, not publisher authenticity. A different runner or interpreter needs a reviewed new reference;
this file never adapts itself. Separate from the runner (libpq) reference and from the fixed wheel lock.
"""

PLATFORM_DATA_REFERENCE_CONTRACT = "platform-data-reference/1"
PLATFORM_DATA_MODULE = '_sysconfigdata__linux_x86_64-linux-gnu'
PLATFORM_DATA_SOURCE = '/usr/local/lib/python3.13/_sysconfigdata__linux_x86_64-linux-gnu.py'
PLATFORM_DATA_SHA256 = 'd23fd462b813d4ff1c2f9b8a010879464f57864918c6cf70191b16204fbc1aa3'
PLATFORM_DATA_SIZE = 52691
PLATFORM_DATA_UID = 0
PLATFORM_DATA_GID = 0
PLATFORM_DATA_MODE = 420
PLATFORM_DATA_INTERPRETER = '/usr/local/bin/python3.13'
PLATFORM_DATA_PYTHON_VERSION = '3.13.18'
PLATFORM_DATA_ABIFLAGS = ''
PLATFORM_DATA_PLATFORM = 'linux'
PLATFORM_DATA_MULTIARCH = 'x86_64-linux-gnu'
