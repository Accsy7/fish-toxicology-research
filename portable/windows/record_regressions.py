"""Retain public, synthetic regression counts and timings alongside the candidate."""
import json
import os
from pathlib import Path
import re
import sys

if (os.name!="nt" or not __debug__ or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("FISH_ISOLATED_LIBRARY_QA")!="1"):
    raise SystemExit("GitHub-hosted Windows checks only.")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop"))
from store_v2 import VERSION

directory=Path(os.environ["RUNNER_TEMP"])
log=(directory/"regressions.log").read_text("utf-8-sig")
summary,=re.findall(r"^Ran ([0-9]+) tests? in ([0-9.]+)s\s*$",log,re.M)
assert re.search(r"^OK\s*$",log,re.M) and int(summary[0])>0
# Save only public test identifiers and fixed metrics, never the raw log.
checks=sorted(re.findall(r"^(test_[a-z0-9_]+) \(test_[\w.]+\)",log,re.M))
required={
    "test_metadata_timeout_retries_only_the_same_header",
    "test_metadata_rejects_denial_tls_and_changed_inputs",
    "test_metadata_retry_respects_limits_and_does_not_hide_failure",
    "test_file_pages_resolve_visible_files_only_and_keep_exact_global_filters",
    "test_tied_sort_order_and_native_paging_match_streamed_export",
    "test_refuse_cross_library_binding_even_when_all_foreign_keys_exist",
    "test_lost_restore_selector_never_falls_back_to_the_old_database",
    "test_management_backup_only_publishes_complete_pairs_and_preserves_other_writers",
    "test_management_backup_keeps_one_snapshot_during_live_commits",
    "test_management_restore_rejects_missing_mixed_or_invalid_descriptor",
    "test_failed_selector_publication_preserves_original_and_allows_retry",
    "test_transient_management_locks_do_not_repeat_worker_effects",
    "test_validator_only_first_download_rejects_a_changed_block_before_pinning",
    "test_pinned_mirror_survives_retirement_and_resumes_without_repeating_intact_blocks",
    "test_no_range_mirror_cycle_and_no_mixed_unchecked_output",
    "test_proxy_auth_tls_dns_and_connect_errors_are_distinct_and_private",
    "test_tls_failure_in_body_never_rotates_to_a_mirror",
    "test_torn_range_header_requires_a_matching_local_checkpoint_or_empty_part",
    "test_restoration_rechecks_early_members_after_last_binding",
    "test_handoff_is_optional_private_and_bound_to_the_selected_backup",
    "test_handoff_preserves_multiplicity_coverage_and_component_boundaries",
    "test_incomplete_or_duplicate_readbacks_cannot_confirm_recovery",
    "test_shared_member_survives_restore_and_export",
    "test_open_backup_requires_a_confirmed_directory",
    "test_local_path_checks_the_volume_and_every_name_before_io",
    "test_unplugged_backup_before_queue_and_before_first_write",
    "test_historical_file_export_keeps_the_selected_copy_and_does_not_activate_it",
    "test_maximum_compact_selection_fits_without_relaxing_unrelated_input_limits",
}
assert required.issubset(checks),required.difference(checks)


def metric(key):
    line,=re.findall("^"+key+r" (\{.+\})$",log,re.M)
    return json.loads(line)


block=metric("BLOCK_METRICS")
assert block["block"]==4194304 and block["bytes"]==50331652
assert [r["limit"] for r in block["runs"]]==[1,4]
for run in block["runs"]:
    assert len(run["sample_seconds"])==3 and sorted(run["sample_seconds"])[1]==run["seconds"]>0
    assert 1<=run["peak"]<=run["limit"] and run["repeat_requests"]==0 and run["requests"]==13
record=dict(schema=1,version=VERSION,commit=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],
            synthetic=True,private_library_accepted=False,scope="Windows source checks and loopback HTTP",
            passed=True,tests=int(summary[0]),seconds=float(summary[1]),required=sorted(required),
            transfer=block,cached_reads=metric("QUERY_METRICS"),loopback=metric("LOOPBACK_METRICS"))
(directory/"regression.json").write_text(json.dumps(record,indent=2)+"\n","utf8")
print("DESKTOP_REGRESSION",record["tests"],"passed with loopback transfer timings")
