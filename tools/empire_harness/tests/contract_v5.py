"""Machine-readable receipt-v5 contract used by the TESTS (pure data; no verifier imports it).

Identical to docs/specs/receipt-v5-contract.json (checked by test_r3_contract when the docs tree is
present). It lives here because the sandbox snapshot contains only *.py files of this package."""

CONTRACT = {'acceptance_requires': ['schema_version is the literal int 5 and harness.version in v5_producer_versions',
                         'integrity (receipt sidecar, manifest, SHA256SUMS) intact',
                         'no consistency finding in either verifier',
                         'overall_status PASS or FAILED_CLOSED_AS_EXPECTED with every decisive condition true',
                         'termination budget not expired and elapsed < seconds',
                         'destroy success recomputed true and members_left_before_sweep == []',
                         'every probe of a main run ends in the terminal state of probe_terminal_contract (both verifiers '
                         'recompute it from the command records AND the raw bootstrap probe records)',
                         '0.5.5: in-sandbox runner outcomes equal EXACTLY the trusted sandbox+both IDs of the pinned inventory '
                         'file; kernel-foundation evidence equals the pinned 68-ID manifest, approved snapshot contents, runner '
                         'libpq identity and the fixed lock (r2_evidence_contract)'],
 'budget_keys': ['elapsed', 'expired', 'reason', 'seconds', 'sleeps', 'sweep_attempted', 'sweep_ok', 'timeline'],
 'budget_reasons': {'killed': ['deadline', 'output hard cap exceeded'], 'normal_exit': 'teardown after normal exit'},
 'contract': 'orchestra-empire receipt v5 termination and cleanup contract',
 'controller_outcome_rule': 'if complete_creation and remaining_dirs_known: for every controller, removed is false exactly when '
                            'its owned directory is listed in remaining_dirs or in vanished_dirs; a removed controller is listed '
                            'in neither',
 'controllers': ['memory', 'pids', 'cpu', 'cpuacct', 'freezer'],
 'destroy_budget_keys': ['expired', 'remaining_at_end'],
 'destroy_conditional_keys': {'kill': 'present iff nonempty_before is null or a non-empty list',
                              'members_after_sweep': 'present iff nonempty_before is a non-empty list'},
 'destroy_not_attempted_keys': ['attempted', 'ok', 'operator_intervention_required', 'reason'],
 'destroy_required_keys': ['attempted',
                           'budget',
                           'complete_creation',
                           'errors',
                           'last_rmdir_attempt_t',
                           'nonempty_before',
                           'ok',
                           'operator_intervention_required',
                           'remaining_dirs',
                           'remaining_dirs_known',
                           'removal_stopped_by_deadline',
                           'removed',
                           'rmdir_attempts',
                           'subgroups_removed',
                           'sweep_attempts_before',
                           'vanished_dirs'],
 'destroy_success_requires': ['complete_creation is true',
                              'all five removed values are literal true',
                              'membership verified empty: nonempty_before == [] or members_after_sweep == []',
                              'remaining_dirs == [] and remaining_dirs_known is true',
                              'vanished_dirs == []',
                              'errors == []',
                              'removal_stopped_by_deadline is false',
                              'destroy budget not expired',
                              'rmdir_attempts >= number of removed controllers + number of removed subgroups',
                              'consistent timeline'],
 'event_common_keys': ['event', 'remaining', 't'],
 'event_letters': {'budget_created': 'B',
                   'destroy_end': 'd',
                   'destroy_start': 'D',
                   'drain_expired': 'X',
                   'freeze': 'F',
                   'freeze_initiated': 'I',
                   'on_kill_end': 'k',
                   'on_kill_start': 'K',
                   'reap': 'P',
                   'signals': 'G',
                   'sweep_end': 's',
                   'sweep_refused_already_attempted': 'R',
                   'sweep_start': 'S',
                   'thaw': 'T'},
 'events': {'budget_created': {'reason': 'budget_reason', 'seconds': 'number'},
            'destroy_end': {'expired': 'bool', 'ok': 'bool', 'preserved': 'bool'},
            'destroy_start': {},
            'drain_expired': {},
            'freeze': {'state': 'freezer_state'},
            'freeze_initiated': {},
            'on_kill_end': {'error': 'str_or_null'},
            'on_kill_start': {},
            'reap': {'drain_expired': 'bool', 'reaped': 'bool'},
            'signals': {'killed': 'nonneg_int', 'skipped': 'nonneg_int'},
            'sweep_end': {'ok': 'bool'},
            'sweep_refused_already_attempted': {},
            'sweep_start': {},
            'thaw': {'ok': 'bool'}},
 'freezer_states': ['FROZEN', 'FREEZING', 'THAWED'],
 'grammar': {'comment': "Timeline as a regular language over event_letters. Sweep := S (I (F G?)? T)? s. A sweep's G requires "
                        'F.state == FROZEN (payload rule, not grammar).',
             'killed': '^B K S (?:I (?:F G?)? T)? s k X? P D R? d$',
             'normal_exit': '^B D (?:S (?:I (?:F G?)? T)? s)? d$',
             'whitespace': 'insignificant; remove spaces before matching'},
 'grammar_side_conditions': {'killed_requires': 'sweeps_during_run == 1 == sweep_attempts; the only sweep is nested in '
                                                'on_kill_start..on_kill_end',
                             'normal_exit_sweep_in_destroy': 'allowed only if destroy.sweep_attempts_before == 0, '
                                                             'complete_creation, nonempty_before is a non-empty list',
                             'refusal_in_destroy': 'R appears iff destroy.sweep_attempts_before == 1 and nonempty_before is a '
                                                   'non-empty list (killed runs only)'},
 'harness_version': '0.5.6',
 'historical_schemas': [1, 2, 3, 4],
 'kernel_mode': {'current_producer': '0.5.6',
                 'dependency_contract': {'ambient_site_packages_source': False,
                                         'distributions': ['Mako',
                                                           'MarkupSafe',
                                                           'Pygments',
                                                           'SQLAlchemy',
                                                           'alembic',
                                                           'greenlet',
                                                           'iniconfig',
                                                           'packaging',
                                                           'pluggy',
                                                           'psycopg',
                                                           'pytest',
                                                           'typing_extensions'],
                                         'execution_authorized': False,
                                         'header_exclusions': {'greenlet': 1, 'other_distributions': 0},
                                         'installed_record_is_trust_anchor': False,
                                         'lock_path': 'tools/empire_harness/kernel_lock/kernel-wheel-candidate-lock.json',
                                         'lock_sha256': 'd8a6bce054159f47e41359a1951d7796171fb8354909be52fe2026a733cda355',
                                         'manifest': 'kernel-deps-view/3',
                                         'payload_files': 1101,
                                         'payload_tree_sha256': 'c0c002edb01e5ead95f66bdbf1228dbc8407123c13f2bd7cc6ef48d09e41bd40',
                                         'source': 'direct-wheel',
                                         'wheelhouse_sha256': 'ee077a32f607a4f942e27c8a81fd4d3dc16e668aab5d49b6fabcb79f2a734aae',
                                         'wheelhouse_size': 7946629},
                 'fault_injection': 'not allowed',
                 'files': ['files/kernel_snapshot_manifest.json',
                           'files/kernel_dependency_manifest.json',
                           'files/kernel_test_manifest.json'],
                 'historical_producers': {'0.5.5': 'judged against kernel_trust_reference_r2.py and inventory_contract_r2.py; '
                                                   'never fresh'},
                 'mode': 'kernel-foundation',
                 'postgres_smoke_section': 'NOT_RUN_IN_THIS_MODE',
                 'probes': ['sandbox_probe',
                            'resource_probe',
                            'kf_provision',
                            'kf_trust_pg',
                            'kf_inventory_before',
                            'kf_trust_kernel',
                            'kernel_foundation',
                            'kf_inventory_after',
                            'pg_teardown'],
                 'producer_versions': ['0.5.5', '0.5.6'],
                 'proof_section': 'kernel_foundation',
                 'python_flags': ['-I', '-S', '-B'],
                 'trust_mount': '/harness/trust'},
 'member_outcome_keys': ['outcome', 'pid', 't'],
 'member_outcome_rules': ['one outcome per frozen member, in processing order: [pid] == members (or [] when members is null)',
                          't non-decreasing; after the first deadline_denied every later outcome is deadline_denied',
                          "killed == pids of submitted; skipped_unverified == the others in order; reason == 'deadline_denied' "
                          'iff outcome deadline_denied',
                          'last_signal_attempt_t == t of the last submitted/submit_failed outcome, else null',
                          'every submission t lies in [freeze.t - tolerance, signals.t] and is strictly < seconds',
                          'any deadline_denied => errors non-empty and sweep.ok false'],
 'member_outcomes': {'deadline_denied': 'no submission: the shared deadline had passed at a check point; t = decision time (>= '
                                        'seconds)',
                     'identity_denied': 'no submission: pidfd or owned-cgroup identity not established; t = decision time',
                     'submit_failed': 'authorised and attempted, the kernel reported the process gone or the send failed; t = '
                                      'the boundary (< seconds)',
                     'submitted': 'authorised at the final checked submission boundary and pidfd_send_signal returned; t = that '
                                  'boundary (rounded down, < seconds)'},
 'ownership_binding': {'base': 'hierarchy + launcher_cgroup == qualification base == feasibility base (trailing slash ignored)',
                       'directory_records': 'remaining_dirs, subgroups_removed and vanished_dirs are judged against the '
                                            'reconstructed map, never the claimed one',
                       'expected': "cgroup_dirs[c] == base + '/' + tag, exactly, type-aware, for exactly the five controllers",
                       'hierarchy': 'the unique cgroup v1 mount in files/parent_mountinfo_before.txt whose super options name '
                                    "the controller; mount root must be '/'",
                       'launcher_cgroup': 'qualification.controller_mapping[c].launcher_cgroup == raw '
                                          'feasibility.controllers[c].current (canonical absolute path)',
                       'probe': "when the resource probe ran: membership_from_probe == raw probe stdout 'cgroup' == {c: "
                                "launcher_cgroup + '/' + tag}",
                       'read_only': 'verification never accesses, signals or modifies a path or PID taken from a receipt',
                       'tag': "'empire-harness-' + run_id; equal to raw resources.json cgroup_tag and raw unshare_command.json "
                              'stdin_config.cgroup_tag',
                       'writes': 'every qualification write is a canonical path directly inside one expected directory'},
 'probe_terminal_contract': {'added_terminal_fields': ['clean',
                                                       'reaped',
                                                       'drain_expired',
                                                       'stdin_complete',
                                                       'on_kill_error',
                                                       'session_leftovers'],
                             'command_record_keys_legacy': ['argv',
                                                            'exit_code',
                                                            'killed_reason',
                                                            'probe',
                                                            'profile',
                                                            'seccomp',
                                                            'seconds',
                                                            'stderr_sha256',
                                                            'stderr_total',
                                                            'stderr_truncated',
                                                            'stdout_sha256',
                                                            'stdout_total',
                                                            'stdout_truncated',
                                                            'timed_out',
                                                            'uid'],
                             'contract': 'probe-terminal/1',
                             'exceptions': {'self-test/containment_deadline': {'exit_code': -9,
                                                                               'killed_reason': 'deadline',
                                                                               'timed_out': True},
                                            'self-test/containment_flood': {'exit_code': -9,
                                                                            'killed_reason': 'output hard cap exceeded',
                                                                            'stdout_truncated': True}},
                             'fresh_qualification_producers': ['0.5.6'],
                             'full_record_producers': ['0.5.4', '0.5.5', '0.5.6'],
                             'legacy_terminal_fields': ['exit_code',
                                                        'timed_out',
                                                        'killed_reason',
                                                        'stdout_truncated',
                                                        'stderr_truncated'],
                             'ordinary': {'clean': True,
                                          'drain_expired': False,
                                          'exit_code': 0,
                                          'killed_reason': None,
                                          'on_kill_error': None,
                                          'reaped': True,
                                          'session_leftovers': [],
                                          'stderr_truncated': False,
                                          'stdin_complete': True,
                                          'stdout_truncated': False,
                                          'timed_out': False},
                             'raw_bound_fields': ['argv',
                                                  'uid',
                                                  'profile',
                                                  'seccomp',
                                                  'exit_code',
                                                  'seconds',
                                                  'timed_out',
                                                  'killed_reason',
                                                  'stdout_total',
                                                  'stdout_truncated',
                                                  'stderr_total',
                                                  'stderr_truncated'],
                             'rules': ['values are type-strict: bool is never an int, strings never stand for numbers or '
                                       'booleans, a missing key is never success',
                                       'exactly one command record per probe of the mode; duplicates, unnamed and malformed '
                                       'records are rejected before keying',
                                       'the command-record probe set equals the raw files/bootstrap_result.json probe set and '
                                       "the mode's probe set",
                                       'each command record equals its raw probe record on raw_bound_fields (and on '
                                       'added_terminal_fields for full-record producers); stdout/stderr sha256 equal the raw '
                                       'record text',
                                       'pre-0.5.4 v5 receipts: legacy terminal fields on the command record, full terminal '
                                       'fields on the raw record',
                                       'self-test: raw containment summary (deadline, flood) equals the raw probe records; no '
                                       'process left after the deadline probe',
                                       'a terminal-state deviation makes required_evidence_complete false (producer and both '
                                       'verifiers); a PASS claim with a deviation is rejected',
                                       'only the two self-test containment probes have exceptions; no kernel-foundation or '
                                       'postgres-smoke probe inherits them']},
 'r2_evidence_contract': {'kernel_rules': ['files/kernel_test_manifest.json bytes == pinned 68-ID manifest (digest, size, parsed '
                                           'IDs and count)',
                                           'snapshot manifest entries == pinned approved contents (sha256, size, source mode); '
                                           'tree == pinned tree',
                                           'collected == the 68 trusted IDs; every node exactly one passed setup, call and '
                                           'teardown; no duplicate phase, unexpected node, deselection, collection error or '
                                           'rejection; outcomes/summary/section consistent',
                                           'fixed pytest argv incl. --assert=plain; cacheprovider absent; plugin autoload '
                                           'disabled; fixed ini',
                                           'import gate refused a non-stdlib name before opening; no third-party module loaded '
                                           'before',
                                           'Q08 live SESSION_USER/CURRENT_USER before/after SET LOCAL ROLE and wrong-identity '
                                           'zero mutations',
                                           'Q09 every non-test native extension of the lock: ExtensionFileLoader, view path, '
                                           'lock sha256/size, mapped once, bounded functional result, read-only view, unchanged '
                                           'privilege context',
                                           'Q10 psycopg 3.3.9, pq impl python, libpq 160015, exactly one /proc/self/maps libpq '
                                           'mapping equal to the pinned runner path/dev/inode, bytes sha256/size equal',
                                           'Q11 12 distributions from the view only with lock versions; Alembic generic template '
                                           'bytes; Mako render; pytest/pluggy versions and fixed settings',
                                           'Q13 real Alembic upgrade + injected failure after the in-transaction DDL -> '
                                           'MigrationFailed; fresh connection shows the exact base; upgrade/downgrade controls; '
                                           'the start state restored',
                                           'the child relays every probe key; relay == raw stdout; every probe check needs an '
                                           'explicit True'],
                          'producer': '0.5.5',
                          'trust_references': {'harness_inventory_file': 'tools/empire_harness/tests/inventory_contract.py',
                                               'kernel_reference_file': 'tools/empire_harness/kernel_trust_reference.py',
                                               'pinning': 'SHA-256 pinned in kernel_bootstrap.py / receipt_policy.py and '
                                                          'independently in independent_verifier.py; read at a fixed path, '
                                                          'O_NOFOLLOW, size-bounded, parsed literal by literal (never imported)',
                                               'runner_reference_file': 'tools/empire_harness/runner_trust_reference.py'},
                          'unit_tests_report_keys': ['context',
                                                     'counts',
                                                     'discovered',
                                                     'duplicates',
                                                     'executed',
                                                     'executed_equals_selected',
                                                     'import_failures',
                                                     'invalid_context',
                                                     'inventory_sha256',
                                                     'missing_from_discovery',
                                                     'not_in_inventory',
                                                     'ok',
                                                     'outcomes',
                                                     'runner',
                                                     'selected',
                                                     'selected_ids_sha256',
                                                     'tests_run'],
                          'unit_tests_rules': ["outcomes keys == trusted IDs with context sandbox|both, each exactly 'pass'",
                                               'selected == executed == tests_run == len(trusted IDs); counts derived, never '
                                               'asserted',
                                               'inventory_sha256 == digest of the trusted inventory; selected_ids_sha256 == '
                                               'digest of the sorted trusted IDs',
                                               'result == the strictly parsed final stdout line (duplicate keys rejected at '
                                               'every depth)',
                                               '0.5.4 receipts keep the historical R1 rule (count 391 + R1 digest); never '
                                               'fresh']},
 'r3_evidence_contract': {'kernel_test_edit': 'tests/kernel/test_f03_roles.py MEMBER_SQL: '
                                              "pg_catalog.starts_with(m.rolname::text, 'kernel_') OR "
                                              "pg_catalog.starts_with(r.rolname::text, 'kernel_') (was LIKE with a literal "
                                              'percent); MANIFEST.json unchanged',
                          'platform_data_rules': ['the import gate admits EXACTLY PLATFORM_DATA_MODULE (no prefix, no other '
                                                  'private module), only after the pinned reference verified',
                                                  'trust refused if any of _PYTHON_SYSCONFIGDATA_NAME, '
                                                  '_PYTHON_SYSCONFIGDATA_PATH, _PYTHON_PROJECT_BASE, _PYTHON_HOST_PLATFORM is '
                                                  'set, if the interpreter path/version or the computed name differ, or if the '
                                                  'source directory is not a trusted stdlib directory',
                                                  'PinnedPlatformDataLoader reads the pinned absolute source (no symlink '
                                                  'component, O_NOFOLLOW, regular, uid/gid/mode/size/SHA-256 equal) and compiles '
                                                  'THOSE bytes; no .pyc is consulted (spec.cached is None)',
                                                  'probe record keys: name, source, sha256, size, trusted, loaded, loader, '
                                                  'problems, load_problems, pyc_consulted; required: trusted, loaded, loader '
                                                  'PinnedPlatformDataLoader, empty problems, no _sysconfigdata* denial',
                                                  'check kf_platform_data_trusted is required for 0.5.6 kernel-foundation '
                                                  'receipts only'],
                          'producer': '0.5.6',
                          'test_fact_rules': ['shape: every phase record keyed by a valid node ID, phases subset of '
                                              'setup/call/teardown, outcome words in passed/failed/skipped/xfailed/xpassed; '
                                              'per-node outcomes == summary of the phase records; summary counts == outcomes; '
                                              'deselected a non-negative int; no duplicate phase report or unexpected node; '
                                              'pytest exit an int, 0 only if every outcome passed',
                                              'kf_no_skipped_or_deselected_tests: shape and deselected == 0 and no '
                                              'skipped/xfailed/xpassed phase (a failed phase is NOT a skip)',
                                              'kf_test_phases_complete: unchanged (exactly the 68 trusted IDs, each with '
                                              'setup/call/teardown all passed)',
                                              'kf_tests_all_passed: unchanged (collection, no-skip, completeness, exit 0, every '
                                              'outcome passed)',
                                              'a probe check labelled True that the evidence refutes is a contradiction in BOTH '
                                              'verifiers'],
                          'trust_references': {'harness_inventory_file': 'tools/empire_harness/tests/inventory_contract.py',
                                               'harness_inventory_r2_file': 'tools/empire_harness/tests/inventory_contract_r2.py '
                                                                            '(historical; 0.5.5 only; sha256 '
                                                                            '5e1d3ed2f54380769460aa681247a2db33a2668f96a3e01fe78e40d95cd60d5d)',
                                               'kernel_reference_file': 'tools/empire_harness/kernel_trust_reference.py',
                                               'kernel_reference_r2_file': 'tools/empire_harness/kernel_trust_reference_r2.py '
                                                                           '(historical; 0.5.5 only; sha256 '
                                                                           '555c2beb1c9613b569535e1db959c4a0ac9714b5b70c9e736a88c2466878c30d)',
                                               'platform_data_reference_file': 'tools/empire_harness/platform_data_reference.py',
                                               'runner_reference_file': 'tools/empire_harness/runner_trust_reference.py '
                                                                        '(unchanged)'}},
 'schema_version': 5,
 'schema_version_type': 'int (bool, float and str are invalid)',
 'signal_check_points': ['before processing the member',
                         'after pidfd acquisition',
                         'after identity verification',
                         'immediately before submission (single-read authorize, also the recorded t)'],
 'strict_deadline_fields': ['sweep.member_outcomes[].t (submitted, submit_failed)',
                            'sweep.last_signal_attempt_t',
                            'destroy.last_rmdir_attempt_t'],
 'strict_deadline_rule': 'recorded rounded DOWN to 1 ms when the action is initiated; must be strictly below seconds (no '
                         'tolerance)',
 'sweep_executed_keys': ['attempt',
                         'budget_remaining_at_end',
                         'budget_remaining_at_start',
                         'errors',
                         'executed',
                         'freeze_initiated',
                         'freeze_state',
                         'frozen',
                         'killed',
                         'last_signal_attempt_t',
                         'member_outcomes',
                         'members',
                         'ok',
                         'operator_intervention_required',
                         'protocol',
                         'remaining',
                         'skipped_unverified',
                         'thawed'],
 'sweep_skip_keys': ['executed', 'ok', 'reason'],
 'sweep_skip_reasons': {'destroy.kill': ['membership_unknown', 'set_incomplete', 'already_attempted'],
                        'resources.sweep': ['not_needed_verified_empty', 'membership_unknown', 'set_incomplete']},
 'termination_budget_s': 10.0,
 'termination_keys': ['budget', 'sweep_attempts', 'sweeps_during_run'],
 'time_tolerance_s': 0.002,
 'types': {'bool': 'literal bool',
           'budget_reason': 'one of budget_reasons',
           'freezer_state': 'one of freezer_states',
           'nonneg_int': 'int (never bool), >= 0',
           'number': 'int or float, never bool, finite',
           'str_or_null': 'str or null'},
 'v5_producer_versions': ['0.4.1', '0.4.2', '0.5.0', '0.5.1', '0.5.2', '0.5.3', '0.5.4', '0.5.5', '0.5.6'],
 'v5_producer_versions_policy': 'one identical v5 rule set for receipts from harness 0.4.1, 0.4.2 and 0.5.0; 0.4.2 adds '
                                'ownership binding and deadline-gated signal submission without a schema change; a 0.4.1 receipt '
                                'containing an executed sweep lacks member_outcomes and is invalid; 0.5.0 adds only the '
                                'kernel-foundation mode (Stage 01B-2A); 0.5.1 remediates its snapshot, interpreter and '
                                'descriptor trust boundaries (Stage 01B-2A-R1); 0.5.2 binds the dependency view to the fixed '
                                'candidate lock (Stage 01B-2A-R2); 0.5.3 builds it directly from the reviewed wheelhouse (Stage '
                                '01B-2A-R3); 0.5.4 adds the probe terminal-state contract (probe-terminal/1, Stage 01B-2B-R1) '
                                'with full terminal fields in every probe command record; 0.5.5 (Stage 01B-2B-R2) binds '
                                'in-sandbox test outcomes to the exact trusted per-context IDs, parses acceptance-critical JSON '
                                'strictly and pins the Kernel manifest/snapshot/runner references; 0.5.6 (Stage 01B-2B-R3) '
                                'admits exactly the pinned CPython platform-data module through a verifying loader, derives the '
                                'no-skip fact independently of pass/fail (a failed phase is not a skip) and pins the R3 Kernel '
                                'reference (single authorized test-SQL edit); kernel-foundation receipts are valid only from '
                                '0.5.5 (historical, R2 reference, never fresh) and 0.5.6, never as self-test or postgres-smoke'}
