"""Fixed harness test inventory and execution contexts (Stage 01B-2B-R1, F04). Pure data; reviewed.

Every discovered harness test ID is listed exactly once with its MANDATORY execution context:
  host     host-safe synthetic/static test, or one needing host-only resources (run on the host only)
  sandbox  needs the live sandbox (identity, seccomp filter); run inside the self-test sandbox only
  both     run in both contexts; must pass in both
``fixed_runner.py`` fails when discovery and this inventory differ, so a new, renamed or removed test
cannot be silently selected or deselected; any change to this file is a reviewed source change.
REASONS gives the justification of every entry that is not 'both'.

Stage 01B-2B-R2: the 469 R1 IDs keep their contexts unchanged; new R2 regression IDs are appended.
This file is a TRUSTED reference: both verifiers pin its SHA-256 (receipt_policy / independent_verifier).

Stage 01B-2B-R3: the 480 R2 IDs keep their contexts and reasons unchanged (the exact R2 file is kept
byte-identical as inventory_contract_r2.py for 0.5.5 receipts); new R3 regression IDs are appended.
"""

INVENTORY = {'empire_harness.tests.test_bounded_io.TestBoundedIO.test_deadline_kills_whole_session': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_hard_cap_kills_producer': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_invalid_caps': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_on_kill_hook_called_once': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_only_stdio_inherited': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_small_output_captured_exactly': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_stdin_delivered': 'both',
 'empire_harness.tests.test_bounded_io.TestBoundedIO.test_truncation_marked_without_kill': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_bad_mode': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_inherited_secret_is_rejected': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_only_allowlisted_keys': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_optional_keys_only_by_name': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_parent_env_is_never_read': 'both',
 'empire_harness.tests.test_environment_allowlist.TestEnvironment.test_removed_names_report_no_values': 'both',
 'empire_harness.tests.test_fixed_inventory.InSandboxEvidence.test_negatives': 'both',
 'empire_harness.tests.test_fixed_inventory.InSandboxEvidence.test_positive': 'both',
 'empire_harness.tests.test_fixed_inventory.InSandboxEvidence.test_result_must_be_the_runner_stdout': 'both',
 'empire_harness.tests.test_fixed_inventory.InSandboxEvidence.test_truthful_in_sandbox_failure_is_valid_fail_evidence': 'both',
 'empire_harness.tests.test_fixed_inventory.InventoryContract.test_contexts_and_reasons': 'both',
 'empire_harness.tests.test_fixed_inventory.InventoryContract.test_evaluate_fails_on_skip_failure_and_extra_or_missing': 'both',
 'empire_harness.tests.test_fixed_inventory.InventoryContract.test_inventory_equals_discovery': 'both',
 'empire_harness.tests.test_fixed_inventory.InventoryContract.test_no_selector_interface': 'both',
 'empire_harness.tests.test_fixed_inventory.InventoryContract.test_verifier_constants_bind_this_inventory': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a01_correct_wheelhouse_is_accepted': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a02_wrong_wheelhouse_digest': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a03_missing_wheel': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a04_additional_wheel': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a05_wrong_wheel_digest': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a06_wrong_platform_tag': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a07_incorrect_metadata': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a08_incorrect_record_digest': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a09_duplicate_record_rows': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a10_missing_record_entries': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.A_ArtifactIntegrity.test_a11_modified_payload_with_recomputed_record': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h01_exact_legitimate_header': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h02_missing_header': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h03_missing_header_record_row': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h04_duplicate_header_record_row': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h05_incorrect_header_digest_or_size': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h06_missing_exclusion_in_receipt': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h07_duplicate_exclusion_in_receipt': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h08_header_incorrectly_admitted_into_view': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.R1_ProtectionsUnchanged.test_r1_mount_policy_unchanged': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.R1_ProtectionsUnchanged.test_r1_trust_primitives_byte_identical': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.S_IdentitySql.test_s01_kernel_pg_whoami_uses_session_user_special_expression': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.S_IdentitySql.test_s02_guard_identity_sql_uses_current_user_special_expression': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.S_IdentitySql.test_s03_identity_tests_registered_in_the_kernel_manifest': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V13_AuthorizationClosed.test_v13_authorization_remains_closed': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v01_exact_payload_inventory': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v02_missing_payload': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v03_unexpected_payload': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v04_namespace_collision': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v05_startup_hook_injection': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v06_existing_destination_collision': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v07_destination_symlink_substitution': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v08_no_ambient_site_fallback': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v09_no_package_import_before_verification': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v10_fixed_lock_substitution': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v14_mount_check_reports_writable_view': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v00_positive_control_both_verifiers': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v10_fixed_lock_substitution_in_receipt': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v11_duplicate_json_keys_in_manifest': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v11_fully_rehashed_contradictory_receipt': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v12_missing_trusted_contract': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v12_producer_and_independent_contract_drift': 'host',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z01_absolute_member_path': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z02_traversal_member_path': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z03_duplicate_normalized_member_path': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z04_symlink_member': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z05_non_regular_member': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z06_encrypted_member': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z07_oversized_member': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z08_excessive_cumulative_decompression': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z09_archive_replacement_after_verification': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_ArchiveSafety.test_z10_symlinked_or_writable_input': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf01_unencrypted_control_accepted': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf02_encryption_flag_present_rejected_for_encryption': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf03_contradictory_local_and_central_flags_rejected': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf04_malformed_header_rejected': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf05_fixture_construction_failure_is_loud': 'both',
 'empire_harness.tests.test_kernel_dependency_trust.Z_FixtureEffectiveness.test_zf06_other_adversarial_fixtures_are_serialized': 'both',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_cleanup_failure_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_consistent_kernel_receipt_is_accepted_by_both': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_extra_file_in_snapshot_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_extra_test_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_fabricated_counts_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_failed_critical_kernel_test_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_mode_from_earlier_producer_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_relabelled_as_other_modes_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_with_fault_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_with_postgres_smoke_result_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_legacy_import_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_hash_in_snapshot_manifest_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_kernel_evidence_file_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_test_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_mode_constants_agree': 'both',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_non_kernel_change_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_other_mode_receipt_with_kernel_section_rejected': 'both',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_probe_deadline_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_raw_probe_and_bootstrap_disagree_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_relabelled_false_check_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_section_of_another_contract_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_sentinel_change_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_skipped_critical_test_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_snapshot_digest_seen_by_probe_differs_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_teardown_failure_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unapproved_dependency_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unknown_mode_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unknown_probe_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_untrusted_descriptor_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_seen_by_probe_differs_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_with_orchestra_collision_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_with_shadowing_package_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_import_from_untrusted_location_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_probe_without_dash_S_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_startup_violation_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_successful_trust_mutation_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_left_after_teardown_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_owned_by_postgres_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_sharing_the_pg_device_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_unapproved_dependency_version_rejected': 'host',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_unsealed_trust_mount_rejected': 'host',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_execution_gate_stays_closed': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_external_orchestra_namespace_collision_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_missing_required_distribution_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_modified_approved_file_in_the_view_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_record_hash_mismatch_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_unapproved_package_shadowing_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_unapproved_version_is_rejected': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.DependencyView.test_valid_view_contains_exactly_the_locked_payload': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.ImportGateOrder.test_locked_gate_denies_non_stdlib_even_if_on_sys_path': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.ImportGateOrder.test_module_locations_outside_trusted_roots_are_reported': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.ImportGateOrder.test_opened_gate_still_denies_unapproved_names': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.ImportGateOrder.test_probe_opens_the_gate_only_after_both_verifications': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupContract.test_clean_startup_has_no_violation': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupContract.test_each_startup_deviation_is_a_violation': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupHooks.test_control_without_dash_S_executes_the_fixture': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupHooks.test_every_kernel_mode_python_argv_uses_I_S_B': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupHooks.test_host_sitecustomize_shadows_fixture_without_resolver': 'both',
 'empire_harness.tests.test_kernel_interpreter_trust.StartupHooks.test_kernel_flags_keep_pth_and_sitecustomize_markers_absent': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_allowlist_is_unchanged_and_excludes_legacy': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_attacker_directory_cannot_redirect_reads_to_external_content': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_concurrent_directory_replacement_between_validation_and_open_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_concurrent_file_modification_during_read_is_detected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_destination_foreign_directory_injection_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_destination_symlink_injection_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_extra_or_missing_snapshot_file_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_manifest_modification_after_snapshot_creation_does_not_change_selection': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_non_directory_parent_and_non_regular_final_are_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_parent_directory_replacement_during_read_is_detected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_r2_synthetic_repo_rejected_by_the_real_reference': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_symlinked_final_file_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_symlinked_intermediate_directory_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_symlinked_repository_root_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_symlinked_top_level_directory_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_traversal_outside_the_repository_root_is_rejected': 'both',
 'empire_harness.tests.test_kernel_snapshot_traversal.SnapshotTraversal.test_valid_unchanged_allowlist_is_copied_and_verified': 'both',
 'empire_harness.tests.test_live_termination.TestLiveForcedTermination.test_forced_termination_single_budget_real_cgroup': 'host',
 'empire_harness.tests.test_live_termination.TestLiveForcedTermination.test_normal_exit_single_cleanup_budget': 'host',
 'empire_harness.tests.test_mountinfo.TestParser.test_escaped_space_tab_backslash': 'both',
 'empire_harness.tests.test_mountinfo.TestParser.test_fields': 'both',
 'empire_harness.tests.test_mountinfo.TestParser.test_malformed_rejected': 'both',
 'empire_harness.tests.test_mountinfo.TestParser.test_peers_reported': 'both',
 'empire_harness.tests.test_mountinfo.TestProtectedRoots.test_deepest_first': 'both',
 'empire_harness.tests.test_mountinfo.TestProtectedRoots.test_exact_matching_no_lookalike': 'both',
 'empire_harness.tests.test_mountinfo.TestProtectedRoots.test_missing_protected_path_reported': 'both',
 'empire_harness.tests.test_mountinfo.TestProtectedRoots.test_shadowed': 'both',
 'empire_harness.tests.test_mountinfo.TestProtectedRoots.test_unexpected_fuse_outside_roots_is_reported': 'both',
 'empire_harness.tests.test_network.TestEvaluate.test_fail_closed': 'both',
 'empire_harness.tests.test_network.TestEvaluate.test_good': 'both',
 'empire_harness.tests.test_network.TestIPv4.test_bad_header_rejected': 'both',
 'empire_harness.tests.test_network.TestIPv4.test_default_and_non_loopback_detected': 'both',
 'empire_harness.tests.test_network.TestIPv4.test_empty_file_means_no_routes': 'both',
 'empire_harness.tests.test_network.TestIPv4.test_header_only': 'both',
 'empire_harness.tests.test_network.TestIPv6.test_disabled_boot_param': 'both',
 'empire_harness.tests.test_network.TestIPv6.test_externally_routed': 'both',
 'empire_harness.tests.test_network.TestIPv6.test_ipv6_route_parser_rejects_garbage': 'both',
 'empire_harness.tests.test_network.TestIPv6.test_loopback_only': 'both',
 'empire_harness.tests.test_network.TestIPv6.test_unknown_cases': 'both',
 'empire_harness.tests.test_network.TestRawRouteRecording.test_malformed_raw_is_unknown_not_empty': 'both',
 'empire_harness.tests.test_network.TestRawRouteRecording.test_read_exact_preserves_text_and_line_endings': 'both',
 'empire_harness.tests.test_policy_contract.TestFdHygiene.test_close_all_above_stdio_in_child': 'both',
 'empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_arguments_are_harmless': 'both',
 'empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_every_policy_denial_is_probed': 'both',
 'empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_simulated_forbidden_call_under_live_filter': 'sandbox',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_clone_namespace_flags_covered': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_dry_build_and_pfc': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_missing_libseccomp_is_blocked': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_policy_hash_stable_and_sensitive': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_probe_numbers_match_libseccomp': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_required_and_added_syscalls_denied_in_both_profiles': 'both',
 'empire_harness.tests.test_policy_contract.TestPolicyContract.test_unsupported_rule_is_blocked': 'both',
 'empire_harness.tests.test_policy_contract.TestSandboxIdentityWhenInside.test_if_sandboxed_then_unprivileged_and_af_unix_denied': 'sandbox',
 'empire_harness.tests.test_policy_contract.TestVerifyUnprivileged.test_control_mode_only_relaxes_seccomp': 'both',
 'empire_harness.tests.test_policy_contract.TestVerifyUnprivileged.test_each_violation': 'both',
 'empire_harness.tests.test_policy_contract.TestVerifyUnprivileged.test_good': 'both',
 'empire_harness.tests.test_policy_contract.TestVerifyUnprivileged.test_refuses_drop_to_root': 'both',
 'empire_harness.tests.test_policy_contract.TestVerifyUnprivileged.test_usage_guards': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_close_failure_after_mutation_fails_and_does_not_claim_no_mutation': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_happy_path_mutates_only_after_verification': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_initial_identity_mismatch_sends_zero_mutations': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_missing_independent_evidence_sends_zero_mutations': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_post_provenance_nonce_mismatch_fails': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_unexpected_reconnect_detected': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_verify_bootstrap_pure': 'both',
 'empire_harness.tests.test_postgres_identity.TestBootstrapBoundary.test_wrong_backend_parent_sends_zero_mutations': 'both',
 'empire_harness.tests.test_postgres_identity.TestClientGate.test_each_mismatch_blocks_every_mutation': 'both',
 'empire_harness.tests.test_postgres_identity.TestClientGate.test_garbage_identity_row': 'both',
 'empire_harness.tests.test_postgres_identity.TestClientGate.test_match_allows_mutation_on_same_session': 'both',
 'empire_harness.tests.test_postgres_identity.TestClientGate.test_missing_values_and_name_or_nonce_alone_never_pass': 'both',
 'empire_harness.tests.test_postgres_identity.TestClientGate.test_wrong_backend_blocks_mutation': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_all_true_passes': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_extra_failing_check_fails': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_false_or_non_boolean_fails': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_missing_evidence_fails_for_every_group': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_mode_specific_requirements': 'both',
 'empire_harness.tests.test_preflight.TestEvaluate.test_no_evidence': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_missing_cgroup_controllers_block_resources': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_missing_libseccomp': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_missing_pivot_root': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_missing_postgres_binaries': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_missing_unshare_binary': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_run_base_on_platform_mount_refused': 'both',
 'empire_harness.tests.test_preflight.TestHostPreflightNegative.test_unexpected_fuse_in_parent_is_refused': 'both',
 'empire_harness.tests.test_preflight.TestNamespaceCollision.test_collision_detected_for_each_kind': 'both',
 'empire_harness.tests.test_preflight.TestNamespaceCollision.test_missing_ids_never_private': 'both',
 'empire_harness.tests.test_preflight.TestNamespaceCollision.test_private': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ContainmentExceptions.test_containment_summary_must_match_raw_probe': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ContainmentExceptions.test_exceptions_never_apply_outside_self_test': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ContainmentExceptions.test_invalid_deliberate_deadline_rejected': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ContainmentExceptions.test_invalid_deliberate_flood_rejected': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ContainmentExceptions.test_processes_left_after_deadline_rejected': 'both',
 'empire_harness.tests.test_probe_terminal_contract.FullyRehashed.test_fully_rehashed_contradictory_terminal_state': 'host',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_command_record_only_claims_kill': 'host',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_contradictory_raw_bootstrap_record': 'host',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_each_case_rejected_by_both_verifiers_in_every_mode': 'host',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_missing_fields_rejected': 'host',
 'empire_harness.tests.test_probe_terminal_contract.PositiveControls.test_consistent_receipts_accepted_and_fresh_in_every_mode': 'host',
 'empire_harness.tests.test_probe_terminal_contract.PositiveControls.test_deliberate_deadline_and_flood_probes_are_valid': 'both',
 'empire_harness.tests.test_probe_terminal_contract.PositiveControls.test_truthful_failure_is_valid_evidence_but_never_acceptance': 'host',
 'empire_harness.tests.test_probe_terminal_contract.ProducerAcceptance.test_bad_terminal_states_incomplete': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ProducerAcceptance.test_command_records_carry_raw_terminal_fields': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ProducerAcceptance.test_fault_runs_unchanged': 'both',
 'empire_harness.tests.test_probe_terminal_contract.ProducerAcceptance.test_good_probe_sets_complete': 'both',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_duplicate_probe_records_rejected_without_overwrite': 'host',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_extra_or_missing_command_record_keys_rejected': 'host',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_malformed_probe_records_rejected': 'host',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_missing_probe_record_rejected': 'host',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_unknown_probe_record_rejected': 'host',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_constants_agree_between_independent_and_producer_policy': 'both',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_kernel_mode_only_from_054': 'host',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_legacy_receipts_still_enforce_the_terminal_state_they_recorded': 'both',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_legacy_v5_receipts_keep_their_acceptance_but_are_not_fresh': 'both',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_new_fields_on_a_legacy_label_are_ambiguous': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_allowed_local_storage': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_bind_alias_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_live_run_base_is_local_disposable_storage': 'host',
 'empire_harness.tests.test_provenance.TestProvenance.test_loop_or_network_block_device_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_malformed_mountinfo_is_controlled': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_missing_or_unknown_provenance_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_mount_change_detected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_nested_mount_and_read_only_and_ownership': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_non_canonical_path_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_protected_root_alias_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_remote_and_shared_filesystems_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_symlink_in_ancestry_rejected': 'both',
 'empire_harness.tests.test_provenance.TestProvenance.test_unknown_filesystem_type_rejected': 'both',
 'empire_harness.tests.test_r2_evidence_binding.ExactHarnessIds.test_host_report_accounting': 'both',
 'empire_harness.tests.test_r2_evidence_binding.ExactHarnessIds.test_matrix': 'both',
 'empire_harness.tests.test_r2_evidence_binding.ExactHarnessIds.test_missing_or_altered_trust_artifact': 'both',
 'empire_harness.tests.test_r2_evidence_binding.ExactHarnessIds.test_producer_predicate_rejects_substitution': 'both',
 'empire_harness.tests.test_r2_evidence_binding.ExactHarnessIds.test_r1_receipts_keep_r1_rule': 'both',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_controls_module_is_stdlib_only_at_import': 'both',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_findings_predicate_directly': 'host',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_launcher_preflight_pins_kernel_inputs': 'host',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_matrix': 'host',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_probe_raw_evidence_missing': 'host',
 'empire_harness.tests.test_r3_audit.TestFinding01Termination.test_baseline_accepted': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding01Termination.test_contradictory_timeline': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding01Termination.test_impossible_elapsed_and_seconds': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding01Termination.test_invalid_sweep_attempt_types': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding02Destroy.test_controller_keys_and_values': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding02Destroy.test_destroy_budget_vs_shared_budget': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding02Destroy.test_incomplete_creation_operator_and_membership': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding02Destroy.test_truthful_failed_destroy_is_valid_failure_evidence': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding03NoDestructiveActionAfterDeadline.test_budget_expired_before_destroy_begins': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding03NoDestructiveActionAfterDeadline.test_budget_expires_between_two_controller_directories': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding03NoDestructiveActionAfterDeadline.test_multiple_failed_removal_attempts_stop_at_deadline': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding03NoDestructiveActionAfterDeadline.test_partial_cleanup_preserves_state_and_reports_it': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding03NoDestructiveActionAfterDeadline.test_thaw_still_happens_after_deadline': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding04MaskTypes.test_independent_mask_types': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding04MaskTypes.test_receipts_with_invalid_mask_types_rejected': 'both',
 'empire_harness.tests.test_r3_audit.TestFinding04MaskTypes.test_valid_values_only': 'both',
 'empire_harness.tests.test_r3_contract.TestCompositional.test_budget_and_cleanup': 'both',
 'empire_harness.tests.test_r3_contract.TestCompositional.test_receipt_and_raw': 'both',
 'empire_harness.tests.test_r3_contract.TestCompositional.test_sweep_and_membership': 'both',
 'empire_harness.tests.test_r3_contract.TestCompositional.test_timeline_and_destroy': 'both',
 'empire_harness.tests.test_r3_contract.TestCompositional.test_version_and_mandatory_fields': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_constants': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_destroy_records_of_every_history_follow_the_field_contract': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_event_vocabulary_and_payload_fields': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_independent_verifier_is_standalone': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_payload_type_validators_against_the_contract_types': 'both',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_test_contract_equals_the_documented_contract': 'host',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_versions': 'both',
 'empire_harness.tests.test_r3_contract.TestFailClosed.test_malformed_inputs_are_controlled_failures': 'both',
 'empire_harness.tests.test_r3_contract.TestFailClosed.test_wrong_types_everywhere_never_crash': 'both',
 'empire_harness.tests.test_r3_contract.TestLatestFindings.test_five_reproduced_findings_rejected': 'both',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_boundary_values': 'both',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_field_matrix': 'host',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_seeded_fuzz': 'host',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_timeline_matrix': 'host',
 'empire_harness.tests.test_r3_contract.TestPositiveControls.test_every_legitimate_history': 'both',
 'empire_harness.tests.test_r3_contract.TestPositiveControls.test_required_histories_are_present': 'both',
 'empire_harness.tests.test_r3_contract.TestRuntimeContract.test_blocked_path_reports_unavailable_cleanup_not_success': 'both',
 'empire_harness.tests.test_r3_contract.TestRuntimeContract.test_every_event_written_by_the_runtime_is_in_the_contract': 'both',
 'empire_harness.tests.test_r3_contract.TestRuntimeContract.test_record_uses_one_clock_read': 'both',
 'empire_harness.tests.test_r3_contract.TestRuntimeContract.test_t_floor_never_reaches_the_deadline_before_expiry': 'both',
 'empire_harness.tests.test_r3_contract.TestStateMachineAgainstOracle.test_both_state_machines_equal_the_contract_grammar': 'both',
 'empire_harness.tests.test_r3_contract.TestVersioning.test_historical_receipts_integrity_only_never_acceptance': 'both',
 'empire_harness.tests.test_r3_contract.TestVersioning.test_invalid_schema_version_types_and_future_version': 'both',
 'empire_harness.tests.test_r3_contract.TestVersioning.test_missing_v5_fields': 'both',
 'empire_harness.tests.test_r3_contract.TestVersioning.test_true_is_not_historical_v1': 'both',
 'empire_harness.tests.test_r3_contract.TestVersioning.test_version_only_promotion_of_v4_is_rejected': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestDeadlineEvidenceConsistency.test_contradictory_signal_timing_and_outcomes': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestDeadlineEvidenceConsistency.test_correct_failures_remain_valid': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestOwnershipBinding.test_O01_genuine_mapping_accepted_for_every_receipt_class': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestOwnershipBinding.test_O02_to_O09_rejected_for_every_receipt_class': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestOwnershipBinding.test_probe_and_raw_probe_rewritten_together_to_a_foreign_group': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestOwnershipHistories.test_O10_directory_records_outside_the_owned_set_rejected': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestOwnershipHistories.test_O10_legitimate_owned_histories': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D01_deadline_expired_before_pidfd_acquisition': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D02_deadline_expires_during_pidfd_acquisition': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D03_deadline_expires_during_identity_verification': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D04_deadline_expires_immediately_before_submission': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D05_verified_member_with_remaining_budget_submitted_exactly_once': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D06_foreign_or_reused_pid_never_submitted': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D08_pidfd_closed_on_every_return_and_failure_path': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D11_recorded_time_is_the_checked_submission_boundary': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSignalBoundary.test_D13_blocking_submission_reported_without_interruption_claims': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSweepDeadline.test_D07_deadline_between_two_members': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSweepDeadline.test_D09_mandatory_thaw_after_expiration': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSweepDeadline.test_D10_no_duplicate_sweep_after_deadline_denial': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSweepDeadline.test_D11_sweep_records_the_boundary_not_the_evaluation_start': 'both',
 'empire_harness.tests.test_r3_ownership_deadline.TestSweepDeadline.test_D12_denial_never_masquerades_as_submission_or_success': 'both',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_actual_skip_is_a_valid_fail_with_noskip_false': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_all_pass_positive_control': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_call_failure_without_skip_is_a_valid_fail': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_derivations_are_written_independently': 'both',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_deselection_is_a_valid_fail_with_noskip_false': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_duplicate_phase_report_is_malformed': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_false_pass_with_coherent_rehashing_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_inconsistent_summary_or_exit_code_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_missing_phase_record_is_a_contradiction_for_completeness_claim': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_nonzero_exit_with_all_reported_passed_is_a_valid_fail': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_outcomes_inconsistent_with_phases_are_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_probe_claiming_noskip_with_a_skip_is_a_contradiction': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_probe_claiming_noskip_with_deselection_is_a_contradiction': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_setup_failure_with_absent_call_is_a_valid_fail': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_teardown_failure_is_a_valid_fail': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_two_call_failures_like_the_genuine_run': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_unknown_phase_or_outcome_word_is_malformed': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_wrong_ids_are_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_xfail_and_xpass_are_valid_fails_with_noskip_false': 'host',
 'empire_harness.tests.test_r3_runtime_repair.HistoricalDispatch.test_reference_and_inventory_dispatch': 'both',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_member_sql_edit_is_exact': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_new_snapshot_relabelled_055_is_never_fresh': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_no_percent_literal_in_kernel_sql_paths': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_old_r2_snapshot_cannot_qualify_fresh_056': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_old_reference_identity_claim_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_preflight_rejects_old_or_unauthorized_kernel_bytes': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_reference_diff_is_exactly_the_authorized_edit': 'host',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_unauthorized_new_snapshot_rejected': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_bytecode_only_replacement_refused': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_cached_bytecode_never_consulted': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_cold_start_exact_module_admitted': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_environment_overrides_refused': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_incorrect_origin_refused': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_locked_gate_still_refuses_third_party_after_trust': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_other_names_and_prefixes_refused': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_probe_trusts_before_open_and_checks_consumed_module': 'both',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_red_control_without_trust_the_import_is_denied': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_reference_pinned_and_matches_runner': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_same_name_shadow_in_cwd_and_path_front_is_ignored': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_symlink_substitution_refused': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_trust_configured_once': 'both',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_unexpected_loader_or_record_rejected_by_both_verifiers': 'both',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_wrong_bytes_refused_at_load': 'host',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_wrong_owner_mode_or_size_refused': 'host',
 'empire_harness.tests.test_r3_semantics.TestIPv6Classification.test_contract_constants_drift': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Classification.test_fixture_classification_and_drift': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Classification.test_parsers_agree': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Tamper.test_disabled_tampering': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Tamper.test_invalid_fixture_states_rejected_as_pass': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Tamper.test_loopback_tampering': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Tamper.test_raw_route_only_in_receipt': 'both',
 'empire_harness.tests.test_r3_semantics.TestIPv6Tamper.test_valid_fixtures_accepted': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_baseline_valid': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_final_view_tampering_both_modes': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_inherited_fuse_outside_roots': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_masking_tampering': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_protected_path_visible_or_private_root_flags': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_raw_mountinfo_altered_with_receipt_hash_recomputed': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountTamper.test_recorded_mountpoints_disagree_with_raw': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_absent_root_rule': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_escapes_decoded_identically': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_final_policy_drift': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_malformed_rejected_by_both': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_prefix_lookalike_is_not_protected': 'both',
 'empire_harness.tests.test_r3_semantics.TestMountinfoParsers.test_valid_fixtures_pass_policy': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_contract_drift_exact_equality': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_duplicate_json_key_still_rejected': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_fault_each_of_eight_keys_removed': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_independent_verifier_imports_no_harness_code': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_main_each_of_eight_keys_removed': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_partial_qualification_valid_only_as_failure': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_pass_with_qualification_removed': 'both',
 'empire_harness.tests.test_r3_semantics.TestQualificationContract.test_values_and_wrong_mode': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_duplicate_sha256sums_line': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_escaping_and_duplicate_paths': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_missing_file_on_disk': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_missing_required_inventory_entry': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_symlink_inside_evidence': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_tampered_evidence_file': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_tampered_receipt_without_rehash': 'both',
 'empire_harness.tests.test_receipt.TestInventoryAndIntegrity.test_unexpected_extra_file': 'both',
 'empire_harness.tests.test_receipt.TestMalformedInput.test_controlled_results': 'both',
 'empire_harness.tests.test_receipt.TestMalformedInput.test_duplicate_keys_detected': 'both',
 'empire_harness.tests.test_receipt.TestMalformedInput.test_historical_v1_never_acceptance_eligible': 'both',
 'empire_harness.tests.test_receipt.TestMalformedInput.test_secret_scanning_and_redaction': 'both',
 'empire_harness.tests.test_receipt.TestMalformedInput.test_total_evidence_cap': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_contradictory_results': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_fault_run_cannot_pass_or_have_wrong_exit': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_malformed_nested_fields': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_missing_db_proof_in_pg_mode': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_rehashed_receipt_with_every_check_removed_but_pass': 'both',
 'empire_harness.tests.test_receipt.TestSemanticRejections.test_rehashed_receipt_with_required_check_omitted': 'both',
 'empire_harness.tests.test_receipt.TestValidReceipts.test_independent_verifier_accepts_valid': 'both',
 'empire_harness.tests.test_receipt.TestValidReceipts.test_valid_pg_pass_and_fault_runs': 'both',
 'empire_harness.tests.test_receipt.TestValidReceipts.test_valid_selftest_pass': 'both',
 'empire_harness.tests.test_receipt.TestVerifierTablesDoNotDrift.test_independent_inventory_equals_policy': 'both',
 'empire_harness.tests.test_receipt.TestVerifierTablesDoNotDrift.test_independent_rules_are_subset_of_policy': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_false': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_missing': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_ok_but_one_controller_missing': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_partial_attachment': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_raises': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_calibration_timeout': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_configure_malformed': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_configure_mismatch': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_fault_run_skips_calibration_only_after_envelope_verified': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_missing_controller': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_postgres_mode_never_provisions_on_failed_gate': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_qualified_envelope_reaches_launch': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_runner_not_authorized': 'both',
 'empire_harness.tests.test_resource_gate.TestGateOrdering.test_workload_attachment_failure_before_exec': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_all_good': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_ancestor_lower_limit': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_controller_mapping_mismatch': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_fault_skip_requires_verified_envelope': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_incomplete_creation': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_ownership_replaced_directory': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_swap_unverified': 'both',
 'empire_harness.tests.test_resource_gate.TestQualifyPure.test_write_outside_owned_set_refused': 'both',
 'empire_harness.tests.test_resources_ipc.TestResources.test_bad_tag_refused': 'both',
 'empire_harness.tests.test_resources_ipc.TestResources.test_controller_mounts': 'both',
 'empire_harness.tests.test_resources_ipc.TestResources.test_current_cgroup_parsing': 'both',
 'empire_harness.tests.test_resources_ipc.TestResources.test_missing_controller_blocks': 'both',
 'empire_harness.tests.test_resources_ipc.TestResources.test_pg_process_cgroup_parsing': 'both',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_fixture_positive_control_and_cleanup': 'host',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_incomplete_scan_reported': 'both',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_no_false_positive_on_fifo_and_files': 'both',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_socket_inode_detected': 'host',
 'empire_harness.tests.test_semantic_receipts.TestArchitectReproduction.test_combined': 'both',
 'empire_harness.tests.test_semantic_receipts.TestArchitectReproduction.test_one_tib_also_in_raw_resources_json': 'both',
 'empire_harness.tests.test_semantic_receipts.TestArchitectReproduction.test_one_tib_memory_limit': 'both',
 'empire_harness.tests.test_semantic_receipts.TestArchitectReproduction.test_uid_zero': 'both',
 'empire_harness.tests.test_semantic_receipts.TestArchitectReproduction.test_uid_zero_with_status_rewritten_too': 'both',
 'empire_harness.tests.test_semantic_receipts.TestBaseline.test_synthetic_runs_are_valid': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_capability_and_privilege_fields': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_child_mount_table_raw_mismatch': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_child_namespace_label_wrong': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_contradictory_resource_numbers': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_db_proof_false_or_mismatched': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_false_nested_proofs_with_positive_labels': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_fault_run_exit_or_skip_contradiction': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_historical_v2_receipt_never_eligible': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_invalid_evidence_vs_valid_failure': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_missing_nested_proofs': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_network_route_present': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_parent_mount_table_raw_mismatch': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_raw_probe_file_changed': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_raw_sandbox_output_says_root': 'both',
 'empire_harness.tests.test_semantic_receipts.TestSemanticNegatives.test_wrong_namespace_labels': 'both',
 'empire_harness.tests.test_termination.TestBoundedDeadlinesMocked.test_failed_on_kill_is_recorded': 'both',
 'empire_harness.tests.test_termination.TestBoundedDeadlinesMocked.test_permanently_open_pipe_returns_and_is_not_clean': 'both',
 'empire_harness.tests.test_termination.TestBoundedDeadlinesMocked.test_stdin_protocol_bounded': 'both',
 'empire_harness.tests.test_termination.TestBoundedDeadlinesMocked.test_unreapable_child_bounded_wait': 'both',
 'empire_harness.tests.test_termination.TestBoundedRealTiny.test_child_never_reads_stdin': 'both',
 'empire_harness.tests.test_termination.TestBoundedRealTiny.test_descendant_holding_pipe_does_not_postpone_return': 'both',
 'empire_harness.tests.test_termination.TestBoundedRealTiny.test_normal_child_is_clean': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_descendant_subgroups_are_included': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_freezer_never_frozen_signals_nothing': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_frozen_consistent_set_uses_verified_signal_only': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_inconsistent_membership_signals_nothing': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_partial_creation': 'both',
 'empire_harness.tests.test_termination.TestIdentitySafeCleanup.test_unreadable_membership_is_not_empty': 'both',
 'empire_harness.tests.test_termination.TestSignalVerified.test_exited_before_pidfd': 'both',
 'empire_harness.tests.test_termination.TestSignalVerified.test_owned_member_signalled_via_pidfd': 'both',
 'empire_harness.tests.test_termination.TestSignalVerified.test_partial_attachment_detected': 'both',
 'empire_harness.tests.test_termination.TestSignalVerified.test_reused_or_foreign_pid_not_signalled': 'both',
 'empire_harness.tests.test_termination.TestSignalVerified.test_unreadable_identity_not_signalled': 'both',
 'empire_harness.tests.test_termination_budget.TestLauncherExceptionPath.test_exception_after_failed_sweep_does_not_repeat_it': 'both',
 'empire_harness.tests.test_termination_budget.TestRealTinyPipes.test_child_and_descendant_hold_pipes_whole_path_in_one_budget': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_callback_consumes_most_budget_sweep_gets_only_remainder': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_callback_exceeds_deadline_no_new_window': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_failed_sweep_is_never_repeated_by_destroy': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_foreign_or_reused_pid_zero_signals': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_freezer_never_frozen_zero_signals': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_membership_differs_across_controllers_zero_signals': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_multiple_paths_share_one_rmdir_deadline': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_second_kill_all_call_sends_nothing': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_successful_termination_within_one_budget': 'both',
 'empire_harness.tests.test_termination_budget.TestSharedBudget.test_unreadable_membership_zero_signals': 'both'}

REASONS = {'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h06_missing_exclusion_in_receipt': 'reads the reviewed kernel lock JSON or '
                                                                                                             'repository files (docs, tests/kernel, '
                                                                                                             'orchestra/kernel) that the *.py-only sandbox '
                                                                                                             'snapshot does not contain (FileNotFoundError '
                                                                                                             'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h07_duplicate_exclusion_in_receipt': 'reads the reviewed kernel lock JSON or '
                                                                                                               'repository files (docs, tests/kernel, '
                                                                                                               'orchestra/kernel) that the *.py-only sandbox '
                                                                                                               'snapshot does not contain (FileNotFoundError '
                                                                                                               'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.H_GreenletHeader.test_h08_header_incorrectly_admitted_into_view': 'reads the reviewed kernel lock JSON or '
                                                                                                                      'repository files (docs, tests/kernel, '
                                                                                                                      'orchestra/kernel) that the *.py-only '
                                                                                                                      'sandbox snapshot does not contain '
                                                                                                                      '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.R1_ProtectionsUnchanged.test_r1_trust_primitives_byte_identical': 'reads the reviewed kernel lock JSON or '
                                                                                                                      'repository files (docs, tests/kernel, '
                                                                                                                      'orchestra/kernel) that the *.py-only '
                                                                                                                      'sandbox snapshot does not contain '
                                                                                                                      '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.S_IdentitySql.test_s02_guard_identity_sql_uses_current_user_special_expression': 'reads the reviewed '
                                                                                                                                     'kernel lock JSON or '
                                                                                                                                     'repository files (docs, '
                                                                                                                                     'tests/kernel, '
                                                                                                                                     'orchestra/kernel) that '
                                                                                                                                     'the *.py-only sandbox '
                                                                                                                                     'snapshot does not '
                                                                                                                                     'contain '
                                                                                                                                     '(FileNotFoundError '
                                                                                                                                     'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.S_IdentitySql.test_s03_identity_tests_registered_in_the_kernel_manifest': 'reads the reviewed kernel lock '
                                                                                                                              'JSON or repository files (docs, '
                                                                                                                              'tests/kernel, orchestra/kernel) '
                                                                                                                              'that the *.py-only sandbox '
                                                                                                                              'snapshot does not contain '
                                                                                                                              '(FileNotFoundError in-sandbox, '
                                                                                                                              'dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v01_exact_payload_inventory': 'reads the reviewed kernel lock JSON or repository '
                                                                                                        'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                        '*.py-only sandbox snapshot does not contain '
                                                                                                        '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v02_missing_payload': 'reads the reviewed kernel lock JSON or repository files '
                                                                                                '(docs, tests/kernel, orchestra/kernel) that the *.py-only '
                                                                                                'sandbox snapshot does not contain (FileNotFoundError '
                                                                                                'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v03_unexpected_payload': 'reads the reviewed kernel lock JSON or repository files '
                                                                                                   '(docs, tests/kernel, orchestra/kernel) that the *.py-only '
                                                                                                   'sandbox snapshot does not contain (FileNotFoundError '
                                                                                                   'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v08_no_ambient_site_fallback': 'reads the reviewed kernel lock JSON or repository '
                                                                                                         'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                         'the *.py-only sandbox snapshot does not contain '
                                                                                                         '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_DependencyView.test_v10_fixed_lock_substitution': 'reads the reviewed kernel lock JSON or repository '
                                                                                                        'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                        '*.py-only sandbox snapshot does not contain '
                                                                                                        '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v00_positive_control_both_verifiers': 'reads the reviewed kernel lock JSON or repository '
                                                                                                          'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                          'the *.py-only sandbox snapshot does not contain '
                                                                                                          '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v10_fixed_lock_substitution_in_receipt': 'reads the reviewed kernel lock JSON or '
                                                                                                             'repository files (docs, tests/kernel, '
                                                                                                             'orchestra/kernel) that the *.py-only sandbox '
                                                                                                             'snapshot does not contain (FileNotFoundError '
                                                                                                             'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v11_duplicate_json_keys_in_manifest': 'reads the reviewed kernel lock JSON or repository '
                                                                                                          'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                          'the *.py-only sandbox snapshot does not contain '
                                                                                                          '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v11_fully_rehashed_contradictory_receipt': 'reads the reviewed kernel lock JSON or '
                                                                                                               'repository files (docs, tests/kernel, '
                                                                                                               'orchestra/kernel) that the *.py-only sandbox '
                                                                                                               'snapshot does not contain (FileNotFoundError '
                                                                                                               'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v12_missing_trusted_contract': 'reads the reviewed kernel lock JSON or repository files '
                                                                                                   '(docs, tests/kernel, orchestra/kernel) that the *.py-only '
                                                                                                   'sandbox snapshot does not contain (FileNotFoundError '
                                                                                                   'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_dependency_trust.V_Receipts.test_v12_producer_and_independent_contract_drift': 'reads the reviewed kernel lock JSON or '
                                                                                                                  'repository files (docs, tests/kernel, '
                                                                                                                  'orchestra/kernel) that the *.py-only '
                                                                                                                  'sandbox snapshot does not contain '
                                                                                                                  '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_cleanup_failure_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                          'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                          'the *.py-only sandbox snapshot does not contain '
                                                                                                          '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_consistent_kernel_receipt_is_accepted_by_both': 'reads the reviewed kernel lock '
                                                                                                                               'JSON or repository files '
                                                                                                                               '(docs, tests/kernel, '
                                                                                                                               'orchestra/kernel) that the '
                                                                                                                               '*.py-only sandbox snapshot '
                                                                                                                               'does not contain '
                                                                                                                               '(FileNotFoundError in-sandbox, '
                                                                                                                               'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_extra_file_in_snapshot_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                 'repository files (docs, tests/kernel, '
                                                                                                                 'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                 'snapshot does not contain (FileNotFoundError '
                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_extra_test_rejected': 'reads the reviewed kernel lock JSON or repository files '
                                                                                                     '(docs, tests/kernel, orchestra/kernel) that the '
                                                                                                     '*.py-only sandbox snapshot does not contain '
                                                                                                     '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_fabricated_counts_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                            'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                            'the *.py-only sandbox snapshot does not contain '
                                                                                                            '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_failed_critical_kernel_test_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                      'repository files (docs, tests/kernel, '
                                                                                                                      'orchestra/kernel) that the *.py-only '
                                                                                                                      'sandbox snapshot does not contain '
                                                                                                                      '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_mode_from_earlier_producer_rejected': 'reads the reviewed kernel lock '
                                                                                                                            'JSON or repository files (docs, '
                                                                                                                            'tests/kernel, orchestra/kernel) '
                                                                                                                            'that the *.py-only sandbox '
                                                                                                                            'snapshot does not contain '
                                                                                                                            '(FileNotFoundError in-sandbox, '
                                                                                                                            'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_relabelled_as_other_modes_rejected': 'reads the reviewed kernel '
                                                                                                                                   'lock JSON or repository '
                                                                                                                                   'files (docs, tests/kernel, '
                                                                                                                                   'orchestra/kernel) that the '
                                                                                                                                   '*.py-only sandbox snapshot '
                                                                                                                                   'does not contain '
                                                                                                                                   '(FileNotFoundError '
                                                                                                                                   'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_with_fault_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                    'repository files (docs, tests/kernel, '
                                                                                                                    'orchestra/kernel) that the *.py-only '
                                                                                                                    'sandbox snapshot does not contain '
                                                                                                                    '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_kernel_receipt_with_postgres_smoke_result_rejected': 'reads the reviewed kernel '
                                                                                                                                    'lock JSON or repository '
                                                                                                                                    'files (docs, '
                                                                                                                                    'tests/kernel, '
                                                                                                                                    'orchestra/kernel) that '
                                                                                                                                    'the *.py-only sandbox '
                                                                                                                                    'snapshot does not contain '
                                                                                                                                    '(FileNotFoundError '
                                                                                                                                    'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_legacy_import_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                        'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                        '*.py-only sandbox snapshot does not contain '
                                                                                                        '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_hash_in_snapshot_manifest_rejected': 'reads the reviewed kernel lock '
                                                                                                                            'JSON or repository files (docs, '
                                                                                                                            'tests/kernel, orchestra/kernel) '
                                                                                                                            'that the *.py-only sandbox '
                                                                                                                            'snapshot does not contain '
                                                                                                                            '(FileNotFoundError in-sandbox, '
                                                                                                                            'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_kernel_evidence_file_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                       'repository files (docs, tests/kernel, '
                                                                                                                       'orchestra/kernel) that the *.py-only '
                                                                                                                       'sandbox snapshot does not contain '
                                                                                                                       '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_missing_test_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                       'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                       '*.py-only sandbox snapshot does not contain '
                                                                                                       '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_non_kernel_change_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                            'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                            'the *.py-only sandbox snapshot does not contain '
                                                                                                            '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_probe_deadline_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                         'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                         'the *.py-only sandbox snapshot does not contain '
                                                                                                         '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_raw_probe_and_bootstrap_disagree_rejected': 'reads the reviewed kernel lock '
                                                                                                                           'JSON or repository files (docs, '
                                                                                                                           'tests/kernel, orchestra/kernel) '
                                                                                                                           'that the *.py-only sandbox '
                                                                                                                           'snapshot does not contain '
                                                                                                                           '(FileNotFoundError in-sandbox, '
                                                                                                                           'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_relabelled_false_check_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                 'repository files (docs, tests/kernel, '
                                                                                                                 'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                 'snapshot does not contain (FileNotFoundError '
                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_section_of_another_contract_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                      'repository files (docs, tests/kernel, '
                                                                                                                      'orchestra/kernel) that the *.py-only '
                                                                                                                      'sandbox snapshot does not contain '
                                                                                                                      '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_sentinel_change_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                          'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                          'the *.py-only sandbox snapshot does not contain '
                                                                                                          '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_skipped_critical_test_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                'repository files (docs, tests/kernel, '
                                                                                                                'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                'snapshot does not contain (FileNotFoundError '
                                                                                                                'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_snapshot_digest_seen_by_probe_differs_rejected': 'reads the reviewed kernel '
                                                                                                                                'lock JSON or repository files '
                                                                                                                                '(docs, tests/kernel, '
                                                                                                                                'orchestra/kernel) that the '
                                                                                                                                '*.py-only sandbox snapshot '
                                                                                                                                'does not contain '
                                                                                                                                '(FileNotFoundError '
                                                                                                                                'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_teardown_failure_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                           'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                           'the *.py-only sandbox snapshot does not contain '
                                                                                                           '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unapproved_dependency_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                'repository files (docs, tests/kernel, '
                                                                                                                'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                'snapshot does not contain (FileNotFoundError '
                                                                                                                'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unknown_mode_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                       'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                       '*.py-only sandbox snapshot does not contain '
                                                                                                       '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_unknown_probe_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                        'files (docs, tests/kernel, orchestra/kernel) that the '
                                                                                                        '*.py-only sandbox snapshot does not contain '
                                                                                                        '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeContract.test_untrusted_descriptor_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                               'repository files (docs, tests/kernel, '
                                                                                                               'orchestra/kernel) that the *.py-only sandbox '
                                                                                                               'snapshot does not contain (FileNotFoundError '
                                                                                                               'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_seen_by_probe_differs_rejected': 'reads the reviewed kernel '
                                                                                                                                  'lock JSON or repository '
                                                                                                                                  'files (docs, tests/kernel, '
                                                                                                                                  'orchestra/kernel) that the '
                                                                                                                                  '*.py-only sandbox snapshot '
                                                                                                                                  'does not contain '
                                                                                                                                  '(FileNotFoundError '
                                                                                                                                  'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_with_orchestra_collision_rejected': 'reads the reviewed '
                                                                                                                                     'kernel lock JSON or '
                                                                                                                                     'repository files (docs, '
                                                                                                                                     'tests/kernel, '
                                                                                                                                     'orchestra/kernel) that '
                                                                                                                                     'the *.py-only sandbox '
                                                                                                                                     'snapshot does not '
                                                                                                                                     'contain '
                                                                                                                                     '(FileNotFoundError '
                                                                                                                                     'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_dependency_view_with_shadowing_package_rejected': 'reads the reviewed kernel '
                                                                                                                                   'lock JSON or repository '
                                                                                                                                   'files (docs, tests/kernel, '
                                                                                                                                   'orchestra/kernel) that the '
                                                                                                                                   '*.py-only sandbox snapshot '
                                                                                                                                   'does not contain '
                                                                                                                                   '(FileNotFoundError '
                                                                                                                                   'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_import_from_untrusted_location_rejected': 'reads the reviewed kernel lock '
                                                                                                                           'JSON or repository files (docs, '
                                                                                                                           'tests/kernel, orchestra/kernel) '
                                                                                                                           'that the *.py-only sandbox '
                                                                                                                           'snapshot does not contain '
                                                                                                                           '(FileNotFoundError in-sandbox, '
                                                                                                                           'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_probe_without_dash_S_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                 'repository files (docs, tests/kernel, '
                                                                                                                 'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                 'snapshot does not contain (FileNotFoundError '
                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_startup_violation_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                              'repository files (docs, tests/kernel, '
                                                                                                              'orchestra/kernel) that the *.py-only sandbox '
                                                                                                              'snapshot does not contain (FileNotFoundError '
                                                                                                              'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_successful_trust_mutation_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                      'repository files (docs, tests/kernel, '
                                                                                                                      'orchestra/kernel) that the *.py-only '
                                                                                                                      'sandbox snapshot does not contain '
                                                                                                                      '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_left_after_teardown_rejected': 'reads the reviewed kernel lock '
                                                                                                                            'JSON or repository files (docs, '
                                                                                                                            'tests/kernel, orchestra/kernel) '
                                                                                                                            'that the *.py-only sandbox '
                                                                                                                            'snapshot does not contain '
                                                                                                                            '(FileNotFoundError in-sandbox, '
                                                                                                                            'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_owned_by_postgres_rejected': 'reads the reviewed kernel lock JSON '
                                                                                                                          'or repository files (docs, '
                                                                                                                          'tests/kernel, orchestra/kernel) '
                                                                                                                          'that the *.py-only sandbox snapshot '
                                                                                                                          'does not contain (FileNotFoundError '
                                                                                                                          'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_trust_mount_sharing_the_pg_device_rejected': 'reads the reviewed kernel lock '
                                                                                                                              'JSON or repository files (docs, '
                                                                                                                              'tests/kernel, orchestra/kernel) '
                                                                                                                              'that the *.py-only sandbox '
                                                                                                                              'snapshot does not contain '
                                                                                                                              '(FileNotFoundError in-sandbox, '
                                                                                                                              'dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_unapproved_dependency_version_rejected': 'reads the reviewed kernel lock JSON '
                                                                                                                          'or repository files (docs, '
                                                                                                                          'tests/kernel, orchestra/kernel) '
                                                                                                                          'that the *.py-only sandbox snapshot '
                                                                                                                          'does not contain (FileNotFoundError '
                                                                                                                          'in-sandbox, dev3)',
 'empire_harness.tests.test_kernel_foundation_contract.KernelModeR1Contract.test_unsealed_trust_mount_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                                 'repository files (docs, tests/kernel, '
                                                                                                                 'orchestra/kernel) that the *.py-only sandbox '
                                                                                                                 'snapshot does not contain (FileNotFoundError '
                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_live_termination.TestLiveForcedTermination.test_forced_termination_single_budget_real_cgroup': 'needs the authorized runner (root, '
                                                                                                                           'runner signature, cgroup v1 '
                                                                                                                           'controllers); skips inside the '
                                                                                                                           'sandbox',
 'empire_harness.tests.test_live_termination.TestLiveForcedTermination.test_normal_exit_single_cleanup_budget': 'needs the authorized runner (root, runner '
                                                                                                                'signature, cgroup v1 controllers); skips '
                                                                                                                'inside the sandbox',
 'empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_simulated_forbidden_call_under_live_filter': 'needs the live sandbox seccomp filter; '
                                                                                                                       'skips on the host',
 'empire_harness.tests.test_policy_contract.TestSandboxIdentityWhenInside.test_if_sandboxed_then_unprivileged_and_af_unix_denied': 'needs the sandbox identity '
                                                                                                                                   '(unprivileged, AF_UNIX '
                                                                                                                                   'denied); skips on the host',
 'empire_harness.tests.test_probe_terminal_contract.FullyRehashed.test_fully_rehashed_contradictory_terminal_state': 'reads the reviewed kernel lock JSON or '
                                                                                                                     'repository files (docs, tests/kernel, '
                                                                                                                     'orchestra/kernel) that the *.py-only '
                                                                                                                     'sandbox snapshot does not contain '
                                                                                                                     '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_command_record_only_claims_kill': 'reads the reviewed kernel lock JSON or '
                                                                                                                  'repository files (docs, tests/kernel, '
                                                                                                                  'orchestra/kernel) that the *.py-only '
                                                                                                                  'sandbox snapshot does not contain '
                                                                                                                  '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_contradictory_raw_bootstrap_record': 'reads the reviewed kernel lock JSON or '
                                                                                                                     'repository files (docs, tests/kernel, '
                                                                                                                     'orchestra/kernel) that the *.py-only '
                                                                                                                     'sandbox snapshot does not contain '
                                                                                                                     '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_each_case_rejected_by_both_verifiers_in_every_mode': 'reads the reviewed '
                                                                                                                                     'kernel lock JSON or '
                                                                                                                                     'repository files (docs, '
                                                                                                                                     'tests/kernel, '
                                                                                                                                     'orchestra/kernel) that '
                                                                                                                                     'the *.py-only sandbox '
                                                                                                                                     'snapshot does not '
                                                                                                                                     'contain '
                                                                                                                                     '(FileNotFoundError '
                                                                                                                                     'in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.OrdinaryProbeNegatives.test_missing_fields_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                          'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                          'the *.py-only sandbox snapshot does not contain '
                                                                                                          '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.PositiveControls.test_consistent_receipts_accepted_and_fresh_in_every_mode': 'reads the reviewed kernel '
                                                                                                                                 'lock JSON or repository '
                                                                                                                                 'files (docs, tests/kernel, '
                                                                                                                                 'orchestra/kernel) that the '
                                                                                                                                 '*.py-only sandbox snapshot '
                                                                                                                                 'does not contain '
                                                                                                                                 '(FileNotFoundError '
                                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.PositiveControls.test_truthful_failure_is_valid_evidence_but_never_acceptance': 'reads the reviewed kernel '
                                                                                                                                    'lock JSON or repository '
                                                                                                                                    'files (docs, '
                                                                                                                                    'tests/kernel, '
                                                                                                                                    'orchestra/kernel) that '
                                                                                                                                    'the *.py-only sandbox '
                                                                                                                                    'snapshot does not contain '
                                                                                                                                    '(FileNotFoundError '
                                                                                                                                    'in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_duplicate_probe_records_rejected_without_overwrite': 'reads the reviewed kernel '
                                                                                                                                 'lock JSON or repository '
                                                                                                                                 'files (docs, tests/kernel, '
                                                                                                                                 'orchestra/kernel) that the '
                                                                                                                                 '*.py-only sandbox snapshot '
                                                                                                                                 'does not contain '
                                                                                                                                 '(FileNotFoundError '
                                                                                                                                 'in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_extra_or_missing_command_record_keys_rejected': 'reads the reviewed kernel lock '
                                                                                                                            'JSON or repository files (docs, '
                                                                                                                            'tests/kernel, orchestra/kernel) '
                                                                                                                            'that the *.py-only sandbox '
                                                                                                                            'snapshot does not contain '
                                                                                                                            '(FileNotFoundError in-sandbox, '
                                                                                                                            'dev3)',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_malformed_probe_records_rejected': 'reads the reviewed kernel lock JSON or '
                                                                                                               'repository files (docs, tests/kernel, '
                                                                                                               'orchestra/kernel) that the *.py-only sandbox '
                                                                                                               'snapshot does not contain (FileNotFoundError '
                                                                                                               'in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_missing_probe_record_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                            'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                            'the *.py-only sandbox snapshot does not contain '
                                                                                                            '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.RecordSetNegatives.test_unknown_probe_record_rejected': 'reads the reviewed kernel lock JSON or repository '
                                                                                                            'files (docs, tests/kernel, orchestra/kernel) that '
                                                                                                            'the *.py-only sandbox snapshot does not contain '
                                                                                                            '(FileNotFoundError in-sandbox, dev3)',
 'empire_harness.tests.test_probe_terminal_contract.VersionPolicy.test_kernel_mode_only_from_054': 'reads the reviewed kernel lock JSON or repository files '
                                                                                                   '(docs, tests/kernel, orchestra/kernel) that the *.py-only '
                                                                                                   'sandbox snapshot does not contain (FileNotFoundError '
                                                                                                   'in-sandbox, dev3)',
 'empire_harness.tests.test_provenance.TestProvenance.test_live_run_base_is_local_disposable_storage': 'inspects the live host run base, which the sandbox '
                                                                                                       'cannot see',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_findings_predicate_directly': 'builds synthetic Kernel receipts from the exact '
                                                                                                        'trusted manifest bytes (tests/kernel/MANIFEST.json) '
                                                                                                        'and the repository Kernel files, which the *.py-only '
                                                                                                        'sandbox snapshot does not contain (same reason as the '
                                                                                                        'R1 host-only Kernel tests)',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_launcher_preflight_pins_kernel_inputs': 'reads the repository Kernel inputs '
                                                                                                                  '(check_inputs on the frozen repository), '
                                                                                                                  'absent from the sandbox snapshot',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_matrix': 'builds synthetic Kernel receipts from the exact trusted manifest bytes '
                                                                                   '(tests/kernel/MANIFEST.json) and the repository Kernel files, which the '
                                                                                   '*.py-only sandbox snapshot does not contain (same reason as the R1 '
                                                                                   'host-only Kernel tests)',
 'empire_harness.tests.test_r2_evidence_binding.KernelEvidenceMatrix.test_probe_raw_evidence_missing': 'builds synthetic Kernel receipts from the exact '
                                                                                                       'trusted manifest bytes (tests/kernel/MANIFEST.json) '
                                                                                                       'and the repository Kernel files, which the *.py-only '
                                                                                                       'sandbox snapshot does not contain (same reason as the '
                                                                                                       'R1 host-only Kernel tests)',
 'empire_harness.tests.test_r3_contract.TestContractDrift.test_test_contract_equals_the_documented_contract': 'reads docs/specs; the sandbox snapshot holds '
                                                                                                              'only *.py files',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_field_matrix': 'host-safe synthetic receipt matrix (~100 s on the host); cannot finish inside '
                                                                               'the fixed 180 s probe deadline under the 1-CPU sandbox quota; no '
                                                                               'sandbox-specific assertion',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_seeded_fuzz': 'host-safe synthetic receipt fuzzing; same deadline budget as test_field_matrix; '
                                                                              'no sandbox-specific assertion',
 'empire_harness.tests.test_r3_contract.TestMutationMatrix.test_timeline_matrix': 'host-safe synthetic receipt matrix; same deadline budget as '
                                                                                  'test_field_matrix; no sandbox-specific assertion',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_actual_skip_is_a_valid_fail_with_noskip_false': 'builds synthetic Kernel receipts '
                                                                                                                          'from the exact trusted manifest '
                                                                                                                          'bytes (tests/kernel/MANIFEST.json) '
                                                                                                                          'and the repository Kernel files, '
                                                                                                                          'which the *.py-only sandbox '
                                                                                                                          'snapshot does not contain (same '
                                                                                                                          'reason as the R1/R2 host-only '
                                                                                                                          'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_all_pass_positive_control': 'builds synthetic Kernel receipts from the exact trusted '
                                                                                                      'manifest bytes (tests/kernel/MANIFEST.json) and the '
                                                                                                      'repository Kernel files, which the *.py-only sandbox '
                                                                                                      'snapshot does not contain (same reason as the R1/R2 '
                                                                                                      'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_call_failure_without_skip_is_a_valid_fail': 'builds synthetic Kernel receipts from '
                                                                                                                      'the exact trusted manifest bytes '
                                                                                                                      '(tests/kernel/MANIFEST.json) and the '
                                                                                                                      'repository Kernel files, which the '
                                                                                                                      '*.py-only sandbox snapshot does not '
                                                                                                                      'contain (same reason as the R1/R2 '
                                                                                                                      'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_deselection_is_a_valid_fail_with_noskip_false': 'builds synthetic Kernel receipts '
                                                                                                                          'from the exact trusted manifest '
                                                                                                                          'bytes (tests/kernel/MANIFEST.json) '
                                                                                                                          'and the repository Kernel files, '
                                                                                                                          'which the *.py-only sandbox '
                                                                                                                          'snapshot does not contain (same '
                                                                                                                          'reason as the R1/R2 host-only '
                                                                                                                          'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_duplicate_phase_report_is_malformed': 'builds synthetic Kernel receipts from the '
                                                                                                                'exact trusted manifest bytes '
                                                                                                                '(tests/kernel/MANIFEST.json) and the '
                                                                                                                'repository Kernel files, which the *.py-only '
                                                                                                                'sandbox snapshot does not contain (same '
                                                                                                                'reason as the R1/R2 host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_false_pass_with_coherent_rehashing_rejected': 'builds synthetic Kernel receipts from '
                                                                                                                        'the exact trusted manifest bytes '
                                                                                                                        '(tests/kernel/MANIFEST.json) and the '
                                                                                                                        'repository Kernel files, which the '
                                                                                                                        '*.py-only sandbox snapshot does not '
                                                                                                                        'contain (same reason as the R1/R2 '
                                                                                                                        'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_inconsistent_summary_or_exit_code_rejected': 'builds synthetic Kernel receipts from '
                                                                                                                       'the exact trusted manifest bytes '
                                                                                                                       '(tests/kernel/MANIFEST.json) and the '
                                                                                                                       'repository Kernel files, which the '
                                                                                                                       '*.py-only sandbox snapshot does not '
                                                                                                                       'contain (same reason as the R1/R2 '
                                                                                                                       'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_missing_phase_record_is_a_contradiction_for_completeness_claim': 'builds synthetic '
                                                                                                                                           'Kernel receipts '
                                                                                                                                           'from the exact '
                                                                                                                                           'trusted manifest '
                                                                                                                                           'bytes '
                                                                                                                                           '(tests/kernel/MANIFEST.json) '
                                                                                                                                           'and the repository '
                                                                                                                                           'Kernel files, '
                                                                                                                                           'which the '
                                                                                                                                           '*.py-only sandbox '
                                                                                                                                           'snapshot does not '
                                                                                                                                           'contain (same '
                                                                                                                                           'reason as the '
                                                                                                                                           'R1/R2 host-only '
                                                                                                                                           'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_nonzero_exit_with_all_reported_passed_is_a_valid_fail': 'builds synthetic Kernel '
                                                                                                                                  'receipts from the exact '
                                                                                                                                  'trusted manifest bytes '
                                                                                                                                  '(tests/kernel/MANIFEST.json) '
                                                                                                                                  'and the repository Kernel '
                                                                                                                                  'files, which the *.py-only '
                                                                                                                                  'sandbox snapshot does not '
                                                                                                                                  'contain (same reason as the '
                                                                                                                                  'R1/R2 host-only Kernel '
                                                                                                                                  'tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_outcomes_inconsistent_with_phases_are_rejected': 'builds synthetic Kernel receipts '
                                                                                                                           'from the exact trusted manifest '
                                                                                                                           'bytes (tests/kernel/MANIFEST.json) '
                                                                                                                           'and the repository Kernel files, '
                                                                                                                           'which the *.py-only sandbox '
                                                                                                                           'snapshot does not contain (same '
                                                                                                                           'reason as the R1/R2 host-only '
                                                                                                                           'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_probe_claiming_noskip_with_a_skip_is_a_contradiction': 'builds synthetic Kernel '
                                                                                                                                 'receipts from the exact '
                                                                                                                                 'trusted manifest bytes '
                                                                                                                                 '(tests/kernel/MANIFEST.json) '
                                                                                                                                 'and the repository Kernel '
                                                                                                                                 'files, which the *.py-only '
                                                                                                                                 'sandbox snapshot does not '
                                                                                                                                 'contain (same reason as the '
                                                                                                                                 'R1/R2 host-only Kernel '
                                                                                                                                 'tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_probe_claiming_noskip_with_deselection_is_a_contradiction': 'builds synthetic Kernel '
                                                                                                                                      'receipts from the exact '
                                                                                                                                      'trusted manifest bytes '
                                                                                                                                      '(tests/kernel/MANIFEST.json) '
                                                                                                                                      'and the repository '
                                                                                                                                      'Kernel files, which the '
                                                                                                                                      '*.py-only sandbox '
                                                                                                                                      'snapshot does not '
                                                                                                                                      'contain (same reason as '
                                                                                                                                      'the R1/R2 host-only '
                                                                                                                                      'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_setup_failure_with_absent_call_is_a_valid_fail': 'builds synthetic Kernel receipts '
                                                                                                                           'from the exact trusted manifest '
                                                                                                                           'bytes (tests/kernel/MANIFEST.json) '
                                                                                                                           'and the repository Kernel files, '
                                                                                                                           'which the *.py-only sandbox '
                                                                                                                           'snapshot does not contain (same '
                                                                                                                           'reason as the R1/R2 host-only '
                                                                                                                           'Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_teardown_failure_is_a_valid_fail': 'builds synthetic Kernel receipts from the exact '
                                                                                                             'trusted manifest bytes '
                                                                                                             '(tests/kernel/MANIFEST.json) and the repository '
                                                                                                             'Kernel files, which the *.py-only sandbox '
                                                                                                             'snapshot does not contain (same reason as the '
                                                                                                             'R1/R2 host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_two_call_failures_like_the_genuine_run': 'builds synthetic Kernel receipts from the '
                                                                                                                   'exact trusted manifest bytes '
                                                                                                                   '(tests/kernel/MANIFEST.json) and the '
                                                                                                                   'repository Kernel files, which the '
                                                                                                                   '*.py-only sandbox snapshot does not '
                                                                                                                   'contain (same reason as the R1/R2 '
                                                                                                                   'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_unknown_phase_or_outcome_word_is_malformed': 'builds synthetic Kernel receipts from '
                                                                                                                       'the exact trusted manifest bytes '
                                                                                                                       '(tests/kernel/MANIFEST.json) and the '
                                                                                                                       'repository Kernel files, which the '
                                                                                                                       '*.py-only sandbox snapshot does not '
                                                                                                                       'contain (same reason as the R1/R2 '
                                                                                                                       'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_wrong_ids_are_rejected': 'builds synthetic Kernel receipts from the exact trusted '
                                                                                                   'manifest bytes (tests/kernel/MANIFEST.json) and the '
                                                                                                   'repository Kernel files, which the *.py-only sandbox '
                                                                                                   'snapshot does not contain (same reason as the R1/R2 '
                                                                                                   'host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.FailedReceiptSemantics.test_xfail_and_xpass_are_valid_fails_with_noskip_false': 'builds synthetic Kernel '
                                                                                                                              'receipts from the exact trusted '
                                                                                                                              'manifest bytes '
                                                                                                                              '(tests/kernel/MANIFEST.json) '
                                                                                                                              'and the repository Kernel '
                                                                                                                              'files, which the *.py-only '
                                                                                                                              'sandbox snapshot does not '
                                                                                                                              'contain (same reason as the '
                                                                                                                              'R1/R2 host-only Kernel tests)',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_member_sql_edit_is_exact': 'reads the repository Kernel test sources, MANIFEST.json and '
                                                                                                'allowlisted Kernel inputs (or builds synthetic Kernel '
                                                                                                'receipts from them), absent from the *.py-only sandbox '
                                                                                                'snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_new_snapshot_relabelled_055_is_never_fresh': 'reads the repository Kernel test sources, '
                                                                                                                  'MANIFEST.json and allowlisted Kernel inputs '
                                                                                                                  '(or builds synthetic Kernel receipts from '
                                                                                                                  'them), absent from the *.py-only sandbox '
                                                                                                                  'snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_no_percent_literal_in_kernel_sql_paths': 'reads the repository Kernel test sources, '
                                                                                                              'MANIFEST.json and allowlisted Kernel inputs (or '
                                                                                                              'builds synthetic Kernel receipts from them), '
                                                                                                              'absent from the *.py-only sandbox snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_old_r2_snapshot_cannot_qualify_fresh_056': 'reads the repository Kernel test sources, '
                                                                                                                'MANIFEST.json and allowlisted Kernel inputs '
                                                                                                                '(or builds synthetic Kernel receipts from '
                                                                                                                'them), absent from the *.py-only sandbox '
                                                                                                                'snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_old_reference_identity_claim_rejected': 'reads the repository Kernel test sources, '
                                                                                                             'MANIFEST.json and allowlisted Kernel inputs (or '
                                                                                                             'builds synthetic Kernel receipts from them), '
                                                                                                             'absent from the *.py-only sandbox snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_preflight_rejects_old_or_unauthorized_kernel_bytes': 'reads the repository Kernel test '
                                                                                                                          'sources, MANIFEST.json and '
                                                                                                                          'allowlisted Kernel inputs (or '
                                                                                                                          'builds synthetic Kernel receipts '
                                                                                                                          'from them), absent from the '
                                                                                                                          '*.py-only sandbox snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_reference_diff_is_exactly_the_authorized_edit': 'reads the repository Kernel test '
                                                                                                                     'sources, MANIFEST.json and allowlisted '
                                                                                                                     'Kernel inputs (or builds synthetic '
                                                                                                                     'Kernel receipts from them), absent from '
                                                                                                                     'the *.py-only sandbox snapshot',
 'empire_harness.tests.test_r3_runtime_repair.KernelReferenceR3.test_unauthorized_new_snapshot_rejected': 'reads the repository Kernel test sources, '
                                                                                                          'MANIFEST.json and allowlisted Kernel inputs (or '
                                                                                                          'builds synthetic Kernel receipts from them), absent '
                                                                                                          'from the *.py-only sandbox snapshot',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_bytecode_only_replacement_refused': 'spawns fresh reviewed interpreters '
                                                                                                        '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                        'root-owned copies, symlinks and forged bytecode of '
                                                                                                        "the runner's pinned stdlib platform-data source; the "
                                                                                                        'unprivileged sandbox can neither chown nor rely on '
                                                                                                        'the runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_cached_bytecode_never_consulted': 'spawns fresh reviewed interpreters '
                                                                                                      '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                      'root-owned copies, symlinks and forged bytecode of the '
                                                                                                      "runner's pinned stdlib platform-data source; the "
                                                                                                      'unprivileged sandbox can neither chown nor rely on the '
                                                                                                      'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_cold_start_exact_module_admitted': 'spawns fresh reviewed interpreters '
                                                                                                       '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                       'root-owned copies, symlinks and forged bytecode of the '
                                                                                                       "runner's pinned stdlib platform-data source; the "
                                                                                                       'unprivileged sandbox can neither chown nor rely on the '
                                                                                                       'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_environment_overrides_refused': 'spawns fresh reviewed interpreters '
                                                                                                    '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                    'root-owned copies, symlinks and forged bytecode of the '
                                                                                                    "runner's pinned stdlib platform-data source; the "
                                                                                                    'unprivileged sandbox can neither chown nor rely on the '
                                                                                                    'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_incorrect_origin_refused': 'spawns fresh reviewed interpreters (/usr/local/bin/python3.13 '
                                                                                               '-I -S -B) and creates root-owned copies, symlinks and forged '
                                                                                               "bytecode of the runner's pinned stdlib platform-data source; "
                                                                                               'the unprivileged sandbox can neither chown nor rely on the '
                                                                                               'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_locked_gate_still_refuses_third_party_after_trust': 'spawns fresh reviewed interpreters '
                                                                                                                        '(/usr/local/bin/python3.13 -I -S -B) '
                                                                                                                        'and creates root-owned copies, '
                                                                                                                        'symlinks and forged bytecode of the '
                                                                                                                        "runner's pinned stdlib platform-data "
                                                                                                                        'source; the unprivileged sandbox can '
                                                                                                                        'neither chown nor rely on the runner '
                                                                                                                        'stdlib path for these cold-start '
                                                                                                                        'controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_other_names_and_prefixes_refused': 'spawns fresh reviewed interpreters '
                                                                                                       '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                       'root-owned copies, symlinks and forged bytecode of the '
                                                                                                       "runner's pinned stdlib platform-data source; the "
                                                                                                       'unprivileged sandbox can neither chown nor rely on the '
                                                                                                       'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_red_control_without_trust_the_import_is_denied': 'spawns fresh reviewed interpreters '
                                                                                                                     '(/usr/local/bin/python3.13 -I -S -B) and '
                                                                                                                     'creates root-owned copies, symlinks and '
                                                                                                                     "forged bytecode of the runner's pinned "
                                                                                                                     'stdlib platform-data source; the '
                                                                                                                     'unprivileged sandbox can neither chown '
                                                                                                                     'nor rely on the runner stdlib path for '
                                                                                                                     'these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_reference_pinned_and_matches_runner': 'spawns fresh reviewed interpreters '
                                                                                                          '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                          'root-owned copies, symlinks and forged bytecode of '
                                                                                                          "the runner's pinned stdlib platform-data source; "
                                                                                                          'the unprivileged sandbox can neither chown nor rely '
                                                                                                          'on the runner stdlib path for these cold-start '
                                                                                                          'controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_same_name_shadow_in_cwd_and_path_front_is_ignored': 'spawns fresh reviewed interpreters '
                                                                                                                        '(/usr/local/bin/python3.13 -I -S -B) '
                                                                                                                        'and creates root-owned copies, '
                                                                                                                        'symlinks and forged bytecode of the '
                                                                                                                        "runner's pinned stdlib platform-data "
                                                                                                                        'source; the unprivileged sandbox can '
                                                                                                                        'neither chown nor rely on the runner '
                                                                                                                        'stdlib path for these cold-start '
                                                                                                                        'controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_symlink_substitution_refused': 'spawns fresh reviewed interpreters '
                                                                                                   '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                   'root-owned copies, symlinks and forged bytecode of the '
                                                                                                   "runner's pinned stdlib platform-data source; the "
                                                                                                   'unprivileged sandbox can neither chown nor rely on the '
                                                                                                   'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_wrong_bytes_refused_at_load': 'spawns fresh reviewed interpreters '
                                                                                                  '(/usr/local/bin/python3.13 -I -S -B) and creates root-owned '
                                                                                                  "copies, symlinks and forged bytecode of the runner's pinned "
                                                                                                  'stdlib platform-data source; the unprivileged sandbox can '
                                                                                                  'neither chown nor rely on the runner stdlib path for these '
                                                                                                  'cold-start controls',
 'empire_harness.tests.test_r3_runtime_repair.PlatformDataGate.test_wrong_owner_mode_or_size_refused': 'spawns fresh reviewed interpreters '
                                                                                                       '(/usr/local/bin/python3.13 -I -S -B) and creates '
                                                                                                       'root-owned copies, symlinks and forged bytecode of the '
                                                                                                       "runner's pinned stdlib platform-data source; the "
                                                                                                       'unprivileged sandbox can neither chown nor rely on the '
                                                                                                       'runner stdlib path for these cold-start controls',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_fixture_positive_control_and_cleanup': 'creates AF_UNIX sockets, which the sandbox probe seccomp '
                                                                                                     'profile denies',
 'empire_harness.tests.test_resources_ipc.TestSocketScan.test_socket_inode_detected': 'creates AF_UNIX sockets, which the sandbox probe seccomp profile denies'}
