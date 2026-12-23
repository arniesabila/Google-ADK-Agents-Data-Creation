"""Builds a clean, CR-agnostic ePerolehan Account Creation dataset from a completed ADK job."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MCP_DIR = PROJECT_ROOT / "mcp_server"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

from account_decision_mcp import ACCOUNT_TYPE_MAP, BUSINESS_TYPE_MATRIX

DRAFTS_DIR = PROJECT_ROOT / "datasets" / "account_creation" / "drafts"


def _extract_business_rules(acc_key: str, bt_key: str) -> list[str]:
    """Pulls verified conditional rules from the MCP decision matrices."""
    acc = ACCOUNT_TYPE_MAP.get(acc_key, {})
    bt = BUSINESS_TYPE_MATRIX.get(bt_key, {})
    rules: list[str] = []

    if acc.get("requires_category_code"):
        rules.append(
            f"{acc.get('display_name')} requires Category Code (Kod Bidang) in Declare Application "
            f"Section 6 ({acc.get('recommended_bidang_range', '')})."
        )
    else:
        rules.append(
            "Basic Account skips MOF Declare Application, Category Codes, and MOF Officer Approval; "
            "proceeds directly to Upload Catalogue and Soft Certificate Application."
        )

    region = bt.get("region", "peninsular")
    if region == "sabah":
        rules.append("Sabah business types require State = SABAH and a valid Local Authority.")
    elif region == "sarawak":
        rules.append("Sarawak business types require State = SARAWAK, Division selection, and Local Authority.")

    p_shape = "consultant_4_tier" if acc_key == "mof_consultant" else bt.get("personnel_shape", "")
    if p_shape == "company_2_directors":
        rules.append("ROC Sdn Bhd / Bhd requires at least two (2) Directors and two (2) Equity Owners in Personnel.")
    elif p_shape == "partnership":
        rules.append("Partnership requires at least two (2) Equity Owners in Personnel.")
    elif p_shape == "consultant_4_tier":
        rules.append(
            "MOF Consultant requires Professional Body details plus 4-tier Personnel roles "
            "(Management, Professional, Semi-Professional, Clerical/Staff) with Work Experience and Academic Qualifications."
        )
    elif p_shape == "member_body":
        rules.append("Cooperative / Society / ROS uses member-body personnel and flat capital/member totals.")

    if bt_key == "individual":
        rules.append("Individual registration uses a single-page form with no Company Name or Supplier Administrator page.")

    return rules


def _build_steps_from_job(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Assembles ordered, anonymized workflow steps from live Playwright captures + verified phases."""
    raw_steps: list[dict[str, Any]] = []

    # Phase 1 steps (from Playwright recorder, with fallback summary if recorder not yet added)
    p1 = job.get("phase1Result") or {}
    if p1.get("recordedSteps"):
        raw_steps.extend(p1["recordedSteps"])
    elif "phase1_registered" in (job.get("completedPhases") or []):
        raw_steps.append({
            "phase": "Phase 1: Public Registration",
            "role": "Public Guest",
            "screen": "Online Registration",
            "navigation_path": "/online-registration",
            "action_type": "fill_and_submit",
            "ui_label": f"Account Type ({job.get('accountType')}), Business Type ({job.get('businessType')}) -> Submit",
            "input_rule": "Complete Company Info, Owner Info, Bank Info, and Supplier Administrator form.",
            "expected_system_response": "Registration accepted and activation email sent.",
            "mandatory": True,
        })

    # Phase 2 steps (Email Activation & First-Time Login)
    if "phase2_activated" in (job.get("completedPhases") or []):
        raw_steps.append({
            "phase": "Phase 2: Activation & First-Time Login",
            "role": "Supplier Administrator",
            "screen": "Supplier User Activation & First Login",
            "navigation_path": "/supplier-user-activation -> /identity/faces/firstlogin -> /web/epapp/dashboard",
            "action_type": "activate_and_change_password",
            "ui_label": "Activation Key, Login ID -> Confirm Yes -> Temporary Password -> New Password -> Submit",
            "input_rule": "Login ID set during activation; first-time login forces password change.",
            "expected_system_response": "Account activated and supplier lands on /web/epapp/dashboard.",
            "mandatory": True,
        })

    # Phase 3 steps (Post-login onboarding from Playwright recorder or completedStages)
    p3 = job.get("phase3Result") or {}
    if p3.get("recordedSteps"):
        raw_steps.extend(p3["recordedSteps"])
    else:
        for stage in p3.get("completedStages") or []:
            role = "MOF Officer" if "Officer" in stage else "Supplier Administrator"
            raw_steps.append({
                "phase": "Phase 3: Post-Login Onboarding",
                "role": role,
                "screen": re.sub(r"\s*\(\d{12}\)", "", stage),  # strip specific officer IC
                "navigation_path": "/web/epapp/dashboard",
                "action_type": "complete_stage",
                "ui_label": re.sub(r"\s*\(\d{12}\)", "", stage),
                "input_rule": "Follow portal validation rules for this onboarding stage.",
                "expected_system_response": f"Stage '{re.sub(r'\\s*\\(\\d{12}\\)', '', stage)}' completes without error.",
                "mandatory": True,
            })

    # Phase 4 steps (CA SoftCert Verification & PIN Enrolment)
    if "phase4_digicert_enroled" in (job.get("completedPhases") or []):
        p4 = job.get("phase4DigicertResult") or {}
        ca = p4.get("caProvider", "CA Portal (PosDigicert / MSC Trustgate)")
        raw_steps.append({
            "phase": "Phase 4: Soft Certificate Issuance & PIN Enrolment",
            "role": "CA Verifier & Supplier Administrator",
            "screen": f"{ca} & Certificate Enrolment",
            "navigation_path": "/web/epapp/dashboard",
            "action_type": "approve_and_enrol_pin",
            "ui_label": "AP Verify / Approve -> Enrolment Email Link -> 5 Challenge Questions + 8-char PIN -> Submit",
            "input_rule": "PIN must meet CA complexity rules; 5 distinct challenge questions answered.",
            "expected_system_response": "Soft Certificate issued and 'Pending for softcert issuance' clears on dashboard.",
            "mandatory": True,
        })

    # Number steps cleanly: S01, S02, ...
    numbered: list[dict[str, Any]] = []
    for idx, step in enumerate(raw_steps, start=1):
        numbered.append({"step_id": f"S{idx:02d}", **step})
    return numbered


def _extract_ui_vocabulary(steps: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Extracts unique screens and UI labels from captured steps for deterministic checks."""
    screens = sorted({s["screen"] for s in steps if s.get("screen")})
    labels = sorted({s["ui_label"] for s in steps if s.get("ui_label")})
    return {
        "screens": screens,
        "ui_elements_observed": labels,
    }


def build_dataset_from_job(job_file: Path, output_dir: Path = DRAFTS_DIR) -> Path | None:
    """Converts a completed account_jobs/job_<ic>.json into a clean draft workflow dataset."""
    job = json.loads(job_file.read_text(encoding="utf-8"))

    # Guardrail: NEVER turn failed or empty runs into ground-truth datasets!
    completed_phases = job.get("completedPhases") or []
    if not completed_phases or job.get("overallStatus") == "in_progress":
        print(f"[SKIP] {job_file.name}: run incomplete (overallStatus={job.get('overallStatus')}).")
        return None

    acc_key = job.get("accountTypeKey", "unknown")
    bt_key = job.get("businessTypeKey", "unknown")
    route = job.get("decisionRoute") or f"{acc_key}__{bt_key}"
    env = job.get("environment", "UAT")
    target_state = job.get("targetState", "full")

    steps = _build_steps_from_job(job)
    actors = sorted({s["role"] for s in steps if s.get("role")})

    # Collect relative screenshot names as QA review evidence (no personal OneDrive paths!)
    evidence_shots: list[str] = []
    for key in ("phase1Result", "phase2Result", "phase3Result"):
        shots = (job.get(key) or {}).get("screenshots") or {}
        for shot_path in shots.values():
            if shot_path:
                evidence_shots.append(f"screenshots/{Path(shot_path).name}")

    dataset = {
        "workflow_id": f"WF-ACC-{route.upper()}-{target_state.upper()}",
        "version": "1.0.0",
        "environment": env,
        "matching_metadata": {
            "module": "Supplier Management",
            "sub_module": "Account Creation & Onboarding",
            "decision_route": route,
            "account_type": job.get("accountType", ""),
            "business_type": job.get("businessType", ""),
            "target_state": target_state,
            "actors": actors,
            "screen_names": sorted({s["screen"] for s in steps if s.get("screen")}),
            "keywords": sorted({
                "account creation",
                "supplier registration",
                acc_key.replace("_", " "),
                bt_key.replace("_", " "),
                *(job.get("accountType", "").lower().split()),
                *(job.get("businessType", "").lower().split()),
            }),
        },
        "preconditions": [
            f"Target environment is ePerolehan {env} in English (en_US).",
            "Username/IC and Business Registration Number do not already exist in the system.",
            "A valid non-Yahoo email mailbox is accessible for activation and first-time login.",
        ],
        "business_rules": _extract_business_rules(acc_key, bt_key),
        "ui_vocabulary": _extract_ui_vocabulary(steps),
        "steps": steps,
        "expected_final_outcome": (
            f"Account ({job.get('accountType')} - {job.get('businessType')}) reaches "
            f"overallStatus='{job.get('overallStatus')}' covering phases: {', '.join(completed_phases)}."
        ),
        "validation_metadata": {
            "source": "adk_account_creation_agent",
            "captured_at": datetime.now().isoformat(timespec="seconds"),
            "source_job_status": job.get("overallStatus"),
            "completed_phases": completed_phases,
            "evidence_screenshots": evidence_shots,
            "status": "pending_review",   # QA Reviewer flips to "approved" after verification
            "validated_by": "",
            "validated_date": "",
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / f"wf_acc_{route}_{target_state}.json"
    out_file.write_text(json.dumps(dataset, indent=2), encoding="utf-8")
    print(f"[OK] Exported draft dataset -> {out_file}")
    return out_file


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Account Creation datasets from ADK account_jobs.")
    parser.add_argument("--job", help="Specific account_jobs/job_<ic>.json file to convert")
    parser.add_argument("--all", action="store_true", help="Convert all completed jobs in account_jobs/")
    args = parser.parse_args()

    if args.job:
        build_dataset_from_job(PROJECT_ROOT / args.job)
    elif args.all:
        jobs_dir = PROJECT_ROOT / "account_jobs"
        for jf in sorted(jobs_dir.glob("job_*.json")):
            build_dataset_from_job(jf)
    else:
        print("Provide --job <path> or --all")


if __name__ == "__main__":
    main()