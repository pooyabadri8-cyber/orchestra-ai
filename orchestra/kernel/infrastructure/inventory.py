"""Exact, read-only inventory of the objects owned by revision 0001_kernel_baseline.

Every query reads ``pg_catalog`` only and returns one JSON text value, so the inventory can be taken
through any ``Session`` (see guards.Session). ``expected_inventory()`` is the complete contract for
revision 0001 on PostgreSQL 16: anything extra (an object, an ACL entry, a dependency from outside
the schema) makes ``diff()`` non-empty and the downgrade fails closed without dropping anything.
"""
from __future__ import annotations

import json

SCHEMA = "kernel"
TABLE = "kernel_info"
OWNER = "kernel_owner"
RUNTIME = "kernel_runtime"

_Q = {
    "schema": """SELECT pg_catalog.json_build_object(
        'exists', count(*) = 1,
        'owner', max(pg_catalog.pg_get_userbyid(n.nspowner)::text),
        'acl', (SELECT pg_catalog.json_agg(a ORDER BY a) FROM pg_catalog.unnest(max(n.nspacl::text)::text[]) AS a))::text
      FROM pg_catalog.pg_namespace n WHERE n.nspname = 'kernel'""",
    "relations": """SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_object(
        'name', c.relname::text, 'kind', c.relkind::text, 'owner', pg_catalog.pg_get_userbyid(c.relowner)::text,
        'acl', (SELECT pg_catalog.json_agg(a ORDER BY a) FROM pg_catalog.unnest(c.relacl::text[]) AS a))
        ORDER BY c.relname), '[]'::json)::text
      FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'kernel'""",
    "constraints": """SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_array(
        r.relname::text, k.conname::text, k.contype::text, pg_catalog.pg_get_constraintdef(k.oid)) ORDER BY k.conname), '[]'::json)::text
      FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_namespace n ON n.oid = k.connamespace
      LEFT JOIN pg_catalog.pg_class r ON r.oid = k.conrelid WHERE n.nspname = 'kernel'""",
    "columns": """SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_array(
        a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
        pg_catalog.pg_get_expr(d.adbin, d.adrelid)) ORDER BY a.attnum), '[]'::json)::text
      FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
      LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
      WHERE n.nspname = 'kernel' AND c.relname = 'kernel_info' AND a.attnum > 0 AND NOT a.attisdropped""",
    "functions": """SELECT COALESCE(pg_catalog.json_agg(p.proname::text ORDER BY p.proname), '[]'::json)::text
      FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'kernel'""",
    "standalone_types": """SELECT COALESCE(pg_catalog.json_agg(t.typname::text ORDER BY t.typname), '[]'::json)::text
      FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace
      WHERE n.nspname = 'kernel'
        AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c WHERE c.reltype = t.oid)
        AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c WHERE c.reltype = t.typelem AND t.typelem <> 0)""",
    "triggers_policies_rules": """SELECT pg_catalog.json_build_array(
        (SELECT count(*) FROM pg_catalog.pg_trigger g JOIN pg_catalog.pg_class c ON c.oid = g.tgrelid
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'kernel'),
        (SELECT count(*) FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid = p.polrelid
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'kernel'),
        (SELECT count(*) FROM pg_catalog.pg_rewrite w JOIN pg_catalog.pg_class c ON c.oid = w.ev_class
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'kernel'))::text""",
    "external_dependents": """SELECT pg_catalog.json_build_array(
        (SELECT count(*) FROM pg_catalog.pg_depend d
           JOIN pg_catalog.pg_rewrite w ON d.classid = 'pg_catalog.pg_rewrite'::pg_catalog.regclass AND d.objid = w.oid
           JOIN pg_catalog.pg_class v ON v.oid = w.ev_class
           JOIN pg_catalog.pg_class c ON d.refclassid = 'pg_catalog.pg_class'::pg_catalog.regclass AND c.oid = d.refobjid
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'kernel' AND v.relnamespace <> c.relnamespace),
        (SELECT count(*) FROM pg_catalog.pg_constraint f JOIN pg_catalog.pg_class c ON c.oid = f.confrelid
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace JOIN pg_catalog.pg_class o ON o.oid = f.conrelid
           WHERE f.contype = 'f' AND n.nspname = 'kernel' AND o.relnamespace <> c.relnamespace),
        (SELECT count(*) FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_class c
           ON d.refclassid = 'pg_catalog.pg_class'::pg_catalog.regclass AND c.oid = d.refobjid
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'kernel' AND d.classid = 'pg_catalog.pg_proc'::pg_catalog.regclass),
        (SELECT count(*) FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class o ON o.oid = a.attrelid
           JOIN pg_catalog.pg_class c ON c.reltype = a.atttypid JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'kernel' AND o.relnamespace <> c.relnamespace AND NOT a.attisdropped),
        (SELECT count(*) FROM pg_catalog.pg_depend d WHERE d.refclassid = 'pg_catalog.pg_namespace'::pg_catalog.regclass
           AND d.refobjid = (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = 'kernel')
           -- relations, their row/array types and their constraints are inventoried above; anything
           -- else that lives in the schema (operators, collations, extensions, ...) is counted here
           AND NOT (d.classid = 'pg_catalog.pg_class'::pg_catalog.regclass AND d.objid IN
                    (SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                     WHERE n.nspname = 'kernel'))
           AND NOT (d.classid = 'pg_catalog.pg_type'::pg_catalog.regclass AND d.objid IN
                    (SELECT t.oid FROM pg_catalog.pg_type t JOIN pg_catalog.pg_class c ON c.reltype = t.oid OR c.reltype = t.typelem
                     JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'kernel'))
           AND NOT (d.classid = 'pg_catalog.pg_constraint'::pg_catalog.regclass AND d.objid IN
                    (SELECT k.oid FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_namespace n ON n.oid = k.connamespace
                     WHERE n.nspname = 'kernel'))
           AND NOT (d.classid = 'pg_catalog.pg_proc'::pg_catalog.regclass))
      )::text""",
}

ABSENT = {"schema": {"exists": False, "owner": None, "acl": None}, "relations": [], "constraints": [], "columns": [],
          "functions": [], "standalone_types": [], "triggers_policies_rules": [0, 0, 0], "external_dependents": [0, 0, 0, 0, 0]}


def expected_inventory() -> dict:
    """Complete object contract of revision 0001 (PostgreSQL 16 catalog spellings)."""
    return {
        "schema": {"exists": True, "owner": OWNER, "acl": [f"{OWNER}=UC/{OWNER}", f"{RUNTIME}=U/{OWNER}"]},
        "relations": [
            {"name": "kernel_info", "kind": "r", "owner": OWNER, "acl": [f"{OWNER}=arwdDxt/{OWNER}", f"{RUNTIME}=r/{OWNER}"]},
            {"name": "kernel_info_pkey", "kind": "i", "owner": OWNER, "acl": None},
        ],
        "constraints": [
            ["kernel_info", "kernel_info_contract_check", "c", "CHECK ((contract = 'kernel-foundation/1'::text))"],
            ["kernel_info", "kernel_info_pkey", "p", "PRIMARY KEY (singleton)"],
            ["kernel_info", "kernel_info_revision_check", "c", "CHECK ((schema_revision = '0001_kernel_baseline'::text))"],
            ["kernel_info", "kernel_info_singleton_check", "c", "CHECK ((singleton = 1))"],
        ],
        "columns": [
            ["singleton", "smallint", True, "1"],
            ["contract", "text", True, None],
            ["schema_revision", "text", True, None],
            ["created_at", "timestamp with time zone", True, "now()"],
        ],
        "functions": [],
        "standalone_types": [],
        "triggers_policies_rules": [0, 0, 0],
        "external_dependents": [0, 0, 0, 0, 0],
    }


def read_inventory(session) -> dict:
    out = {}
    for key, sql in _Q.items():
        row = session.fetch_row(sql)
        if not (isinstance(row, tuple) and len(row) == 1 and type(row[0]) is str):
            raise ValueError(f"inventory query {key} returned an unexpected shape")
        out[key] = json.loads(row[0])
    return out


def diff(observed: dict, expected: dict) -> list[str]:
    """Human-readable differences (type-exact via JSON canonical form)."""
    out = []
    for key in sorted(set(observed) | set(expected)):
        a = json.dumps(observed.get(key), sort_keys=True)
        b = json.dumps(expected.get(key), sort_keys=True)
        if a != b:
            out.append(f"{key}: observed {a} expected {b}")
    return out
