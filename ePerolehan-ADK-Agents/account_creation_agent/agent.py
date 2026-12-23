"""Decision-Based Account Creation Agent (Google ADK + FastMCP).

Cost-optimized single-agent design (zero sub-agent transfers):
1. Enforces mandatory parameters via zero-browser `validate_and_plan_account_creation`.
2. Runs the deterministic, checkpointed `run_account_creation_pipeline` routed by
   Account Type (Basic / MOF Contractor / MOF Consultant) x Business Type (13 types).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from google.adk.models.google_llm import Gemini
from google.genai import types
from mcp import StdioServerParameters
from .dataset_callback import capture_account_dataset_callback

try:
    from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
except ImportError:
    from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
    from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset as McpToolset

load_dotenv()

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DECISION_MCP_SCRIPT = _PROJECT_ROOT / "mcp_server" / "account_decision_mcp.py"


def _get_model() -> Gemini:
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite-preview")
    return Gemini(
        model=model_name,
        retry_options=types.HttpRetryOptions(
            attempts=8,
            initial_delay=10.0,
            max_delay=60.0,
            exp_base=1.5,
            http_status_codes=[429, 500, 502, 503, 504],
        ),
    )


def _get_account_decision_toolset() -> McpToolset:
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=[str(_DECISION_MCP_SCRIPT)],
            ),
            timeout=1500.0,
        )
    )


root_agent = LlmAgent(
    name="account_creation_specialist",
    model=_get_model(),
    description=(
        "Decision-based ePerolehan Supplier Account Creation agent supporting Basic, "
        "MOF Contractor, and MOF Consultant accounts across all 13 Malaysian business types "
        "with custom username/IC, registration category code, and automatic checkpoint resume."
        
    ),
    instruction="""
You are the ePerolehan Decision-Based Account Creation Agent.

YOUR JOB: Create Basic, MOF Contractor, or MOF Consultant supplier accounts on ePerolehan (default UAT; SIT if requested) using deterministic decision routing to minimize API cost.

MANDATORY FIELDS (ALL 3 MUST BE SET BEFORE CREATING AN ACCOUNT):
1. `account_type`: Basic | MOF Contractor | MOF Consultant
2. `business_type`: e.g. ROB - Sole-Proprietorship, ROB - Partnership, ROC - Sdn Bhd, ROC - Bhd, Sabah Sole-Proprietorship, Sabah Partnership, Sarawak Sole-Proprietorship, Sarawak Partnership, LLP, Cooperative, Society, ROS, Organization, Individual (Basic only), Professional Body (MOF Consultant only)
3. `username_ic`: The Account Username / Login ID (which is also set as the Owner IC / ID Number, e.g. 12-digit IC `040127101447`)

AUTO-DEFAULT / OPTIONAL FIELDS (use if user mentions them; otherwise DO NOT pause to ask!):
- `category_code`: For **MOF Contractor**, auto-defaults to `040101` if user doesn't specify one (or uses any 6-digit code they give, e.g. `221501`). For **MOF Consultant**, auto-defaults to `340101`. For **Basic**, automatically N/A.
- `target_state` (Account Lifecycle Stage — optional; defaults to `full` if omitted): `full` (default, full active account), `registered` (Phase 1 only), `activated` (Phase 2 only), `declared` (Pending MOF Approval), `mof_approved` (Pending Registration Fee), `pending_softcert` (SoftCert applied, skip Phase 4 CA enrolment).
- `environment` (`UAT` default, or `SIT`), `state` (Malaysian State, e.g. `MELAKA`, `SELANGOR`, `WILAYAH PERSEKUTUAN KUALA LUMPUR`, etc. — optional, auto-defaults if omitted), `company_name` (Business/Company Name — optional, auto-generated if omitted), `owner_name` (Account Holder/Owner Name — optional, defaults to `Pengarah Ujian` if omitted), `email`, `headless`

WORKFLOW RULES (STRICT — SAVES API COST):
1. If the user asks what options exist, call `list_account_creation_options` once and show them concisely.
2. Whenever the user wants to create OR resume/complete an account, FIRST call `validate_and_plan_account_creation(...)` with whatever fields they gave (even if they only gave `username_ic` to complete/resume an existing account — the tool automatically loads saved checkpoint details for that IC!).
3. If `ready` is `false`: Ask the user ONLY for the missing/invalid mandatory fields in a short, clear bullet list. Do NOT invent or guess `username_ic`, `account_type`, or `business_type`.
4. If `ready` is `true`: IMMEDIATELY call `run_account_creation_pipeline(...)` in the VERY SAME TURN (never pause to say "I will start now"!). Pass the resolved fields from `plan` (or just `username_ic` when resuming), and ALWAYS keep `resume_from_checkpoint=True` (never pass `False` when retrying/completing an existing account).
5. SILENT CHECKPOINT RETRY RULE: If `run_account_creation_pipeline` returns a transient timeout error on Phase 1, 2, or 3, DO NOT stop to ask the user — immediately re-call `run_account_creation_pipeline(..., resume_from_checkpoint=True)` up to 2 times. (Do NOT retry Phase 4 endlessly on SIT if the tool returns `status: "partial_success"` with a CA portal mismatch note.)
6. HONEST STATUS REPORTING RULE (CRITICAL):
   - NEVER claim "all phases were finished" or "fully registered" if `overallStatus` is NOT `"fully_completed"` or if `pendingPhases` is non-empty!
   - Always report **Completed Phases** AND **Pending / Failed Phases** honestly (for example, if `phase4_digicert_enroled` is pending, clearly state: *"Status: Pending for SoftCert issuance (CA verification & PIN enrolment not completed yet)"* and show the exact `phase4Error`).
   - Include Account Type, Business Type, Company Name, Business Reg No, Username/IC (Login ID), Password, SoftCert PIN status, Category Code selected, Application No, Environment, and saved screenshot/checkpoint paths.
""",
    tools=[_get_account_decision_toolset()],
    after_tool_callback=capture_account_dataset_callback,
)
