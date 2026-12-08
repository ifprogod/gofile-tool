# Path map of the 0.3.4 layout restructure

Every path that moved in `0.3.4` (2026-12-07) and where it lives now. The repository
layout is internal: there is no shim at an old path, so a stale reference fails loudly
instead of silently testing something else. `tests/contract/layout/` enforces the result.

## 1. Test modules (`git mv`, 129 moves, 41 renames)

| Old path | New path |
|---|---|
| `tests/security/test_v040_chaos.py` | `tests/security/test_storage_chaos.py` |
| `tests/test_ci_actions.py` | `tests/contract/tooling/test_ci_actions.py` |
| `tests/test_docs_contract.py` | `tests/contract/docs/test_docs_contract.py` |
| `tests/test_security_waivers.py` | `tests/contract/security/test_security_waivers.py` |
| `tests/test_type_gate.py` | `tests/contract/tooling/test_type_gate.py` |
| `tests/unit/test_account_contract.py` | `tests/unit/client/test_account_contract.py` |
| `tests/unit/test_api_status_redaction.py` | `tests/unit/api/test_api_status_redaction.py` |
| `tests/unit/test_auth.py` | `tests/unit/authentication/test_auth.py` |
| `tests/unit/test_auth_workflows.py` | `tests/unit/cli/engine/test_auth_workflows.py` |
| `tests/unit/test_browser_hash_redaction.py` | `tests/unit/authentication/test_browser_hash_redaction.py` |
| `tests/unit/test_browser_worker_fake.py` | `tests/unit/authentication/test_browser_worker_fake.py` |
| `tests/unit/test_cli.py` | `tests/unit/cli/test_cli.py` |
| `tests/unit/test_cli_failure_paths.py` | `tests/unit/cli/test_cli_failure_paths.py` |
| `tests/unit/test_cli_presentation.py` | `tests/unit/cli/presentation/test_cli_presentation.py` |
| `tests/unit/test_cli_profiles.py` | `tests/unit/cli/test_cli_profiles.py` |
| `tests/unit/test_command_help.py` | `tests/unit/cli/test_command_help.py` |
| `tests/unit/test_container_security_updates.py` | `tests/contract/security/test_container_security_updates.py` |
| `tests/unit/test_content_boundaries.py` | `tests/unit/client/test_content_boundaries.py` |
| `tests/unit/test_content_child_ids.py` | `tests/unit/client/test_content_child_ids.py` |
| `tests/unit/test_content_pagination_conflicts.py` | `tests/unit/client/test_content_pagination_conflicts.py` |
| `tests/unit/test_content_pagination_terminal.py` | `tests/unit/client/test_content_pagination_terminal.py` |
| `tests/unit/test_content_pagination_totals.py` | `tests/unit/client/test_content_pagination_totals.py` |
| `tests/unit/test_content_pagination_types.py` | `tests/unit/client/test_content_pagination_types.py` |
| `tests/unit/test_contents.py` | `tests/unit/client/test_contents.py` |
| `tests/unit/test_developer_workflow.py` | `tests/contract/tooling/test_developer_workflow.py` |
| `tests/unit/test_dispatch_policy_seams.py` | `tests/unit/cli/test_dispatch_policy_seams.py` |
| `tests/unit/test_docker_context.py` | `tests/contract/security/test_docker_context.py` |
| `tests/unit/test_docs_guard.py` | `tests/contract/docs/test_docs_guard.py` |
| `tests/unit/test_download_close_failures.py` | `tests/unit/transfers/download/test_download_close_failures.py` |
| `tests/unit/test_download_directory_collisions.py` | `tests/unit/transfers/download/test_download_directory_collisions.py` |
| `tests/unit/test_download_md5_type.py` | `tests/unit/transfers/download/test_download_md5_type.py` |
| `tests/unit/test_download_partial_disappears.py` | `tests/unit/transfers/download/test_download_partial_disappears.py` |
| `tests/unit/test_download_policy_seams.py` | `tests/unit/transfers/download/test_download_policy_seams.py` |
| `tests/unit/test_download_range_length.py` | `tests/unit/transfers/download/test_download_range_length.py` |
| `tests/unit/test_download_structure.py` | `tests/unit/transfers/download/test_download_structure.py` |
| `tests/unit/test_download_unidentified_resume.py` | `tests/unit/transfers/download/test_download_unidentified_resume.py` |
| `tests/unit/test_dry_run_scope.py` | `tests/unit/cli/test_dry_run_scope.py` |
| `tests/unit/test_engine_structure.py` | `tests/unit/cli/engine/test_engine_structure.py` |
| `tests/unit/test_examples.py` | `tests/contract/docs/test_examples.py` |
| `tests/unit/test_expiry_confirmation.py` | `tests/unit/cli/engine/test_expiry_confirmation.py` |
| `tests/unit/test_failure_matrix.py` | `tests/unit/api/test_transport_error_classification.py` |
| `tests/unit/test_generated_report_hygiene.py` | `tests/contract/tooling/test_generated_report_hygiene.py` |
| `tests/unit/test_listing_options.py` | `tests/unit/cli/engine/test_listing_options.py` |
| `tests/unit/test_local_profile.py` | `tests/contract/tooling/test_local_profile.py` |
| `tests/unit/test_maintenance_tools.py` | `tests/contract/tooling/test_maintenance_tools.py` |
| `tests/unit/test_management.py` | `tests/unit/api/test_management.py` |
| `tests/unit/test_management_password.py` | `tests/unit/client/test_management_password.py` |
| `tests/unit/test_network_probe.py` | `tests/unit/api/test_network_probe.py` |
| `tests/unit/test_output.py` | `tests/unit/cli/presentation/test_output.py` |
| `tests/unit/test_pagination_policy_seams.py` | `tests/unit/client/test_pagination_policy_seams.py` |
| `tests/unit/test_paths.py` | `tests/unit/filesystem/test_paths.py` |
| `tests/unit/test_proxy_environment_isolation.py` | `tests/contract/tooling/test_proxy_environment_isolation.py` |
| `tests/unit/test_public_preflight.py` | `tests/unit/client/test_public_preflight.py` |
| `tests/unit/test_py39_compatibility.py` | `tests/contract/tooling/test_py39_compatibility.py` |
| `tests/unit/test_pypi_badge_links.py` | `tests/contract/docs/test_pypi_badge_links.py` |
| `tests/unit/test_quality_locks.py` | `tests/contract/tooling/test_quality_locks.py` |
| `tests/unit/test_refresh_metadata_types.py` | `tests/unit/transfers/test_refresh_metadata_types.py` |
| `tests/unit/test_regressions.py` | `tests/unit/cli/test_cli_error_reporting.py` |
| `tests/unit/test_release_artifacts.py` | `tests/contract/release/test_release_artifacts.py` |
| `tests/unit/test_release_provenance.py` | `tests/contract/release/test_release_provenance.py` |
| `tests/unit/test_release_sbom.py` | `tests/contract/release/test_release_sbom.py` |
| `tests/unit/test_release_version.py` | `tests/contract/release/test_release_version.py` |
| `tests/unit/test_reproducible_sdist.py` | `tests/contract/release/test_reproducible_sdist.py` |
| `tests/unit/test_retry_jitter_source.py` | `tests/unit/api/test_transport_retry_jitter.py` |
| `tests/unit/test_root_file_metadata.py` | `tests/unit/client/test_root_file_metadata.py` |
| `tests/unit/test_schema.py` | `tests/unit/cli/engine/test_schema.py` |
| `tests/unit/test_search_time_filters.py` | `tests/unit/cli/engine/test_search_time_filters.py` |
| `tests/unit/test_store_close_failures.py` | `tests/unit/filesystem/store/test_store_close_failures.py` |
| `tests/unit/test_store_fd_failures.py` | `tests/unit/filesystem/store/test_store_fd_failures.py` |
| `tests/unit/test_store_invalid_mode.py` | `tests/unit/filesystem/store/test_store_invalid_mode.py` |
| `tests/unit/test_store_primary_errors.py` | `tests/unit/filesystem/store/test_store_primary_errors.py` |
| `tests/unit/test_store_walk_close_failures.py` | `tests/unit/filesystem/store/test_store_walk_close_failures.py` |
| `tests/unit/test_subprocess_security_contract.py` | `tests/unit/cli/supervisor/test_subprocess_security_contract.py` |
| `tests/unit/test_supervisor_unit.py` | `tests/unit/cli/supervisor/test_supervisor_unit.py` |
| `tests/unit/test_supply_chain_pins.py` | `tests/contract/release/test_supply_chain_pins.py` |
| `tests/unit/test_temp_downloads.py` | `tests/unit/jobs/test_temp_downloads.py` |
| `tests/unit/test_terminal_customization.py` | `tests/unit/cli/presentation/test_terminal_customization.py` |
| `tests/unit/test_termination_guard.py` | `tests/unit/cli/supervisor/test_termination_guard.py` |
| `tests/unit/test_token_close_failure.py` | `tests/unit/cli/engine/test_token_close_failure.py` |
| `tests/unit/test_transfer_faults.py` | `tests/unit/transfers/test_transfer_faults.py` |
| `tests/unit/test_transfer_safety.py` | `tests/unit/transfers/test_transfer_safety.py` |
| `tests/unit/test_transfers.py` | `tests/unit/transfers/download/test_download_resume.py` |
| `tests/unit/test_transport.py` | `tests/unit/api/test_transport.py` |
| `tests/unit/test_type_docs_scope.py` | `tests/contract/docs/test_type_docs_scope.py` |
| `tests/unit/test_upload_checksum_types.py` | `tests/unit/transfers/upload/test_upload_checksum_types.py` |
| `tests/unit/test_upload_jobs.py` | `tests/unit/jobs/test_upload_jobs.py` |
| `tests/unit/test_upload_optional_link_types.py` | `tests/unit/transfers/upload/test_upload_optional_link_types.py` |
| `tests/unit/test_upload_plan.py` | `tests/unit/transfers/test_upload_plan.py` |
| `tests/unit/test_upload_policy_seams.py` | `tests/unit/transfers/upload/test_upload_policy_seams.py` |
| `tests/unit/test_upload_regions.py` | `tests/unit/transfers/test_upload_regions.py` |
| `tests/unit/test_upload_response_schema.py` | `tests/unit/transfers/upload/test_upload_response_schema.py` |
| `tests/unit/test_upload_response_size.py` | `tests/unit/transfers/upload/test_upload_response_size.py` |
| `tests/unit/test_uploads.py` | `tests/unit/transfers/upload/test_upload_streaming.py` |
| `tests/unit/test_v023_coverage_core.py` | `tests/unit/api/test_dedup_clone_branches.py`, `tests/unit/api/test_transport_session_lease.py`, `tests/unit/authentication/test_provider_branches.py`, `tests/unit/client/test_client_convenience_methods.py`, `tests/unit/cli/test_cli_engine_supervisor_skill_branches.py`, `tests/unit/skill/test_skill_helper_scripts.py`, `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/jobs/test_download_queue_drain_failures.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py`, `tests/unit/integrations/mcp/test_mcp_policy_and_server_branches.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/jobs/test_download_queue_drain_success.py`, `tests/unit/jobs/test_reconcile_paged_branches.py`, `tests/unit/transfers/test_archive_plain_roundtrip.py`, `tests/unit/transfers/download/test_download_worker_fallback_branches.py`, `tests/unit/transfers/test_pack_upload_failure_branches.py`, `tests/unit/transfers/test_stream_upload_no_link.py`, `tests/unit/transfers/test_sync_paged_and_collision_branches.py`, `tests/unit/transfers/test_upload_tree_parallel_branches.py` |
| `tests/unit/test_v023_coverage_transfers.py` | `tests/unit/transfers/download/test_segmented_download_worker_branches.py`, `tests/unit/transfers/test_upload_plan_filters.py`, `tests/unit/transfers/test_upload_regions_fallback.py`, `tests/unit/transfers/test_crypto_boundary_branches.py`, `tests/unit/transfers/test_archive_boundary_branches.py`, `tests/unit/transfers/test_pack_boundary_branches.py`, `tests/unit/transfers/test_stream_io_boundary_branches.py`, `tests/unit/transfers/test_sync_boundary_branches.py`, `tests/unit/transfers/test_upload_tree_boundary_branches.py`, `tests/unit/cli/test_extended_cli_boundary_branches.py` |
| `tests/unit/test_v023_upgrades.py` | `tests/contract/release/test_package_version.py`, `tests/unit/authentication/test_token_providers.py`, `tests/unit/transfers/test_upload_regions_probe.py`, `tests/unit/filesystem/store/test_store_locks_cleanup.py`, `tests/unit/transfers/upload/test_upload_plan_empty_dirs.py`, `tests/unit/jobs/test_journal_parallel_and_reconcile.py`, `tests/unit/transfers/download/test_segmented_range_download.py`, `tests/unit/transfers/test_crypto_streaming_roundtrip.py`, `tests/unit/transfers/test_pack_roundtrip.py`, `tests/unit/transfers/test_sync_modes.py`, `tests/unit/cli/test_quota_batch_verify_drain.py`, `tests/unit/integrations/mcp/test_mcp_enhancements.py`, `tests/unit/api/test_transport_connection_pool.py`, `tests/unit/transfers/test_archive_roundtrip.py`, `tests/unit/transfers/test_stream_roundtrip.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/test_i18n.py` |
| `tests/unit/test_v030_wave1_primitives.py` | `tests/unit/transfers/test_transfer_primitives.py` |
| `tests/unit/test_v030_wave2_transfers.py` | `tests/unit/transfers/test_fastcdc.py`, `tests/unit/transfers/test_pack_engine.py`, `tests/unit/transfers/test_archive_engine.py`, `tests/unit/transfers/test_repo_engine.py`, `tests/unit/transfers/test_download_worker_segments.py`, `tests/unit/transfers/download/test_download_mixin.py`, `tests/unit/transfers/test_sync_engine.py` |
| `tests/unit/test_v030_wave3_gateways_ecosystem.py` | `tests/unit/gateways/test_xml_mini.py`, `tests/unit/gateways/test_range_util.py`, `tests/unit/gateways/test_http_stream.py`, `tests/unit/gateways/test_webdav.py`, `tests/unit/gateways/test_s3.py`, `tests/unit/transfers/pack/test_pack_raw_upload.py`, `tests/unit/integrations/test_git_lfs_agent.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_lifecycle.py`, `tests/unit/test_async_client.py`, `tests/unit/integrations/mcp/test_mcp_server_tools.py` |
| `tests/unit/test_v030_wave4_cli_sdk.py` | `tests/unit/test_package.py`, `tests/unit/client/test_client_v030_wrappers.py`, `tests/unit/cli/test_command_handlers.py`, `tests/unit/cli/test_tui_snapshot.py` |
| `tests/unit/test_v031_coverage_completion.py` | `tests/unit/api/test_transport_keyring_aimd.py`, `tests/unit/cli/engine/test_engine_keyring_and_webhooks.py`, `tests/unit/cli/presentation/test_output_rendered_payload.py`, `tests/unit/cli/test_command_handler_paths.py`, `tests/unit/client/test_client_wrapper_methods.py`, `tests/unit/cli/test_extended_dispatch_branches.py`, `tests/unit/transfers/test_archive_extraction_edges.py`, `tests/unit/transfers/test_archive_zstd_index_edges.py`, `tests/unit/cli/test_tui_snapshot_loop.py`, `tests/unit/cli/test_download_dispatch_resume.py` |
| `tests/unit/test_v031_hardening.py` | `tests/unit/cli/test_keygen_key_file_hardening.py`, `tests/unit/transfers/test_crypto_argon2id_backend.py`, `tests/unit/transfers/test_archive_seekable_zstd_index.py`, `tests/unit/transfers/test_archive_extraction_hardening.py` |
| `tests/unit/test_v040_backup_storage.py` | `tests/unit/jobs/test_backup_spec_storage.py` |
| `tests/unit/test_v040_cli_roadmap.py` | `tests/unit/cli/test_cli_expansion_commands.py` |
| `tests/unit/test_v040_mcp_scopes.py` | `tests/unit/integrations/mcp/test_mcp_scopes.py` |
| `tests/unit/test_v040_roadmap_edges.py` | `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/unit/test_v040_roadmap_modules.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/observability/test_observability.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/unit/test_v050_audit_aimd.py` | `tests/unit/transfers/test_aimd_pacing.py` |
| `tests/unit/test_v050_audit_auth.py` | `tests/unit/authentication/test_auth_mode_defaults.py` |
| `tests/unit/test_v050_audit_backup.py` | `tests/unit/jobs/test_backup_spec_naming_and_drill.py` |
| `tests/unit/test_v050_audit_crypto.py` | `tests/unit/transfers/test_crypto_header_authentication.py` |
| `tests/unit/test_v050_audit_gateways.py` | `tests/unit/gateways/test_gateway_streaming_get.py` |
| `tests/unit/test_v050_audit_lfs.py` | `tests/unit/integrations/test_git_lfs_pagination.py` |
| `tests/unit/test_v050_audit_low.py` | `tests/unit/cli/test_cli_surface_guards.py`, `tests/unit/transfers/test_archive_integrity_and_targets.py`, `tests/unit/client/test_public_private_toggle.py`, `tests/unit/transfers/test_pack_chunk_size_floor.py`, `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/gateways/test_s3_auth_env.py` |
| `tests/unit/test_v050_audit_mcp.py` | `tests/unit/integrations/mcp/test_mcp_resource_access.py` |
| `tests/unit/test_v050_audit_n10_clients.py` | `tests/unit/test_async_client.py`, `tests/unit/cli/test_tui_panes.py`, `tests/unit/controlplane/test_audit_log_shapes.py`, `tests/unit/test_diagnostics.py`, `tests/unit/integrations/mcp/test_mcp_server_policy_values.py` |
| `tests/unit/test_v050_audit_n10_jobs.py` | `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py` |
| `tests/unit/test_v050_audit_n10_storage.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/jobs/test_backup_spec_storage.py`, `tests/unit/plugins/test_plugin_sdk.py` |
| `tests/unit/test_v050_audit_n11_git_lfs.py` | `tests/unit/integrations/test_git_lfs_real_agent.py` |
| `tests/unit/test_v050_audit_n11_repo.py` | `tests/unit/transfers/test_repo_encrypted_metadata.py` |
| `tests/unit/test_v050_audit_n12_followups.py` | `tests/unit/jobs/test_error_summary_scrubbing.py`, `tests/unit/transfers/test_bandwidth_limiter.py`, `tests/unit/transfers/test_sync_hash_cache.py`, `tests/unit/transfers/test_sync_push_vanished_files.py`, `tests/unit/jobs/test_journal_state_validation.py`, `tests/unit/controlplane/test_audit_log_concurrency.py`, `tests/unit/controlplane/test_controlplane_principal_store.py`, `tests/unit/integrations/mcp/test_mcp_client_lifecycle.py`, `tests/unit/integrations/mcp/test_mcp_launcher_http_policy.py` |
| `tests/unit/test_v050_audit_names.py` | `tests/unit/filesystem/test_paths_unsafe_remote_names.py` |
| `tests/unit/test_v050_audit_options.py` | `tests/unit/cli/test_cli_option_policy.py` |
| `tests/unit/test_v050_audit_transfers.py` | `tests/unit/transfers/test_retry_policy.py`, `tests/unit/transfers/test_stream_io_retry.py`, `tests/unit/transfers/test_archive_retry.py`, `tests/unit/transfers/test_sync_remote_copies.py`, `tests/unit/transfers/test_pack_fallback_healing.py` |
| `tests/unit/test_v050_audit_webui.py` | `tests/unit/webui/test_webui_token_hardening.py` |
| `tests/unit/test_wave1_regressions.py` | `tests/unit/test_i18n.py`, `tests/unit/cli/presentation/test_output.py`, `tests/unit/cli/test_batch_refresh_links.py`, `tests/unit/integrations/mcp/test_mcp_server_version.py` |
| `tests/unit/test_wave2_queue_journal_mcp.py` | `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/integrations/mcp/test_mcp_policy_boundaries.py`, `tests/unit/test_package.py` |
| `tests/unit/test_worker_boundaries.py` | `tests/unit/client/test_worker_boundaries.py` |

## 2. Test modules split by runtime module

| Old path | New paths |
|---|---|
| `tests/unit/test_v050_audit_n13_followups.py` | `tests/unit/controlplane/test_controlplane_cross_process.py` (10 tests), `tests/unit/integrations/mcp/test_mcp_launcher_preflight.py` (5 tests) |
| `tests/platform/test_windows_adapters_fake.py` | `tests/unit/filesystem/test_locks_windows_adapter.py` (3 tests), `tests/unit/cli/supervisor/test_supervisor_windows_adapters.py` (6 tests) |

`tests/platform/` was removed: its only module covered `filesystem/locks.py` and
`cli/supervisor.py`, so both halves now sit with the module they exercise.

## 3. Documentation

| Old path | New path |
|---|---|
| `docs/OPERATIONS_AND_QUEUE.md` | `docs/guides/operations-and-queue.en.md` |


## 4. Test suites split by package after `0.3.4`

The multi-theme suites of `0.3.4` were split so that every module covers one runtime
package or one feature; `tests/regression/` is gone. Right-hand paths are current.

| `0.3.4` path | Current paths |
|---|---|
| `tests/regression/test_architecture_upgrades.py` | `tests/contract/release/test_package_version.py`, `tests/unit/authentication/test_token_providers.py`, `tests/unit/transfers/test_upload_regions_probe.py`, `tests/unit/filesystem/store/test_store_locks_cleanup.py`, `tests/unit/transfers/upload/test_upload_plan_empty_dirs.py`, `tests/unit/jobs/test_journal_parallel_and_reconcile.py`, `tests/unit/transfers/download/test_segmented_range_download.py`, `tests/unit/transfers/test_crypto_streaming_roundtrip.py`, `tests/unit/transfers/test_pack_roundtrip.py`, `tests/unit/transfers/test_sync_modes.py`, `tests/unit/cli/test_quota_batch_verify_drain.py`, `tests/unit/integrations/mcp/test_mcp_enhancements.py`, `tests/unit/api/test_transport_connection_pool.py`, `tests/unit/transfers/test_archive_roundtrip.py`, `tests/unit/transfers/test_stream_roundtrip.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/test_i18n.py` |
| `tests/regression/test_async_tui_audit_diagnostics.py` | `tests/unit/test_async_client.py`, `tests/unit/cli/test_tui_panes.py`, `tests/unit/controlplane/test_audit_log_shapes.py`, `tests/unit/test_diagnostics.py`, `tests/unit/integrations/mcp/test_mcp_server_policy_values.py` |
| `tests/regression/test_branch_closure_sweep.py` | `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/jobs/test_download_queue_drain_success.py`, `tests/unit/jobs/test_reconcile_paged_branches.py`, `tests/unit/transfers/test_archive_plain_roundtrip.py`, `tests/unit/transfers/download/test_download_worker_fallback_branches.py`, `tests/unit/transfers/test_pack_upload_failure_branches.py`, `tests/unit/transfers/test_stream_upload_no_link.py`, `tests/unit/transfers/test_sync_paged_and_collision_branches.py`, `tests/unit/transfers/test_upload_tree_parallel_branches.py` |
| `tests/regression/test_coverage_completion.py` | `tests/unit/api/test_transport_keyring_aimd.py`, `tests/unit/cli/engine/test_engine_keyring_and_webhooks.py`, `tests/unit/cli/presentation/test_output_rendered_payload.py`, `tests/unit/cli/test_command_handler_paths.py`, `tests/unit/client/test_client_wrapper_methods.py`, `tests/unit/cli/test_extended_dispatch_branches.py`, `tests/unit/transfers/test_archive_extraction_edges.py`, `tests/unit/transfers/test_archive_zstd_index_edges.py`, `tests/unit/cli/test_tui_snapshot_loop.py`, `tests/unit/cli/test_download_dispatch_resume.py` |
| `tests/regression/test_dedup_clone_skill_and_i18n.py` | `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/test_i18n.py` |
| `tests/regression/test_ecosystem_modules.py` | `tests/unit/gateways/test_xml_mini.py`, `tests/unit/gateways/test_range_util.py`, `tests/unit/gateways/test_http_stream.py`, `tests/unit/gateways/test_webdav.py`, `tests/unit/gateways/test_s3.py`, `tests/unit/transfers/pack/test_pack_raw_upload.py`, `tests/unit/integrations/test_git_lfs_agent.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_lifecycle.py`, `tests/unit/test_async_client.py`, `tests/unit/integrations/mcp/test_mcp_server_tools.py` |
| `tests/regression/test_expansion_modules.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/observability/test_observability.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/regression/test_fail_safe_followups.py` | `tests/unit/jobs/test_error_summary_scrubbing.py`, `tests/unit/transfers/test_bandwidth_limiter.py`, `tests/unit/transfers/test_sync_hash_cache.py`, `tests/unit/transfers/test_sync_push_vanished_files.py`, `tests/unit/jobs/test_journal_state_validation.py`, `tests/unit/controlplane/test_audit_log_concurrency.py`, `tests/unit/controlplane/test_controlplane_principal_store.py`, `tests/unit/integrations/mcp/test_mcp_client_lifecycle.py`, `tests/unit/integrations/mcp/test_mcp_launcher_http_policy.py` |
| `tests/regression/test_low_severity_findings.py` | `tests/unit/cli/test_cli_surface_guards.py`, `tests/unit/transfers/test_archive_integrity_and_targets.py`, `tests/unit/client/test_public_private_toggle.py`, `tests/unit/transfers/test_pack_chunk_size_floor.py`, `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/gateways/test_s3_auth_env.py` |
| `tests/regression/test_optional_dependency_edges.py` | `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/regression/test_package_boundary_coverage.py` | `tests/unit/api/test_dedup_clone_branches.py`, `tests/unit/api/test_transport_session_lease.py`, `tests/unit/authentication/test_provider_branches.py`, `tests/unit/client/test_client_convenience_methods.py`, `tests/unit/cli/test_cli_engine_supervisor_skill_branches.py`, `tests/unit/skill/test_skill_helper_scripts.py`, `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/jobs/test_download_queue_drain_failures.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py`, `tests/unit/integrations/mcp/test_mcp_policy_and_server_branches.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/jobs/test_download_queue_drain_success.py`, `tests/unit/jobs/test_reconcile_paged_branches.py`, `tests/unit/transfers/test_archive_plain_roundtrip.py`, `tests/unit/transfers/download/test_download_worker_fallback_branches.py`, `tests/unit/transfers/test_pack_upload_failure_branches.py`, `tests/unit/transfers/test_stream_upload_no_link.py`, `tests/unit/transfers/test_sync_paged_and_collision_branches.py`, `tests/unit/transfers/test_upload_tree_parallel_branches.py` |
| `tests/regression/test_queue_journal_mcp_status.py` | `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/integrations/mcp/test_mcp_policy_boundaries.py`, `tests/unit/test_package.py` |
| `tests/regression/test_remediation_hardening.py` | `tests/unit/cli/test_keygen_key_file_hardening.py`, `tests/unit/transfers/test_crypto_argon2id_backend.py`, `tests/unit/transfers/test_archive_seekable_zstd_index.py`, `tests/unit/transfers/test_archive_extraction_hardening.py` |
| `tests/regression/test_runtime_lock_queue_journal_branches.py` | `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/jobs/test_download_queue_drain_failures.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py`, `tests/unit/integrations/mcp/test_mcp_policy_and_server_branches.py` |
| `tests/regression/test_sdk_cli_tui.py` | `tests/unit/test_package.py`, `tests/unit/client/test_client_v030_wrappers.py`, `tests/unit/cli/test_command_handlers.py`, `tests/unit/cli/test_tui_snapshot.py` |
| `tests/regression/test_sdk_i18n_output_mcp.py` | `tests/unit/test_i18n.py`, `tests/unit/cli/presentation/test_output.py`, `tests/unit/cli/test_batch_refresh_links.py`, `tests/unit/integrations/mcp/test_mcp_server_version.py` |
| `tests/unit/cli/test_v030_handlers.py` | `tests/unit/cli/test_command_handlers.py` |
| `tests/unit/jobs/test_jobs_resilience_and_integrity.py` | `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py` |
| `tests/unit/storage/test_storage_list_and_retention.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/jobs/test_backup_spec_storage.py`, `tests/unit/plugins/test_plugin_sdk.py` |
| `tests/unit/test_async_client_http2.py` | `tests/unit/test_async_client.py` |
| `tests/unit/test_diagnostics_export_report.py` | `tests/unit/test_diagnostics.py` |
| `tests/unit/test_lazy_top_level_import.py` | `tests/unit/test_package.py` |
| `tests/unit/test_top_level_exports.py` | `tests/unit/test_package.py` |
| `tests/unit/transfers/test_transfer_engines.py` | `tests/unit/transfers/test_fastcdc.py`, `tests/unit/transfers/test_pack_engine.py`, `tests/unit/transfers/test_archive_engine.py`, `tests/unit/transfers/test_repo_engine.py`, `tests/unit/transfers/test_download_worker_segments.py`, `tests/unit/transfers/download/test_download_mixin.py`, `tests/unit/transfers/test_sync_engine.py` |
| `tests/unit/transfers/test_transfer_engines_boundary_coverage.py` | `tests/unit/transfers/download/test_segmented_download_worker_branches.py`, `tests/unit/transfers/test_upload_plan_filters.py`, `tests/unit/transfers/test_upload_regions_fallback.py`, `tests/unit/transfers/test_crypto_boundary_branches.py`, `tests/unit/transfers/test_archive_boundary_branches.py`, `tests/unit/transfers/test_pack_boundary_branches.py`, `tests/unit/transfers/test_stream_io_boundary_branches.py`, `tests/unit/transfers/test_sync_boundary_branches.py`, `tests/unit/transfers/test_upload_tree_boundary_branches.py`, `tests/unit/cli/test_extended_cli_boundary_branches.py` |
| `tests/unit/transfers/test_transfer_retry_sync_pack.py` | `tests/unit/transfers/test_retry_policy.py`, `tests/unit/transfers/test_stream_io_retry.py`, `tests/unit/transfers/test_archive_retry.py`, `tests/unit/transfers/test_sync_remote_copies.py`, `tests/unit/transfers/test_pack_fallback_healing.py` |

Entries in `CHANGELOG.md` older than `0.3.4` keep the paths of their release.
