# Bản đồ đường dẫn của đợt tái cấu trúc bố cục 0.2.3 beta thử nghiệm 5

Mọi đường dẫn đã di chuyển trong `0.2.3 beta thử nghiệm 5` (2026-12-07) và nơi nó sống bây giờ. Bố cục
kho là nội bộ: không có shim ở đường dẫn cũ, nên tham chiếu lỗi thời sẽ báo lỗi ngay thay vì âm thầm tiếp tục
kiểm thử thứ khác. `tests/contract/layout/` ép kết quả này.

## 0. Quy ước đặt tên (đợt rà soát 2026-12-20)

Đây là chuẩn mà mọi đường dẫn trong kho phải theo; đợt rà soát đã đổi tên các trường hợp lệch chuẩn
thay vì ghi chúng thành ngoại lệ thường trực.

**Module Python** — danh từ (hoặc cụm danh từ) nêu vai trò trong miền nghiệp vụ, không nêu trạng
thái triển khai:

| Quy tắc | Đã áp dụng trong đợt này |
|---|---|
| Không dùng tên gom chung kiểu `util`/`helper`/`misc` cho module mới. `common.py` chỉ tồn tại khi bên trong đúng là kiểu dùng chung của package (được review, không mặc định mở rộng). | — |
| Không dùng từ chỉ mức độ (`mini`, `simple`, `basic`, `quick`, `tiny`): người đọc không thể biết `simple.py` cấu hình cái gì. | `cli/command_help/simple{,_advanced,_service,_transfer}.py` → `usage{,_advanced,_service,_transfer}.py`; `gateways/xml_mini.py` → `gateways/xml_codec.py` |
| Không dùng động từ trần chỉ có nghĩa trong một luồng gọi. | `transfers/pack/send.py` → `transfers/pack/upload.py` (đi cặp với `download.py`) |
| Cấm hậu tố `_util`; đặt tên theo chủ thể. | `gateways/range_util.py` → `gateways/http_ranges.py` (cùng họ `http_stream.py` / `http_errors.py`) |
| Từ định ngữ phải phân biệt với một module anh em có thật. | `hardening.py` → `extraction_hardening.py` (anh em `process_hardening.py`) |
| Script bảo trì mở đầu bằng động từ (`benchmark`/`check`/`scan`/`generate`/`verify`), không viết tắt. | `tools/quality/bench_rate.py` → `tools/quality/benchmark_rate.py` |
| Module test đặt theo `test_<module được test>.py`; đổi tên module thì đổi tên test. | `test_xml_mini.py` → `test_xml_codec.py`, `test_range_util.py` → `test_http_ranges.py`, `test_hardening.py` → `test_extraction_hardening.py` |

**Tài liệu** — một quy ước ngôn ngữ duy nhất cho toàn bộ cây:

| Quy tắc | Đã áp dụng trong đợt này |
|---|---|
| `X.md` là tiếng Anh và `X.vi.md` là tiếng Việt ở mọi thư mục (đúng quy tắc gốc repo đang dùng: `README.md` + `README.vi.md`). `X.md` không bao giờ là tiếng Việt, và `.en.md` bị loại bỏ. | 24 trang `.en.md` đổi thành `X.md`; `docs/README.md`, `docs/ROADMAP.md`, `docs/ecosystem/gofile-projects.md` (trước đây là tiếng Việt dưới tên trần) nay chứa bản tiếng Anh, bản tiếng Việt ở `X.vi.md` |
| Tên tài liệu nhiều từ dùng kebab-case. Cấm snake_case; chữ in hoa chỉ dành cho input build không render thành trang. | `reference/automation_contract` → `automation-contract`; `reference/gofile_api_audit` → `gofile-api-audit`; `reference/gofile_api_inventory` → `gofile-api-inventory` |
| `PYPI_DESCRIPTION.md` / `PYPI_OVERVIEW.md` giữ chữ in hoa: input build chỉ tiếng Anh, nằm trong allowlist của `tools/quality/scan_doc_pairs.py`. | không đổi |

**Cố ý giữ nguyên, kèm lý do:**

- `jobs/temp_downloads/` — tên nói đúng thứ tính năng tạo ra (thư mục download tạm dùng một lần cho
  `gft check`) và khớp từ vựng `gft cleanup` đã có trong CLI lẫn tài liệu; đây là vai trò miền, không
  phải trạng thái triển khai.
- `tests/unit/cli/test_cli.py` — test CLI ở mức entrypoint; tên chung khớp với module nó phủ
  (`cli/commands.py` không có chủ thể hẹp hơn).
- `cli/units.py`, `cli/vocabulary.py` — module một mục đích, tên chính là toàn bộ hợp đồng.

## 1. Module test (`git mv`, 128 module cũ: 107 chuyển đơn và 21 tách)

Trong 107 chuyển đơn, 88 giữ tên file và 19 bị đổi tên; 21 module tách thành 172 module, nên
mục này liệt kê 279 đường dẫn hiện tại. Mục 1–3 cùng liệt kê 131 hàng: 130 module test và một
tài liệu, và 42 trong 130 module test cũng đổi tên file (40 ở đây, 2 ở mục 2).

| Đường dẫn cũ | Đường dẫn mới |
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
| `tests/unit/test_python_support_contract.py` | `tests/contract/tooling/test_python_support_contract.py` |
| `tests/unit/test_pypi_badge_links.py` | `tests/contract/docs/test_pypi_badge_links.py` |
| `tests/unit/test_quality_locks.py` | `tests/contract/tooling/test_quality_locks.py` |
| `tests/unit/test_refresh_metadata_types.py` | `tests/unit/transfers/test_refresh_metadata_types.py` |
| `tests/unit/test_regressions.py` | `tests/unit/api/test_transport_replay_policy.py`, `tests/unit/cli/supervisor/test_supervisor_stderr_reporting.py`, `tests/unit/cli/test_cli_error_reporting.py` |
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
| `tests/unit/test_v023_upgrades.py` | `tests/contract/release/test_package_version.py`, `tests/unit/authentication/test_token_providers.py`, `tests/unit/transfers/test_upload_regions_probe.py`, `tests/unit/filesystem/store/test_store_locks_cleanup.py`, `tests/unit/transfers/upload/test_upload_plan_empty_dirs.py`, `tests/unit/jobs/test_journal_parallel_and_reconcile.py`, `tests/unit/transfers/download/test_segmented_range_download.py`, `tests/unit/transfers/test_crypto_streaming_roundtrip.py`, `tests/unit/transfers/test_pack_roundtrip.py`, `tests/unit/transfers/test_sync_modes.py`, `tests/unit/cli/test_quota_batch_verify_drain.py`, `tests/unit/integrations/mcp/test_mcp_enhancements.py`, `tests/unit/api/test_transport_connection_pool.py`, `tests/unit/transfers/test_archive_roundtrip.py`, `tests/unit/transfers/test_stream_roundtrip.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/i18n/test_i18n.py` |
| `tests/unit/test_v030_wave1_primitives.py` | `tests/unit/transfers/test_transfer_primitives.py` |
| `tests/unit/test_v030_wave2_transfers.py` | `tests/unit/transfers/test_fastcdc.py`, `tests/unit/transfers/test_pack_direct_unpack.py`, `tests/unit/transfers/test_pack_direct_unpack_failures.py`, `tests/unit/transfers/test_pack_upload_and_inspect.py`, `tests/unit/transfers/test_archive_engine.py`, `tests/unit/transfers/test_repo_engine.py`, `tests/unit/transfers/test_download_worker_segments.py`, `tests/unit/transfers/download/test_download_mixin.py`, `tests/unit/transfers/test_sync_engine.py` |
| `tests/unit/test_v030_wave3_gateways_ecosystem.py` | `tests/unit/gateways/test_xml_codec.py`, `tests/unit/gateways/test_http_ranges.py`, `tests/unit/gateways/test_http_gateway.py`, `tests/unit/gateways/test_http_stream.py`, `tests/unit/gateways/test_webdav.py`, `tests/unit/gateways/test_s3_access_control.py`, `tests/unit/gateways/test_s3_multipart.py`, `tests/unit/gateways/test_s3_objects.py`, `tests/unit/gateways/test_s3_write_paths.py`, `tests/unit/transfers/pack/test_pack_raw_upload.py`, `tests/unit/integrations/test_git_lfs_agent.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_lifecycle.py`, `tests/unit/api/test_async_http2_retry.py`, `tests/unit/test_async_client.py`, `tests/unit/integrations/mcp/test_mcp_server_tools.py` |
| `tests/unit/test_v030_wave4_cli_sdk.py` | `tests/unit/test_package.py`, `tests/unit/client/test_client_transfer_wrappers.py`, `tests/unit/cli/test_command_handlers.py`, `tests/unit/cli/test_tui_snapshot.py` |
| `tests/unit/test_v031_coverage_completion.py` | `tests/unit/api/test_transport_keyring_aimd.py`, `tests/unit/cli/engine/test_engine_keyring_and_webhooks.py`, `tests/unit/cli/presentation/test_output_rendered_payload.py`, `tests/unit/cli/test_command_handler_paths.py`, `tests/unit/client/test_client_wrapper_methods.py`, `tests/unit/cli/test_extended_dispatch_branches.py`, `tests/unit/transfers/test_archive_extraction_edges.py`, `tests/unit/transfers/test_archive_zstd_index_edges.py`, `tests/unit/cli/test_tui_snapshot_loop.py`, `tests/unit/cli/test_download_dispatch_resume.py` |
| `tests/unit/test_v031_hardening.py` | `tests/unit/cli/test_keygen_key_file_hardening.py`, `tests/unit/transfers/test_crypto_argon2id_backend.py`, `tests/unit/transfers/test_archive_seekable_zstd_index.py`, `tests/unit/transfers/test_archive_extraction_hardening.py` |
| `tests/unit/test_v040_backup_storage.py` | `tests/unit/jobs/test_backup_spec_storage.py` |
| `tests/unit/test_v040_cli_roadmap.py` | `tests/unit/cli/test_cli_expansion_commands.py` |
| `tests/unit/test_v040_mcp_scopes.py` | `tests/unit/integrations/mcp/test_mcp_scopes.py` |
| `tests/unit/test_v040_roadmap_edges.py` | `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_extraction_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/unit/test_v040_roadmap_modules.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/observability/test_observability.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_extraction_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/unit/test_v050_audit_aimd.py` | `tests/unit/transfers/test_aimd_pacing.py` |
| `tests/unit/test_v050_audit_auth.py` | `tests/unit/authentication/test_auth_mode_defaults.py` |
| `tests/unit/test_v050_audit_backup.py` | `tests/unit/jobs/test_backup_spec_name_safety.py`, `tests/unit/jobs/test_backup_spec_naming_and_drill.py` |
| `tests/unit/test_v050_audit_crypto.py` | `tests/unit/transfers/test_crypto_header_authentication.py` |
| `tests/unit/test_v050_audit_gateways.py` | `tests/unit/gateways/test_gateway_streaming_get.py` |
| `tests/unit/test_v050_audit_lfs.py` | `tests/unit/integrations/test_git_lfs_pagination.py` |
| `tests/unit/test_v050_audit_low.py` | `tests/unit/cli/test_cli_surface_guards.py`, `tests/unit/transfers/test_archive_integrity_and_targets.py`, `tests/unit/client/test_public_private_toggle.py`, `tests/unit/transfers/test_pack_chunk_size_floor.py`, `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/gateways/test_s3_auth_env.py` |
| `tests/unit/test_v050_audit_mcp.py` | `tests/unit/integrations/mcp/test_mcp_download_cleanup.py`, `tests/unit/integrations/mcp/test_mcp_launcher_limits.py`, `tests/unit/integrations/mcp/test_mcp_resource_access.py` |
| `tests/unit/test_v050_audit_n10_clients.py` | `tests/unit/api/test_async_http2_retry.py`, `tests/unit/test_async_client.py`, `tests/unit/cli/test_tui_panes.py`, `tests/unit/controlplane/test_audit_log_shapes.py`, `tests/unit/test_diagnostics.py`, `tests/unit/integrations/mcp/test_mcp_server_policy_values.py` |
| `tests/unit/test_v050_audit_n10_jobs.py` | `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py` |
| `tests/unit/test_v050_audit_n10_storage.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/jobs/test_backup_spec_storage.py`, `tests/unit/plugins/test_plugin_sdk.py` |
| `tests/unit/test_v050_audit_n11_git_lfs.py` | `tests/unit/integrations/test_git_lfs_real_agent.py` |
| `tests/unit/test_v050_audit_n11_repo.py` | `tests/unit/transfers/test_repo_encrypted_metadata.py` |
| `tests/unit/test_v050_audit_n12_followups.py` | `tests/unit/jobs/test_error_summary_scrubbing.py`, `tests/unit/transfers/test_bandwidth_limiter.py`, `tests/unit/transfers/test_sync_hash_cache.py`, `tests/unit/transfers/test_sync_push_vanished_files.py`, `tests/unit/jobs/test_journal_state_validation.py`, `tests/unit/controlplane/test_audit_log_concurrency.py`, `tests/unit/controlplane/test_controlplane_principal_store.py`, `tests/unit/integrations/mcp/test_mcp_client_lifecycle.py`, `tests/unit/integrations/mcp/test_mcp_launcher_http_policy.py` |
| `tests/unit/test_v050_audit_names.py` | `tests/unit/filesystem/test_paths_unsafe_remote_names.py` |
| `tests/unit/test_v050_audit_options.py` | `tests/unit/cli/test_cli_option_policy.py` |
| `tests/unit/test_v050_audit_transfers.py` | `tests/unit/transfers/test_retry_policy.py`, `tests/unit/transfers/test_stream_io_retry.py`, `tests/unit/transfers/test_archive_retry.py`, `tests/unit/transfers/test_sync_remote_copies.py`, `tests/unit/transfers/test_pack_fallback_healing.py` |
| `tests/unit/test_v050_audit_webui.py` | `tests/unit/webui/test_webui_token_hardening.py` |
| `tests/unit/test_wave1_regressions.py` | `tests/unit/i18n/test_i18n.py`, `tests/unit/cli/presentation/test_output.py`, `tests/unit/cli/test_batch_refresh_links.py`, `tests/unit/integrations/mcp/test_mcp_server_version.py` |
| `tests/unit/test_wave2_queue_journal_mcp.py` | `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/integrations/mcp/test_mcp_policy_boundaries.py`, `tests/unit/test_package.py` |
| `tests/unit/test_worker_boundaries.py` | `tests/unit/client/test_worker_boundaries.py` |

## 2. Module test tách theo module runtime

| Old path | New paths |
|---|---|
| `tests/unit/test_v050_audit_n13_followups.py` | `tests/unit/controlplane/test_controlplane_cross_process.py` (10 tests), `tests/unit/integrations/mcp/test_mcp_launcher_preflight.py` (5 tests) |
| `tests/platform/test_windows_adapters_fake.py` | `tests/unit/filesystem/test_locks_windows_adapter.py` (3 tests), `tests/unit/cli/supervisor/test_supervisor_windows_adapters.py` (6 tests) |

`tests/platform/` đã bị loại: module duy nhất của nó phủ `filesystem/locks.py` và
`cli/supervisor.py`, nên cả hai nửa giờ nằm cạnh module mà chúng kiểm thử.
Marker package `tests/platform/__init__.py` chuyển sang `tests/contract/__init__.py`, đường
dẫn di chuyển duy nhất mà bản đồ này không liệt kê.

## 3. Tài liệu

| Đường dẫn cũ | Đường dẫn mới |
|---|---|
| `docs/OPERATIONS_AND_QUEUE.md` | `docs/guides/operations-and-queue.en.md` |


## 4. Suite test tách theo package sau `0.2.3 beta thử nghiệm 5`

Các suite đa-theme của `0.2.3 beta thử nghiệm 5` được tách để mỗi module phủ một package runtime
hoặc một tính năng; `tests/regression/` đã được loại bỏ. Đường dẫn cột phải là hiện tại.

| `0.2.3 beta thử nghiệm 5` path | Current paths |
|---|---|
| `tests/regression/test_architecture_upgrades.py` | `tests/contract/release/test_package_version.py`, `tests/unit/authentication/test_token_providers.py`, `tests/unit/transfers/test_upload_regions_probe.py`, `tests/unit/filesystem/store/test_store_locks_cleanup.py`, `tests/unit/transfers/upload/test_upload_plan_empty_dirs.py`, `tests/unit/jobs/test_journal_parallel_and_reconcile.py`, `tests/unit/transfers/download/test_segmented_range_download.py`, `tests/unit/transfers/test_crypto_streaming_roundtrip.py`, `tests/unit/transfers/test_pack_roundtrip.py`, `tests/unit/transfers/test_sync_modes.py`, `tests/unit/cli/test_quota_batch_verify_drain.py`, `tests/unit/integrations/mcp/test_mcp_enhancements.py`, `tests/unit/api/test_transport_connection_pool.py`, `tests/unit/transfers/test_archive_roundtrip.py`, `tests/unit/transfers/test_stream_roundtrip.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/i18n/test_i18n.py` |
| `tests/regression/test_async_tui_audit_diagnostics.py` | `tests/unit/api/test_async_http2_retry.py`, `tests/unit/test_async_client.py`, `tests/unit/cli/test_tui_panes.py`, `tests/unit/controlplane/test_audit_log_shapes.py`, `tests/unit/test_diagnostics.py`, `tests/unit/integrations/mcp/test_mcp_server_policy_values.py` |
| `tests/regression/test_branch_closure_sweep.py` | `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/jobs/test_download_queue_drain_success.py`, `tests/unit/jobs/test_reconcile_paged_branches.py`, `tests/unit/transfers/test_archive_plain_roundtrip.py`, `tests/unit/transfers/download/test_download_worker_fallback_branches.py`, `tests/unit/transfers/test_pack_upload_failure_branches.py`, `tests/unit/transfers/test_stream_upload_no_link.py`, `tests/unit/transfers/test_sync_paged_and_collision_branches.py`, `tests/unit/transfers/test_upload_tree_parallel_branches.py` |
| `tests/regression/test_coverage_completion.py` | `tests/unit/api/test_transport_keyring_aimd.py`, `tests/unit/cli/engine/test_engine_keyring_and_webhooks.py`, `tests/unit/cli/presentation/test_output_rendered_payload.py`, `tests/unit/cli/test_command_handler_paths.py`, `tests/unit/client/test_client_wrapper_methods.py`, `tests/unit/cli/test_extended_dispatch_branches.py`, `tests/unit/transfers/test_archive_extraction_edges.py`, `tests/unit/transfers/test_archive_zstd_index_edges.py`, `tests/unit/cli/test_tui_snapshot_loop.py`, `tests/unit/cli/test_download_dispatch_resume.py` |
| `tests/regression/test_dedup_clone_skill_and_i18n.py` | `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/client/test_progress_callback.py`, `tests/unit/client/test_dedup_and_clone_methods.py`, `tests/unit/cli/test_dedup_clone_cli_guards.py`, `tests/unit/skill/test_skill_install_and_scripts.py`, `tests/unit/i18n/test_i18n.py` |
| `tests/regression/test_ecosystem_modules.py` | `tests/unit/gateways/test_xml_codec.py`, `tests/unit/gateways/test_http_ranges.py`, `tests/unit/gateways/test_http_gateway.py`, `tests/unit/gateways/test_http_stream.py`, `tests/unit/gateways/test_webdav.py`, `tests/unit/gateways/test_s3_access_control.py`, `tests/unit/gateways/test_s3_multipart.py`, `tests/unit/gateways/test_s3_objects.py`, `tests/unit/gateways/test_s3_write_paths.py`, `tests/unit/transfers/pack/test_pack_raw_upload.py`, `tests/unit/integrations/test_git_lfs_agent.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_lifecycle.py`, `tests/unit/api/test_async_http2_retry.py`, `tests/unit/test_async_client.py`, `tests/unit/integrations/mcp/test_mcp_server_tools.py` |
| `tests/regression/test_expansion_modules.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/observability/test_observability.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_extraction_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/regression/test_fail_safe_followups.py` | `tests/unit/jobs/test_error_summary_scrubbing.py`, `tests/unit/transfers/test_bandwidth_limiter.py`, `tests/unit/transfers/test_sync_hash_cache.py`, `tests/unit/transfers/test_sync_push_vanished_files.py`, `tests/unit/jobs/test_journal_state_validation.py`, `tests/unit/controlplane/test_audit_log_concurrency.py`, `tests/unit/controlplane/test_controlplane_principal_store.py`, `tests/unit/integrations/mcp/test_mcp_client_lifecycle.py`, `tests/unit/integrations/mcp/test_mcp_launcher_http_policy.py` |
| `tests/regression/test_low_severity_findings.py` | `tests/unit/cli/test_cli_surface_guards.py`, `tests/unit/transfers/test_archive_integrity_and_targets.py`, `tests/unit/client/test_public_private_toggle.py`, `tests/unit/transfers/test_pack_chunk_size_floor.py`, `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/gateways/test_s3_auth_env.py` |
| `tests/regression/test_optional_dependency_edges.py` | `tests/unit/controlplane/test_controlplane_rbac.py`, `tests/unit/integrations/mcp/test_mcp_scope_approval.py`, `tests/unit/jobs/test_backup_job_spec.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/plugins/test_plugin_sdk.py`, `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/transfers/test_envelope.py`, `tests/unit/test_extraction_hardening.py`, `tests/unit/webui/test_webui_health.py` |
| `tests/regression/test_package_boundary_coverage.py` | `tests/unit/api/test_dedup_clone_branches.py`, `tests/unit/api/test_transport_session_lease.py`, `tests/unit/authentication/test_provider_branches.py`, `tests/unit/client/test_client_convenience_methods.py`, `tests/unit/cli/test_cli_engine_supervisor_skill_branches.py`, `tests/unit/skill/test_skill_helper_scripts.py`, `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/jobs/test_download_queue_drain_failures.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py`, `tests/unit/integrations/mcp/test_mcp_policy_and_server_branches.py`, `tests/unit/authentication/test_token_provider_branches.py`, `tests/unit/jobs/test_download_queue_drain_success.py`, `tests/unit/jobs/test_reconcile_paged_branches.py`, `tests/unit/transfers/test_archive_plain_roundtrip.py`, `tests/unit/transfers/download/test_download_worker_fallback_branches.py`, `tests/unit/transfers/test_pack_upload_failure_branches.py`, `tests/unit/transfers/test_stream_upload_no_link.py`, `tests/unit/transfers/test_sync_paged_and_collision_branches.py`, `tests/unit/transfers/test_upload_tree_parallel_branches.py` |
| `tests/regression/test_queue_journal_mcp_status.py` | `tests/unit/jobs/test_download_queue_bounds.py`, `tests/unit/integrations/mcp/test_mcp_policy_boundaries.py`, `tests/unit/test_package.py` |
| `tests/regression/test_remediation_hardening.py` | `tests/unit/cli/test_keygen_key_file_hardening.py`, `tests/unit/transfers/test_crypto_argon2id_backend.py`, `tests/unit/transfers/test_archive_seekable_zstd_index.py`, `tests/unit/transfers/test_archive_extraction_hardening.py` |
| `tests/regression/test_runtime_lock_queue_journal_branches.py` | `tests/unit/filesystem/store/test_runtime_lock_branches.py`, `tests/unit/jobs/test_download_queue_drain_failures.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py`, `tests/unit/integrations/mcp/test_mcp_policy_and_server_branches.py` |
| `tests/regression/test_sdk_cli_tui.py` | `tests/unit/test_package.py`, `tests/unit/client/test_client_transfer_wrappers.py`, `tests/unit/cli/test_command_handlers.py`, `tests/unit/cli/test_tui_snapshot.py` |
| `tests/regression/test_sdk_i18n_output_mcp.py` | `tests/unit/i18n/test_i18n.py`, `tests/unit/cli/presentation/test_output.py`, `tests/unit/cli/test_batch_refresh_links.py`, `tests/unit/integrations/mcp/test_mcp_server_version.py` |
| `tests/unit/cli/test_v030_handlers.py` | `tests/unit/cli/test_command_handlers.py` |
| `tests/unit/jobs/test_jobs_resilience_and_integrity.py` | `tests/unit/jobs/test_watcher.py`, `tests/unit/jobs/test_scheduler.py`, `tests/unit/jobs/test_webhooks.py`, `tests/unit/jobs/test_sqlite_journal_branches.py`, `tests/unit/jobs/test_reconcile_upload_job_branches.py` |
| `tests/unit/storage/test_storage_list_and_retention.py` | `tests/unit/storage/test_storage_base_and_local.py`, `tests/unit/storage/test_webdav_storage.py`, `tests/unit/storage/test_sftp_storage.py`, `tests/unit/storage/test_s3_storage.py`, `tests/unit/jobs/test_backup_spec_storage.py`, `tests/unit/plugins/test_plugin_sdk.py` |
| `tests/unit/test_async_client_http2.py` | `tests/unit/api/test_async_http2_retry.py`, `tests/unit/test_async_client.py` |
| `tests/unit/test_diagnostics_export_report.py` | `tests/unit/test_diagnostics.py` |
| `tests/unit/test_lazy_top_level_import.py` | `tests/unit/test_package.py` |
| `tests/unit/test_top_level_exports.py` | `tests/unit/test_package.py` |
| `tests/unit/transfers/test_transfer_engines.py` | `tests/unit/transfers/test_fastcdc.py`, `tests/unit/transfers/test_pack_direct_unpack.py`, `tests/unit/transfers/test_pack_direct_unpack_failures.py`, `tests/unit/transfers/test_pack_upload_and_inspect.py`, `tests/unit/transfers/test_archive_engine.py`, `tests/unit/transfers/test_repo_engine.py`, `tests/unit/transfers/test_download_worker_segments.py`, `tests/unit/transfers/download/test_download_mixin.py`, `tests/unit/transfers/test_sync_engine.py` |
| `tests/unit/transfers/test_transfer_engines_boundary_coverage.py` | `tests/unit/transfers/download/test_segmented_download_worker_branches.py`, `tests/unit/transfers/test_upload_plan_filters.py`, `tests/unit/transfers/test_upload_regions_fallback.py`, `tests/unit/transfers/test_crypto_boundary_branches.py`, `tests/unit/transfers/test_archive_boundary_branches.py`, `tests/unit/transfers/test_pack_boundary_branches.py`, `tests/unit/transfers/test_stream_io_boundary_branches.py`, `tests/unit/transfers/test_sync_boundary_branches.py`, `tests/unit/transfers/test_upload_tree_boundary_branches.py`, `tests/unit/cli/test_extended_cli_boundary_branches.py` |
| `tests/unit/transfers/test_transfer_retry_sync_pack.py` | `tests/unit/transfers/test_retry_policy.py`, `tests/unit/transfers/test_stream_io_retry.py`, `tests/unit/transfers/test_archive_retry.py`, `tests/unit/transfers/test_sync_remote_copies.py`, `tests/unit/transfers/test_pack_fallback_healing.py` |

Các mục trong `CHANGELOG.md` cũ hơn `0.2.3 beta thử nghiệm 5` giữ đường dẫn của bản phát hành đó.

### Module tách lại theo tính năng

Mười module từ `400` dòng trở lên bị thu gọn: tám tách theo tính năng, và hai chuyển khối lớn
nhất vào một module helper. Test double dùng chung của các module mới chuyển sang
`tests/support/` (`download_queue.py`, `mcp_server.py`, `webdav.py`, cùng các helper pack trong
`pack_manifest.py`), và các danh sách golden của hợp đồng bố cục chuyển sang
`tests/contract/layout/golden.py`.

| Module after the first split | Current modules |
|---|---|
| `tests/security/test_queue_hardening.py` | `test_queue_hardening.py`, `test_queue_process_isolation.py`, `test_queue_crash_consistency.py` |
| `tests/unit/cli/test_cli_error_reporting.py` | `test_cli_error_reporting.py`, `tests/unit/cli/supervisor/test_supervisor_stderr_reporting.py`, `tests/unit/api/test_transport_replay_policy.py` |
| `tests/unit/gateways/test_http_stream.py` | `test_http_stream.py`, `test_http_gateway.py` |
| `tests/unit/gateways/test_s3.py` | `test_s3_objects.py`, `test_s3_write_paths.py`, `test_s3_multipart.py`, `test_s3_access_control.py` |
| `tests/unit/integrations/mcp/test_mcp_resource_access.py` | `test_mcp_resource_access.py`, `test_mcp_launcher_limits.py`, `test_mcp_download_cleanup.py` |
| `tests/unit/jobs/test_backup_spec_naming_and_drill.py` | `test_backup_spec_naming_and_drill.py`, `test_backup_spec_name_safety.py` |
| `tests/unit/test_async_client.py` | `test_async_client.py`, `tests/unit/api/test_async_http2_retry.py` |
| `tests/unit/transfers/test_pack_engine.py` | `test_pack_upload_and_inspect.py`, `test_pack_direct_unpack.py`, `test_pack_direct_unpack_failures.py` |
| `tests/unit/storage/test_webdav_storage.py` | `test_webdav_storage.py` (the in-memory DAV session moved to `tests/support/webdav.py`) |
| `tests/contract/layout/test_tests_layout.py` | `test_tests_layout.py` (the golden lists moved to `golden.py`) |


## 5. Module runtime tách thành package sau `0.2.3 beta thử nghiệm 5`

Mọi runtime module từ `400` dòng trở lên thành package, cùng chín module nhỏ hơn có kích thước
hoặc trách nhiệm trộn khiến chúng khó review (`api/contents.py`, `cli/profiles.py`,
`cli/supervisor.py`, `cli/v030_handlers.py`, `controlplane/__init__.py`, `filesystem/store.py`,
`i18n.py`, `jobs/journal.py` và `transfers/upload_tree.py`, vốn bị lượt cải thiện hiệu năng đẩy
lên `422` dòng). Façade (`__init__.py`) re-export mọi tên công khai mà module cũ expose, nên
đường dẫn import và truy cập attribute không đổi; các tên stdlib, typing và bên thứ ba đã import
không còn được re-export, và test tự patch chính module đã import. Ngoại lệ là `client`,
`controlplane` và `i18n`, mã của chính chúng vẫn dùng import kiểu như vậy (`client`: `os`, `Any`,
`Optional`, `Union`; `controlplane`: `11` tên; `i18n`: `os`, `re` và bốn tên typing).
Số dòng là hiện tại.

| `0.2.3 beta thử nghiệm 5` path (lines) | Current package parts (lines) |
|---|---|
| `src/gofile_tool/api/contents.py` (304) | `src/gofile_tool/api/contents/`: `__init__.py` (16), `content.py` (192), `options.py` (144) |
| `src/gofile_tool/api/transport.py` (449) | `src/gofile_tool/api/transport/`: `__init__.py` (27), `client.py` (303), `config.py` (95), `response.py` (134) |
| `src/gofile_tool/cli/command_help.py` (795) | `src/gofile_tool/cli/command_help/`: `__init__.py` (27), `api.py` (168), `sections.py` (176), `usage.py` (111), `usage_advanced.py` (71), `usage_service.py` (92), `usage_transfer.py` (119), `tables.py` (162) |
| `src/gofile_tool/cli/engine.py` (456) | `src/gofile_tool/cli/engine/`: `__init__.py` (34), `runner.py` (302), `tokens.py` (113), `validation.py` (66) |
| `src/gofile_tool/cli/extended_commands.py` (643) | `src/gofile_tool/cli/extended_commands/`: `__init__.py` (24), `dispatch.py` (274), `handlers.py` (228), `schema.py` (182) |
| `src/gofile_tool/cli/parser.py` (686) | `src/gofile_tool/cli/parser/`: `__init__.py` (27), `build.py` (178), `options.py` (155), `spec.py` (71), `transfer.py` (104), `transfer_crypto.py` (52), `transfer_service.py` (118), `transfer_upload.py` (95) |
| `src/gofile_tool/cli/profiles.py` (300) | `src/gofile_tool/cli/profiles/`: `__init__.py` (20), `arguments.py` (71), `cli.py` (105), `model.py` (151) |
| `src/gofile_tool/cli/supervisor.py` (308) | `src/gofile_tool/cli/supervisor/`: `__init__.py` (22), `entry.py` (158), `process.py` (79), `worker.py` (104) |
| `src/gofile_tool/cli/v030_handlers.py` (381) | `src/gofile_tool/cli/command_handlers/`: `__init__.py` (19), `lifecycle.py` (84), `security.py` (133), `serve.py` (123), `transfers.py` (91) |
| `src/gofile_tool/client.py` (516) | `src/gofile_tool/client/`: `__init__.py` (95), `content.py` (96), `jobs.py` (72), `pack.py` (169), `protocol.py` (24), `repo.py` (108), `sync.py` (83) |
| `src/gofile_tool/controlplane/__init__.py` (369) | `src/gofile_tool/controlplane/`: `__init__.py` (191), `audit.py` (212) |
| `src/gofile_tool/filesystem/store.py` (332) | `src/gofile_tool/filesystem/store/`: `__init__.py` (19), `locks.py` (97), `store.py` (253) |
| `src/gofile_tool/gateways/s3.py` (571) | `src/gofile_tool/gateways/s3/`: `__init__.py` (30), `auth.py` (67), `context.py` (25), `gateway.py` (64), `handler.py` (84), `multipart.py` (130), `objects.py` (63), `read.py` (133), `write.py` (125) |
| `src/gofile_tool/i18n.py` (385) | `src/gofile_tool/i18n/`: `__init__.py` (89), `catalog.py` (276), `segments.py` (40) |
| `src/gofile_tool/integrations/mcp/server.py` (546) | `src/gofile_tool/integrations/mcp/server/`: `__init__.py` (42), `context.py` (37), `factory.py` (217), `limits.py` (27), `models.py` (53), `resources.py` (56), `tools_local.py` (60), `tools_remote.py` (138), `tools_repo.py` (59), `tools_upload.py` (112) |
| `src/gofile_tool/jobs/backup_spec.py` (594) | `src/gofile_tool/jobs/backup_spec/`: `__init__.py` (47), `drill.py` (90), `model.py` (156), `naming.py` (171), `storage.py` (223) |
| `src/gofile_tool/jobs/download_queue.py` (435) | `src/gofile_tool/jobs/download_queue/`: `__init__.py` (34), `__main__.py` (5), `cli.py` (111), `execute.py` (49), `model.py` (116), `queue.py` (210) |
| `src/gofile_tool/jobs/journal.py` (306) | `src/gofile_tool/jobs/journal/`: `__init__.py` (16), `api.py` (80), `json.py` (66), `sqlite.py` (297) |
| `src/gofile_tool/jobs/temp_downloads.py` (490) | `src/gofile_tool/jobs/temp_downloads/`: `__init__.py` (30), `__main__.py` (5), `common.py` (9), `limiter.py` (57), `parser.py` (199), `runner.py` (249) |
| `src/gofile_tool/transfers/archive.py` (1019) | `src/gofile_tool/transfers/archive/`: `__init__.py` (59), `build.py` (194), `common.py` (18), `download.py` (97), `extract.py` (67), `member.py` (273), `sync_batch.py` (54), `tar_object.py` (369), `tar_safety.py` (49), `upload.py` (148) |
| `src/gofile_tool/transfers/crypto.py` (510) | `src/gofile_tool/transfers/crypto/`: `__init__.py` (48), `common.py` (27), `files.py` (98), `keys.py` (137), `ranges.py` (111), `stream.py` (218) |
| `src/gofile_tool/transfers/download_worker.py` (576) | `src/gofile_tool/transfers/download_worker/`: `__init__.py` (27), `common.py` (6), `http.py` (159), `segmented.py` (225), `transfer.py` (235) |
| `src/gofile_tool/transfers/envelope.py` (414) | `src/gofile_tool/transfers/envelope/`: `__init__.py` (43), `common.py` (8), `files.py` (115), `keys.py` (139), `stream.py` (185) |
| `src/gofile_tool/transfers/pack.py` (1178) | `src/gofile_tool/transfers/pack/`: `__init__.py` (61), `common.py` (3), `direct.py` (255), `download.py` (195), `inspect.py` (140), `limits.py` (5), `manifest.py` (121), `upload.py` (301), `transport.py` (242) |
| `src/gofile_tool/transfers/repo.py` (649) | `src/gofile_tool/transfers/repo/`: `__init__.py` (51), `backup.py` (226), `check.py` (69), `common.py` (50), `fastcdc.py` (106), `objects.py` (64), `restore.py` (159), `snapshots.py` (92) |
| `src/gofile_tool/transfers/sync.py` (571) | `src/gofile_tool/transfers/sync/`: `__init__.py` (34), `common.py` (3), `pull.py` (154), `push.py` (258), `tree.py` (187) |
| `src/gofile_tool/transfers/upload_tree.py` (399) | `src/gofile_tool/transfers/upload_tree/`: `__init__.py` (33), `common.py` (53), `job.py` (96), `ledger.py` (106), `parallel.py` (111), `prepare.py` (141), `sequential.py` (48), `state.py` (48) |

Module thêm sau khi tách không có hàng: `src/gofile_tool/transfers/pool.py` (`31` dòng).
