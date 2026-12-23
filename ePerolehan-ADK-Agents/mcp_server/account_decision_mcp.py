"""Decision-Based Account Creation FastMCP Server for ePerolehan (UAT & SIT).

Built from all 27 proven seed scripts across Basic, MOF Contractor, and MOF Consultant.
Uses deterministic routing + local JSON checkpointing so the ADK LLM only spends
~2-3 turns collecting mandatory parameters and invoking the pipeline (saving API cost).
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import string
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# Ensure sibling module imports work whether launched from project root or mcp_server/
_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR.parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import account_db as _db

try:
    from dotenv import load_dotenv

    load_dotenv(_PROJECT_ROOT / ".env")
except ImportError:
    pass

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _MCPServer

# Reuse proven Gmail IMAP, PDF generation, Digicert AP/PIN, and Playwright runner helpers
import eperolehan_mcp_server as _core

mcp = _MCPServer("ePerolehan-Account-Decision-MCP")

_JOBS_DIR = _PROJECT_ROOT / "account_jobs"
_JOBS_DIR.mkdir(parents=True, exist_ok=True)

# =============================================================================
# DETERMINISTIC DECISION MATRIX (extracted from all 27 seed scripts)
# =============================================================================

ACCOUNT_TYPE_MAP: dict[str, dict[str, Any]] = {
    "basic": {
        "key": "basic",
        "portal_account_type": "Basic",
        "portal_supplier_type": "",
        "display_name": "Basic Account",
        "requires_category_code": False,
        "category_code_note": (
            "Basic Accounts do NOT have an MOF Declare Application / Category Code (Kod Bidang) step. "
            "They are eligible for Direct Purchase after Upload Catalogue + Soft Certificate."
        ),
    },
    "mof_contractor": {
        "key": "mof_contractor",
        "portal_account_type": "MOF",
        "portal_supplier_type": "Contractor",
        "display_name": "MOF Contractor (Kontraktor - Supply & Services)",
        "requires_category_code": True,
        "recommended_bidang_range": "01xxxx - 22xxxx (e.g. 221501, 130201, 010101, or 'auto')",
        "category_code_note": (
            "Set after first proper login in Declare Application -> Section 6 (Category Codes / Kod Bidang). "
            "Determines which Supply & Services quotations/tenders this account qualifies for."
        ),
    },
    "mof_consultant": {
        "key": "mof_consultant",
        "portal_account_type": "MOF",
        "portal_supplier_type": "Consultant",
        "display_name": "MOF Consultant (Perunding - Physical / Non-Physical Consultancy)",
        "requires_category_code": True,
        "recommended_bidang_range": "33xxxx - 34xxxx (e.g. 340101, 330101, or 'auto')",
        "category_code_note": (
            "Set after first proper login in Declare Application -> Section 6 (Category Codes / Kod Bidang). "
            "Determines which Consultancy quotations/tenders this account qualifies for."
        ),
    },
}

BUSINESS_TYPE_MATRIX: dict[str, dict[str, Any]] = {
    "rob_sole": {
        "key": "rob_sole",
        "label": "ROB - Sole-Proprietorship",
        "aliases": ["rob sole", "rob-sole", "rob sole proprietorship", "rob - sole-proprietorship", "rob perseorangan", "sole prop", "sole proprietorship"],
        "reg_no_rule": "rob",
        "region": "peninsular",
        "default_state": "SELANGOR",
        "default_district": "GOMBAK",
        "default_city": "GOMBAK SETIA",
        "default_postcode": "53100",
        "default_local_authority": "",
        "personnel_shape": "sole_prop",
        "capital_shape": "single_owner",
        "sit_contractor_available": True,
    },
    "rob_partnership": {
        "key": "rob_partnership",
        "label": "ROB - Partnership",
        "aliases": ["rob partnership", "rob-partnership", "rob - partnership", "rob perkongsian", "partnership"],
        "reg_no_rule": "rob",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "partnership",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "roc_sdn_bhd": {
        "key": "roc_sdn_bhd",
        "label": "ROC - Sdn Bhd",
        "aliases": ["roc sdn bhd", "roc-sdn-bhd", "roc - sdn bhd", "sdn bhd", "private limited", "sdn. bhd."],
        "reg_no_rule": "roc",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "company_2_directors",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "roc_bhd": {
        "key": "roc_bhd",
        "label": "ROC - Bhd",
        "aliases": ["roc bhd", "roc-bhd", "roc - bhd", "bhd", "berhad", "public limited"],
        "reg_no_rule": "roc",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "company_2_directors",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "sabah_sole": {
        "key": "sabah_sole",
        "label": "Business Registration In Sabah (Sole-Proprietorship)",
        "aliases": ["sabah sole", "sabah-sole", "sabah sole proprietorship", "sabah perseorangan", "business registration in sabah (sole-proprietorship)"],
        "reg_no_rule": "sabah_sarawak",
        "region": "sabah",
        "default_state": "SABAH",
        "default_district": "BEAUFORT",
        "default_city": "BEAUFORT",
        "default_postcode": "88000",
        "default_local_authority": "Majlis Perbandaran Tawau",
        "personnel_shape": "sole_prop",
        "capital_shape": "single_owner",
        "sit_contractor_available": True,
    },
    "sabah_partnership": {
        "key": "sabah_partnership",
        "label": "Business Registration In Sabah (Partnership)",
        "aliases": ["sabah partnership", "sabah-partnership", "sabah perkongsian", "business registration in sabah (partnership)"],
        "reg_no_rule": "sabah_sarawak",
        "region": "sabah",
        "default_state": "SABAH",
        "default_district": "BEAUFORT",
        "default_city": "BEAUFORT",
        "default_postcode": "88000",
        "default_local_authority": "Majlis Perbandaran Tawau",
        "personnel_shape": "partnership",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "sarawak_sole": {
        "key": "sarawak_sole",
        "label": "Business Registration In Sarawak (Sole-Proprietorship)",
        "aliases": ["sarawak sole", "sarawak-sole", "sarawak sole proprietorship", "sarawak perseorangan", "business registration in sarawak (sole-proprietorship)"],
        "reg_no_rule": "sabah_sarawak",
        "region": "sarawak",
        "default_state": "SARAWAK",
        "default_division": "KUCHING",
        "default_district": "KUCHING",
        "default_city": "KUCHING",
        "default_postcode": "93000",
        "default_local_authority": "DBKU",
        "personnel_shape": "sole_prop",
        "capital_shape": "single_owner",
        "sit_contractor_available": True,
    },
    "sarawak_partnership": {
        "key": "sarawak_partnership",
        "label": "Business Registration In Sarawak (Partnership)",
        "aliases": ["sarawak partnership", "sarawak-partnership", "sarawak perkongsian", "business registration in sarawak (partnership)"],
        "reg_no_rule": "sabah_sarawak",
        "region": "sarawak",
        "default_state": "SARAWAK",
        "default_division": "KUCHING",
        "default_district": "KUCHING",
        "default_city": "KUCHING",
        "default_postcode": "93000",
        "default_local_authority": "DBKU",
        "personnel_shape": "partnership",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "llp": {
        "key": "llp",
        "label": "Limited Liability Partnership (LLP)",
        "aliases": ["llp", "plt", "limited liability partnership", "perkongsian liabiliti terhad"],
        "reg_no_rule": "llp",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "partnership",
        "capital_shape": "two_owners",
        "sit_contractor_available": True,
    },
    "cooperative": {
        "key": "cooperative",
        "label": "Cooperative (Registered With SKM)",
        "aliases": ["cooperative", "koperasi", "skm", "cooperative (registered with skm)"],
        "reg_no_rule": "cooperative",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "member_body",
        "capital_shape": "cooperative_totals",
        "sit_contractor_available": True,
    },
    "society": {
        "key": "society",
        "label": "Society",
        "aliases": ["society", "persatuan"],
        "reg_no_rule": "sabah_sarawak",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "member_body",
        "capital_shape": "cooperative_totals",
        "sit_contractor_available": True,
    },
    "ros": {
        "key": "ros",
        "label": "ROS - Organization (Registered With JPPM)",
        "aliases": ["ros", "jppm", "ros - organization", "ros - organization (registered with jppm)", "pertubuhan jppm"],
        "reg_no_rule": "ros",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "member_body",
        "capital_shape": "bumi_only",
        "sit_contractor_available": False,
    },
    "organization": {
        "key": "organization",
        "label": "Organization (Others)",
        "aliases": ["organization", "organisation", "organization (others)", "pertubuhan lain-lain", "others"],
        "reg_no_rule": "sabah_sarawak",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "member_body",
        "capital_shape": "bumi_only",
        "sit_contractor_available": False,
    },
    "individual": {
        "key": "individual",
        "label": "Individual",
        "aliases": ["individual", "individu"],
        "reg_no_rule": "sabah_sarawak",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "sole_prop",
        "capital_shape": "single_owner",
        "sit_contractor_available": False,
    },
    "professional_body": {
        "key": "professional_body",
        "label": "Professional Body",
        "aliases": ["professional body", "professional_body", "badan profesional"],
        "reg_no_rule": "sabah_sarawak",
        "region": "peninsular",
        "default_state": "JOHOR",
        "default_district": "JOHOR BAHRU",
        "default_city": "JOHOR BAHRU",
        "default_postcode": "80000",
        "default_local_authority": "",
        "personnel_shape": "consultant_4_tier",
        "capital_shape": "single_owner",
        "sit_contractor_available": False,
    },
}

_STATE_DEFAULTS: dict[str, dict[str, str]] = {
    "SABAH": {"district": "BEAUFORT", "city": "BEAUFORT", "postcode": "88000", "tel_area": "088", "local_authority": "Majlis Perbandaran Tawau"},
    "SARAWAK": {"division": "KUCHING", "district": "KUCHING", "city": "KUCHING", "postcode": "93000", "tel_area": "082", "local_authority": "DBKU"},
    "SELANGOR": {"district": "GOMBAK", "city": "GOMBAK SETIA", "postcode": "53100", "tel_area": "03", "local_authority": ""},
    "JOHOR": {"district": "JOHOR BAHRU", "city": "JOHOR BAHRU", "postcode": "80000", "tel_area": "07", "local_authority": ""},
    "WILAYAH PERSEKUTUAN KUALA LUMPUR": {"district": "W.P. KUALA LUMPUR", "city": "KUALA LUMPUR", "postcode": "50000", "tel_area": "03", "local_authority": ""},
    "KEDAH": {"district": "BALING", "city": "BALING", "postcode": "09100", "tel_area": "04", "local_authority": ""},
    "KELANTAN": {"district": "KOTA BHARU", "city": "KOTA BHARU", "postcode": "15000", "tel_area": "09", "local_authority": ""},
    "PULAU PINANG": {"district": "TIMUR LAUT", "city": "GEORGETOWN", "postcode": "10000", "tel_area": "04", "local_authority": ""},
    "PERAK": {"district": "KINTA", "city": "IPOH", "postcode": "30000", "tel_area": "05", "local_authority": ""},
    "PAHANG": {"district": "KUANTAN", "city": "KUANTAN", "postcode": "25000", "tel_area": "09", "local_authority": ""},
    "MELAKA": {"district": "MELAKA TENGAH", "city": "MELAKA", "postcode": "75000", "tel_area": "06", "local_authority": ""},
    "NEGERI SEMBILAN": {"district": "SEREMBAN", "city": "SEREMBAN", "postcode": "70000", "tel_area": "06", "local_authority": ""},
    "TERENGGANU": {"district": "KUALA TERENGGANU", "city": "KUALA TERENGGANU", "postcode": "20000", "tel_area": "09", "local_authority": ""},
    "PERLIS": {"district": "KANGAR", "city": "KANGAR", "postcode": "01000", "tel_area": "04", "local_authority": ""},
}


def _rand_digits(n: int) -> str:
    return "".join(random.choices(string.digits, k=n))


def _rand_letter() -> str:
    return random.choice(string.ascii_uppercase)


def _generate_reg_no(rule: str, portal_account_type: str) -> str:
    """Generates a live-validated Business Registration Number matching ePerolehan rules."""
    if rule == "rob":
        # Confirmed live: 1 letter + 6 digits + '-' + 1 letter (works on Basic & MOF)
        return f"{_rand_letter()}{_rand_digits(6)}-{_rand_letter()}"
    if rule == "roc":
        # Confirmed live: max 7 chars before '-' (A1234-B for MOF, A1234-5 for Basic)
        suffix = _rand_digits(1) if portal_account_type == "Basic" else _rand_letter()
        return f"{_rand_letter()}{_rand_digits(4)}-{suffix}"
    if rule == "llp":
        return f"LLP{_rand_digits(7)}-LGN"
    if rule == "cooperative":
        year = random.randint(2010, 2024)
        return f"{year}10{_rand_digits(6)}"
    if rule == "ros":
        today = datetime.now().strftime("%d%m%Y")
        return f"PPM-D{random.randint(1, 99):02d}-{random.randint(1, 99):02d}-{today}"
    # sabah_sarawak / society / organization
    if portal_account_type == "Basic":
        return f"{_rand_letter()}{_rand_digits(7)}"
    return f"{_rand_digits(8)}-{_rand_letter()}"


def _normalize_account_type(raw: str) -> dict[str, Any] | None:
    s = re.sub(r"[^a-z0-9]+", " ", (raw or "").lower()).strip()
    if not s:
        return None
    if "basic" in s:
        return ACCOUNT_TYPE_MAP["basic"]
    if "consult" in s or "perunding" in s:
        return ACCOUNT_TYPE_MAP["mof_consultant"]
    if "contract" in s or "kontraktor" in s or s == "mof" or "mof supplier" in s:
        return ACCOUNT_TYPE_MAP["mof_contractor"]
    return None


def _normalize_business_type(raw: str) -> dict[str, Any] | None:
    s = re.sub(r"[^a-z0-9]+", " ", (raw or "").lower()).strip()
    if not s:
        return None
    # Direct key match
    for k, prof in BUSINESS_TYPE_MATRIX.items():
        if s == k.replace("_", " ") or s == k or s == re.sub(r"[^a-z0-9]+", " ", prof["label"].lower()).strip():
            return prof
    # Alias exact match
    for prof in BUSINESS_TYPE_MATRIX.values():
        for alias in prof["aliases"]:
            if s == re.sub(r"[^a-z0-9]+", " ", alias.lower()).strip():
                return prof
    # Heuristic match
    if "sabah" in s:
        return BUSINESS_TYPE_MATRIX["sabah_sole" if "sole" in s or "perseorangan" in s else "sabah_partnership"]
    if "sarawak" in s:
        return BUSINESS_TYPE_MATRIX["sarawak_sole" if "sole" in s or "perseorangan" in s else "sarawak_partnership"]
    if "rob" in s:
        return BUSINESS_TYPE_MATRIX["rob_sole" if "sole" in s or "perseorangan" in s else "rob_partnership"]
    if "sdn" in s:
        return BUSINESS_TYPE_MATRIX["roc_sdn_bhd"]
    if "roc" in s or "bhd" in s or "berhad" in s:
        return BUSINESS_TYPE_MATRIX["roc_bhd"]
    if "llp" in s or "plt" in s or "limited liability" in s:
        return BUSINESS_TYPE_MATRIX["llp"]
    if "coop" in s or "koperasi" in s or "skm" in s:
        return BUSINESS_TYPE_MATRIX["cooperative"]
    if "ros" in s or "jppm" in s:
        return BUSINESS_TYPE_MATRIX["ros"]
    if "society" in s or "persatuan" in s:
        return BUSINESS_TYPE_MATRIX["society"]
    if "org" in s or "pertubuhan" in s:
        return BUSINESS_TYPE_MATRIX["organization"]
    if "individu" in s:
        return BUSINESS_TYPE_MATRIX["individual"]
    if "professional" in s or "badan profesional" in s:
        return BUSINESS_TYPE_MATRIX["professional_body"]
    return None


def _parse_category_code(raw: str, account_key: str) -> dict[str, Any]:
    """Parses a 6-digit MOF category code (e.g. '221501'), 3-part ('22/15/01'), or auto-defaults if omitted."""
    if account_key == "basic":
        return {"mode": "not_applicable", "raw": "N/A", "lvl1": "", "lvl2": "", "lvl3": ""}

    s = (raw or "").strip()
    if not s or s.lower() in ("auto", "any", "default", "random"):
        # Auto-default: 040101 for MOF Contractor, 340101 for MOF Consultant
        if account_key == "mof_consultant":
            return {"mode": "default", "raw": "340101", "lvl1": "34", "lvl2": "01", "lvl3": "01", "warning": ""}
        return {"mode": "default", "raw": "040101", "lvl1": "04", "lvl2": "01", "lvl3": "01", "warning": ""}

    # 6-digit standard Malaysian MOF Kod Bidang (e.g. 221501 -> 22, 15, 01)
    digits_only = re.sub(r"\s+", "", s)
    if re.fullmatch(r"\d{6}", digits_only):
        l1, l2, l3 = digits_only[0:2], digits_only[2:4], digits_only[4:6]
        warning = ""
        if account_key == "mof_consultant" and l1 not in ("33", "34"):
            warning = (
                f"Note: Code '{digits_only}' starts with Bidang '{l1}', which is usually Supply/Services (Contractor). "
                "MOF Consultant (Perunding) typically uses Bidang 33 or 34 (e.g. 340101)."
            )
        elif account_key == "mof_contractor" and l1 in ("33", "34"):
            warning = (
                f"Note: Code '{digits_only}' starts with Bidang '{l1}', which is Consultancy (Perunding). "
                "MOF Contractor typically uses Bidang 01-22 (e.g. 221501)."
            )
        return {"mode": "exact_code", "raw": digits_only, "lvl1": l1, "lvl2": l2, "lvl3": l3, "warning": warning}

    # Slash / dash / comma separated (e.g. "22/95/230" or "22-15-01")
    parts = [p.strip() for p in re.split(r"[/,\-:\s]+", s) if p.strip()]
    if len(parts) == 3:
        return {"mode": "explicit_parts", "raw": s, "lvl1": parts[0], "lvl2": parts[1], "lvl3": parts[2]}

    return {
        "mode": "invalid",
        "raw": s,
        "error": (
            f"Unrecognized category code '{s}'. Provide a 6-digit MOF code (e.g. '221501' for Contractor, "
            "'340101' for Consultant), 3-part format 'lvl1/lvl2/lvl3', or 'auto'."
        ),
    }


ALLOWED_BY_ACCOUNT: dict[str, set[str]] = {
    "basic": {
        "sabah_partnership", "sabah_sole", "sarawak_partnership", "sarawak_sole",
        "rob_partnership", "rob_sole", "roc_bhd", "roc_sdn_bhd", "llp",
        "cooperative", "society", "ros", "organization", "individual",
    },
    "mof_contractor": {
        "sabah_partnership", "sabah_sole", "sarawak_partnership", "sarawak_sole",
        "rob_partnership", "rob_sole", "roc_bhd", "roc_sdn_bhd", "llp",
        "cooperative", "society", "ros", "organization",
    },
    "mof_consultant": {
        "sabah_partnership", "sabah_sole", "sarawak_partnership", "sarawak_sole",
        "rob_partnership", "rob_sole", "roc_bhd", "roc_sdn_bhd", "llp",
        "professional_body",
    },
}


def _job_path(username_ic: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", username_ic or "unknown")
    return _JOBS_DIR / f"job_{safe}.json"


def _load_job(username_ic: str, environment: str | None = None) -> dict[str, Any]:
    db_job = _db.load_job(username_ic, environment) or {}
    file_job: dict[str, Any] = {}
    p = _job_path(username_ic)
    if p.exists():
        try:
            file_job = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            file_job = {}
    return max((db_job, file_job), key=lambda j: j.get("updatedAt", ""))


def _save_job(username_ic: str, data: dict[str, Any]) -> str:
    p = _job_path(username_ic)
    data["updatedAt"] = datetime.now().isoformat(timespec="seconds")
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")  # JSON stays as a safety net
    _db.save_job(username_ic, data)
    return str(p)


# =============================================================================
# MCP TOOLS
# =============================================================================


@mcp.tool()
def list_account_creation_options() -> dict[str, Any]:
    """Lists all valid Account Types, Business Types, and Category Code formats supported by the decision engine."""
    return {
        "mandatory_inputs": [
            "account_type: 'Basic', 'MOF Contractor', or 'MOF Consultant'",
            "business_type: one of the 13 Malaysian entity types below",
            "username_ic: Account Username (used as BOTH Login ID and Owner IC/ID Number, e.g. 12-digit IC '040127101447')",
        ],
        "auto_default_inputs": [
            "category_code: Optional for MOF (auto-defaults to '040101' for MOF Contractor and '340101' for MOF Consultant if omitted; pass any 6-digit code like '221501' to override). Not applicable for Basic accounts.",
        ],
        "account_types": {k: {"display_name": v["display_name"], "requires_category_code": v["requires_category_code"], "note": v["category_code_note"]} for k, v in ACCOUNT_TYPE_MAP.items()},
        "business_types": [
            {
                "key": v["key"],
                "label": v["label"],
                "region": v["region"],
                "personnel_shape": v["personnel_shape"],
                "capital_shape": v["capital_shape"],
                "sit_contractor_available": v["sit_contractor_available"],
            }
            for v in BUSINESS_TYPE_MATRIX.values()
        ],
        "optional_inputs": [
            "environment: 'UAT' (default) or 'SIT'",
            "state: Optional state override (must stay SABAH for Sabah types and SARAWAK for Sarawak types)",
            "company_name: Optional custom company name (auto-generated if omitted)",
            "email: Default 'testingredmagic@gmail.com'",
            "new_password: Default 'P@ssw0rd1234'",
        ],
    }


@mcp.tool()
def get_account_job_status(username_ic: str) -> dict[str, Any]:
    """Reads the saved checkpoint JSON for an account creation job by its username/IC."""
    job = _load_job(username_ic)
    if not job:
        return {"found": False, "username_ic": username_ic, "message": "No checkpoint found for this username/IC."}
    expected = job.get("expectedPhases") or [
        "phase1_registered",
        "phase2_activated",
        "phase3_post_login",
        "phase4_digicert_enroled",
    ]
    completed = job.get("completedPhases") or []
    pending = [p for p in expected if p not in completed]
    if not pending:
        overall = "fully_completed"
    elif "phase3_post_login" in completed and pending == ["phase4_digicert_enroled"]:
        overall = "pending_softcert_issuance"
    else:
        overall = "incomplete"
    return {
        "found": True,
        "checkpoint_file": str(_job_path(username_ic)),
        "overallStatus": overall,
        "completedPhases": completed,
        "pendingPhases": pending,
        "job": job,
    }


def _normalize_target_state(raw: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (raw or "").lower()).strip("_")
    if not s or s in ("default", "full", "fully_completed", "active", "completed", "all"):
        return "full"
    if s in ("registered", "registered_only", "phase1", "public_registration"):
        return "registered"
    if s in ("activated", "activated_only", "phase2", "first_login"):
        return "activated"
    if s in ("declared", "pending_mof", "pending_mof_approval", "processing_fee", "pending_approval"):
        return "declared"
    if s in ("mof_approved", "approved", "pending_reg_fee", "pending_registration_fee"):
        return "mof_approved"
    if s in ("pending_softcert", "pending_softcert_issuance", "softcert_applied", "pending_ca"):
        return "pending_softcert"
    return "full"


@mcp.tool()
def validate_and_plan_account_creation(
    account_type: str = "",
    business_type: str = "",
    username_ic: str = "",
    category_code: str = "",
    environment: str = "UAT",
    state: str = "",
    company_name: str = "",
    owner_name: str = "",
    email: str = "testingredmagic@gmail.com",
    target_state: str = "",
) -> dict[str, Any]:
    """Deterministic zero-browser decision validator. Checks all mandatory inputs and builds the exact execution plan.

    ALWAYS call this first before running browser automation. If any mandatory field is missing or invalid,
    returns `ready: false` with the exact list of missing fields to ask the user.
    """
    missing: list[str] = []
    warnings: list[str] = []

    clean_ic = re.sub(r"[\s-]+", "", (username_ic or "").strip())
    existing_job = _load_job(clean_ic) if len(clean_ic) >= 6 else {}
    if existing_job:
        if not (account_type or "").strip():
            account_type = existing_job.get("accountTypeKey") or existing_job.get("accountType") or ""
        if not (business_type or "").strip():
            business_type = existing_job.get("businessTypeKey") or existing_job.get("businessType") or ""
        if not (category_code or "").strip():
            saved_cat = existing_job.get("categoryCode") or ""
            category_code = saved_cat.get("raw", "") if isinstance(saved_cat, dict) else str(saved_cat)
        if not (state or "").strip():
            state = existing_job.get("state") or ""
        if not (company_name or "").strip():
            company_name = existing_job.get("companyName") or ""
        if not (owner_name or "").strip():
            owner_name = existing_job.get("ownerName") or ""
        if existing_job.get("environment") and environment == "UAT":
            environment = existing_job["environment"]
        if existing_job.get("email") and email == "testingredmagic@gmail.com":
            email = existing_job["email"]
        if not (target_state or "").strip() and existing_job.get("targetState"):
            target_state = existing_job["targetState"]

    acc = _normalize_account_type(account_type)
    if not acc:
        missing.append("account_type (choose: 'Basic', 'MOF Contractor', or 'MOF Consultant')")

    bt = _normalize_business_type(business_type)
    if not bt:
        missing.append(
            "business_type (e.g. 'ROB - Sole-Proprietorship', 'ROB - Partnership', 'ROC - Sdn Bhd', "
            "'ROC - Bhd', 'Sabah Sole-Proprietorship', 'Sabah Partnership', 'Sarawak Sole-Proprietorship', "
            "'Sarawak Partnership', 'LLP', 'Cooperative', 'Society', 'ROS', 'Organization')"
        )

    if not clean_ic or len(clean_ic) < 6:
        missing.append("username_ic (Account Username / Owner IC Number — e.g. 12-digit IC like '920415125432')")

    acc_key = acc["key"] if acc else ""
    cat_info = _parse_category_code(category_code, acc_key) if acc else {"mode": "unknown"}
    if acc and acc["requires_category_code"]:
        if cat_info.get("mode") == "missing":
            missing.append(
                f"category_code (MOF Registration Category Code / Kod Bidang — {acc.get('recommended_bidang_range')})"
            )
        elif cat_info.get("mode") == "invalid":
            missing.append(f"category_code ({cat_info.get('error')})")
        elif cat_info.get("warning"):
            warnings.append(cat_info["warning"])

    if missing:
        return {
            "ready": False,
            "missing_fields": missing,
            "warnings": warnings,
            "available_account_types": ["Basic", "MOF Contractor", "MOF Consultant"],
            "available_business_types": [v["label"] for v in BUSINESS_TYPE_MATRIX.values()],
        }

    assert acc is not None and bt is not None
    norm_env = "SIT" if "sit" in (environment or "").lower() else "UAT"

    # Enforce exact portal-verified Business Type availability per Account Type
    allowed_keys = ALLOWED_BY_ACCOUNT.get(acc["key"], set())
    if bt["key"] not in allowed_keys and not existing_job:
        valid_bts = [v["label"] for k, v in BUSINESS_TYPE_MATRIX.items() if k in allowed_keys]
        return {
            "ready": False,
            "missing_fields": [
                f"business_type ('{bt['label']}' is not available for {acc['display_name']} — choose one of: {', '.join(valid_bts)})"
            ],
            "warnings": warnings,
            "available_business_types": valid_bts,
        }

    # Resolve location safely (protect Sabah/Sarawak business types from Peninsular state mismatches)
    req_state = (state or "").strip().upper()
    if bt["region"] == "sabah":
        resolved_state = "SABAH"
        if req_state and req_state != "SABAH":
            warnings.append(f"Sabah business type requires State=SABAH (overriding '{req_state}' to SABAH so dropdowns don't fail).")
    elif bt["region"] == "sarawak":
        resolved_state = "SARAWAK"
        if req_state and req_state != "SARAWAK":
            warnings.append(f"Sarawak business type requires State=SARAWAK (overriding '{req_state}' to SARAWAK so dropdowns don't fail).")
    else:
        resolved_state = req_state or bt["default_state"]

    loc = _STATE_DEFAULTS.get(resolved_state, _STATE_DEFAULTS["SELANGOR"])
    existing_job = _load_job(clean_ic)

    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    short_bt = bt["key"].upper().replace("_", " ")
    default_co = f"AUTO {acc['portal_account_type'].upper()} {short_bt} {ts[-6:]}"
    resolved_company = (company_name or "").strip() or existing_job.get("companyName") or default_co
    resolved_owner = (owner_name or "").strip() or existing_job.get("ownerName") or "Pengarah Ujian"
    if bt["key"] == "individual":
        # Individual registration has no Company Name field — the portal uses Name as per I/C for emails/profile.
        if (owner_name or "").strip():
            resolved_company = resolved_owner
        else:
            resolved_owner = resolved_company
    resolved_reg_no = existing_job.get("regNo") or _generate_reg_no(bt["reg_no_rule"], acc["portal_account_type"])

    plan = {
        "decision_route": f"{acc['key']}__{bt['key']}",
        "environment": norm_env,
        "account_type_key": acc["key"],
        "account_type_display": acc["display_name"],
        "portal_account_type": acc["portal_account_type"],
        "portal_supplier_type": acc["portal_supplier_type"],
        "business_type_key": bt["key"],
        "business_type_label": bt["label"],
        "personnel_shape": "consultant_4_tier" if acc["key"] == "mof_consultant" else bt["personnel_shape"],
        "capital_shape": bt["capital_shape"],
        "username_ic": clean_ic,
        "category_code": cat_info,
        "company_name": resolved_company,
        "owner_name": resolved_owner,
        "reg_no": resolved_reg_no,
        "state": resolved_state,
        "division": loc.get("division", ""),
        "district": loc["district"],
        "city": loc["city"],
        "postcode": loc["postcode"],
        "tel_area": loc["tel_area"],
        "local_authority": loc.get("local_authority", ""),
        "email": (email or "testingredmagic@gmail.com").strip(),
        "target_state": _normalize_target_state(target_state),
        "has_existing_checkpoint": bool(existing_job),
        "completed_phases_in_checkpoint": existing_job.get("completedPhases", []),
    }
    return {
        "ready": True,
        "warnings": warnings,
        "plan": plan,
    }


def _build_phase1_registration_js(plan: dict[str, Any], shot_page1: str, shot_admin: str, shot_result: str, headless: bool) -> str:
    """Decision-driven Phase 1 registration JS supporting all 13 business types & Basic/Contractor/Consultant."""
    base_url = _core._base_url(plan["environment"])
    return f"""
const {{ chromium }} = require('{_core._PLAYWRIGHT_MODULE}');
{_core._JS_TIMEOUT_RETRY_HELPERS}
const P = '_onlineRegistration_WAR_NGePportlet_:form:';

function normText(s) {{
  return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}}

async function waitCascade(page) {{
  await page.waitForSelector('.ui-blockui:visible', {{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
  await page.waitForLoadState('networkidle', {{ timeout: 4000 }}).catch(() => {{}});
  await page.waitForTimeout(600);
}}

async function selectPfDropdown(page, baseIdSuffix, targetText, waitForOptions = false, fallbackIndex = 1) {{
  const selectSel = `select[id$="${{baseIdSuffix}}_input"]`;
  if (waitForOptions) {{
    await page.waitForFunction((sel) => {{
      const el = document.querySelector(sel);
      return el && el.options && el.options.length > 1;
    }}, selectSel, {{ timeout: 15000 }}).catch(() => {{}});
  }}
  const trigger = page.locator(`div[id$="${{baseIdSuffix}}"] .ui-selectonemenu-trigger, label[id$="${{baseIdSuffix}}_label"]`).first();
  const label = page.locator(`label[id$="${{baseIdSuffix}}_label"]`).first();
  const panel = page.locator(`div[id$="${{baseIdSuffix}}_panel"]`).first();

  await label.waitFor({{ state: 'visible', timeout: 15000 }});
  await label.scrollIntoViewIfNeeded();
  await trigger.click();
  try {{
    await panel.waitFor({{ state: 'visible', timeout: 5000 }});
  }} catch {{
    await label.click();
    await panel.waitFor({{ state: 'visible', timeout: 10000 }});
  }}

  const items = panel.locator('li.ui-selectonemenu-item');
  await items.first().waitFor({{ state: 'attached', timeout: 10000 }});
  const count = await items.count();
  const texts = await items.allTextContents();
  const wanted = normText(targetText);

  let chosenIdx = -1;
  if (wanted) {{
    chosenIdx = texts.findIndex(t => normText(t) === wanted);
    if (chosenIdx === -1) {{
      chosenIdx = texts.findIndex(t => {{
        const nt = normText(t);
        return nt && (nt.includes(wanted) || wanted.includes(nt));
      }});
    }}
  }}
  if (chosenIdx === -1) {{
    chosenIdx = Math.min(Math.max(0, fallbackIndex), Math.max(0, count - 1));
  }}

  const chosen = items.nth(chosenIdx);
  await chosen.scrollIntoViewIfNeeded().catch(() => {{}});
  await chosen.click();
  await panel.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
  await waitCascade(page);
  return (await label.innerText().catch(() => texts[chosenIdx] || '')).trim();
}}

async function pickDate(page, triggerLocator, monthValZeroBased, yearVal, dayNum) {{
  await triggerLocator.click();
  await page.locator('.ui-datepicker:visible').waitFor({{ state: 'visible', timeout: 10000 }});
  await page.locator('.ui-datepicker:visible select.ui-datepicker-year').selectOption(String(yearVal));
  await page.locator('.ui-datepicker:visible select.ui-datepicker-month').selectOption(String(monthValZeroBased));
  await page.locator('.ui-datepicker:visible').getByRole('link', {{ name: String(dayNum), exact: true }}).click();
  if (await page.locator('.ui-datepicker:visible').isVisible().catch(() => false)) {{
    await page.keyboard.press('Escape');
  }}
}}

(async () => {{
  const cfg = JSON.parse(process.env.EP_DECISION_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();

  // [RECORDER] Capture verified Phase 1 UI steps
  const recordedSteps = [];
  function logStep(screen, actionType, uiLabel, inputRule, expectedResponse) {{
    let cleanPath = '';
    try {{ cleanPath = new URL(page.url()).pathname; }} catch {{ cleanPath = String(page.url() || '').split('?')[0]; }}
    recordedSteps.push({{
      phase: 'Phase 1: Public Registration',
      role: 'Public Guest',
      screen,
      navigation_path: cleanPath,
      action_type: actionType,
      ui_label: uiLabel,
      input_rule: inputRule,
      expected_system_response: expectedResponse,
      mandatory: true
    }});
  }}

  try {{
    // Switch portal to English
    await safeGoto(page, '{base_url}/home', 2, 60000);
    await dismissModalsAndOverlays(page);
    if (await page.locator('[id="_82_languageId"]').isVisible().catch(() => false)) {{
      await page.locator('[id="_82_languageId"]').selectOption('en_US');
      await page.waitForTimeout(2500);
    }}

    await safeGoto(page, '{base_url}/online-registration', 2, 60000);
    await dismissModalsAndOverlays(page);

    // Step 1 (Account Type) & Step 2 (T&C)
    const busTypeDiv = page.locator('div[id$="busTypeId"]');
    for (let attempt = 1; attempt <= 3; attempt++) {{
      try {{
        if (await busTypeDiv.isVisible().catch(() => false)) break;
        const anyRadio = page.locator('.ui-radiobutton-box').first();
        if (await anyRadio.isVisible().catch(() => false)) {{
          if (cfg.portal_account_type === 'MOF') {{
            const mofRadioText = page.getByText('MOF Account', {{ exact: true }}).first();
            if (await mofRadioText.isVisible().catch(() => false)) {{
              await mofRadioText.click();
            }} else {{
              await page.locator('.ui-radiobutton-box').nth(1).click();
            }}
          }} else {{
            const basicRadioText = page.getByText('Basic Account', {{ exact: true }}).first();
            if (await basicRadioText.isVisible().catch(() => false)) {{
              await basicRadioText.click();
            }} else {{
              await page.locator('.ui-radiobutton-box').first().click();
            }}
          }}
          await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click({{ timeout: 10000 }});
        }}
        const tncBox = page.locator(`[id="${{P}}chkTcId"] .ui-chkbox-box, .ui-chkbox-box`).first();
        await tncBox.waitFor({{ state: 'visible', timeout: 15000 }});
        await tncBox.click();
        await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click({{ timeout: 10000 }});
        await busTypeDiv.waitFor({{ state: 'visible', timeout: 20000 }});
        break;
      }} catch (err) {{
        if (await busTypeDiv.isVisible().catch(() => false)) break;
        if (attempt === 3) throw err;
        await safeGoto(page, '{base_url}/online-registration', 2, 45000);
      }}
    }}
    // [RECORDER]
    logStep(
      'Online Registration - Account Type & T&C',
      'select_and_click',
      `Account Type = '${{cfg.portal_account_type}} Account' -> Next -> Terms & Conditions checkbox -> Next`,
      'Select Account Type radio button and tick Terms & Conditions checkbox before clicking Next.',
      'System displays Business Type (and Supplier Type for MOF) selection.'
    );

    // Step 3: Supplier Type (MOF only) & Business Type
    if (cfg.portal_account_type === 'MOF') {{
      await selectPfDropdown(page, 'suppTypeId', cfg.portal_supplier_type, false, 1);
    }}
    const selectedBusinessType = await selectPfDropdown(page, 'busTypeId', cfg.business_type_label, true, 1);

    // =========================================================================
    // SPECIAL 1-PAGE BRANCH: BASIC -> INDIVIDUAL (no Company Name / no Admin page!)
    // =========================================================================
    if (cfg.business_type_key === 'individual' || (await page.locator(`[id="${{P}}individualRegNoId"]`).isVisible({{ timeout: 2500 }}).catch(() => false))) {{
      const regInd = page.locator(`[id="${{P}}regNo"]`);
      if ((await regInd.isVisible().catch(() => false)) && !(await regInd.isDisabled().catch(() => false))) {{
        await regInd.fill(cfg.reg_no);
      }}
      if (await page.locator('div[id$="serviceTypeId"]').isVisible().catch(() => false)) {{
        await selectPfDropdown(page, 'serviceTypeId', '', true, 1);
      }}
      await page.locator('tr', {{ hasText: 'Bumiputera' }}).locator('.ui-radiobutton-box').first().click().catch(() => {{}});
      await page.locator(`label[for="${{P}}religionId:0"], label[for$="religionId:0"]`).first().click().catch(() => {{}});
      await page.locator(`[id="${{P}}individualRegNoId"]`).fill(cfg.username_ic);
      await page.locator(`[id="${{P}}individualNameId"]`).fill(cfg.owner_name || cfg.company_name || 'Pengarah Ujian');
      const indDob = page.locator(`[id="${{P}}dobCalId"] button.ui-datepicker-trigger, [id="${{P}}dobCalId_input"] ~ button.ui-datepicker-trigger`).first();
      if (await indDob.isVisible().catch(() => false)) {{
        await pickDate(page, indDob, 4, 1990, 20);
      }}
      await page.locator(`[id="${{P}}txtPermAdd1"]`).fill('No. 12, Jalan Automasi 1');
      await selectPfDropdown(page, 'cmbPermState', cfg.state, true, 1);
      if (cfg.state === 'SARAWAK') {{
        await waitCascade(page);
        const indDiv = page.locator('tr', {{ hasText: /Division|Bahagian/i }}).locator('div.ui-selectonemenu:visible').first();
        const indDivFallback = page.locator('div.ui-selectonemenu[id*="Div"]:visible, div.ui-selectonemenu[id*="div"]:visible').first();
        const targetDiv = (await indDiv.isVisible({{ timeout: 3000 }}).catch(() => false)) ? indDiv : indDivFallback;
        if (await targetDiv.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
          const divId = await targetDiv.getAttribute('id');
          if (divId) await selectPfDropdown(page, divId.split(':').slice(-1)[0], cfg.division || 'KUCHING', true, 1);
        }}
      }}
      await selectPfDropdown(page, 'cmbPermDistrict', cfg.district, true, 1);
      await selectPfDropdown(page, 'cmbPermCity', cfg.city, true, 1);
      await page.locator(`[id="${{P}}txtPermPostcodeMy"]`).fill(cfg.postcode || '25000');

      // Bank Information
      const indAddBank = page.locator(`[id="${{P}}addBnkBtnId"]`).first();
      if (await indAddBank.isVisible().catch(() => false)) {{
        await indAddBank.click();
        await waitCascade(page);
        const bSel = page.locator('div[id*="bankName"], div[id*="cmbBank"]').first();
        if (await bSel.isVisible().catch(() => false)) {{
          const bId = await bSel.getAttribute('id');
          if (bId) {{
            const suf = bId.split(':').slice(-1)[0];
            await selectPfDropdown(page, suf, 'AGROBANK', false, 1);
          }}
        }}
        const bAcc = page.locator('input[id*="bankAcc"], input[id*="accNo"], input[id*="bnkAcc"]').first();
        if (await bAcc.isVisible().catch(() => false)) {{
          await bAcc.fill('1234567890');
        }}
      }}

      // Contact Information
      await page.locator(`[id="${{P}}txtMobileNoId:areaCodeCompId"], [id$="txtMobileNoId:areaCodeCompId"]`).first().fill('012');
      await page.locator(`[id="${{P}}txtMobileNoId:phoneNoCompId"], [id$="txtMobileNoId:phoneNoCompId"]`).first().fill('1234567');
      await page.locator('[id$="usrEmail"]').fill(cfg.email);
      await page.locator('[id$="conEmail"]').fill(cfg.email);
      const sameIndAddr = page.locator(`[id="${{P}}chkAddMode"] .ui-chkbox-box, tr:has-text("Same as above") .ui-chkbox-box`).first();
      if (await sameIndAddr.isVisible().catch(() => false)) {{
        await sameIndAddr.click();
        await waitCascade(page);
      }}
      await page.screenshot({{ path: '{shot_page1}', fullPage: true }});
      // [RECORDER]
      logStep(
        'Individual Registration Form',
        'fill_form',
        `Business Type (${{selectedBusinessType || 'Individual'}}), Registration No, Service Type, Bumiputera, Religion, IC Number, Name as per I/C, DOB, Permanent Address, State/District/City, Postcode, Bank Info, Mobile No, Email, Confirm Email`,
        `Single-page Basic Individual registration (no Company Name or Supplier Administrator page); State=${{cfg.state}}; Email and Confirm Email must match.`,
        'All mandatory Individual registration fields populated.'
      );

      // Submit -> T&C Dialog -> Proceed
      await page.locator(`[id="${{P}}btnSubmit"], button:has-text("Submit")`).first().click();
      const tncInd = page.locator('.ui-dialog:visible').last();
      await tncInd.waitFor({{ state: 'visible', timeout: 15000 }});
      await tncInd.locator('.ui-chkbox-box').first().click();
      await tncInd.getByRole('button', {{ name: /Proceed|Seterusnya/i }}).first().click({{ timeout: 20000 }});
      await page.waitForTimeout(1500);
      const finalIndSub = page.getByRole('button', {{ name: /^(Submit|Serah)$/i }}).first();
      if (await finalIndSub.isVisible().catch(() => false)) {{
        await finalIndSub.click({{ timeout: 15000, force: true }}).catch(() => {{}});
      }}
      await page.waitForTimeout(5000);
      await page.waitForLoadState('networkidle', {{ timeout: 5000 }}).catch(() => {{}});
      await page.screenshot({{ path: '{shot_result}', fullPage: true }});

      const indBody = await page.locator('body').innerText();
      const indAcc = /accepted|diterima/i.test(indBody);
      const indErrs = indBody.split('\\n').map(l => l.trim()).filter(l => /error|invalid|mandatory|not valid|already exist|accepted/i.test(l)).slice(0, 12);
      if (!indAcc) {{
        throw new Error('Individual registration did not show accepted message. Portal messages: ' + indErrs.join(' | '));
      }}
      // [RECORDER]
      logStep(
        'Individual Registration Confirmation',
        'submit_and_confirm',
        'Submit -> T&C Confirmation Dialog Checkbox -> Proceed -> Submit',
        'Must tick T&C confirmation checkbox before final submission.',
        'Portal displays registration accepted message and sends activation email.'
      );
      console.log(JSON.stringify({{
        status: 'ok',
        selectedBusinessType: selectedBusinessType || 'Individual',
        companyName: cfg.owner_name || cfg.company_name,
        regNo: cfg.reg_no,
        usernameIc: cfg.username_ic,
        summary: indErrs.join(' | '),
        recordedSteps,
        screenshots: {{ page1: '{shot_page1}', admin: '{shot_page1}', result: '{shot_result}' }}
      }}));
      return;
    }}

    // Decision branch (from seeds): Sabah types have an intermediate page (Next after regNo);
    // ROB/ROC/Sarawak/LLP/etc. show Company Name on the SAME page! Auto-detect cleanly.
    const compNameInput = page.locator(`[id="${{P}}companyNameId"]`);
    if (!(await compNameInput.isVisible({{ timeout: 3000 }}).catch(() => false))) {{
      const regNoEarly = page.locator(`[id="${{P}}regNo"]`);
      if (await regNoEarly.isVisible().catch(() => false)) {{
        await regNoEarly.fill(cfg.reg_no);
      }}
      await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click();
      await waitCascade(page);
      // [RECORDER]
      logStep(
        'Intermediate Registration Verification',
        'fill_and_click',
        `Business Type (${{selectedBusinessType || cfg.business_type_label}}), Business Registration No -> Next`,
        `Intermediate registration number verification page shown for ${{cfg.business_type_label}}.`,
        'System validates registration number and opens Company Information page.'
      );
    }}

    // Step 4: Company Information
    await compNameInput.waitFor({{ state: 'visible', timeout: 20000 }});
    await compNameInput.fill(cfg.company_name);
    const estTrig = page.locator(`[id="${{P}}estDateCalId"] button.ui-datepicker-trigger`).first();
    if (await estTrig.isVisible().catch(() => false)) {{
      await pickDate(page, estTrig, 4, 2024, 15);
    }}
    // Seed lesson: fill regNo AFTER datepicker (datepicker AJAX can wipe regNo!)
    const regNoField = page.locator(`[id="${{P}}regNo"]`);
    if ((await regNoField.isVisible().catch(() => false)) && !(await regNoField.isDisabled().catch(() => false))) {{
      await regNoField.fill(cfg.reg_no);
    }}
    await page.locator(`[id="${{P}}compAdd1"]`).fill('No. 12, Jalan Automasi 1');

    // Cascading location dropdowns (State -> [Division for Sarawak] -> District -> City -> [Local Authority])
    if (await page.locator('div[id$="busState"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'busState', cfg.state, true, 1);
    }}
    if (cfg.state === 'SARAWAK' && await page.locator('div[id$="busDivision"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'busDivision', cfg.division || 'KUCHING', true, 1);
    }}
    if (await page.locator('div[id$="busDistrict"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'busDistrict', cfg.district, true, 1);
    }}
    if (await page.locator('div[id$="busCity"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'busCity', cfg.city, true, 1);
    }}
    const laDiv = page.locator('div[id$="localAuthorityId"]').first();
    if (await laDiv.isVisible().catch(() => false)) {{
      const laCls = (await laDiv.getAttribute('class').catch(() => '')) || '';
      const laTxt = (await laDiv.innerText().catch(() => '')).trim();
      if (!laCls.includes('ui-state-disabled') && (!laTxt || /select|pilih/i.test(laTxt))) {{
        await selectPfDropdown(page, 'localAuthorityId', cfg.local_authority || 'Majlis', true, 1);
      }}
    }}

    // Map coordinates (direct enable & fill — avoids flaky Google Maps popup)
    await page.$eval('input[name*="gmapInput:plat"]', el => el.removeAttribute('disabled')).catch(() => {{}});
    await page.fill('input[name*="gmapInput:plat"]', '5.980408').catch(() => {{}});
    await page.$$eval('input[name*="gmapInput:pl"]', els => els.forEach(el => el.removeAttribute('disabled'))).catch(() => {{}});
    await page.fill('input[name*="gmapInput:plng"]', '116.073457').catch(() => {{}});

    await page.locator(`[id="${{P}}compPostCodeMy"]`).fill(cfg.postcode || '53100');
    await page.locator(`[id="${{P}}telNoId:areaCodeCompId"]`).fill(cfg.tel_area || '03');
    await page.locator(`[id="${{P}}telNoId:phoneNoCompId"]`).fill('1234567');

    // Business Network checkbox (MOF Contractor)
    if (cfg.account_type_key === 'mof_contractor') {{
      const bnBox = page.locator('fieldset, div.ui-panel', {{ hasText: /Business Network/i }}).locator('.ui-chkbox-box').first();
      if (await bnBox.isVisible().catch(() => false)) {{
        await bnBox.scrollIntoViewIfNeeded();
        await bnBox.click();
      }}
    }}

    // Owner Info — uses USER'S MANDATORY username_ic as Owner IC!
    const ownerRow = page.locator('[id$="tableOwner_data"] tr[data-ri="0"]');
    if (await ownerRow.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
      await ownerRow.locator('input.ui-inputtext[type="text"]').first().fill(cfg.owner_name || 'Pengarah Ujian');
      await ownerRow.locator('input.ui-inputtext[type="text"]').nth(1).fill(cfg.username_ic);
      const ownerEquityBox = ownerRow.locator('.ui-chkbox-box').last();
      if (await ownerEquityBox.isVisible().catch(() => false)) {{
        await ownerEquityBox.click().catch(() => {{}});
      }}
    }}

    // Nature of Business (first row)
    await page.locator(`[id="${{P}}busiNatureId:busiNatureIdlovBtn"]`).click();
    const nobRow = page.locator('.ui-dialog:visible tbody[id$="_data"] tr[data-ri="0"] .ui-chkbox-box').first();
    await nobRow.waitFor({{ state: 'visible', timeout: 15000 }});
    await nobRow.click();
    await page.getByRole('button', {{ name: /^Select$|^Pilih$/i }}).click();
    await waitCascade(page);

    // Bank Info (click payment checkbox BEFORE typing account number per seed lesson!)
    await page.locator(`[id="${{P}}addBnkBtnId"]`).click();
    await selectPfDropdown(page, 'bankInfoId:0:bankNameId', 'AGROBANK', false, 1);
    await waitCascade(page);
    const bankPayChk = page.locator('[id*="bankInfoId:0"] .ui-chkbox-box').first();
    if (await bankPayChk.isVisible().catch(() => false)) {{
      await bankPayChk.click().catch(() => {{}});
      await waitCascade(page);
    }}
    const accInput = page.locator(`[id="${{P}}bankInfoId:0:bankAccNoId"]`);
    await accInput.waitFor({{ state: 'visible', timeout: 15000 }});
    await accInput.click();
    await accInput.fill('');
    await accInput.pressSequentially('1234567890', {{ delay: 40 }});

    // Professional Body (MOF Consultant only)
    if (cfg.account_type_key === 'mof_consultant') {{
      const addProf = page.locator('fieldset, div.ui-panel', {{ hasText: /Professional Body|Badan Profesional/i }}).getByRole('button', {{ name: /^(Add|Tambah)$/i }}).first();
      const addProfFallback = page.getByRole('button', {{ name: 'Add' }}).nth(2);
      const profBtn = (await addProf.isVisible().catch(() => false)) ? addProf : addProfFallback;
      if (await profBtn.isVisible().catch(() => false)) {{
        await profBtn.click();
        await waitCascade(page);
        await selectPfDropdown(page, 'profBodyId:0:profBodyName', 'Audit Test Professional', false, 1);
        await page.locator(`[id="${{P}}profBodyId:0:assocBodyRegNoId"]`).fill('12437654');
        await pickDate(page, page.locator(`[id="${{P}}profBodyId:0:assocBodyExpDateId"] button.ui-datepicker-trigger`), 11, 2027, 31);
      }}
    }}

    // Guard against late PrimeFaces AJAX wiping upper Page 1 fields (seen on Sabah Sole)
    if (await compNameInput.isVisible().catch(() => false) && !(await compNameInput.inputValue().catch(() => '')).trim()) {{
      await compNameInput.fill(cfg.company_name);
    }}
    if ((await regNoField.isVisible().catch(() => false)) && !(await regNoField.isDisabled().catch(() => false)) && !(await regNoField.inputValue().catch(() => '')).trim()) {{
      await regNoField.fill(cfg.reg_no);
    }}
    const estInpCheck = page.locator(`[id="${{P}}estDateCalId_input"]`).first();
    if (await estInpCheck.isVisible().catch(() => false) && !(await estInpCheck.inputValue().catch(() => '')).trim()) {{
      if (await estTrig.isVisible().catch(() => false)) await pickDate(page, estTrig, 4, 2024, 15);
    }}
    const add1Check = page.locator(`[id="${{P}}compAdd1"]`).first();
    if (await add1Check.isVisible().catch(() => false) && !(await add1Check.inputValue().catch(() => '')).trim()) {{
      await add1Check.fill('No. 12, Jalan Automasi 1');
    }}
    const coordXCheck = page.locator('input[id*="coordX"], input[id*="coorX"], input[id*="latitude"]').first();
    const coordYCheck = page.locator('input[id*="coordY"], input[id*="coorY"], input[id*="longitude"]').first();
    if (await coordXCheck.isVisible().catch(() => false) && !(await coordXCheck.inputValue().catch(() => '')).trim()) {{
      await coordXCheck.fill(cfg.coord_x || '3.1390');
    }}
    if (await coordYCheck.isVisible().catch(() => false) && !(await coordYCheck.inputValue().catch(() => '')).trim()) {{
      await coordYCheck.fill(cfg.coord_y || '101.6869');
    }}

    await page.screenshot({{ path: '{shot_page1}', fullPage: true }});

    // Next -> Supplier Administrator Page
    await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click();
    await page.locator('td:has-text("supplier administrator same as owner"), tr:has-text("supplier administrator same as owner"), [id$="fullName"]').first().waitFor({{ state: 'visible', timeout: 25000 }});
    // [RECORDER]
    logStep(
      'Company Information',
      'fill_form',
      `Supplier Type (${{cfg.portal_supplier_type || 'N/A'}}), Business Type (${{selectedBusinessType || cfg.business_type_label}}), Company Name, Establishment Date, Business Registration No, Address, State/District/City${{cfg.state === 'SARAWAK' ? '/Division' : ''}}, Postcode, Telephone, Owner Info, Nature of Business, Bank Info${{cfg.account_type_key === 'mof_contractor' ? ', Business Network' : ''}}${{cfg.account_type_key === 'mof_consultant' ? ', Professional Body' : ''}} -> Next`,
      `Business Type=${{cfg.business_type_label}}; State=${{cfg.state}}; fill Business Registration No after Establishment Datepicker; tick Bank payment checkbox before entering Bank Account No.`,
      'System validates Company Information and navigates to Supplier Administrator page.'
    );

    const sameOwnerChk = page.locator('td:has-text("supplier administrator same as owner") .ui-chkbox-box, tr:has-text("supplier administrator same as owner") .ui-chkbox-box').first();
    if (await sameOwnerChk.isVisible().catch(() => false)) {{
      await sameOwnerChk.click();
      await page.waitForTimeout(1200);
      await waitCascade(page);
    }}

    const adminFullName = page.locator(`[id="${{P}}fullName"]`);
    if (!(await adminFullName.inputValue().catch(() => '')).trim()) {{
      await adminFullName.fill(cfg.owner_name || 'Pengarah Ujian');
    }}
    const adminIdNo = page.locator(`[id="${{P}}txtIdNumber1"]`);
    if (!(await adminIdNo.inputValue().catch(() => '')).trim()) {{
      await adminIdNo.fill(cfg.username_ic);
    }}
    const eqRoleBox = page.locator('td span:has-text("Equity Owner"), label:has-text("Equity Owner")').first().locator('xpath=preceding::div[contains(@class,"ui-chkbox-box")][1]');
    if (await eqRoleBox.isVisible().catch(() => false)) {{
      const isChecked = await eqRoleBox.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
      if (!isChecked) await eqRoleBox.click().catch(() => {{}});
    }}

    await selectPfDropdown(page, 'salutationId', 'Cik', false, 1);
    await page.locator('tr', {{ hasText: 'Bumiputera' }}).locator('.ui-radiobutton-box').first().click();
    await pickDate(
      page,
      page.locator(`[id="${{P}}dobCalId"] button.ui-datepicker-trigger, [id="${{P}}dobCalId_input"] ~ button.ui-datepicker-trigger`).first(),
      4, 1990, 20
    );
    await page.locator(`label[for="${{P}}religionId:0"]`).click();
    await page.locator(`[id="${{P}}txtPermAdd1"]`).fill('34, Taman Kenari');
    await page.locator('tr', {{ hasText: 'Position in Business / Company' }}).locator('td.tdContent input[type="text"]').first().fill('Director');

    await selectPfDropdown(page, 'cmbPermState', cfg.state, true, 1);
    if (cfg.state === 'SARAWAK') {{
      await waitCascade(page);
      const admDiv = page.locator('tr', {{ hasText: /Division|Bahagian/i }}).locator('div.ui-selectonemenu:visible').first();
      const admDivFallback = page.locator('div.ui-selectonemenu[id*="Div"]:visible, div.ui-selectonemenu[id*="div"]:visible').first();
      const targetDiv = (await admDiv.isVisible({{ timeout: 4000 }}).catch(() => false)) ? admDiv : admDivFallback;
      if (await targetDiv.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
        const divId = await targetDiv.getAttribute('id');
        if (divId) await selectPfDropdown(page, divId.split(':').slice(-1)[0], cfg.division || 'KUCHING', true, 1);
      }}
    }}
    await selectPfDropdown(page, 'cmbPermDistrict', cfg.district, true, 1);
    await selectPfDropdown(page, 'cmbPermCity', cfg.city, true, 1);

    await page.locator(`[id="${{P}}txtMobileNoId:areaCodeCompId"]`).fill('012');
    await page.locator(`[id="${{P}}txtMobileNoId:phoneNoCompId"]`).fill('1234567');
    await page.locator(`[id="${{P}}txtPermPostcodeMy"]`).fill(cfg.postcode || '53100');
    await page.locator('[id$="usrEmail"]').fill(cfg.email);
    await page.locator('[id$="conEmail"]').fill(cfg.email);

    const sameAddrBox = page.locator(`[id="${{P}}chkAddMode"] .ui-chkbox-box, tr:has-text("Same as above") .ui-chkbox-box`).first();
    if (await sameAddrBox.isVisible().catch(() => false)) {{
      await sameAddrBox.click();
      await waitCascade(page);
    }}

    if (!(await adminFullName.inputValue().catch(() => '')).trim()) await adminFullName.fill(cfg.owner_name || 'Pengarah Ujian');
    if (!(await adminIdNo.inputValue().catch(() => '')).trim()) await adminIdNo.fill(cfg.username_ic);
    const salLabel = (await page.locator('div[id$="salutationId"] label.ui-selectonemenu-label').first().innerText().catch(() => '')).trim();
    if (!salLabel || /select|pilih/i.test(salLabel)) {{
      await selectPfDropdown(page, 'salutationId', 'Cik', false, 1);
    }}

    await page.screenshot({{ path: '{shot_admin}', fullPage: true }});

    // Submit -> T&C Dialog -> Final Submit
    await page.getByRole('button', {{ name: /^(Submit|Serah)$/i }}).click();
    const tncDialog = page.locator('.ui-dialog:visible').last();
    await tncDialog.waitFor({{ state: 'visible', timeout: 15000 }});
    await tncDialog.locator('.ui-chkbox-box').first().click();
    await tncDialog.getByRole('button', {{ name: /Proceed|Seterusnya/i }}).first().click({{ timeout: 20000 }});
    await page.waitForTimeout(1500);
    const finalSubmitBtn = page.getByRole('button', {{ name: /^(Submit|Serah)$/i }}).first();
    if (await finalSubmitBtn.isVisible().catch(() => false)) {{
      await finalSubmitBtn.click({{ timeout: 20000, force: true }}).catch(() => {{}});
    }}
    await page.waitForTimeout(5000);
    await page.waitForLoadState('networkidle').catch(() => {{}});
    await page.screenshot({{ path: '{shot_result}', fullPage: true }});

    const bodyText = await page.locator('body').innerText();
    const accepted = /accepted|diterima/i.test(bodyText);
    const errLines = bodyText.split('\\n').map(l => l.trim()).filter(l => /error|invalid|mandatory|not valid|already exist|accepted/i.test(l)).slice(0, 12);
    if (!accepted) {{
      throw new Error('Registration did not show accepted message. Portal messages: ' + errLines.join(' | '));
    }}
    // [RECORDER]
    logStep(
      'Supplier Administrator',
      'fill_and_submit',
      'Supplier administrator same as owner, Full Name, ID No, Equity Owner, Salutation, Bumiputera, DOB, Religion, Permanent Address, Position, State/District/City, Mobile No, Postcode, Email, Confirm Email, Same as above -> Submit -> T&C Dialog Checkbox -> Proceed -> Submit',
      'Email and Confirm Email must match; T&C confirmation dialog must be accepted before final submission.',
      'Portal displays registration accepted message and sends activation email with Activation Key.'
    );

    console.log(JSON.stringify({{
      status: 'ok',
      selectedBusinessType: selectedBusinessType || cfg.business_type_label,
      companyName: cfg.company_name,
      regNo: cfg.reg_no,
      usernameIc: cfg.username_ic,
      summary: errLines.join(' | '),
      recordedSteps,
      screenshots: {{ page1: '{shot_page1}', admin: '{shot_admin}', result: '{shot_result}' }}
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_result}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      recordedSteps,
      errorScreenshot: '{shot_result}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""


def _build_phase3_post_login_js(
    plan: dict[str, Any],
    shot_declare: str,
    shot_approved: str,
    shot_final: str,
    headless: bool,
) -> str:
    """Decision-driven Phase 3 post-login onboarding JS.

    Handles ALL 3 account modes (Basic, MOF Contractor, MOF Consultant) and ALL 13 business types
    using the exact personnel/capital/category-code/catalogue/softcert rules from the 27 seed scripts.
    """
    base_url = _core._base_url(plan["environment"])
    return f"""
const {{ chromium }} = require('{_core._PLAYWRIGHT_MODULE}');
{_core._JS_TIMEOUT_RETRY_HELPERS}
const BASE = '{base_url}';
const DASHBOARD_URL = BASE + '/web/epapp/dashboard#!';
const TASK_LIST_URL = BASE + '/web/epapp/task-list#!';
const VIRTUAL_CERT_URL = BASE + '/web/epapp/view-virtual-certification#!';
const PENDING_PROCESS_URL = BASE + '/NGeP-portlet/rest/sm/smpendingprocess';

function normStr(s) {{
  return String(s || '').toLowerCase().replace(/\\s+/g, ' ').trim();
}}

async function waitAjax(page, pauseMs = 1000) {{
  // Only wait for PrimeFaces AJAX loading spinner (.ui-blockui), NEVER .ui-widget-overlay
  // (which stays visible intentionally whenever a modal dialog is open!).
  await page.waitForSelector('.ui-blockui:visible, .ui-blockui-content:visible', {{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
  await page.waitForLoadState('networkidle', {{ timeout: 4000 }}).catch(() => {{}});
  if (pauseMs > 0) await page.waitForTimeout(pauseMs);
}}

async function dismissModalsAndEnglish(page) {{
  await page.getByRole('button', {{ name: /^OK$/i }}).first().click({{ timeout: 1500 }}).catch(() => {{}});
  await page.locator('.ui-dialog:visible a.ui-dialog-titlebar-close').first().click({{ timeout: 1500 }}).catch(() => {{}});
  await page.waitForSelector('.ui-blockui:visible, .ui-blockui-content:visible', {{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
  const lang = page.locator('[id="_82_languageId"]');
  if (await lang.isVisible().catch(() => false)) {{
    if ((await lang.inputValue().catch(() => '')) !== 'en_US') {{
      await lang.selectOption('en_US');
      await page.waitForTimeout(2000);
    }}
  }}
}}

async function loginAs(page, uid, pwd) {{
  for (let attempt = 1; attempt <= 3; attempt++) {{
    try {{
      await safeGoto(page, BASE + '/web/epapp/dashboard', 2, 60000);
      await page.locator('#username, .user-avatar-link.dropdown-toggle').first().waitFor({{ state: 'visible', timeout: 45000 }}).catch(() => {{}});
      if (await page.locator('#username').isVisible().catch(() => false)) {{
        await page.locator('#username').fill(uid);
        await page.locator('#password').fill(pwd);
        await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
        await page.waitForURL(u => u.toString().includes('/web/epapp/'), {{ timeout: 45000 }}).catch(() => {{}});
        await page.waitForTimeout(2500);
        await page.waitForLoadState('networkidle', {{ timeout: 5000 }}).catch(() => {{}});
      }}
      if (!page.url().includes('/web/epapp/dashboard') && !page.url().includes('ssologin')) {{
        await safeGoto(page, DASHBOARD_URL, 2, 60000);
        await page.waitForLoadState('networkidle', {{ timeout: 5000 }}).catch(() => {{}});
      }}
      if (!page.url().includes('ssologin') && page.url().includes('/web/epapp/')) {{
        await dismissModalsAndEnglish(page);
        return;
      }}
    }} catch (err) {{
      if (attempt === 3) throw err;
      await page.waitForTimeout(2000);
    }}
  }}
  throw new Error('Login failed for ' + uid);
}}

async function ensureDashboard(page, uid, pwd) {{
  await safeGoto(page, DASHBOARD_URL, 2, 60000);
  await waitAjax(page, 1800);
  if (page.url().includes('ssologin') || (await page.locator('#username').isVisible().catch(() => false))) {{
    await loginAs(page, uid, pwd);
    await safeGoto(page, DASHBOARD_URL, 2, 60000);
    await waitAjax(page, 1800);
  }}
  await dismissModalsAndEnglish(page);
}}

async function logoutUser(page) {{
  await safeGoto(page, DASHBOARD_URL, 2, 60000);
  await waitAjax(page, 1200);
  const avatar = page.locator('.user-avatar-link.dropdown-toggle').first();
  await avatar.waitFor({{ state: 'visible', timeout: 25000 }});
  await avatar.click();
  await page.waitForTimeout(800);
  const signOut = page.getByRole('menuitem').filter({{ hasText: /Sign Out|Log Keluar/i }}).first();
  await signOut.waitFor({{ state: 'visible', timeout: 10000 }});
  await signOut.click();
  await page.waitForLoadState('networkidle').catch(() => {{}});
  await page.waitForTimeout(2000);
}}

async function selectPfMenu(page, suffix, targetText, fallbackIdx = 1) {{
  const trigger = page.locator(`[id$="${{suffix}}_label"], div[id$="${{suffix}}"] .ui-selectonemenu-trigger`).first();
  const panel = page.locator(`[id$="${{suffix}}_panel"]`).first();
  await trigger.waitFor({{ state: 'visible', timeout: 25000 }});
  await trigger.scrollIntoViewIfNeeded();
  await trigger.click();
  await panel.waitFor({{ state: 'visible', timeout: 10000 }}).catch(async () => {{
    await page.locator(`div[id$="${{suffix}}"] .ui-selectonemenu-trigger`).first().click();
    await panel.waitFor({{ state: 'visible', timeout: 10000 }});
  }});
  const items = panel.locator('li.ui-selectonemenu-item');
  await items.first().waitFor({{ state: 'attached', timeout: 10000 }});
  const texts = await items.allInnerTexts();
  const want = normStr(targetText);
  let idx = texts.findIndex(t => normStr(t) === want);
  if (idx === -1) idx = texts.findIndex(t => normStr(t).includes(want) || want.includes(normStr(t)));
  if (idx === -1) idx = Math.min(fallbackIdx, Math.max(0, texts.length - 1));
  await items.nth(idx).scrollIntoViewIfNeeded().catch(() => {{}});
  await items.nth(idx).click();
  await panel.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
  await waitAjax(page, 900);
}}

async function fillAndConfirm(page, locator, val) {{
  await locator.waitFor({{ state: 'visible', timeout: 20000 }});
  await locator.fill(val);
  await locator.press('Tab').catch(() => {{}});
  await waitAjax(page, 400);
}}

async function fillAddrBlock(page, addrSuffix, postSuffix, stateSuffix, distSuffix, citySuffix, addrVal, postVal) {{
  for (let a = 1; a <= 3; a++) {{
    await selectPfMenu(page, stateSuffix, 'KEDAH');
    await selectPfMenu(page, distSuffix, 'BALING');
    await selectPfMenu(page, citySuffix, 'BALING');
    await fillAndConfirm(page, page.locator(`[id$="${{addrSuffix}}"]:visible`).first(), addrVal);
    await fillAndConfirm(page, page.locator(`[id$="${{postSuffix}}"]:visible`).first(), postVal);
    const av = await page.locator(`[id$="${{addrSuffix}}"]:visible`).first().inputValue().catch(() => '');
    const pv = await page.locator(`[id$="${{postSuffix}}"]:visible`).first().inputValue().catch(() => '');
    if (av.trim() === addrVal && pv.trim() === postVal) return;
    await waitAjax(page, 600);
  }}
}}

async function selectCategoryCodeLevel(page, suffix, codeOrPrefix) {{
  // Works for both standard <select> (catCodeLvl1..3) and PrimeFaces SelectOneMenu
  const sel = page.locator(`select[id$="${{suffix}}"]:visible, select[id$="${{suffix}}_input"]`).first();
  for (let attempt = 1; attempt <= 5; attempt++) {{
    const opts = await sel.evaluate((el) => {{
      if (!el || !el.options) return [];
      return Array.from(el.options).map(o => ({{ value: o.value, text: (o.textContent || '').trim() }}));
    }}).catch(() => []);
    const validOpts = opts.filter(o => o.value && !/select one|pilih satu/i.test(o.text));
    if (validOpts.length === 0) {{
      await waitAjax(page, 1200);
      continue;
    }}

    let target = null;
    const want = String(codeOrPrefix || '').trim();
    if (want) {{
      // 1) Exact value match
      target = validOpts.find(o => o.value === want);
      // 2) Code prefix match like "22 -" or "01 -" or "34 -"
      if (!target) {{
        const rx = new RegExp('^' + want.replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&') + '(\\\\s*-|\\\\s|$)', 'i');
        target = validOpts.find(o => rx.test(o.text));
      }}
      // 3) Substring match
      if (!target) {{
        target = validOpts.find(o => o.text.toLowerCase().includes(want.toLowerCase()));
      }}
    }}
    if (!target) target = validOpts[0];

    // If native <select> is visible, use selectOption; else use PrimeFaces menu
    if (await sel.isVisible().catch(() => false)) {{
      await sel.selectOption(target.value);
      await waitAjax(page, 1000);
    }} else {{
      await selectPfMenu(page, suffix, target.text, 1);
    }}
    return target.text;
  }}
  throw new Error('Category dropdown never populated for ' + suffix);
}}

async function uploadMandatoryDocs(page, defaultPdfPath, bankStmtPdfPath) {{
  await page.locator('tbody[id$="mandatoryTableId_data"] tr[data-ri]').first().waitFor({{ state: 'visible', timeout: 30000 }}).catch(() => {{}});
  let rows = page.locator('tbody[id$="mandatoryTableId_data"] tr[data-ri]');
  if ((await rows.count()) === 0) {{
    const table = page.locator('table').filter({{ hasText: /Upload Document|Muat Naik/i }}).filter({{ hasText: /Document Name|Nama Dokumen/i }}).first();
    await table.waitFor({{ state: 'visible', timeout: 30000 }});
    rows = table.locator('tbody tr').filter({{ has: page.locator('img[src*="upload"], img[src*="/ai/"]') }});
  }}
  const rowCount = await rows.count();
  for (let i = 0; i < rowCount; i++) {{
    const row = rows.nth(i);
    const uploadedLinkText = (await row.locator('a[id$=":file"], td:nth-child(4) a, td:nth-child(5) a').allInnerTexts().catch(() => [])).join(' ').trim();
    if (uploadedLinkText.length > 0) continue;

    const rowText = (await row.innerText().catch(() => '')).toUpperCase();
    const isAiIcon = (await row.locator('img[src*="/ai/"]').count().catch(() => 0)) > 0;
    const isBankStmtRow = isAiIcon || /PENYATA AKAUN BANK|SLIP DEPOSIT|BANK STATEMENT|CURRENT ACCOUNT/.test(rowText);
    const fileToUpload = (isBankStmtRow && bankStmtPdfPath) ? bankStmtPdfPath : defaultPdfPath;

    const trigger = row.locator('img[src*="upload"], img[src*="/ai/"], a[id*="upload"]').first();
    await trigger.waitFor({{ state: 'visible', timeout: 15000 }});
    await trigger.scrollIntoViewIfNeeded();
    await trigger.click();

    const dialog = page.locator('.ui-dialog:visible').filter({{ has: page.locator('input[type="file"]') }}).last();
    await dialog.waitFor({{ state: 'visible', timeout: 15000 }});
    const fileInput = dialog.locator('input[type="file"]').first();
    await fileInput.waitFor({{ state: 'attached', timeout: 15000 }});
    await fileInput.setInputFiles(fileToUpload);
    await page.waitForTimeout(1000);

    const uploadBtn = dialog.locator('td.start button, button:has-text("Upload"), button:has-text("Muat Naik"), button:has-text("Start")').first();
    if (await uploadBtn.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
      await uploadBtn.click();
    }}
    await dialog.locator('tr.template-upload').first().waitFor({{ state: 'hidden', timeout: 30000 }}).catch(() => {{}});
    await waitAjax(page, 2500);

    const confirmBtn = page.locator('.ui-dialog:visible button:has-text("OK"), .ui-dialog:visible button:has-text("Confirm"), .ui-dialog:visible button:has-text("Sahkan"), .ui-dialog:visible button:has-text("Proceed"), .ui-dialog:visible button:has-text("Teruskan"), .ui-dialog:visible button:has-text("Close"), .ui-dialog:visible button:has-text("Tutup")').first();
    if (await confirmBtn.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
      await confirmBtn.click();
      await waitAjax(page, 1000);
    }}
    const closeBtn = dialog.locator('.ui-dialog-titlebar-close').first();
    if (await closeBtn.isVisible({{ timeout: 2500 }}).catch(() => false)) {{
      await closeBtn.click();
    }}
    await dialog.waitFor({{ state: 'hidden', timeout: 10000 }}).catch(() => {{}});
    await waitAjax(page, 800);
  }}
}}

async function detectCompanyAndAppNo(page) {{
  await safeGoto(page, DASHBOARD_URL, 2, 45000);
  await waitAjax(page, 1200);
  const overview = page.getByRole('menuitem', {{ name: /Overview|Paparan/i }}).first();
  if (await overview.isVisible().catch(() => false)) {{
    await overview.click();
    await waitAjax(page, 1200);
  }}
  const body = await page.locator('body').innerText();
  const appMatch = body.match(/(KN|JN|KB|KU|KA|KR|JA|JB|JU|JR)-\\d{{8}}-\\d{{4}}/);
  return {{ appNo: appMatch ? appMatch[0] : '' }};
}}

async function getAssignedOfficer(page, applicationNo) {{
  await safeGoto(page, DASHBOARD_URL, 2, 45000);
  await waitAjax(page, 1000);
  const docInput = page.locator('[id="_taskStatusSearch_WAR_NGePportlet_:form:j_idt6"]');
  await docInput.waitFor({{ state: 'visible', timeout: 25000 }});
  await docInput.fill(applicationNo);
  await page.getByRole('button', {{ name: /^Search$|^Cari$/i }}).first().click();
  await waitAjax(page, 2000);
  const assignedRow = page.getByRole('row').filter({{ hasText: /\\[\\d{{12}}/ }}).filter({{ hasText: /Assigned|Ditugaskan|Diagihkan/i }}).last();
  await assignedRow.waitFor({{ state: 'visible', timeout: 25000 }});
  const text = await assignedRow.innerText();
  const matches = [...text.matchAll(/\\[(\\d{{12}})/g)].map(m => m[1]);
  if (!matches.length) throw new Error('No 12-digit officer ID in row: ' + text);
  return matches[0];
}}

async function ensureRoleChecked(page, roleRx) {{
  const roleBox = page.locator('[id$="shrRolesPanel_content"] span, td span').filter({{ hasText: roleRx }}).first().locator('xpath=preceding::div[contains(@class,"ui-chkbox-box")][1]');
  if (await roleBox.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
    const isChecked = await roleBox.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
    if (!isChecked) {{
      await roleBox.click();
      await waitAjax(page, 700);
    }}
    return true;
  }}
  return false;
}}

async function ensureAddressCheckboxesChecked(page) {{
  for (const sel of [
    '[id$="resiAddrPan"] .ui-chkbox-box, tr:has-text("Same as permanent address") .ui-chkbox-box, tr:has-text("Sama seperti alamat tetap") .ui-chkbox-box',
    '[id$="offcAddrPan"] .ui-chkbox-box, tr:has-text("Same as company address") .ui-chkbox-box, tr:has-text("Sama seperti alamat syarikat") .ui-chkbox-box',
  ]) {{
    const boxes = page.locator(sel);
    const cnt = await boxes.count().catch(() => 0);
    for (let i = 0; i < cnt; i++) {{
      const box = boxes.nth(i);
      if (await box.isVisible().catch(() => false)) {{
        const active = await box.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
        if (!active) {{
          await box.click();
          await waitAjax(page, 500);
        }}
      }}
    }}
  }}
}}

async function fillShareholderAddrBlocksIfEmpty(page) {{
  const blocks = [
    ['equiPersPermAddrLine', 'equiPersPermAddrPostCodeMy', 'shrPermState', 'shrPermDist', 'shrPermCity', 'No 1, Test', '12312'],
    ['equiPersMailAddrLine', 'equiPersMailAddrPostCodeMy', 'shrMailState', 'shrMailDist', 'shrMailCity', 'No 2, Test', '12312'],
    ['equiPersResiAddrLine', 'equiPersResdAddrPostCodeMy', 'shrResState', 'shrResDist', 'shrResCity', 'No 3, Test', '12312'],
    ['equiPersOffcAddrLine', 'equiPersOffcAddrPostCodeMy', 'shrOffState', 'shrOffDist', 'shrOffCity', 'No 4, Test', '12312'],
  ];
  for (const [addrSuf, postSuf, stSuf, distSuf, citySuf, addrVal, postVal] of blocks) {{
    if (!(await page.locator(`[id$="${{stSuf}}"]`).isVisible().catch(() => false))) continue;
    const curAddr = await page.locator(`[id$="${{addrSuf}}"]:visible`).first().inputValue().catch(() => '');
    if (!curAddr.trim()) {{
      await fillAddrBlock(page, addrSuf, postSuf, stSuf, distSuf, citySuf, addrVal, postVal);
    }}
  }}
  await ensureAddressCheckboxesChecked(page);
}}

async function addWorkExperience(page, companyName) {{
  const addWe = page.locator('button[onclick*="equiJobFunctionInfo"]').first();
  if (!(await addWe.isVisible({{ timeout: 2500 }}).catch(() => false))) return;
  const wePanel = page.locator('fieldset, div.ui-panel', {{ hasText: /Work Experience|Pengalaman Kerja/i }}).first();
  if ((await wePanel.locator('tbody tr[data-ri]').count().catch(() => 0)) > 0) return;
  await addWe.click();
  await waitAjax(page, 1200);
  const dlg = page.locator('[id$="equiJobFunctionInfo"], .ui-dialog:visible').filter({{ hasText: /Working Experience|Work Experience|Pengalaman Kerja/i }}).last();
  await dlg.waitFor({{ state: 'visible', timeout: 10000 }}).catch(() => {{}});
  const cmp = dlg.locator('input[id$="equiJbFnInfCmpName"]').first();
  if (await cmp.isVisible().catch(() => false)) {{
    await cmp.fill(companyName || 'Auto Test Company');
  }}
  const desg = dlg.locator('input[id$="equiJbFnInfDesg"]').first();
  if (await desg.isVisible().catch(() => false)) {{
    await desg.fill('Director');
  }}
  if (await dlg.locator('[id$="YrFrm"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'YrFrm', '2020', 1);
  }}
  if (await dlg.locator('[id$="YrTo"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'YrTo', '2024', 1);
  }}
  await dlg.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).first().click();
  await waitAjax(page, 1500);
  await dlg.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(async () => {{
    await dlg.getByRole('button', {{ name: /^Cancel$|^Batal$/i }}).first().click({{ timeout: 2000 }}).catch(() => {{}});
    await waitAjax(page, 800);
  }});
}}

async function addProfessionalBody(page) {{
  const addPb = page.locator('button[onclick*="equiShrProfBeanInfo"]').first();
  if (!(await addPb.isVisible({{ timeout: 2500 }}).catch(() => false))) return;
  // Match panel HEADER specifically (avoid matching company name "AUTO MOF PROFESSIONAL BODY ..." in Work Experience!)
  const pbPanel = page.locator('fieldset:has(legend:has-text("PROFESSIONAL BODY")), div.ui-panel:has(.ui-panel-title:has-text("PROFESSIONAL BODY")), div.ui-panel:has(.ui-panel-title:has-text("BADAN PROFESIONAL"))').first();
  if ((await pbPanel.locator('tbody tr[data-ri]').count().catch(() => 0)) > 0) return;
  await addPb.click();
  await waitAjax(page, 1200);
  const dlg = page.locator('[id$="equiShrProfBeanInfo"], .ui-dialog:visible').filter({{ hasText: /Professional Body|Badan Profesional/i }}).last();
  await dlg.waitFor({{ state: 'visible', timeout: 10000 }}).catch(() => {{}});
  if (await dlg.locator('[id$="equiStfPrdBdyLbl"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'equiStfPrdBdyLbl', 'Audit Test Professional', 1);
  }}
  const reg = dlg.locator('input[id$="equiPrfBdyRegNo"]').first();
  if (await reg.isVisible().catch(() => false)) {{
    await reg.fill('12437654');
  }}
  const calTrig = dlg.locator('.ui-datepicker-trigger').first();
  if (await calTrig.isVisible().catch(() => false)) {{
    await calTrig.click();
    await page.locator('#ui-datepicker-div').waitFor({{ state: 'visible', timeout: 8000 }}).catch(() => {{}});
    const targetYr = String(new Date().getFullYear() + 5);
    const yrSel = page.locator('#ui-datepicker-div select.ui-datepicker-year');
    if ((await yrSel.locator(`option[value="${{targetYr}}"]`).count().catch(() => 0)) > 0) {{
      await yrSel.selectOption(targetYr);
    }}
    await page.locator('#ui-datepicker-div td:not(.ui-datepicker-unselectable) a').first().click().catch(() => {{}});
    await waitAjax(page, 600);
  }}
  await dlg.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).first().click();
  await waitAjax(page, 1500);
  await dlg.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(async () => {{
    await dlg.getByRole('button', {{ name: /^Cancel$|^Batal$/i }}).first().click({{ timeout: 2000 }}).catch(() => {{}});
    await waitAjax(page, 800);
  }});
}}

async function addAcademicQualification(page, qualLevel) {{
  // Add Academic Qualification (exact IDs: equiStfAcaYr, equiStfAcaInst, equiStfAcaQl, equiStfAcaEduFld)
  const addAca = page.locator('button[onclick*="equiAcadInfo"]').first();
  const addAcaFallback = page.locator('fieldset, div.ui-panel', {{ hasText: /Academic Qualification|Kelayakan Akademik/i }}).getByRole('button', {{ name: /^(Add|Tambah)$/i }}).first();
  const btn = (await addAca.isVisible({{ timeout: 2000 }}).catch(() => false)) ? addAca : addAcaFallback;
  if (!(await btn.isVisible({{ timeout: 2500 }}).catch(() => false))) return;
  const acaPanel = page.locator('fieldset, div.ui-panel', {{ hasText: /Academic Qualification|Kelayakan Akademik/i }}).first();
  if ((await acaPanel.locator('tbody tr[data-ri]').count().catch(() => 0)) > 0) return;
  await btn.click();
  await waitAjax(page, 1200);
  const dlg = page.locator('[id$="equiAcadInfo"], .ui-dialog:visible').filter({{ hasText: /Academic Qualification|Kelayakan Akademik/i }}).last();
  await dlg.waitFor({{ state: 'visible', timeout: 10000 }}).catch(() => {{}});
  if (await dlg.locator('[id$="equiStfAcaYr"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'equiStfAcaYr', '2020');
  }}
  const inst = dlg.locator('input[id$="equiStfAcaInst"]').first();
  if (await inst.isVisible().catch(() => false)) {{
    await inst.fill('Universiti Malaya');
    await waitAjax(page, 400);
  }}
  if (await dlg.locator('[id$="equiStfAcaQl"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'equiStfAcaQl', qualLevel || "Bachelor'S Degree", 1);
  }}
  if (await dlg.locator('[id$="equiStfAcaEduFld"]').isVisible().catch(() => false)) {{
    await selectPfMenu(page, 'equiStfAcaEduFld', 'Aero Angkasa', 1);
  }}
  // Re-verify Institute wasn't wiped by PrimeFaces AJAX cascades
  if (await inst.isVisible().catch(() => false)) {{
    if (!(await inst.inputValue().catch(() => '')).trim()) {{
      await inst.fill('Universiti Malaya');
    }}
  }}
  await dlg.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).first().click();
  await waitAjax(page, 1500);
  await dlg.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(async () => {{
    // Never leave an orphan modal overlay blocking the rest of the page
    await dlg.getByRole('button', {{ name: /^Cancel$|^Batal$/i }}).first().click({{ timeout: 2000 }}).catch(() => {{}});
    await waitAjax(page, 800);
  }});
}}

async function addPersonnelMember(page, cfg, roleLabelRx, extraRoleRx, qualLevel, isStaffRole = false) {{
  await page.locator('[id*="personDt_data"]').first().waitFor({{ state: 'visible', timeout: 15000 }});
  const beforeCount = await page.locator('[id*="personDt_data"] tr[data-ri]').count();
  const panelAdd = page.locator('[id$="persInfoDtPanel"] button').filter({{ hasText: /^(Add|Tambah)$/i }}).first();
  const addBtn = (await panelAdd.isVisible({{ timeout: 3000 }}).catch(() => false))
    ? panelAdd
    : page.locator('button').filter({{ hasText: /^(Add|Tambah)$/i }}).first();
  await addBtn.click();
  await waitAjax(page, 1500);
  const ic = String(Date.now() + Math.floor(Math.random() * 9000)).slice(-12);
  await page.locator('[id$="equiPerNam"]').fill('Emp_' + ic.slice(-6));
  await selectPfMenu(page, 'equiPerSalutation', 'Cik');
  await page.getByRole('button', {{ name: 'ui-button' }}).first().click();
  await page.getByRole('combobox').nth(1).selectOption('1976').catch(() => {{}});
  await page.getByRole('link', {{ name: '1', exact: true }}).click();
  await waitAjax(page, 500);
  await page.locator('[id$="equiEmail"]').fill(cfg.email);
  await page.locator('.ui-radiobutton-box').first().click();
  await waitAjax(page, 400);
  await selectPfMenu(page, 'equiPerRace', 'MELAYU');
  await page.locator('[id$="equiPerIcNum"]').fill(ic);
  await page.locator('[id$="smPerDesignation"]').fill('Manager');
  if (await page.locator('[id$="equiEpfNo"]').isVisible().catch(() => false)) {{
    await page.locator('[id$="equiEpfNo"]').fill('12345678');
  }}
  if (await page.locator('[id$="equiExper"]').isVisible().catch(() => false)) {{
    await page.locator('[id$="equiExper"]').fill('5');
  }}
  await page.locator('[id$="equiPerMob:areaCodeCompId"]').fill('012');
  await page.locator('[id$="equiPerMob:phoneNoCompId"]').fill('1234567');
  await page.getByRole('cell', {{ name: 'Muslim' }}).nth(1).click().catch(() => {{}});
  await waitAjax(page, 400);

  await ensureRoleChecked(page, roleLabelRx);
  if (extraRoleRx) {{
    await ensureRoleChecked(page, extraRoleRx);
  }}
  await waitAjax(page, 600);

  await fillShareholderAddrBlocksIfEmpty(page);
  if (await page.locator('[id$="staffEquiPersPermState"]').isVisible().catch(() => false)) {{
    await fillAddrBlock(page, 'staffEquiPersPermAddrLine', 'staffEquiPersPermAddrPostCodeMy', 'staffEquiPersPermState', 'staffEquiPersPermDist', 'staffEquiPersPermCity', 'No 5, Test', '12312');
  }}
  if (await page.locator('[id$="staffEquiPersMailState"]').isVisible().catch(() => false)) {{
    await fillAddrBlock(page, 'staffEquiPersMailAddrLine', 'staffEquiPersMailAddrPostCodeMy', 'staffEquiPersMailState', 'staffEquiPersMailDist', 'staffEquiPersMailCity', 'No 6, Test', '12312');
  }}
  await ensureAddressCheckboxesChecked(page);

  if (cfg.personnel_shape === 'consultant_4_tier' && extraRoleRx) {{
    await addWorkExperience(page, cfg.company_name);
    await addProfessionalBody(page);
  }}
  if (qualLevel) {{
    await addAcademicQualification(page, qualLevel);
    // Seed lesson: Academic dialog AJAX can wipe postcode — re-fill if empty!
    for (const pSuf of ['equiPersPermAddrPostCodeMy', 'staffEquiPersPermAddrPostCodeMy']) {{
      const pInp = page.locator(`[id$="${{pSuf}}"]:visible`).first();
      if (await pInp.isVisible().catch(() => false)) {{
        if (!(await pInp.inputValue().catch(() => '')).trim()) await pInp.fill('12312');
      }}
    }}
  }}

  for (let saveTry = 1; saveTry <= 2; saveTry++) {{
    await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).last().click();
    await waitAjax(page, 1800);
    const afterCount = await page.locator('[id*="personDt_data"] tr[data-ri]').count();
    if (afterCount > beforeCount) break;
    await ensureAddressCheckboxesChecked(page);
  }}
}}

async function runUploadCatalogueStep(page, cfg) {{
  await ensureDashboard(page, cfg.username_ic, cfg.password);
  const catLink = page.getByRole('link', {{ name: /Upload Catalogue|Muat Naik Katalog/i }}).first();
  if (!(await catLink.isVisible({{ timeout: 6000 }}).catch(() => false))) {{
    return 'Upload Catalogue already completed previously';
  }}
  await catLink.click();
  await waitAjax(page, 2500);

  const itemTitleInput = page.locator('[id$=":itemTitle"]').first();
  const draftRow = page.locator('[id$=":draftSupplierItemID_data"]').first();
  await page.locator('[id$=":itemTitle"], [id$=":draftSupplierItemID_data"]').first().waitFor({{ state: 'visible', timeout: 25000 }});

  if (!(await draftRow.isVisible().catch(() => false))) {{
    await itemTitleInput.waitFor({{ state: 'visible', timeout: 15000 }});
    for (const kw of ['Katering', 'Pembersihan']) {{
      await itemTitleInput.fill(kw);
      await page.waitForTimeout(600);
      await page.locator('[id$=":j_idt40"], button:has-text("Search"), button:has-text("Cari")').first().click();
      await waitAjax(page, 2500);
      const katTarget = page.locator('[id$=":unspscTableID_data"] a:has-text("90101603")').first();
      const firstResultLink = (await katTarget.isVisible({{ timeout: 6000 }}).catch(() => false))
        ? katTarget
        : page.locator('[id$=":unspscTableID_data"] tr a').first();
      if (await firstResultLink.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
        await firstResultLink.click();
        await waitAjax(page, 1500);
        break;
      }}
    }}
    const okCatBtn = page.locator('[id$=":j_idt114"], button:has-text("OK")').first();
    await okCatBtn.waitFor({{ state: 'visible', timeout: 15000 }});
    await okCatBtn.click();
    await waitAjax(page, 2000);
    await draftRow.waitFor({{ state: 'visible', timeout: 20000 }});
  }}

  // Price
  await page.locator('[id$=":draftSupplierItemID:0:stdPrice"], [id$=":stdPrice"]').first().fill('100');
  await waitAjax(page, 500);

  // UOM LOV — proven selector with disabled-Select guard from eperolehan_mcp_server.py
  await page.locator('[id$=":draftUomLovIdlovLink"], [id*="draftUomLovIdlovLink"]').first().click();
  await waitAjax(page, 2000);
  const uomDlg = page.locator('.ui-dialog:visible').filter({{ hasText: /UOM|Packaging/i }}).last();
  await uomDlg.waitFor({{ state: 'visible', timeout: 15000 }});
  const auRow = uomDlg.locator('tbody tr[data-ri]').filter({{ hasText: /Activity unit|unit|piece|M-2|\bAU\b/i }}).first();
  const targetUomRow = (await auRow.isVisible({{ timeout: 3000 }}).catch(() => false))
    ? auRow
    : uomDlg.locator('tbody tr[data-ri]').first();
  await targetUomRow.waitFor({{ state: 'visible', timeout: 15000 }});
  await targetUomRow.click();
  await waitAjax(page, 1000);
  const selBtn = uomDlg.locator('button:has-text("Select"), button:has-text("Pilih"), [id$=":slbtn"]').first();
  await selBtn.waitFor({{ state: 'visible', timeout: 10000 }});
  if (!(await selBtn.isDisabled().catch(() => false))) {{
    await selBtn.click();
  }} else {{
    await targetUomRow.locator('td').first().click();
    await waitAjax(page, 600);
    await selBtn.click();
  }}
  await waitAjax(page, 2000);

  // Image & Basic Spec (auto-uploads on setInputFiles; only click td.start button if present)
  await page.locator('a:has(img[title*="Upload image"]), img[title*="Upload image"], [id$=":draftSupplierItemID_data"] tr:first-child td:nth-child(6) a, [id$=":j_idt114"]').first().click();
  await waitAjax(page, 1500);
  const imgInput = page.locator('[id$=":uploadImageBasicDirect_input"], .ui-dialog:visible input[type="file"]').first();
  await imgInput.waitFor({{ state: 'attached', timeout: 15000 }});
  await imgInput.setInputFiles(cfg.imgPath);
  await waitAjax(page, 2500);
  const imgStartBtn = page.locator('.ui-dialog:visible td.start button').first();
  if (await imgStartBtn.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
    await imgStartBtn.click().catch(() => {{}});
    await waitAjax(page, 2000);
  }}
  const basicDesc = page.locator('[id$=":basicDesc"], .ui-dialog:visible textarea').first();
  await basicDesc.waitFor({{ state: 'visible', timeout: 15000 }});
  await basicDesc.fill('testing');
  await page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Close$|^Tutup$/i }}).first().click();
  await waitAjax(page, 2000);

  // Start & End dates
  await page.locator('[id$=":draftSupplierItemID_data"] button.ui-datepicker-trigger, button.ui-datepicker-trigger').first().click();
  await page.locator('#ui-datepicker-div').waitFor({{ state: 'visible', timeout: 10000 }});
  await page.locator('#ui-datepicker-div td:not(.ui-datepicker-unselectable) a').first().click();
  await waitAjax(page, 2000);
  const endDateInput = page.locator('[id$=":endDate_input"], [id$="endDate_input"]').first();
  if (!(await endDateInput.inputValue().catch(() => '')).trim()) {{
    const secondCal = page.locator('[id$=":draftSupplierItemID_data"] button.ui-datepicker-trigger, button.ui-datepicker-trigger').nth(1);
    if (await secondCal.isVisible().catch(() => false)) {{
      await secondCal.click();
      await page.locator('#ui-datepicker-div').waitFor({{ state: 'visible', timeout: 10000 }});
      const yrSel = page.locator('#ui-datepicker-div select.ui-datepicker-year');
      const targetYear = String(new Date().getFullYear() + 2);
      if ((await yrSel.locator(`option[value="${{targetYear}}"]`).count().catch(() => 0)) > 0) {{
        await yrSel.selectOption(targetYear);
      }}
      await page.locator('#ui-datepicker-div td:not(.ui-datepicker-unselectable) a').first().click();
      await waitAjax(page, 1500);
    }}
  }}

  // Seed lesson (18/11/2026): Click Save FIRST before ticking & clicking Publish so fields persist!
  const saveCatBtn = page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).first();
  if (await saveCatBtn.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
    await saveCatBtn.click();
    await waitAjax(page, 2500);
  }}

  // Tick row checkbox
  const rowChk = page.locator('[id$=":draftSupplierItemID_data"] .ui-chkbox-box').first();
  if (await rowChk.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
    const checked = await rowChk.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
    if (!checked) await rowChk.click();
  }}
  await waitAjax(page, 800);

  // Publish + Confirmation Dialog (proven filter from eperolehan_mcp_server.py)
  await page.locator('[id$=":submitLink"], button:has-text("Publish"), a:has-text("Publish")').first().click();
  await waitAjax(page, 2000);
  const confDlg = page.locator('.ui-dialog:visible').filter({{ hasText: /declare|sah|pengesahan|confirm/i }}).first();
  if (await confDlg.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
    const confirmChk = confDlg.locator('.ui-chkbox-box').first();
    if (await confirmChk.isVisible().catch(() => false)) {{
      await confirmChk.click();
      await waitAjax(page, 600);
    }}
  }} else {{
    const strayChk = page.locator('.ui-dialog:visible .ui-chkbox-box').first();
    if (await strayChk.isVisible().catch(() => false)) {{
      await strayChk.click();
      await waitAjax(page, 600);
    }}
  }}
  const catYesBtn = page.locator('[id$=":yesWithLoadId"], .ui-dialog:visible button:has-text("Yes"), .ui-dialog:visible button:has-text("Ya")').first();
  if (await catYesBtn.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
    await catYesBtn.click();
    await waitAjax(page, 3000);
  }}
  return 'Upload Catalogue';
}}

async function runSoftCertStep(page, cfg) {{
  await ensureDashboard(page, cfg.username_ic, cfg.password);
  const softCertLink = page.getByRole('link', {{ name: /Soft Certificate Application|Request Soft Cert|Permohonan Sijil Digital/i }}).first();
  if (!(await softCertLink.isVisible({{ timeout: 6000 }}).catch(() => false))) {{
    return 'Soft Certificate Application already completed previously';
  }}
  await softCertLink.click();
  await waitAjax(page, 2500);
  const proceedSc = page.locator('[id$=":proceedBtnId"]').first();
  await proceedSc.waitFor({{ state: 'visible', timeout: 20000 }});
  await proceedSc.click();
  await waitAjax(page, 2500);

  const reqBtn = page.locator('[id$=":uploadRequestBtnId"], button:has-text("Request SoftCert")').first();
  await reqBtn.waitFor({{ state: 'visible', timeout: 25000 }});
  await waitAjax(page, 1000);

  // Proven upload trigger loop from eperolehan_mcp_server.py (handles both MOF 2 docs & Basic 3 docs,
  // scopes strictly inside uploadDialog, waits for template-upload to finish, and closes dialog X!)
  let scUploadTriggers = page.locator('[id*="softcertUploadDtlId"] a:has(img[src*="upload"]), a[id*=":softcertUploadDtlId:"][id$=":j_idt103"]');
  let scCount = await scUploadTriggers.count();
  if (scCount === 0) {{
    const adminRow = page.getByRole('row').filter({{ hasText: /Temporary Supplier Admin Role|Supplier Admin/i }}).first();
    if (await adminRow.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
      scUploadTriggers = adminRow.getByRole('gridcell').last().locator('a, button, img[role="button"]');
      scCount = await scUploadTriggers.count();
    }}
  }}
  for (let idx = 0; idx < scCount; idx++) {{
    const trig = scUploadTriggers.nth(idx);
    if (!(await trig.isVisible().catch(() => false))) continue;
    await trig.scrollIntoViewIfNeeded().catch(() => {{}});
    await trig.click();
    const scDialog = page.locator('[id$=":uploadDialog"], .ui-dialog:visible').first();
    if (!(await scDialog.waitFor({{ state: 'visible', timeout: 5000 }}).then(() => true).catch(() => false))) {{
      await trig.click();
      await scDialog.waitFor({{ state: 'visible', timeout: 15000 }});
    }}
    await waitAjax(page, 800);
    const scFileInput = scDialog.locator('[id$=":upload_input"], input[type="file"]').first();
    await scFileInput.waitFor({{ state: 'attached', timeout: 15000 }});
    await scFileInput.setInputFiles(cfg.pdfPath);
    await page.waitForTimeout(2000);
    const scUploadStart = scDialog.locator('td.start button, button:has-text("Upload"), button:has-text("Start"), button.ui-button-icon-only').first();
    if (await scUploadStart.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
      await scUploadStart.click();
      await scDialog.locator('tr.template-upload').first().waitFor({{ state: 'hidden', timeout: 25000 }}).catch(() => {{}});
      await waitAjax(page, 2500);
    }}
    const scClose = scDialog.locator('.ui-dialog-titlebar-close').first();
    if (await scClose.isVisible().catch(() => false)) {{
      await scClose.click();
      await scDialog.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
      await page.waitForTimeout(1000);
    }}
  }}

  await reqBtn.click();
  await waitAjax(page, 2500);

  const payScBtn = page.locator('[id$=":makePaymentBtnId"]').first();
  if (await payScBtn.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
    await payScBtn.click();
    await waitAjax(page, 2500);
  }}

  const btnYes = page.locator('[id$=":btnYes"]').first();
  await btnYes.waitFor({{ state: 'visible', timeout: 20000 }});
  const scChk = page.locator('.ui-dialog:visible .ui-chkbox-box').first();
  if (await scChk.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
    await scChk.click();
  }} else {{
    await page.locator('.ui-chkbox-box').last().click().catch(() => {{}});
  }}
  await page.waitForTimeout(1500);
  await btnYes.click();
  await waitAjax(page, 4000);
  return 'Soft Certificate Application';
}}

(async () => {{
  const cfg = JSON.parse(process.env.EP_POST_DECISION_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  const completedStages = [];
  let applicationNo = cfg.applicationNo || '';
  let pickedCategory = '';

  // [RECORDER] Capture verified Phase 3 UI steps
  const recordedSteps = [];
  function logStep(role, screen, actionType, uiLabel, inputRule, expectedResponse) {{
    let cleanPath = '';
    try {{ cleanPath = new URL(page.url()).pathname; }} catch {{ cleanPath = String(page.url() || '').split('?')[0]; }}
    recordedSteps.push({{
      phase: 'Phase 3: Post-Login Onboarding',
      role,
      screen,
      navigation_path: cleanPath,
      action_type: actionType,
      ui_label: uiLabel,
      input_rule: inputRule,
      expected_system_response: expectedResponse,
      mandatory: true
    }});
  }}

  try {{
    await loginAs(page, cfg.username_ic, cfg.password);
    // [RECORDER]
    logStep(
      'Supplier Administrator',
      'SSO Login & Dashboard',
      'login',
      'Username, Password -> Login',
      'Log in with activated Supplier Administrator Login ID and password.',
      'System authenticates user and lands on /web/epapp/dashboard.'
    );

    // =========================================================================
    // BRANCH A: BASIC ACCOUNT (Upload Catalogue -> Soft Certificate Application)
    // =========================================================================
    if (cfg.account_type_key === 'basic') {{
      completedStages.push(await runUploadCatalogueStep(page, cfg));
      // [RECORDER]
      if (completedStages[completedStages.length - 1] === 'Upload Catalogue') {{
        logStep(
          'Supplier Administrator',
          'Upload Catalogue',
          'fill_and_publish',
          'Dashboard -> Upload Catalogue -> Search Item Title -> Select UNSPSC -> OK -> Standard Price, UOM LOV, Upload Image & Basic Description, Start/End Date -> Save -> Tick Row -> Publish -> Confirm Checkbox -> Yes',
          'Basic Account skips Declare Application; click Save before ticking and clicking Publish.',
          'Catalogue item is published and Upload Catalogue task completes.'
        );
      }}
      completedStages.push(await runSoftCertStep(page, cfg));
      // [RECORDER]
      if (completedStages[completedStages.length - 1] === 'Soft Certificate Application') {{
        logStep(
          'Supplier Administrator',
          'Soft Certificate Application',
          'upload_and_submit',
          'Dashboard -> Soft Certificate Application -> Proceed -> Upload Mandatory SoftCert Documents -> Request SoftCert -> Make Payment -> Declaration Checkbox -> Yes',
          'Upload all mandatory SoftCert supporting documents before submitting request.',
          'Soft Certificate application submitted and dashboard updates to Pending for softcert issuance.'
        );
      }}
      await ensureDashboard(page, cfg.username_ic, cfg.password);
      await page.screenshot({{ path: '{shot_final}', fullPage: true }});
      const basicDashTxt = await page.locator('body').innerText().catch(() => '');
      const basicPendingSc = /Pending for softcert issuance|Menunggu pengeluaran sijil/i.test(basicDashTxt);
      const basicAlreadyDone = /Congratulation! Your Basic Account is successfully registered|Akaun Asas anda telah berjaya didaftarkan/i.test(basicDashTxt);
      if (!basicPendingSc && !basicAlreadyDone) {{
        throw new Error('Basic Phase 3 incomplete — Soft Certificate Application did not reach Pending for softcert issuance.');
      }}
      console.log(JSON.stringify({{
        status: 'ok',
        accountTypeKey: 'basic',
        loginId: cfg.username_ic,
        companyName: cfg.company_name,
        needsSoftcertPhase4: basicPendingSc,
        completedStages,
        recordedSteps,
        screenshots: {{ final: '{shot_final}' }}
      }}));
      return;
    }}

    // =========================================================================
    // BRANCH B & C: MOF CONTRACTOR / MOF CONSULTANT (Steps 1-7)
    // =========================================================================
    const info0 = await detectCompanyAndAppNo(page);
    if (!applicationNo && info0.appNo) applicationNo = info0.appNo;

    const declareLink = page.getByRole('link', {{ name: /Declare Application|Isytihar Permohonan/i }}).first();
    if (await declareLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
      const annRev = page.locator('[id$="smSupAnnRev"]');
      await declareLink.click();
      await waitAjax(page, 1500);
      const draftTask = page.locator('[id$="taskListMyTaskId_data"] a').filter({{ hasText: /draft application|draf permohonan/i }}).first();
      if (await draftTask.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
        await draftTask.click();
        await waitAjax(page, 1800);
      }}
      if (!(await annRev.isVisible({{ timeout: 4000 }}).catch(() => false))) {{
        const coLink = page.getByRole('link', {{ name: /Company Info|Maklumat Syarikat/i }}).first();
        if (await coLink.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await coLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await annRev.waitFor({{ state: 'visible', timeout: 25000 }});

      // Extract docNo/applicationNo from URL or wizard body whenever present
      const extractDocNoFromPage = async () => {{
        const uMatch = page.url().match(/(KN|JN|KB|KU|KA|KR|JA|JB|JU|JR)-\\d{{8}}-\\d{{4}}/);
        if (uMatch) return uMatch[0];
        const bTxt = await page.locator('body').innerText().catch(() => '');
        const bMatch = bTxt.match(/(KN|JN|KB|KU|KA|KR|JA|JB|JU|JR)-\\d{{8}}-\\d{{4}}/);
        return bMatch ? bMatch[0] : '';
      }};
      if (!applicationNo) {{
        const foundDoc = await extractDocNoFromPage();
        if (foundDoc) applicationNo = foundDoc;
      }}

      // 1. Company Info (Decision branch: Contractor vs Consultant!)
      const tinInput = page.locator('input[id$="smIncTaxNum"]').first();
      if (await tinInput.isVisible().catch(() => false)) {{
        if (!(await tinInput.inputValue().catch(() => '')).trim()) await tinInput.fill('C1234567890');
      }}
      await selectPfMenu(page, 'smSupAnnRev', 'RM500,001 -');

      // Consultant shows 3 separate bumiStf inputs; fill ALL visible ones safely!
      const bumiInputs = page.locator('[id$="bumiStf"]:visible');
      const bumiCount = await bumiInputs.count();
      for (let b = 0; b < bumiCount; b++) {{
        await bumiInputs.nth(b).fill('3');
      }}

      // Premises Type: select Ownership Type = Owned FIRST, then Facility Type = Business Office
      // (On SIT, clicking Owned triggers AJAX that resets Facility Type if selected beforehand!)
      const ownedRadio = page.locator('tr', {{ hasText: /Ownership Type|Jenis Pemilikan/i }}).locator('label:has-text("Owned"), label:has-text("Milik Sendiri")').first();
      if (await ownedRadio.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
        await ownedRadio.click();
      }} else {{
        await page.locator('.ui-radiobutton-box').first().click().catch(() => {{}});
        await page.getByRole('cell', {{ name: 'Owned' }}).nth(1).click().catch(() => {{}});
      }}
      await waitAjax(page, 1200);
      const busOfficeLbl = page.locator('label').filter({{ hasText: /^Business Office$|^Pejabat Perniagaan$/i }}).first();
      if (await busOfficeLbl.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
        await busOfficeLbl.click();
      }} else {{
        await page.getByRole('cell', {{ name: 'Business Office' }}).last().click().catch(() => {{}});
      }}
      await waitAjax(page, 1000);
      await page.locator('[id$="fcltyOwnerName"]').fill('MAHMUD');
      await page.locator('[id$="purchaseDate"]').getByRole('button', {{ name: 'ui-button' }}).click();
      await page.getByRole('link', {{ name: '1', exact: true }}).click();
      await waitAjax(page, 600);
      await page.locator('[id$="purchasePrice"]').fill('10');
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1200);
      const coHereLink = page.locator('.ui-messages-info-detail a, a').filter({{ hasText: /^(HERE|CLICK HERE|SINI)$/i }}).first();
      if (await coHereLink.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
        if (!applicationNo) {{
          const d = await extractDocNoFromPage();
          if (d) applicationNo = d;
        }}
        await coHereLink.click();
        await waitAjax(page, 1500);
        await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click().catch(() => {{}});
        await waitAjax(page, 1200);
      }}
      if (!applicationNo) {{
        const d = await extractDocNoFromPage();
        if (d) applicationNo = d;
      }}
      // [RECORDER]
      logStep(
        'Supplier Administrator',
        'Declare Application - 1. Company Info',
        'fill_form',
        'Dashboard -> Declare Application -> Income Tax No (if shown), Annual Revenue, Bumiputera Staff, Ownership Type (Owned), Facility Type (Business Office), Facility Owner Name, Purchase Date, Purchase Price -> Next Section',
        'Select Ownership Type before Facility Type to prevent AJAX reset; Consultant shows multiple Bumiputera staff inputs.',
        'Company Info saved and wizard proceeds to Assocs / Projects.'
      );

      // 2. Assocs / Projects
      const okAssocs = page.getByRole('button', {{ name: /^OK$/i }}).first();
      if (await okAssocs.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
        await okAssocs.click();
        await waitAjax(page, 800);
      }}
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1200);
      // [RECORDER]
      logStep(
        'Supplier Administrator',
        'Declare Application - 2. Assocs / Projects',
        'click_next',
        'OK (if prompt shown) -> Next Section',
        'Acknowledge Assocs / Projects section and continue.',
        'Wizard proceeds to Personnel / Branch section.'
      );

      // 3. Personnel / Branch (Decision branch on personnel_shape!)
      // Always edit Row 0 (auto-created Owner/Admin) first
      const ownerEditBtn = page.locator('[id*="personDt_data"] tr[data-ri="0"] img[title="Edit"], [id*="personDt_data"] tr[data-ri="0"] img[title="Kemaskini"], [id*="personDt_data"] tr[data-ri="0"] img[src*="edit"]').first();
      if (await ownerEditBtn.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
        await ownerEditBtn.click();
        await waitAjax(page, 1500);
        if (await page.locator('[id$="equiPerRace"]').isVisible().catch(() => false)) {{
          await selectPfMenu(page, 'equiPerRace', 'MELAYU');
        }}
        const row0Exp = page.locator('[id$="equiExper"]').first();
        if (await row0Exp.isVisible().catch(() => false)) {{
          if (!(await row0Exp.inputValue().catch(() => '')).trim()) {{
            await row0Exp.fill('5');
          }}
        }}
        await ensureRoleChecked(page, /^Equity Owner$|^Pemilik Ekuiti$/i);
        await ensureRoleChecked(page, /^Management$|^Pengurusan$/i);
        await fillShareholderAddrBlocksIfEmpty(page);
        if (cfg.personnel_shape === 'consultant_4_tier') {{
          // Proven in consultant seed: Admin/Owner row REQUIRES Work Experience + Professional Body + Academic Qualification (ERR-721082 if skipped!)
          await addWorkExperience(page, cfg.company_name);
          await addProfessionalBody(page);
          await addAcademicQualification(page, "Bachelor'S Degree");
        }}
        await ensureAddressCheckboxesChecked(page);
        await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).last().click();
        await waitAjax(page, 2000);
        await page.locator('[id*="personDt_data"]').first().waitFor({{ state: 'visible', timeout: 15000 }}).catch(() => {{}});
      }}

      const getRowCount = async () => await page.locator('[id*="personDt_data"] tr[data-ri]').count();
      if (cfg.personnel_shape === 'consultant_4_tier') {{
        // MOF Consultant: 4-tier roles with minimum qualifications (proven in consultant seed!)
        // Tick Equity Owner on Management too so partnership/company consultant accounts satisfy >=2 equity owners (ERR-722508).
        if ((await getRowCount()) < 2) await addPersonnelMember(page, cfg, /^Management$|^Pengurusan$/i, /^Equity Owner$|^Pemilik Ekuiti$/i, "Bachelor'S Degree");
        if ((await getRowCount()) < 3) await addPersonnelMember(page, cfg, /^Professional$|^Profesional$/i, null, "Bachelor'S Degree");
        if ((await getRowCount()) < 4) await addPersonnelMember(page, cfg, /^Semi-Professional$|^Separa Profesional$/i, null, 'Diploma');
        if ((await getRowCount()) < 5) await addPersonnelMember(page, cfg, /^Clerical|^Perkeranian|^Staff/i, null, 'Certificate', true);
        // ROC Bhd / Sdn Bhd Consultant requires >= 2 Directors (ERR-722513)
        const consPersTxt = await page.locator('body').innerText().catch(() => '');
        const consRoleCells = await page.locator('[id*="personDt_data"] tr td:nth-child(6)').allInnerTexts().catch(() => []);
        const consDirCnt = consRoleCells.filter(t => /Director|Pengarah/i.test(t)).length;
        if (/At least two \\(2\\) directors|Sekurang-kurangnya dua \\(2\\) pengarah/i.test(consPersTxt) && consDirCnt < 2) {{
          await addPersonnelMember(page, cfg, /^Director$|^Pengarah$/i, null, "Bachelor'S Degree");
        }}
      }} else {{
        // MOF Contractor: Management (+ Equity Owner only for partnership/company!) + Staff (+ 2nd Director for ROC!)
        const wantExtraEquity = (cfg.personnel_shape === 'partnership' || cfg.personnel_shape === 'company_2_directors');
        if ((await getRowCount()) < 2) {{
          await addPersonnelMember(
            page,
            cfg,
            /^Management$|^Pengurusan$/i,
            wantExtraEquity ? /^Equity Owner$|^Pemilik Ekuiti$/i : null,
            "Bachelor'S Degree"
          );
        }}
        if ((await getRowCount()) < 3) {{
          await addPersonnelMember(page, cfg, /^Staff$|^Kakitangan$/i, null, "Bachelor'S Degree", true);
        }}
        if (cfg.personnel_shape === 'company_2_directors' && (await getRowCount()) < 4) {{
          // Seed lesson (12/11/2026): ROC Sdn Bhd & Bhd require >= 2 Directors (ERR-722513)
          await addPersonnelMember(page, cfg, /^Director$|^Pengarah$/i, null, "Bachelor'S Degree");
        }} else {{
          // Society / others that explicitly require >= 1 Director when Admin only has Management role
          const persPageTxt = await page.locator('body').innerText().catch(() => '');
          // Check the Role column specifically (avoid matching owner name "PENGARAH UJIAN"!)
          const roleCellsTxt = await page.locator('[id*="personDt_data"] tr td:nth-child(6)').allInnerTexts().catch(() => []);
          const hasDirectorRole = roleCellsTxt.some(t => /Director|Pengarah/i.test(t));
          if (/At least one \\(1\\) director|Sekurang-kurangnya satu \\(1\\) pengarah/i.test(persPageTxt) && !hasDirectorRole) {{
            await addPersonnelMember(page, cfg, /^Director$|^Pengarah$/i, null, "Bachelor'S Degree");
          }}
        }}
      }}

      await page.locator('.ui-dialog:visible a.ui-dialog-titlebar-close').first().click({{ timeout: 1000 }}).catch(() => {{}});
      // [RECORDER]
      logStep(
        'Declare Application - 3. Personnel / Branch',
        'fill_table',
        'Edit Owner Row (Race, Equity Owner, Management, Addresses) + Add Required Personnel Rows -> Save -> Next Section',
        `Personnel shape=${{cfg.personnel_shape}}; satisfies mandatory Equity Owners, Directors, Staff, and Consultant qualifications where applicable.`,
        'Personnel records saved and wizard proceeds to Capital Info.'
      );

      // 4. Capital Info (Decision branch on capital_shape!)
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      const bumiAmt = page.locator('[id$="bumiAmt"]');
      if (!(await bumiAmt.isVisible({{ timeout: 4000 }}).catch(() => false))) {{
        const capLink = page.getByRole('link', {{ name: /Capital|Modal.*Ekuiti/i }}).first();
        if (await capLink.isVisible().catch(() => false)) {{
          await capLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await bumiAmt.dblclick();
      await bumiAmt.fill('50000');
      await page.getByRole('gridcell', {{ name: '50000' }}).click().catch(() => {{}});
      const okCap = page.getByRole('button', {{ name: /^OK$/i }}).first();
      if (await okCap.isVisible({{ timeout: 2500 }}).catch(() => false)) {{
        await okCap.click();
        await waitAjax(page, 800);
      }}

      // Fill flat Cooperative/Society/ROS totals if those fields exist on screen (match by visible row label!)
      const totalShareByLabel = page.locator('tr', {{ hasText: /Total Share|Jumlah Saham/i }}).locator('input[type="text"]:visible').first();
      const totalShareById = page.locator('input[id*="totShr"], input[id*="totalShare"], input[id*="authCap"]').first();
      const totalShare = (await totalShareByLabel.isVisible({{ timeout: 1500 }}).catch(() => false)) ? totalShareByLabel : totalShareById;
      if (await totalShare.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
        await totalShare.dblclick().catch(() => {{}});
        await totalShare.fill('50000');
        await totalShare.press('Tab').catch(() => {{}});
        await waitAjax(page, 1200);
        // Dismiss interstitial "Capital / Equity Status Change" OK-only dialog if it pops up!
        for (let okTry = 0; okTry < 2; okTry++) {{
          const okDlgBtn = page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^OK$/i }}).first();
          if (await okDlgBtn.isVisible({{ timeout: 2500 }}).catch(() => false)) {{
            await okDlgBtn.click();
            await waitAjax(page, 1000);
          }} else {{
            break;
          }}
        }}
      }}
      const totalMemByLabel = page.locator('tr', {{ hasText: /Total Members|Jumlah Ahli/i }}).locator('input[type="text"]:visible').first();
      const totalMemById = page.locator('input[id*="totMem"], input[id*="totalMember"]').first();
      const totalMem = (await totalMemByLabel.isVisible({{ timeout: 1500 }}).catch(() => false)) ? totalMemByLabel : totalMemById;
      if (await totalMem.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
        await totalMem.dblclick().catch(() => {{}});
        await totalMem.fill('2');
        await totalMem.press('Tab').catch(() => {{}});
        await waitAjax(page, 800);
        const okMemBtn = page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^OK$/i }}).first();
        if (await okMemBtn.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
          await okMemBtn.click();
          await waitAjax(page, 800);
        }}
      }}
      if ((await totalShare.isVisible().catch(() => false)) || (await totalMem.isVisible().catch(() => false))) {{
        const capSaveCoop = page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first();
        if (await capSaveCoop.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
          await capSaveCoop.click();
          await waitAjax(page, 1500);
        }}
      }}

      // Dismiss any interstitial "Capital / Equity Status Change" dialog (equityChangeAlertDialog) before editing shrPerDt
      const dismissEquityAlert = async () => {{
        for (let okTry = 0; okTry < 4; okTry++) {{
          const eqDlg = page.locator('[id*="equityChangeAlertDialog"]:visible, .ui-dialog:visible:has-text("Capital / Equity Status Change")').first();
          if (await eqDlg.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
            const okBtn = eqDlg.locator('button:has-text("OK"), a:has-text("OK"), input[value="OK"], a.ui-dialog-titlebar-close').first();
            if (await okBtn.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
              await okBtn.click({{ force: true }}).catch(() => {{}});
            }} else {{
              await page.keyboard.press('Escape').catch(() => {{}});
            }}
            await waitAjax(page, 1200);
          }} else {{
            break;
          }}
        }}
      }};
      await dismissEquityAlert();

      // Always distribute paid-up capital across visible Equity Owner rows if shrPerDt table is present
      const shrEditSelector = '[id*="shrPerDt"] img[title="Edit"], [id*="shrPerDt"] img[title="Kemaskini"], [id*="shrPerDt"] img[src*="edit"]';
      const shrRows = await page.locator(shrEditSelector).count();
      if (shrRows > 0) {{
        // Always distribute across ALL visible Equity Owner rows so none stays 0.00 (ERR-722552)
        const maxRowsToEdit = shrRows;
        const shareAmtEach = String(Math.floor(50000 / maxRowsToEdit));
        for (let sIdx = 0; sIdx < maxRowsToEdit; sIdx++) {{
          await dismissEquityAlert();
          const sEdit = page.locator(shrEditSelector).nth(sIdx);
          if (!(await sEdit.isVisible({{ timeout: 3000 }}).catch(() => false))) break;
          for (let clickTry = 0; clickTry < 3; clickTry++) {{
            try {{
              await sEdit.click({{ timeout: 6000 }});
              break;
            }} catch (e) {{
              await dismissEquityAlert();
              const anyOk = page.locator('.ui-dialog:visible button:has-text("OK"), .ui-dialog:visible a.ui-dialog-titlebar-close').first();
              if (await anyOk.isVisible({{ timeout: 1500 }}).catch(() => false)) {{
                await anyOk.click({{ force: true }}).catch(() => {{}});
                await waitAjax(page, 1200);
              }}
              if (clickTry === 2) throw e;
            }}
          }}
          await waitAjax(page, 1000);
          const shrInput = page.locator('input[id$="equiShrDetAmt"]');
          await shrInput.fill(sIdx === 0 ? String(50000 - Number(shareAmtEach) * (maxRowsToEdit - 1)) : shareAmtEach);
          await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first().click();
          await shrInput.waitFor({{ state: 'hidden', timeout: 15000 }}).catch(() => {{}});
          await waitAjax(page, 1500);
        }}
        // Seed lesson: Share edit AJAX can wipe top bumiAmt — re-verify & Save before Next Section!
        if (await bumiAmt.isVisible().catch(() => false)) {{
          const curBumi = (await bumiAmt.inputValue().catch(() => '')).replace(/[^0-9.]/g, '');
          if (!curBumi || Number(curBumi) <= 0) {{
            await bumiAmt.dblclick();
            await bumiAmt.fill('50000');
            await bumiAmt.press('Tab').catch(() => {{}});
            await waitAjax(page, 600);
            await page.getByRole('button', {{ name: /^OK$/i }}).first().click({{ timeout: 2000 }}).catch(() => {{}});
          }}
        }}
        const capSaveBtn = page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first();
        if (await capSaveBtn.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
          await capSaveBtn.click();
          await waitAjax(page, 1500);
        }}
      }}
      // [RECORDER]
      logStep(
        'Declare Application - 4. Capital Info',
        'fill_table',
        'Bumiputera Amount, Total Share / Total Members (if shown), Edit Equity Owner Share Allocation -> Save -> Next Section',
        `Capital shape=${{cfg.capital_shape}}; all Equity Owner rows must have non-zero share allocation matching paid-up capital.`,
        'Capital & Equity details saved and wizard proceeds to Bank Info.'
      );

      // 5. Bank Info
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      const bankTitle = page.getByText(/Bank Account Details|Maklumat Akaun Bank/i).first();
      if (!(await bankTitle.isVisible({{ timeout: 4000 }}).catch(() => false))) {{
        const bankLink = page.getByRole('link', {{ name: /Bank Info|Maklumat Bank/i }}).first();
        if (await bankLink.isVisible().catch(() => false)) {{
          await bankLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await bankTitle.waitFor({{ state: 'visible', timeout: 25000 }});
      await page.locator('img[title="Edit"], img[title="Kemaskini"]').first().click();
      await waitAjax(page, 1200);
      await selectPfMenu(page, 'smBankAcctPurposeVal', 'Both (Payment,Registration)');
      await selectPfMenu(page, 'smBankState', 'WILAYAH PERSEKUTUAN KUALA LUMPUR');
      await selectPfMenu(page, 'smBankDist', 'W.P. KUALA LUMPUR');
      await selectPfMenu(page, 'smBankCity', 'MUKIM PETALING');
      await fillAndConfirm(page, page.locator('[id$="smBankBranchName"]'), 'PETALING JAYA');
      await fillAndConfirm(page, page.locator('[id$="suppBankAddrs"]'), 'PETALING STREET LOT 67');
      await fillAndConfirm(page, page.locator('[id$="suppBankPostCodeMy"]'), '65000');
      await fillAndConfirm(page, page.locator('[id$="banCqTnc"]'), 'Test');
      const bankDlg = page.getByRole('dialog', {{ name: /Bank Information/i }});
      const sigItems = bankDlg.locator('.ui-selectlistbox-item');
      const sigCount = await sigItems.count();
      for (let s = 0; s < sigCount; s++) {{
        const item = sigItems.nth(s);
        const box = item.locator('.ui-chkbox-box').first();
        const target = (await box.count()) > 0 ? box : item;
        const isSelected = await item.evaluate(el => el.classList.contains('ui-state-highlight') || !!el.querySelector('.ui-state-active, .ui-icon-check'));
        if (!isSelected) {{
          await target.click();
          await page.waitForTimeout(300);
        }}
      }}
      await bankDlg.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).click();
      await waitAjax(page, 1200);
      await bankDlg.waitFor({{ state: 'hidden', timeout: 15000 }}).catch(() => {{}});
      // [RECORDER]
      logStep(
        'Declare Application - 5. Bank Info',
        'fill_dialog',
        'Edit Bank Account -> Account Purpose (Both Payment & Registration), State/District/City, Branch Name, Address, Postcode, Cheque T&C, Authorised Signatories -> Save -> Next Section',
        'Must select authorised signatories and save Bank Information dialog.',
        'Bank Account Details saved and wizard proceeds to Category Codes.'
      );

      // 6. Category Codes — DYNAMICALLY SELECTS USER'S MANDATORY CATEGORY CODE!
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      const catAddBtn = page.locator('button').filter({{ hasText: /^(Add|Tambah)$/i }}).first();
      if (!(await catAddBtn.isVisible({{ timeout: 3000 }}).catch(() => false))) {{
        const catLink = page.getByRole('link', {{ name: /Category Codes|Kod Bidang/i }}).first();
        if (await catLink.isVisible().catch(() => false)) {{
          await catLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      // Only treat Category Codes as already added if an actual 6-digit code or Pending Verification cell exists
      const catBodyText = await page.locator('body').innerText().catch(() => '');
      const hasCatRows = /Pending Verification|Menunggu Pengesahan/i.test(catBodyText) ||
        (await page.locator('tbody tr[data-ri]').filter({{ hasText: /\\b\\d{{6}}\\b/ }}).first().isVisible({{ timeout: 1500 }}).catch(() => false));
      if (!hasCatRows) {{
        await page.getByRole('button', {{ name: /^(Add|Tambah)$/i }}).first().click();
        await waitAjax(page, 1200);
        const c1 = await selectCategoryCodeLevel(page, 'catCodeLvl1', cfg.category_code.lvl1);
        const c2 = await selectCategoryCodeLevel(page, 'catCodeLvl2', cfg.category_code.lvl2);
        const c3 = await selectCategoryCodeLevel(page, 'catCodeLvl3', cfg.category_code.lvl3);
        pickedCategory = `${{c1}} > ${{c2}} > ${{c3}}`;
        await page.getByRole('button', {{ name: /^OK$/i }}).first().click();
        await waitAjax(page, 1500);
        const cancelCatBtn = page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Cancel$|^Batal$/i }}).first();
        if (await cancelCatBtn.isVisible().catch(() => false)) {{
          await cancelCatBtn.click();
          await waitAjax(page, 800);
        }}
      }}
      // [RECORDER]
      logStep(
        'Declare Application - 6. Category Codes',
        'select_and_add',
        `Add -> Category Code Level 1 (${{cfg.category_code.lvl1}}), Level 2 (${{cfg.category_code.lvl2}}), Level 3 (${{cfg.category_code.lvl3}}) -> OK -> Next Section`,
        `Account type=${{cfg.account_type_key}}; selected Kod Bidang=${{pickedCategory || cfg.category_code.raw}}.`,
        'Category Code added with Pending Verification status and wizard proceeds to Supporting Documents.'
      );

      // 7. Supporting Documents
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      if (!(await page.locator('tbody[id$="mandatoryTableId_data"]').first().isVisible({{ timeout: 3000 }}).catch(() => false))) {{
        const docLink = page.getByRole('link', {{ name: /Supporting Documents|Dokumen Sokongan/i }}).first();
        if (await docLink.isVisible().catch(() => false)) {{
          await docLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await uploadMandatoryDocs(page, cfg.pdfPath, cfg.bankStmtPath || cfg.pdfPath);
      const saveDocsBtn = page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).first();
      if (await saveDocsBtn.isVisible().catch(() => false)) {{
        await saveDocsBtn.click();
        await waitAjax(page, 2000);
      }}
      // [RECORDER]
      logStep(
        'Declare Application - 7. Supporting Documents',
        'upload_documents',
        'Upload Mandatory Supporting Documents (including Bank Statement PDF) -> Save -> Next Section',
        'All mandatory document rows must have an uploaded PDF before proceeding to Declaration.',
        'Mandatory supporting documents uploaded and saved.'
      );

      // 8. Declaration & Pay Processing Fee
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      const declareBtn = page.getByRole('button', {{ name: /^Declare$|^Isytihar$/i }}).first();
      if (!(await declareBtn.isVisible({{ timeout: 4000 }}).catch(() => false))) {{
        const decLink = page.getByRole('link', {{ name: /Declaration|Pengisytiharan/i }}).first();
        if (await decLink.isVisible().catch(() => false)) {{
          await decLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await page.getByRole('button', {{ name: /^Declare$|^Isytihar$/i }}).first().click();
      await waitAjax(page, 2500);
      await page.getByRole('button', {{ name: /^Proceed$|^Teruskan$/i }}).first().click();
      await waitAjax(page, 2000);
      await page.locator('.ui-messages-info-detail a, a').filter({{ hasText: /^(HERE|CLICK HERE|SINI)$/i }}).first().click();
      await waitAjax(page, 2000);

      // Seed lesson (12/11/2026): HERE may land on Task List instead of direct Proceed
      const procProceed = page.getByRole('button', {{ name: /^Proceed$|^Teruskan$/i }}).first();
      if (!(await procProceed.isVisible({{ timeout: 5000 }}).catch(() => false))) {{
        const feeLink = page.locator('[id$="taskListMyTaskId_data"] a, tr a').filter({{ hasText: /Processing Fee|Fi Proses|KN-|JN-/i }}).first();
        if (await feeLink.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
          await feeLink.click();
          await waitAjax(page, 2000);
        }}
      }}
      await procProceed.click();
      await waitAjax(page, 3000);
      await page.screenshot({{ path: '{shot_declare}', fullPage: true }});
      completedStages.push('Declare Application & Pay Processing Fee');
      // [RECORDER]
      logStep(
        'Declare Application - 8. Declaration & Pay Processing Fee',
        'declare_and_pay',
        'Declare -> Proceed -> HERE link -> Processing Fee Task (if routed to Task List) -> Proceed',
        'Complete Declaration and Processing Fee payment to submit application to MOF.',
        'Application submitted for MOF Officer review and processing fee recorded.'
      );

      await safeGoto(page, PENDING_PROCESS_URL, 2, 35000);
      await page.waitForTimeout(4000);
    }} else {{
      completedStages.push('Declare Application already submitted previously');
    }}

    const postDeclInfo = await detectCompanyAndAppNo(page);
    if (!applicationNo && postDeclInfo.appNo) applicationNo = postDeclInfo.appNo;
    if (!applicationNo) {{
      // Fallback: check Task List / My Application so Officer Approval is never skipped due to empty applicationNo
      await safeGoto(page, TASK_LIST_URL, 2, 35000);
      await waitAjax(page, 1200);
      const tlTxt = await page.locator('body').innerText().catch(() => '');
      const tlMatch = tlTxt.match(/(KN|JN|KB|KU|KA|KR|JA|JB|JU|JR)-\\d{{8}}-\\d{{4}}/);
      if (tlMatch) applicationNo = tlMatch[0];
    }}
    const escapedCo = (cfg.company_name || '').replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&');

    // Early stop if user requested target_state = 'declared' (Pending MOF Approval)
    if (cfg.target_state === 'declared') {{
      await ensureDashboard(page, cfg.username_ic, cfg.password);
      await page.screenshot({{ path: '{shot_final}', fullPage: true }});
      console.log(JSON.stringify({{
        status: 'ok',
        stoppedAtTargetState: 'declared',
        accountTypeKey: cfg.account_type_key,
        businessTypeKey: cfg.business_type_key,
        loginId: cfg.username_ic,
        companyName: cfg.company_name,
        applicationNo,
        pickedCategory,
        needsSoftcertPhase4: false,
        completedStages,
        recordedSteps,
        screenshots: {{ declare: '{shot_declare}', final: '{shot_final}' }}
      }}));
      return;
    }}

    // Step 3: 3-Stage Officer Approval (serialized via lockfile so parallel workers don't collide on MOF officer SSO)
    if (applicationNo) {{
      const _ofcFs = require('fs');
      const _ofcPath = require('path').join(require('os').tmpdir(), 'eperolehan_officer_login.lock');
      let _ofcLockHeld = false;
      const _acquireOfcLock = async () => {{
        const deadline = Date.now() + 300000;
        while (Date.now() < deadline) {{
          try {{
            const fd = _ofcFs.openSync(_ofcPath, 'wx');
            _ofcFs.writeSync(fd, String(process.pid));
            _ofcFs.closeSync(fd);
            _ofcLockHeld = true;
            return;
          }} catch (e) {{
            try {{
              const st = _ofcFs.statSync(_ofcPath);
              if (Date.now() - st.mtimeMs > 240000) _ofcFs.unlinkSync(_ofcPath);
            }} catch {{}}
            await page.waitForTimeout(2000);
          }}
        }}
      }};
      const _releaseOfcLock = () => {{
        if (_ofcLockHeld) {{
          try {{ _ofcFs.unlinkSync(_ofcPath); }} catch {{}}
          _ofcLockHeld = false;
        }}
      }};
      await _acquireOfcLock();
      try {{
      let didOfficerLogin = false;
      for (let step = 1; step <= 8; step++) {{
        let officerId = '';
        try {{
          officerId = await getAssignedOfficer(page, applicationNo);
        }} catch {{
          break;
        }}
        // If the assigned task belongs to the supplier itself (e.g. Pending Payment Registration Fee),
        // all 3 MOF officer stages are already complete — break cleanly into Step 4!
        if (!officerId || officerId === cfg.username_ic) {{
          break;
        }}
        await logoutUser(page);
        await loginAs(page, officerId, cfg.password);
        didOfficerLogin = true;

        let taskType = '';
        for (let attempt = 1; attempt <= 3; attempt++) {{
          await safeGoto(page, TASK_LIST_URL, 2, 45000);
          await waitAjax(page, 2000);
          const patterns = [
            {{ type: 'escalated', rx: new RegExp(`Review escalated.*MOF.*${{escapedCo}}`, 'i') }},
            {{ type: 'verify', rx: new RegExp(`verify supporting documents.*${{escapedCo}}`, 'i') }},
            {{ type: 'review', rx: new RegExp(`Review New MOF.*${{escapedCo}}`, 'i') }},
          ];
          for (const tblSel of ['[id$="taskListMyTaskId_data"]', '[id$="taskListGroupId_data"]']) {{
            const tbl = page.locator(tblSel);
            for (const p of patterns) {{
              const lnk = tbl.getByRole('link').filter({{ hasText: p.rx }}).first();
              if (await lnk.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
                await lnk.click();
                await waitAjax(page, 2000);
                taskType = p.type;
                break;
              }}
            }}
            if (taskType) break;
          }}
          if (taskType) break;
          if (attempt < 3) {{
            await safeGoto(page, PENDING_PROCESS_URL, 2, 35000);
            await page.waitForTimeout(4000);
          }}
        }}
        if (!taskType) throw new Error('Officer task not found for ' + applicationNo);

        const claimBtn = page.getByRole('button', {{ name: /^Claim$/i }}).first();
        if (await claimBtn.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await claimBtn.click();
          await waitAjax(page, 1500);
        }}

        if (taskType === 'verify') {{
          const cal = page.getByRole('button', {{ name: 'ui-button' }}).first();
          if (await cal.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
            await cal.click();
            await page.waitForTimeout(600);
            await page.getByRole('link', {{ name: String(new Date().getDate()), exact: true }}).click();
            await page.waitForTimeout(600);
          }}
          await page.getByRole('button', {{ name: /Receive All|Terima Semua/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Verify$|^Sahkan$/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Yes$|^Ya$/i }}).first().click();
          await page.locator('.ui-messages-info').first().waitFor({{ state: 'visible', timeout: 25000 }}).catch(() => {{}});
          await waitAjax(page, 2000);
          completedStages.push(`Officer Verify (${{officerId}})`);
          // [RECORDER]
          logStep(
            'MOF Verification Officer',
            'Officer Task - Verify Supporting Documents',
            'verify_documents',
            'Task List -> Claim -> Received Date -> Receive All -> Verify -> Yes',
            'Verification Officer must mark all supporting documents received before verifying.',
            'Portal displays confirmation message and routes task to MOF Review Officer (PO).'
          );
        }} else if (taskType === 'review') {{
          const ensurePoTick = async () => {{
            const cb = page.locator('.ui-chkbox-box').first();
            if (await cb.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
              const active = await cb.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
              if (!active) {{
                await cb.click();
                await waitAjax(page, 1200);
              }}
            }}
          }};
          const clickConfirmIfVisible = async () => {{
            const yesDlg = page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Yes$|^Ya$|^OK$/i }}).first();
            if (await yesDlg.isVisible({{ timeout: 2000 }}).catch(() => false)) {{
              await yesDlg.click();
              await waitAjax(page, 1500);
            }}
          }};
          const completePoSections = async () => {{
            await ensurePoTick();
            const catMenu = page.getByRole('link', {{ name: /Register Category Code|Category Code|Kod Bidang/i }}).first();
            if (await catMenu.isVisible({{ timeout: 8000 }}).catch(() => false)) {{
              await catMenu.click();
              await waitAjax(page, 1800);
              await ensurePoTick();
              const appAll = page.getByRole('button', {{ name: /Approve All|Lulus Semua/i }}).first();
              if (await appAll.isVisible({{ timeout: 15000 }}).catch(() => false)) {{
                await appAll.click();
                await waitAjax(page, 1500);
                await clickConfirmIfVisible();
              }}
            }}
            await page.getByRole('link', {{ name: /Supporting Document|Dokumen Sokongan/i }}).first().click();
            await waitAjax(page, 1800);
            await ensurePoTick();
            const allValid = page.getByRole('button', {{ name: /All Valid|Semua Sah/i }}).first();
            if (await allValid.isVisible({{ timeout: 15000 }}).catch(() => false)) {{
              await allValid.click();
              await waitAjax(page, 1500);
              await clickConfirmIfVisible();
            }}
            await page.getByRole('link', {{ name: /PO Decision|Keputusan PO/i }}).first().click();
            await waitAjax(page, 1800);
            await ensurePoTick();
          }};

          await completePoSections();
          const recBtn = page.getByRole('button', {{ name: /Recommend to Approve|Cadangkan untuk Lulus/i }}).first();
          if (await recBtn.isDisabled().catch(() => false)) {{
            // Retry once in case SIT AJAX was slow on Approve All / All Valid
            await completePoSections();
          }}
          await recBtn.click();
          await waitAjax(page, 1500);
          const poRemarks = page.locator("textarea[id$='rmrksForApprTxtArea'], .ui-dialog:visible textarea").first();
          if (await poRemarks.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
            await poRemarks.fill('Approved for automation testing');
          }}
          await page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Submit$|^Serah$/i }}).first().click();
          await waitAjax(page, 1500);
          await page.getByRole('button', {{ name: /^Yes$|^Ya$/i }}).first().click();
          await page.locator('.ui-messages-info').first().waitFor({{ state: 'visible', timeout: 25000 }}).catch(() => {{}});
          await waitAjax(page, 2000);
          completedStages.push(`Officer Review (${{officerId}})`);
          // [RECORDER]
          logStep(
            'MOF Review Officer (PO)',
            'Officer Task - Review New MOF Application',
            'review_and_recommend',
            'Task List -> Claim -> Register Category Code (Approve All) -> Supporting Documents (All Valid) -> PO Decision (Recommend to Approve) -> Remarks -> Submit -> Yes',
            'PO must approve all Category Codes and mark all Supporting Documents Valid to enable Recommend to Approve.',
            'Portal displays confirmation message and escalates task to MOF Approver.'
          );
        }} else {{
          await page.getByRole('link', {{ name: /Approver Decision|Keputusan Pelulus/i }}).first().click();
          await waitAjax(page, 1500);
          await page.getByRole('button', {{ name: /^Approve$|^Lulus$/i }}).first().click();
          await waitAjax(page, 1500);
          const appRemarks = page.locator("textarea[id$='rmrksForApprTxtArea'], .ui-dialog:visible textarea").first();
          if (await appRemarks.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
            await appRemarks.fill('Approved for automation testing');
          }}
          await page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Submit$|^Serah$/i }}).first().click();
          await waitAjax(page, 1500);
          await page.getByRole('button', {{ name: /^Yes$|^Ya$/i }}).first().click();
          await page.locator('.ui-messages-info').first().waitFor({{ state: 'visible', timeout: 25000 }}).catch(() => {{}});
          await waitAjax(page, 2000);
          await page.screenshot({{ path: '{shot_approved}', fullPage: true }});
          completedStages.push(`Officer Escalated Approval (${{officerId}})`);
          // [RECORDER]
          logStep(
            'MOF Approver',
            'Officer Task - Escalated Approval',
            'approve_application',
            'Task List -> Claim -> Approver Decision -> Approve -> Remarks -> Submit -> Yes',
            'Final MOF Approver reviews escalated application and submits approval.',
            'MOF application is approved and Pay Registration Fee task unlocks for Supplier.'
          );
          break;
        }}

        // Switch back to supplier so Task Status Search widget is always available for the next stage lookup
        await logoutUser(page);
        await loginAs(page, cfg.username_ic, cfg.password);
        didOfficerLogin = false;
      }}
      if (didOfficerLogin) {{
        await logoutUser(page);
        await loginAs(page, cfg.username_ic, cfg.password);
      }}
      }} finally {{
        _releaseOfcLock();
      }}
    }}

    // Early stop if user requested target_state = 'mof_approved' (Pending Registration Fee)
    if (cfg.target_state === 'mof_approved') {{
      await ensureDashboard(page, cfg.username_ic, cfg.password);
      await page.screenshot({{ path: '{shot_final}', fullPage: true }});
      console.log(JSON.stringify({{
        status: 'ok',
        stoppedAtTargetState: 'mof_approved',
        accountTypeKey: cfg.account_type_key,
        businessTypeKey: cfg.business_type_key,
        loginId: cfg.username_ic,
        companyName: cfg.company_name,
        applicationNo,
        pickedCategory,
        needsSoftcertPhase4: false,
        completedStages,
        recordedSteps,
        screenshots: {{ declare: '{shot_declare}', approved: '{shot_approved}', final: '{shot_final}' }}
      }}));
      return;
    }}

    // Step 4: Pay Registration Fee
    await ensureDashboard(page, cfg.username_ic, cfg.password);
    const payRegLink = page.getByRole('link', {{ name: /Pay Registration Fee|Bayar Fi Pendaftaran|Bayar Yuran Pendaftaran/i }}).first();
    if (await payRegLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
      await payRegLink.click();
      await waitAjax(page, 2000);
      const regFeeTask = page.locator('[id$="taskListMyTaskId_data"] a, tr a').filter({{ hasText: /Make payment|New MOF registration|Registration Fee|Fi Pendaftaran|Bayar/i }}).first();
      if (await regFeeTask.isVisible({{ timeout: 8000 }}).catch(() => false)) {{
        await regFeeTask.click();
        await waitAjax(page, 2500);
      }} else {{
        const firstMyTask = page.locator('[id$="taskListMyTaskId_data"] a').first();
        if (await firstMyTask.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
          await firstMyTask.click();
          await waitAjax(page, 2500);
        }}
      }}
      await page.getByRole('button', {{ name: /^Proceed$|^Teruskan$/i }}).first().click();
      await waitAjax(page, 2000);
      // Complete mock payment gateway callback (same as Pay Processing Fee)
      await safeGoto(page, PENDING_PROCESS_URL, 2, 35000);
      await page.waitForTimeout(4000);
      await page.goBack().catch(() => {{}});
      const regHereLnk = page.getByRole('link', {{ name: /^(HERE|SINI)$/i }}).first();
      if (await regHereLnk.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
        await regHereLnk.click();
        await waitAjax(page, 2500);
      }}
      completedStages.push('Pay Registration Fee');
      // [RECORDER]
      logStep(
        'Supplier Administrator',
        'Pay Registration Fee',
        'pay_fee',
        'Dashboard -> Pay Registration Fee -> Task List Payment Link -> Proceed -> HERE link -> Logout & Re-login',
        'Genuine logout and re-login is required after payment to unlock View Virtual Certificate.',
        'Registration fee paid and View Virtual Certificate unlocks on dashboard.'
      );

      // Seed lesson (12/11/2026): Genuine logout + login forces server to unlock View Virtual Certificate
      await logoutUser(page);
      await page.waitForTimeout(3000);
      await loginAs(page, cfg.username_ic, cfg.password);
    }}

    // Step 5: View Virtual Certificate (+ Survey) — poll up to 4x in case server takes a few seconds to unlock link
    let viewCertVisible = false;
    const viewCertLink = page.getByRole('link', {{ name: /View Virtual Certificate|Paparan Sijil Maya/i }}).first();
    for (let vcPoll = 1; vcPoll <= 4; vcPoll++) {{
      await ensureDashboard(page, cfg.username_ic, cfg.password);
      if (await viewCertLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        viewCertVisible = true;
        break;
      }}
      if (vcPoll < 4) await page.waitForTimeout(8000);
    }}
    if (viewCertVisible) {{
      await viewCertLink.click();
      await waitAjax(page, 3000);
      // Fallback to direct view-virtual-certification-temp URL if clicking link didn't render survey radios
      if (!(await page.locator('.ui-radiobutton-box, table.ui-selectoneradio').first().isVisible({{ timeout: 12000 }}).catch(() => false))) {{
        await safeGoto(page, `${{BASE}}/web/epapp/view-virtual-certification-temp`, 2, 35000);
        await waitAjax(page, 3000);
      }}
      for (let qTry = 1; qTry <= 3; qTry++) {{
        const radioTables = page.locator('table.ui-selectoneradio');
        const rCount = await radioTables.count();
        if (rCount > 0) {{
          for (let r = 0; r < rCount; r++) {{
            await radioTables.nth(r).locator('.ui-radiobutton-box').first().click().catch(() => {{}});
            await page.waitForTimeout(400);
          }}
        }} else if (await page.locator('.ui-radiobutton-box').first().isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await page.locator('.ui-radiobutton-box').first().click().catch(() => {{}});
          await page.waitForTimeout(700);
        }} else {{
          break;
        }}
        // Proven Q3 selector from eperolehan_mcp_server.py (sometimes outside table.ui-selectoneradio)
        const q3 = page.locator('[id="_virtualCert_WAR_NGePportlet_:form:j_idt29:2:answerId"] > tbody > tr > td > .ui-radiobutton').first();
        if (await q3.isVisible().catch(() => false)) {{
          await q3.click().catch(() => {{}});
          await page.waitForTimeout(500);
        }}
        const subBtn = page.getByRole('button', {{ name: /^Submit$|^Serah$/i }}).first();
        if (await subBtn.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
          await subBtn.click();
          await waitAjax(page, 2500);
          const yesConfirm = page.locator('[id$=":yesWithLoadId"]:visible, .ui-dialog:visible button:has-text("Yes"), .ui-dialog:visible button:has-text("Ya"), .ui-dialog:visible button:has-text("OK")').first();
          if (await yesConfirm.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
            await yesConfirm.click();
            await waitAjax(page, 4000);
          }}
        }}
        const stillErr = await page.locator('.ui-messages-error:visible').isVisible().catch(() => false);
        if (!stillErr) break;
      }}
      completedStages.push('View Virtual Certificate');
      // [RECORDER]
      logStep(
        'Supplier Administrator',
        'View Virtual Certificate & Survey',
        'submit_survey',
        'Dashboard -> View Virtual Certificate -> Answer Customer Satisfaction Survey Radio Buttons -> Submit -> Yes',
        'All survey radio questions must be answered to complete Virtual Certificate.',
        'Survey submitted and View Virtual Certificate step completes.'
      );
    }}

    // Step 6: Upload Catalogue
    completedStages.push(await runUploadCatalogueStep(page, cfg));
    // [RECORDER]
    if (completedStages[completedStages.length - 1] === 'Upload Catalogue') {{
      logStep(
        'Supplier Administrator',
        'Upload Catalogue',
        'fill_and_publish',
        'Dashboard -> Upload Catalogue -> Search Item Title -> Select UNSPSC -> OK -> Standard Price, UOM LOV, Upload Image & Basic Description, Start/End Date -> Save -> Tick Row -> Publish -> Confirm Checkbox -> Yes',
        'Click Save before ticking row and clicking Publish so catalogue fields persist.',
        'Catalogue item is published and Upload Catalogue step completes.'
      );
    }}

    // Step 7: Soft Certificate Application
    completedStages.push(await runSoftCertStep(page, cfg));
    // [RECORDER]
    if (completedStages[completedStages.length - 1] === 'Soft Certificate Application') {{
      logStep(
        'Supplier Administrator',
        'Soft Certificate Application',
        'upload_and_submit',
        'Dashboard -> Soft Certificate Application -> Proceed -> Upload Mandatory SoftCert Documents -> Request SoftCert -> Make Payment -> Declaration Checkbox -> Yes',
        'Upload all mandatory SoftCert supporting documents before submitting request.',
        'Soft Certificate application submitted and dashboard updates to Pending for softcert issuance.'
      );
    }}

    await ensureDashboard(page, cfg.username_ic, cfg.password);
    await page.screenshot({{ path: '{shot_final}', fullPage: true }});

    // Strict verification gate: NEVER falsely mark Phase 3 ok if earlier onboarding steps are still active!
    const stillPendingSteps = [];
    for (const chk of [
      {{ label: 'Declare Application', rx: /Declare Application|Isytihar Permohonan/i }},
      {{ label: 'Pay Processing Fee', rx: /Pay Processing Fee|Bayar Fi Pemprosesan/i }},
      {{ label: 'Pay Registration Fee', rx: /Pay Registration Fee|Bayar Fi Pendaftaran|Bayar Yuran Pendaftaran/i }},
      {{ label: 'View Virtual Certificate', rx: /View Virtual Certificate|Paparan Sijil Maya/i }},
      {{ label: 'Upload Catalogue', rx: /Upload Catalogue|Muat Naik Katalog/i }},
    ]) {{
      if (await page.getByRole('link', {{ name: chk.rx }}).first().isVisible({{ timeout: 1200 }}).catch(() => false)) {{
        stillPendingSteps.push(chk.label);
      }}
    }}
    const scStillClickable = await page.getByRole('link', {{ name: /Soft Certificate Application|Request Soft Cert|Permohonan Sijil Digital/i }}).first().isVisible({{ timeout: 1200 }}).catch(() => false);
    const dashBodyTxt = await page.locator('body').innerText().catch(() => '');
    if (scStillClickable && !/Pending for softcert issuance|Menunggu pengeluaran sijil/i.test(dashBodyTxt)) {{
      stillPendingSteps.push('Soft Certificate Application');
    }}
    if (stillPendingSteps.length > 0) {{
      throw new Error('Phase 3 incomplete — dashboard still shows active step(s): ' + stillPendingSteps.join(', '));
    }}

    const needsSoftcertPhase4 = /Pending for softcert issuance|Menunggu pengeluaran sijil/i.test(dashBodyTxt);
    console.log(JSON.stringify({{
      status: 'ok',
      accountTypeKey: cfg.account_type_key,
      businessTypeKey: cfg.business_type_key,
      loginId: cfg.username_ic,
      companyName: cfg.company_name,
      applicationNo,
      pickedCategory,
      needsSoftcertPhase4,
      completedStages,
      recordedSteps,
      screenshots: {{ declare: '{shot_declare}', approved: '{shot_approved}', final: '{shot_final}' }}
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_final}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      loginId: cfg.username_ic,
      companyName: cfg.company_name,
      applicationNo,
      pickedCategory,
      completedStages,
      recordedSteps,
      errorScreenshot: '{shot_final}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""


async def _run_account_creation_pipeline_impl(
    username_ic: str,
    account_type: str = "",
    business_type: str = "",
    category_code: str = "",
    environment: str = "UAT",
    state: str = "",
    company_name: str = "",
    owner_name: str = "",
    email: str = "testingredmagic@gmail.com",
    new_password: str = "P@ssw0rd1234",
    complete_digicert_pin: bool = True,
    headless: bool = False,
    resume_from_checkpoint: bool = True,
    target_state: str = "",
) -> dict[str, Any]:
    """Executes the full decision-routed ePerolehan account creation pipeline with automatic checkpointing.

    Optional `target_state` (default '' / 'full' = full end-to-end completion):
      - 'full' (default): Full Active Account (all phases)
      - 'registered': Stop after Phase 1 (Public Registration only)
      - 'activated': Stop after Phase 2 (Email Activated + First-Time Login only)
      - 'declared': Stop after Declare Application + Pay Processing Fee (Pending MOF Approval)
      - 'mof_approved': Stop after 3-Stage MOF Officer Approval (Pending Registration Fee)
      - 'pending_softcert': Stop after SoftCert Application (skip Phase 4 CA PIN Enrolment)
    """
    val = validate_and_plan_account_creation(
        account_type=account_type,
        business_type=business_type,
        username_ic=username_ic,
        category_code=category_code,
        environment=environment,
        state=state,
        company_name=company_name,
        owner_name=owner_name,
        email=email,
        target_state=target_state,
    )
    if not val.get("ready"):
        return {
            "status": "validation_error",
            "missing_fields": val.get("missing_fields", []),
            "warnings": val.get("warnings", []),
        }

    plan = val["plan"]
    uid = plan["username_ic"]
    norm_target = plan.get("target_state", "full")
    job = _load_job(uid) if resume_from_checkpoint else {}
    completed: list[str] = list(job.get("completedPhases", []))

    if norm_target == "registered":
        expected_phases = ["phase1_registered"]
    elif norm_target == "activated":
        expected_phases = ["phase1_registered", "phase2_activated"]
    elif norm_target in ("declared", "mof_approved", "pending_softcert"):
        expected_phases = ["phase1_registered", "phase2_activated", "phase3_post_login"]
    else:
        expected_phases = ["phase1_registered", "phase2_activated", "phase3_post_login"]
        if complete_digicert_pin:
            expected_phases.append("phase4_digicert_enroled")

    job.update(
        {
            "decisionRoute": plan["decision_route"],
            "environment": plan["environment"],
            "accountType": plan["account_type_display"],
            "accountTypeKey": plan["account_type_key"],
            "businessType": plan["business_type_label"],
            "businessTypeKey": plan["business_type_key"],
            "usernameIc": uid,
            "password": new_password,
            "companyName": plan["company_name"],
            "ownerName": plan["owner_name"],
            "regNo": plan["reg_no"],
            "categoryCode": plan["category_code"],
            "state": plan["state"],
            "email": plan["email"],
            "targetState": norm_target,
            "expectedPhases": expected_phases,
            "completedPhases": completed,
            "pendingPhases": [p for p in expected_phases if p not in completed],
            "overallStatus": "in_progress",
        }
    )
    _save_job(uid, job)

    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    safe_id = re.sub(r"[^A-Za-z0-9]", "", uid)

    # -------------------------------------------------------------------------
    # PHASE 1: PUBLIC REGISTRATION
    # Self-healing guard: if an activation email for this company ALREADY exists
    # in Gmail (e.g. browser was closed before checkpoint saved), skip Phase 1!
    # -------------------------------------------------------------------------
    if "phase1_registered" in expected_phases and "phase1_registered" not in completed:
        if plan.get("company_name"):
            try:
                existing_act = await asyncio.to_thread(
                    _core._poll_activation_email_imap, plan["company_name"], 2, 1
                )
                if existing_act and existing_act.get("activationLink"):
                    completed.append("phase1_registered")
                    job["completedPhases"] = completed
                    job["phase1Result"] = {
                        "status": "ok",
                        "recoveredFromEmail": True,
                        "summary": f"Auto-skipped Phase 1: activation email for '{plan['company_name']}' already exists in Gmail.",
                    }
                    _save_job(uid, job)
            except Exception:
                pass

    if "phase1_registered" in expected_phases and "phase1_registered" not in completed:
        shot_p1 = str((_core._SCREENSHOT_DIR / f"dec_p1_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        shot_adm = str((_core._SCREENSHOT_DIR / f"dec_adm_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        shot_res = str((_core._SCREENSHOT_DIR / f"dec_reg_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        js_p1 = _build_phase1_registration_js(plan, shot_p1, shot_adm, shot_res, headless=headless)
        p1_res = await _core._run_playwright_js(js_p1, {"EP_DECISION_CFG": json.dumps(plan)}, timeout_s=360)
        job["phase1Result"] = p1_res
        if p1_res.get("status") != "ok":
            _save_job(uid, job)
            return {
                "status": "error",
                "failed_phase": "phase1_registration",
                "checkpoint_file": str(_job_path(uid)),
                "plan": plan,
                "details": p1_res,
            }
        # If the portal dropdown fell back to another business type, align plan so Phase 3 matches!
        actual_bt = _normalize_business_type(p1_res.get("selectedBusinessType", ""))
        if actual_bt and actual_bt["key"] != plan["business_type_key"]:
            plan["business_type_key"] = actual_bt["key"]
            plan["business_type_label"] = actual_bt["label"]
            plan["capital_shape"] = actual_bt["capital_shape"]
            if plan["account_type_key"] != "mof_consultant":
                plan["personnel_shape"] = actual_bt["personnel_shape"]
            job["businessType"] = actual_bt["label"]
            job["businessTypeKey"] = actual_bt["key"]
        completed.append("phase1_registered")
        job["completedPhases"] = completed
        _save_job(uid, job)

    # -------------------------------------------------------------------------
    # PHASE 2: EMAIL ACTIVATION (loginId == username_ic) + FIRST-TIME LOGIN
    # -------------------------------------------------------------------------
    if "phase2_activated" in expected_phases and "phase2_activated" not in completed:
        act_res = await _core.activate_supplier_account_from_email_live(
            company_name=plan["company_name"],
            login_id=uid,
            email_address=plan["email"],
            new_password=new_password,
            environment=plan["environment"],
            auto_complete_mof_steps=False,
            reg_no=plan["reg_no"],
            headless=headless,
        )
        job["phase2Result"] = act_res
        if act_res.get("status") != "ok":
            _save_job(uid, job)
            return {
                "status": "error",
                "failed_phase": "phase2_activation_and_first_login",
                "checkpoint_file": str(_job_path(uid)),
                "plan": plan,
                "details": act_res,
            }
        completed.append("phase2_activated")
        job["completedPhases"] = completed
        _save_job(uid, job)

    # -------------------------------------------------------------------------
    # PHASE 3: POST-LOGIN ONBOARDING (Basic OR MOF Contractor/Consultant)
    # -------------------------------------------------------------------------
    if "phase3_post_login" in expected_phases and "phase3_post_login" not in completed:
        pdf_path = _core._ensure_dummy_pdf()
        img_path = _core._ensure_dummy_img()
        bank_stmt_path = _core._generate_custom_bank_statement_pdf(
            company_name=plan["company_name"],
            reg_no=plan["reg_no"],
            account_no="1234567890",
        )
        shot_decl = str((_core._SCREENSHOT_DIR / f"dec_decl_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        shot_appr = str((_core._SCREENSHOT_DIR / f"dec_appr_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        shot_fin = str((_core._SCREENSHOT_DIR / f"dec_final_{safe_id}_{ts}.png").resolve()).replace("\\", "/")

        post_cfg = {
            **plan,
            "password": new_password,
            "pdfPath": pdf_path,
            "imgPath": img_path,
            "bankStmtPath": bank_stmt_path,
            "applicationNo": job.get("applicationNo", ""),
        }
        js_p3 = _build_phase3_post_login_js(plan, shot_decl, shot_appr, shot_fin, headless=headless)
        p3_res = await _core._run_playwright_js(js_p3, {"EP_POST_DECISION_CFG": json.dumps(post_cfg)}, timeout_s=1200)
        job["phase3Result"] = p3_res
        if p3_res.get("applicationNo"):
            job["applicationNo"] = p3_res["applicationNo"]
        if p3_res.get("pickedCategory"):
            job["pickedCategory"] = p3_res["pickedCategory"]
        if p3_res.get("status") != "ok":
            _save_job(uid, job)
            return {
                "status": "error",
                "failed_phase": "phase3_post_login_onboarding",
                "checkpoint_file": str(_job_path(uid)),
                "plan": plan,
                "details": p3_res,
            }
        completed.append("phase3_post_login")
        job["completedPhases"] = completed
        _save_job(uid, job)

    # -------------------------------------------------------------------------
    # PHASE 4: DIGICERT (UAT) / MSC TRUSTGATE ePRA (SIT) AP VERIFY + PIN ENROLMENT
    # Skip Phase 4 automatically if target_state stops earlier OR Phase 3 already unlocked
    # the full active MOF dashboard (e.g. MOF Consultant finishes at Step 5 View Virtual Cert!)
    # -------------------------------------------------------------------------
    resolved_pin = "123456Qw"
    phase4_error = ""
    p3_needs_softcert = job.get("phase3Result", {}).get("needsSoftcertPhase4", True)
    if "phase4_digicert_enroled" not in expected_phases:
        job["phase4DigicertResult"] = {
            "status": "skipped",
            "reason": f"Stopped cleanly at requested target_state='{norm_target}'.",
        }
    elif p3_needs_softcert is False:
        if "phase4_digicert_enroled" in expected_phases:
            expected_phases.remove("phase4_digicert_enroled")
        job["expectedPhases"] = expected_phases
        job["phase4DigicertResult"] = {
            "status": "skipped",
            "reason": "Account is already fully active on the ePerolehan dashboard (no SoftCert step required for this account flow).",
        }
    elif complete_digicert_pin and "phase4_digicert_enroled" not in completed:
        shot_dc = str((_core._SCREENSHOT_DIR / f"dec_digicert_{safe_id}_{ts}.png").resolve()).replace("\\", "/")
        try:
            dc_res = await _core._approve_softcert_ap_and_enrol_live(
                login_id=uid,
                password=new_password,
                company_name=plan["company_name"],
                base_url=_core._base_url(plan["environment"]),
                shot_final=shot_dc,
                softcert_pin=resolved_pin,
                challenge_answer="Inde_Navarette",
                headless=headless,
            )
            job["phase4DigicertResult"] = dc_res
            if dc_res.get("status") == "ok":
                completed.append("phase4_digicert_enroled")
                job["completedPhases"] = completed
            else:
                phase4_error = str(dc_res.get("error") or dc_res)
        except Exception as exc:
            phase4_error = str(exc)
            job["phase4DigicertResult"] = {
                "status": "error",
                "error": phase4_error,
            }

    pending_phases = [p for p in expected_phases if p not in completed]
    if not pending_phases:
        overall_status = "fully_completed"
        result_status = "ok"
    else:
        overall_status = "pending_softcert_issuance"
        result_status = "partial_success"

    job["completedPhases"] = completed
    job["pendingPhases"] = pending_phases
    job["overallStatus"] = overall_status
    _save_job(uid, job)

    return {
        "status": result_status,
        "overallStatus": overall_status,
        "decisionRoute": plan["decision_route"],
        "environment": plan["environment"],
        "accountType": plan["account_type_display"],
        "businessType": plan["business_type_label"],
        "usernameIc": uid,
        "password": new_password,
        "softcertPin": resolved_pin if "phase4_digicert_enroled" in completed else "NOT SET YET (Pending CA issuance)",
        "companyName": plan["company_name"],
        "regNo": plan["reg_no"],
        "categoryCodeRequested": plan["category_code"],
        "categoryCodeSelected": job.get("pickedCategory", "N/A"),
        "applicationNo": job.get("applicationNo", "N/A"),
        "state": plan["state"],
        "email": plan["email"],
        "completedPhases": completed,
        "pendingPhases": pending_phases,
        "phase4Error": phase4_error or None,
        "checkpointFile": str(_job_path(uid)),
        "warnings": val.get("warnings", []),
        "phase3Summary": job.get("phase3Result", {}),
        "phase4DigicertSummary": job.get("phase4DigicertResult", {}),
    }


@mcp.tool()
async def run_account_creation_pipeline(
    username_ic: str,
    account_type: str = "",
    business_type: str = "",
    category_code: str = "",
    environment: str = "UAT",
    state: str = "",
    company_name: str = "",
    owner_name: str = "",
    email: str = "testingredmagic@gmail.com",
    new_password: str = "P@ssw0rd1234",
    complete_digicert_pin: bool = True,
    headless: bool = False,
    resume_from_checkpoint: bool = True,
    target_state: str = "",
) -> dict[str, Any]:
    """Executes the full decision-routed ePerolehan account creation pipeline with automatic checkpointing.

    Optional `target_state` (default '' / 'full' = full end-to-end completion):
      - 'full' (default): Full Active Account (all phases)
      - 'registered': Stop after Phase 1 (Public Registration only)
      - 'activated': Stop after Phase 2 (Email Activated + First-Time Login only)
      - 'declared': Stop after Declare Application + Pay Processing Fee (Pending MOF Approval)
      - 'mof_approved': Stop after 3-Stage MOF Officer Approval (Pending Registration Fee)
      - 'pending_softcert': Stop after SoftCert Application (skip Phase 4 CA PIN Enrolment)
    """
    args = dict(locals())  # must stay the first statement: captures only the parameters
    uid = re.sub(r"[\s-]+", "", (username_ic or "").strip())
    _db.begin_run(uid, {
        "target_state": target_state or "full",
        "headless": headless,
        "complete_digicert_pin": complete_digicert_pin,
        "resume_from_checkpoint": resume_from_checkpoint,
    })
    try:
        result = await _run_account_creation_pipeline_impl(**args)
    except Exception as exc:
        _db.finish_run(uid, None, error=str(exc))
        raise
    _db.finish_run(uid, result)
    return result


if __name__ == "__main__":
    _db.sync_lookups(ACCOUNT_TYPE_MAP, BUSINESS_TYPE_MATRIX, _STATE_DEFAULTS, ALLOWED_BY_ACCOUNT)
    mcp.run(transport="stdio")
