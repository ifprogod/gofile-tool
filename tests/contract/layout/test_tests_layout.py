"""Layout contract for `tests/`: exact membership, package chain, naming, and mirrors.

`MEMBERSHIP` is the golden list of every test module per group. Adding, moving, or renaming a
test is a layout change: update this contract in the same commit.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / "tests"
RUNTIME = ROOT / "src" / "gofile_tool"

# Every test module, keyed by its directory below `tests/`.
MEMBERSHIP: dict[str, tuple[str, ...]] = {
    "contract/docs": (
        "test_docs_contract.py",
        "test_docs_guard.py",
        "test_examples.py",
        "test_pypi_badge_links.py",
        "test_type_docs_scope.py",
    ),
    "contract/layout": (
        "test_repo_layout.py",
        "test_tests_layout.py",
    ),
    "contract/release": (
        "test_release_artifacts.py",
        "test_release_provenance.py",
        "test_release_sbom.py",
        "test_release_version.py",
        "test_reproducible_sdist.py",
        "test_supply_chain_pins.py",
    ),
    "contract/security": (
        "test_container_security_updates.py",
        "test_docker_context.py",
        "test_security_waivers.py",
    ),
    "contract/tooling": (
        "test_ci_actions.py",
        "test_developer_workflow.py",
        "test_generated_report_hygiene.py",
        "test_local_profile.py",
        "test_maintenance_tools.py",
        "test_proxy_environment_isolation.py",
        "test_py39_compatibility.py",
        "test_quality_locks.py",
        "test_type_gate.py",
    ),
    "integration": (
        "test_broken_pipe.py",
        "test_http.py",
        "test_live_smoke_contract.py",
        "test_local_benchmark.py",
        "test_management_wire.py",
        "test_mcp.py",
        "test_sigterm_cleanup.py",
        "test_simulator.py",
        "test_streaming_benchmark.py",
        "test_upload_tree_http.py",
        "test_watchdog.py",
        "test_watchdog_tree_native.py",
    ),
    "regression": (
        "test_architecture_upgrades.py",
        "test_async_tui_audit_diagnostics.py",
        "test_coverage_completion.py",
        "test_ecosystem_modules.py",
        "test_expansion_modules.py",
        "test_fail_safe_followups.py",
        "test_low_severity_findings.py",
        "test_optional_dependency_edges.py",
        "test_package_boundary_coverage.py",
        "test_queue_journal_mcp_status.py",
        "test_remediation_hardening.py",
        "test_sdk_cli_tui.py",
        "test_sdk_i18n_output_mcp.py",
    ),
    "security": (
        "test_docker_seccomp.py",
        "test_download_argument_preflight.py",
        "test_download_queue.py",
        "test_download_validation_budget.py",
        "test_filesystem_boundaries.py",
        "test_local_diagnostics.py",
        "test_numeric_configuration.py",
        "test_planning_limit_types.py",
        "test_properties.py",
        "test_queue_hardening.py",
        "test_recovery_deadline_and_journal.py",
        "test_recovery_policy_adversarial.py",
        "test_resume_preflight.py",
        "test_storage_chaos.py",
        "test_storage_security.py",
        "test_store_mode_semantics.py",
        "test_token_export_safety.py",
        "test_windows_unicode_devices.py",
    ),
    "unit": ("test_i18n.py",),
    "unit/api": (
        "test_api_status_redaction.py",
        "test_management.py",
        "test_network_probe.py",
        "test_transport.py",
        "test_transport_error_classification.py",
        "test_transport_retry_jitter.py",
    ),
    "unit/authentication": (
        "test_auth.py",
        "test_auth_mode_defaults.py",
        "test_browser_hash_redaction.py",
        "test_browser_worker_fake.py",
    ),
    "unit/cli": (
        "test_cli.py",
        "test_cli_error_reporting.py",
        "test_cli_expansion_commands.py",
        "test_cli_failure_paths.py",
        "test_cli_option_policy.py",
        "test_cli_profiles.py",
        "test_command_help.py",
        "test_dispatch_policy_seams.py",
        "test_dry_run_scope.py",
    ),
    "unit/cli/engine": (
        "test_auth_workflows.py",
        "test_engine_structure.py",
        "test_expiry_confirmation.py",
        "test_listing_options.py",
        "test_schema.py",
        "test_search_time_filters.py",
        "test_token_close_failure.py",
    ),
    "unit/cli/presentation": (
        "test_cli_presentation.py",
        "test_output.py",
        "test_terminal_customization.py",
    ),
    "unit/cli/supervisor": (
        "test_subprocess_security_contract.py",
        "test_supervisor_unit.py",
        "test_supervisor_windows_adapters.py",
        "test_termination_guard.py",
    ),
    "unit/client": (
        "test_account_contract.py",
        "test_content_boundaries.py",
        "test_content_child_ids.py",
        "test_content_pagination_conflicts.py",
        "test_content_pagination_terminal.py",
        "test_content_pagination_totals.py",
        "test_content_pagination_types.py",
        "test_contents.py",
        "test_management_password.py",
        "test_pagination_policy_seams.py",
        "test_public_preflight.py",
        "test_root_file_metadata.py",
        "test_worker_boundaries.py",
    ),
    "unit/controlplane": ("test_controlplane_cross_process.py",),
    "unit/filesystem": (
        "test_locks_windows_adapter.py",
        "test_paths.py",
        "test_paths_unsafe_remote_names.py",
    ),
    "unit/filesystem/store": (
        "test_store_close_failures.py",
        "test_store_fd_failures.py",
        "test_store_invalid_mode.py",
        "test_store_primary_errors.py",
        "test_store_walk_close_failures.py",
    ),
    "unit/gateways": ("test_gateway_streaming_get.py",),
    "unit/integrations": (
        "test_git_lfs_pagination.py",
        "test_git_lfs_real_agent.py",
    ),
    "unit/integrations/mcp": (
        "test_mcp_launcher_preflight.py",
        "test_mcp_resource_access.py",
        "test_mcp_scopes.py",
    ),
    "unit/jobs": (
        "test_backup_spec_naming_and_drill.py",
        "test_backup_spec_storage.py",
        "test_jobs_resilience_and_integrity.py",
        "test_temp_downloads.py",
        "test_upload_jobs.py",
    ),
    "unit/storage": ("test_storage_list_and_retention.py",),
    "unit/transfers": (
        "test_aimd_pacing.py",
        "test_crypto_header_authentication.py",
        "test_refresh_metadata_types.py",
        "test_repo_encrypted_metadata.py",
        "test_transfer_engines.py",
        "test_transfer_engines_boundary_coverage.py",
        "test_transfer_faults.py",
        "test_transfer_primitives.py",
        "test_transfer_retry_sync_pack.py",
        "test_transfer_safety.py",
        "test_upload_plan.py",
        "test_upload_regions.py",
    ),
    "unit/transfers/download": (
        "test_download_close_failures.py",
        "test_download_directory_collisions.py",
        "test_download_md5_type.py",
        "test_download_partial_disappears.py",
        "test_download_policy_seams.py",
        "test_download_range_length.py",
        "test_download_resume.py",
        "test_download_structure.py",
        "test_download_unidentified_resume.py",
    ),
    "unit/transfers/upload": (
        "test_upload_checksum_types.py",
        "test_upload_optional_link_types.py",
        "test_upload_policy_seams.py",
        "test_upload_response_schema.py",
        "test_upload_response_size.py",
        "test_upload_streaming.py",
    ),
    "unit/webui": ("test_webui_token_hardening.py",),
}

# Directories below `tests/` that hold helpers instead of test modules.
HELPERS: dict[str, tuple[str, ...]] = {
    "fixtures": ("__init__.py", "proxy.py", "service.py"),
    "support": ("__init__.py", "http.py", "lfs_agent.py"),
}

# Directories that only group other directories.
GROUP_ONLY = {"contract", "unit"}

# Pre-0.3.4 paths that must not come back (the map lives in docs/development/layout-map.md).
BANNED_REFERENCES = re.compile(
    r"tests[/.]unit[/.]test_v0\d\d_|tests[/.]unit[/.]test_wave|tests[/.]platform|"
    r"OPERATIONS_AND_QUEUE|test_windows_adapters_fake"
)
# Opaque file names: version stamps, waves, and filler words are not descriptions.
OPAQUE_NAMES = re.compile(
    r"^test_(?:v\d{3}_.+|wave\d.*|gap_fill\d*|misc|stuff|temp\d*|d_batch|batch\d*)$"
)
SCAN_FILES = (
    ".dockerignore",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    "CONTRIBUTING.md",
    "Dockerfile",
    "MANIFEST.in",
    "README.en.md",
    "README.md",
    "SECURITY.md",
    "pyproject.toml",
    "setup.cfg",
)
SCAN_DIRS = (
    ".github",
    "LICENSES",
    "constraints",
    "docker",
    "docs",
    "examples",
    "skills",
    "src",
    "tests",
    "tools",
    "typings",
)
# The two layout documents name the pre-0.3.4 paths on purpose.
LAYOUT_DOCS = (
    ROOT / "docs/development/layout-map.md",
    ROOT / "docs/development/workspace.md",
)


def _directories() -> list[Path]:
    return sorted(p for p in TESTS.rglob("*") if p.is_dir() and "__pycache__" not in p.parts)


def _source_files() -> list[Path]:
    files = [ROOT / name for name in SCAN_FILES]
    for name in SCAN_DIRS:
        files.extend(sorted((ROOT / name).rglob("*")))
    return [
        path
        for path in files
        if path.is_file()
        and "__pycache__" not in path.parts
        and "egg-info" not in path.as_posix()
        and path.suffix not in {".pyc", ".svg"}
    ]


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    return [name for name in modules if name.split(".")[0] in {"tests", "tools", "examples"}]


def test_group_membership_is_exact() -> None:
    actual: dict[str, set[str]] = {}
    for path in TESTS.rglob("test_*.py"):
        actual.setdefault(path.parent.relative_to(TESTS).as_posix(), set()).add(path.name)
    expected = {group: set(names) for group, names in MEMBERSHIP.items()}
    assert actual == expected, "update MEMBERSHIP in this contract"


def test_no_stray_entry_below_tests() -> None:
    allowed_dirs = set(MEMBERSHIP) | set(HELPERS) | GROUP_ONLY
    stray: list[str] = []
    for directory in [TESTS, *_directories()]:
        group = directory.relative_to(TESTS).as_posix()
        allowed_files = (
            {"__init__.py", "conftest.py"}
            | set(MEMBERSHIP.get(group, ()))
            | set(HELPERS.get(group, ()))
        )
        for entry in sorted(directory.iterdir()):
            if entry.is_dir():
                if entry.name == "__pycache__":
                    continue
                if entry.relative_to(TESTS).as_posix() not in allowed_dirs:
                    stray.append(f"{group}/{entry.name}/")
            elif entry.name not in allowed_files:
                stray.append(f"{group}/{entry.name}")
    assert stray == []


def test_every_directory_is_a_non_empty_package() -> None:
    for directory in [TESTS, *_directories()]:
        assert (directory / "__init__.py").is_file(), directory
        assert [p.name for p in directory.iterdir() if p.name != "__pycache__"], directory


def test_every_mirror_directory_has_tests() -> None:
    for group, names in MEMBERSHIP.items():
        assert names, group
        assert sorted(p.name for p in (TESTS / group).glob("test_*.py")) == sorted(names)


def test_unit_layout_mirrors_the_runtime_package() -> None:
    unit = TESTS / "unit"
    for entry in sorted(unit.iterdir()):
        if entry.name == "__pycache__":
            continue
        if entry.is_dir():
            package = RUNTIME / entry.name
            assert package.is_dir() or package.with_suffix(".py").is_file(), entry
            for sub in sorted(entry.iterdir()):
                if sub.is_dir() and sub.name != "__pycache__":
                    assert (package / f"{sub.name}.py").is_file() or (
                        package / sub.name
                    ).is_dir(), sub
        elif entry.name.startswith("test_"):
            module = entry.stem[len("test_") :]
            assert (RUNTIME / f"{module}.py").is_file(), entry


def test_test_module_names_are_descriptive_and_unique() -> None:
    names = sorted(path.name for path in TESTS.rglob("test_*.py"))
    assert [name for name in names if OPAQUE_NAMES.match(name)] == []
    assert len(names) == len(set(names))


def test_first_party_test_imports_resolve() -> None:
    unresolved: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        for module in _imported_modules(path):
            target = ROOT.joinpath(*module.split("."))
            if not (target.with_suffix(".py").is_file() or target.is_dir()):
                unresolved.append(f"{path.relative_to(ROOT)}: {module}")
    assert unresolved == []


def test_no_pre_restructure_path_survives() -> None:
    hits: list[str] = []
    for path in _source_files():
        if path in (*LAYOUT_DOCS, Path(__file__)):
            continue
        match = BANNED_REFERENCES.search(path.read_text(encoding="utf-8"))
        if match:
            hits.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
    assert hits == []
