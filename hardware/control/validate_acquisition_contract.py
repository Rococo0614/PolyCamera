from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_CONTRACT = ROOT / "acquisition_contract_v1.json"
EXPECTED_POSES = {
    "TT00": 0.0,
    "TT01": 45.0,
    "TT02": 90.0,
    "TT03": 135.0,
    "TT04": 180.0,
    "TT05": 225.0,
    "TT06": 270.0,
    "TT07": 315.0,
}


def validate(contract: dict) -> list[str]:
    errors: list[str] = []

    architecture = contract.get("control_architecture", {})
    if architecture.get("logical_orchestrator") != "host_pc":
        errors.append("host PC must remain the simulation/prototype logical orchestrator")
    if architecture.get("light_transport") is not None:
        errors.append("light transport must remain null until the light controller is selected")
    if architecture.get("dedicated_master_controller") != "deferred_until_simulation_and_timing_gates":
        errors.append("dedicated master-controller decision must remain deferred")

    poses = contract.get("turntable_poses", [])
    pose_map = {item.get("turntable_station_id"): item.get("commanded_angle_deg") for item in poses}
    if pose_map != EXPECTED_POSES:
        errors.append(f"turntable poses must be exactly {EXPECTED_POSES}")

    scope = contract.get("scope", {})
    if scope.get("key_rule") != "pose, illumination, and camera settings are independent axes":
        errors.append("pose, illumination, and camera axes must stay independent")

    plan = contract.get("algorithm_plan_interface", {})
    forbidden = set(plan.get("executor_must_not_infer", []))
    required_forbidden = {
        "light_state_from_turntable_station",
        "camera_profile_from_light_state",
        "eight_turntable_poses_as_same_view_illumination_frames",
    }
    if not required_forbidden.issubset(forbidden):
        errors.append("executor anti-conflation rules are incomplete")

    timing = contract.get("timing_budget", {})
    released_timing = {key: value for key, value in timing.items() if value is not None}
    if released_timing:
        errors.append(f"timing values must remain unreleased until measured: {released_timing}")

    protocols = contract.get("protocol_candidates", [])
    if not protocols:
        errors.append("at least one simulation protocol candidate is required")
    for protocol in protocols:
        if protocol.get("release_state") != "simulation_only":
            errors.append(f"protocol is not simulation-only: {protocol.get('protocol_id')}")

    guards = set(contract.get("trigger_guards", []))
    required_guards = {
        "safety_ok",
        "stage_idle",
        "stage_warning_clear",
        "settling_complete",
        "requested_light_state_confirmed",
        "light_stable",
        "camera_armed",
        "previous_frame_accounted",
    }
    if not required_guards.issubset(guards):
        errors.append(f"missing trigger guards: {sorted(required_guards - guards)}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate the v7 simulation acquisition contract.")
    parser.add_argument("contract", nargs="?", type=Path, default=DEFAULT_CONTRACT)
    arguments = parser.parse_args()

    contract_path = arguments.contract.resolve()
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    errors = validate(contract)
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        return 1

    print(f"PASS: {contract_path}")
    print(f"poses: {len(contract['turntable_poses'])}")
    print(f"light templates: {len(contract['light_state_templates'])}")
    print(f"protocol candidates: {len(contract['protocol_candidates'])}")
    print("dedicated master controller: deferred")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
