"""Complete missing healthy process blocks without rewriting a failed campaign."""
import copy
from collections import Counter, defaultdict
from pathlib import Path

from experiments import collection_campaign as campaign
from experiments.protocol import REPO, build_plan, digest, load_config

# These reviewed changes affect quality, admission, completion provenance and
# tests. Runtime application/engine/protocol/feature sources are never exempted.
COMPATIBLE_CHANGES = {
    "experiments/archive.py", "experiments/balanced_design.py",
    "experiments/collection_campaign.py", "experiments/campaign_processing.py",
    "experiments/balanced_completion.py", "scripts/collection_campaign.py",
    "experiments/tests/test_archive_quality.py", "experiments/tests/test_balanced_collection.py",
    "experiments/tests/test_balanced_completion.py", "experiments/tests/test_collection_campaign.py",
}
REVIEW_REASON = "First failed fresh capture is replaced with its complete process block; immutable parent and all earlier accepted blocks are retained"


def definition(parent, deep=False):
    parent = campaign.campaign_path(parent)
    plan = campaign.verify_plan(parent)
    campaign.require(plan.get("recipe_version") == 3 and plan["profile"] == "balanced-healthy" and
        plan["repeats"] == 1 and "completion_of" not in plan, "Completion needs one original balanced healthy day")
    state = campaign.read(parent / "state.json")
    campaign.require(state["status"] == "failed" and not state.get("active_run_path"), "Parent must be a sealed inactive failure")
    hashes = campaign.read(parent / "state-seal.json")["files_sha256"]
    campaign.require(set(hashes) == campaign.metadata_files(state) and all(
        (parent / name).resolve().is_relative_to(parent) and campaign.file_hash(parent / name) == value
        for name, value in hashes.items()), "Parent metadata checksum mismatch")
    attempted = state["sessions"]
    accepted = attempted[:-1]
    campaign.require(accepted and len(accepted) % 2 == 0 and len(attempted) < len(plan["design"]) and
        all(r["passed"] for r in accepted) and not attempted[-1]["passed"] and attempted[-1]["condition"] == "fresh",
        "Parent must stop at its first failed fresh capture after complete accepted blocks")
    campaign.require([r["ordinal"] for r in attempted] == list(range(1,len(attempted)+1)) and
        all(all(row[key] == value for key,value in plan["design"][i].items()) for i,row in enumerate(attempted)),
        "Parent prefix differs from its design")
    if deep:
        campaign.require(campaign.verify_campaign(parent)["integrity_passed"], "Parent integrity failed")
    missing = plan["design"][len(accepted):]
    rows = [{**copy.deepcopy(row), "ordinal": i, "original_ordinal": row["ordinal"]} for i,row in enumerate(missing,1)]
    for index in range(0,len(rows),2):
        a,b = rows[index:index+2]
        campaign.require((a["condition"],b["condition"]) == ("fresh","continuing") and
            a["lifecycle_block"] == b["lifecycle_block"] and a["role"] == b["role"], "Missing block is incomplete or crosses roles")
    link = {"campaign_path": str(parent), "files_sha256": {name: campaign.file_hash(parent / name)
        for name in ("campaign.json","state.json","state-seal.json")},
        "accepted_ordinals": [r["ordinal"] for r in accepted], "replacement_ordinals": [r["ordinal"] for r in missing],
        "excluded_failed_ordinal": attempted[-1]["ordinal"], "review_reason": REVIEW_REASON,
        "parent_rewritten": False, "workload_policy": "Original missing request plans; new run identities and process lifecycles"}
    return plan,rows,link


def source_compatibility(original, current):
    before,after = original["files_sha256"],current["files_sha256"]
    changes = {name: {"capture_sha256": before.get(name), "completion_sha256": after.get(name)}
        for name in sorted(set(before)|set(after)) if before.get(name) != after.get(name)}
    campaign.require(set(changes) <= COMPATIBLE_CHANGES, "Unreviewed source change prevents completion cohort compatibility")
    return {"schema": "bank-balanced-source-compatibility/1.0", "parent_fingerprint": original["fingerprint"],
        "completion_fingerprint": current["fingerprint"], "reviewed_file_changes": changes,
        "application_engine_protocol_and_feature_sources_unchanged": True,
        "operational_configs_and_request_plans_must_match": True,
        "all_runtime_images_must_match": True, "python_runtime_must_match": True,
        "scope": "Only this linked healthy-day completion; no general permission to mix source cohorts"}


def verify_definition(plan):
    original,rows,link = definition(plan["completion_of"]["campaign_path"])
    campaign.require(plan["completion_of"] == link, "Completion parent binding changed")
    campaign.require(plan.get("recipe_version") == 3 and plan["profile"] == original["profile"] and
        plan["seed"] == original["seed"] and plan["repeats"] == original["repeats"] and
        plan["collection_day"] == original["collection_day"], "Completion recipe differs from its parent")
    campaign.require(plan["runtime"] == original["runtime"], "Completion Python/package runtime differs from parent")
    campaign.require(plan["source_compatibility"] == source_compatibility(original["source"],plan["source"]), "Source compatibility evidence differs")
    # Preserve every operational config field, not just the approximate cell.
    for row in rows:
        old = load_config(Path(link["campaign_path"]) / f"session-{row['original_ordinal']:03d}.json")
        new = campaign.config_for(row,"new-process-namespace",plan["profile"])
        campaign.require(set(new) == set(old)|{"collection_original_ordinal"} and all(
            new[name] == value for name,value in old.items() if name not in {"name","lifecycle_group"}),
            "Completion changed an operational workload field")
        campaign.require(digest(build_plan(new)) == original["request_plan_sha256"][str(row["original_ordinal"])],
            "Completion request plan differs from original missing workload")
    return rows


def create_completion(parent, min_free_gib=10, max_growth_gib=8):
    original,_,_ = definition(parent,deep=True)
    return campaign.create_campaign(original["profile"],original["repeats"],original["seed"],min_free_gib,max_growth_gib,
        recipe_version=3,collection_day=original["collection_day"],completion_parent=parent)


def completed_selection(completion):
    from experiments.campaign_processing import admit
    completion = campaign.campaign_path(completion)
    plan = campaign.verify_plan(completion)
    campaign.require("completion_of" in plan, "Need an explicitly linked completion campaign")
    link = plan["completion_of"]
    parent = Path(link["campaign_path"])
    parent_entries,old,_ = admit([parent],{link["excluded_failed_ordinal"]: link["review_reason"]})
    completion_entries,new,_ = admit([completion])
    old_state,new_state = (campaign.read(p / "state.json") for p in (parent,completion))
    campaign.require(old_state["stack_images"] == new_state["stack_images"], "Completion runtime images differ from parent")
    original = campaign.verify_plan(parent)
    campaign.require(plan["runtime"] == original["runtime"], "Completion runtime differs from parent")
    selected = old+new
    campaign.require(len({r["run_id"] for r in selected}) == len(selected), "Duplicate capture in completed day")
    identity = lambda r: r.get("original_ordinal",r["ordinal"])
    campaign.require(sorted(identity(r) for r in selected) == list(range(1,len(original["design"])+1)), "Completed day omits or repeats an original cell")
    campaign.require(min(r["measurement_start_unix_ns"] for r in new) >
        max(campaign.read(Path(r["run_path"]) / "manifest.json")["capture_end_unix_ns"] for r in old),
        "Completion overlaps original accepted captures")
    expected = {(r["role"],r["traffic_pattern"],r["mix_name"]) for r in original["design"]}
    actual = Counter((r["role"],r["traffic_pattern"],r["mix_name"]) for r in selected)
    campaign.require(set(actual) == expected and all(n == 1 for n in actual.values()), "Completed traffic/mix/role grid differs")
    groups,workloads = defaultdict(list),set()
    for row in selected:
        config = row["config"]
        value = digest(build_plan(config))
        campaign.require(value == original["request_plan_sha256"][str(identity(row))] and value not in workloads,
            "Completed workload was changed or duplicated")
        campaign.require(config["fault"] is None and config["partition"] == row["role"], "Completed role/fault policy differs")
        workloads.add(value)
        groups[config["lifecycle_group"]].append(row)
    campaign.require(all(len(m) == 2 and [r["condition"] for r in m] == ["fresh","continuing"] and
        len({r["role"] for r in m}) == 1 for m in groups.values()), "Completed day has an incomplete or cross-role process block")
    bridge = {"schema": "bank-balanced-day-completion/1.0", "parent": link,
        "completion_campaign_path": str(completion), "completion_plan_sha256": campaign.file_hash(completion / "campaign.json"),
        "completion_state_sha256": campaign.file_hash(completion / "state.json"),
        "source_compatibility": plan["source_compatibility"], "runtime_images_sha256": digest(new_state["stack_images"]),
        "sessions": len(selected), "unique_workload_plans": len(workloads), "process_blocks": len(groups),
        "daily_cell_coverage_complete": True, "independent_second_day_claimed": False,
        "parent_failed_status_retained": True, "model_fitted": False}
    return parent_entries+completion_entries,selected,bridge


def process_completed_day(completion, output=None):
    from experiments.campaign_processing import OUTPUTS, _process_admitted
    entries,sessions,bridge = completed_selection(completion)
    output = output or OUTPUTS / (Path(bridge["parent"]["campaign_path"]).name+"-completed-r1")
    return _process_admitted(entries,sessions,[],output,{bridge["parent"]["excluded_failed_ordinal"]: REVIEW_REASON},bridge)
