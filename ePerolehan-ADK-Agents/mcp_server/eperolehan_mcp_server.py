"""Custom FastMCP server providing ePerolehan domain tools for Account and Quotation/Tender agents."""

from __future__ import annotations

import asyncio
import email as email_pkg
import html
import imaplib
import json
import os
import random
import re
import shutil
import string
import time
from datetime import datetime, timedelta
from email.header import decode_header
from pathlib import Path
from typing import Any, Callable

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp < 2.0
    from mcp.server.fastmcp import FastMCP as _MCPServer

mcp = _MCPServer("ePerolehan-Domain-MCP")

_STATE_DATA: dict[str, dict[str, str]] = {
    "SABAH": {"district": "KOTA KINABALU", "postcode": "88000", "tel_prefix": "088"},
    "SARAWAK": {"district": "KUCHING", "postcode": "93000", "tel_prefix": "082"},
    "SELANGOR": {"district": "SHAH ALAM", "postcode": "40000", "tel_prefix": "03"},
    "WILAYAH PERSEKUTUAN KUALA LUMPUR": {
        "district": "KUALA LUMPUR",
        "postcode": "50000",
        "tel_prefix": "03",
    },
    "JOHOR": {"district": "JOHOR BAHRU", "postcode": "80000", "tel_prefix": "07"},
    "PULAU PINANG": {"district": "GEORGETOWN", "postcode": "10000", "tel_prefix": "04"},
}

_KNOWN_ACCOUNTS: list[dict[str, Any]] = [
    {
        "alias": "DO_MOF1",
        "role": "Desk Officer (Agency 24010301)",
        "username": "100000000021",
        "password": "P@ssw0rd1234",
        "welcomeName": "DESK OFFICER 24010301",
        "category": "officer",
    },
    {
        "alias": "APPROVER_MOF1",
        "role": "Committee Appointment Approver (Agency 24010301)",
        "username": "100000000022",
        "password": "P@ssw0rd1234",
        "welcomeName": "COMMITTEE APPOINTMENT APPROVER 24010301",
        "category": "officer",
    },
    {
        "alias": "DO_25010101",
        "role": "Desk Officer (Agency 25010101)",
        "username": "200000000021",
        "password": "P@ssw0rd1234",
        "welcomeName": "DESK OFFICER 25010101",
        "category": "officer",
    },
    {
        "alias": "SIMPLE_QT_OFFICER",
        "role": "Quotation/Tender Officer",
        "username": "881204115188",
        "password": "P@ssw0rd1234",
        "welcomeName": "Wan Nurhazwani Binti Wan Yusoff",
        "category": "officer",
    },
    {
        "alias": "SABAH_BUMI_SUPPLIER",
        "role": "Supplier (Sabah Bumiputera)",
        "username": "900512125543",
        "password": "P@ssw0rd1234",
        "welcomeName": "Sabah Bumiputera Supplier",
        "locality": "SABAH",
        "bumiputera_status": "Bumiputera",
        "category": "supplier",
    },
    {
        "alias": "SARAWAK_BUMI_SUPPLIER",
        "role": "Supplier (Sarawak Bumiputera)",
        "username": "920310135824",
        "password": "P@ssw0rd1234",
        "welcomeName": "Sarawak Bumiputera Supplier",
        "locality": "SARAWAK",
        "bumiputera_status": "Bumiputera",
        "category": "supplier",
    },
    {
        "alias": "MOF_SABAH_PARTNERSHIP",
        "role": "MOF Contractor - Sabah Partnership",
        "username": "900101071415",
        "password": "P@ssw0rd1234",
        "welcomeName": "Owner 1123",
        "locality": "SABAH",
        "category": "supplier",
    },
]

_WORKFLOW_GUIDES: dict[str, dict[str, Any]] = {
    "login": {
        "workflow": "login",
        "urls": {
            "uat_dashboard": "http://ngepuat.eperolehan.com.my/web/epapp/dashboard",
            "uat_ssologin": "http://ngepuat.eperolehan.com.my/ssologin",
            "sit_home": "http://ngepsit.eperolehan.com.my/home",
            "sit_ssologin": "http://ngepsit.eperolehan.com.my/ssologin",
        },
        "selectors": {
            "language_dropdown": "#_82_languageId",
            "username_input": "#username",
            "password_input": "#password",
            "login_button": "button matching /Login|Log Masuk/i",
        },
        "steps": [
            "Navigate to /web/epapp/dashboard (redirects to /ssologin if unauthenticated) or /home.",
            "Optionally switch language using #_82_languageId -> en_US.",
            "Fill #username and #password, then click the Login / Log Masuk button.",
            "Wait until redirected to /web/epapp/dashboard or /home.",
        ],
    },
    "account_registration": {
        "workflow": "account_registration",
        "form_prefix": "_onlineRegistration_WAR_NGePportlet_:form:",
        "urls": {
            "home": "http://ngepuat.eperolehan.com.my/home",
            "user_profiles": "http://ngepuat.eperolehan.com.my/web/epapp/user-profiles",
        },
        "selectors": {
            "quick_links_menu": "menuitem 'QUICK LINKS'",
            "new_supplier_registration_menu": "menuitem 'New Supplier Registration'",
            "account_type_radio": ".ui-radiobutton-box",
            "tnc_checkbox": '[id="_onlineRegistration_WAR_NGePportlet_:form:chkTcId"] .ui-chkbox-box',
            "supplier_type_dropdown": "suppTypeId (PrimeFaces SelectOneMenu)",
            "business_type_dropdown": "busTypeId (PrimeFaces SelectOneMenu)",
            "business_reg_no": '[id="_onlineRegistration_WAR_NGePportlet_:form:regNo"]',
            "company_name": '[id="_onlineRegistration_WAR_NGePportlet_:form:companyNameId"]',
            "income_tax_no": '[id="_onlineRegistration_WAR_NGePportlet_:form:incomeTaxId"]',
            "address_line_1": '[id="_onlineRegistration_WAR_NGePportlet_:form:compAdd1"]',
            "address_line_2": '[id="_onlineRegistration_WAR_NGePportlet_:form:compAdd2"]',
            "next_button": "button 'Next'",
            "proceed_button": "button 'Proceed'",
            "submit_button": "button 'Submit'",
        },
        "steps": [
            "From guest home page, hover/click QUICK LINKS -> New Supplier Registration.",
            "Page 1: Select Account Type (.ui-radiobutton-box) and click Next.",
            "Page 2: Check Terms & Conditions ([id$='chkTcId'] .ui-chkbox-box) and click Next / Proceed.",
            "Page 3: Fill Account, Company, Individual/Owner, GST, Nature of Business (MOF codes), and Bank Information.",
            "Submit and verify confirmation/application status; for existing accounts, verify roles & locality at /web/epapp/user-profiles.",
        ],
    },
    "quotation_tender_creation": {
        "workflow": "quotation_tender_creation",
        "form_prefixes": {
            "qt_review": "_scQTReview_WAR_NGePportlet_:form:",
            "manual_sourcing": "_scCreateManualSourcing_WAR_NGePportlet_:form:",
        },
        "urls": {
            "qt_maintenance": "http://ngepuat.eperolehan.com.my/web/epapp/quotation-tender-maintenance",
            "create_qt": "http://ngepuat.eperolehan.com.my/web/epapp/create-quotation-tender#!",
            "task_list": "http://ngepuat.eperolehan.com.my/web/epapp/task-list#!",
        },
        "side_menu_sections": [
            "Committee Appointment",
            "Approval",
            "Quotation / Tender Details",
            "Supplier Qualification Criteria",
            "Briefing / Site Visit",
            "Publishing Detail",
            "Payment Deduction",
            "Documents",
            "Activities",
            "Publication Approval",
        ],
        "steps": [
            "Log in as Desk Officer (e.g., DO_MOF1: 100000000021).",
            "Go to /web/epapp/quotation-tender-maintenance and click 'Create Quotation/Tender'.",
            "Fill General Details (Title, File Ref No, Indicative Price, Open For, Procurement Category, Contract/Fulfilment Type, Zonal/Tier Pricing options).",
            "Complete 'Committee Appointment' (SC/EC Chairperson, Secretary, Members) and submit for 'Approval' (Approver: 100000000022).",
            "Configure 'Quotation / Tender Details' and 'Supplier Qualification Criteria' (MOF Category Codes, Locality/State, Bumiputera status).",
            "Complete 'Briefing / Site Visit', 'Publishing Detail', 'Documents', and 'Activities', then submit 'Publication Approval'.",
        ],
    },
    "notice_board_qualification": {
        "workflow": "notice_board_qualification",
        "urls": {
            "epapp_notice_board": "http://ngepuat.eperolehan.com.my/web/epapp/notice-board",
            "public_notice_board": "http://ngepuat.eperolehan.com.my/quotation-tender-notice",
        },
        "selectors": {
            "search_button": "button matching /Cari|Search/i",
            "result_rows": '[id*="nbsearchresults_data"] tr[data-ri]',
            "check_qualification_icon": 'a[id*="chkQualIcon"]',
            "check_supplier_qual_button": '[id*="nbCheckSupplierQualification"]',
            "dialog": ".ui-dialog:visible",
        },
        "steps": [
            "Log in as the target supplier (e.g., 900512125543 for Sabah Bumi or 920310135824 for Sarawak Bumi).",
            "Navigate to /web/epapp/notice-board and click Search / Cari.",
            "Locate the target quotation row inside [id*='nbsearchresults_data'] tr[data-ri].",
            "Click a[id*='chkQualIcon'] to open the qualification criteria dialog, then click [id*='nbCheckSupplierQualification'] to verify Qualified/Disqualified result.",
        ],
    },
}


def _random_digits(length: int) -> str:
    return "".join(random.choices(string.digits, k=length))


def _random_ic(min_age: int = 22, max_age: int = 55) -> str:
    days_ago = random.randint(min_age * 365, max_age * 365)
    dob = datetime.now() - timedelta(days=days_ago)
    state_code = f"{random.randint(1, 16):02d}"
    suffix = f"{random.randint(1, 9999):04d}"
    return f"{dob.strftime('%y%m%d')}{state_code}{suffix}"


@mcp.tool()
def generate_supplier_account_data(
    account_type: str = "MOF",
    mof_supplier_type: str = "Supplier",
    business_type: str = "Sole Proprietorship",
    state: str = "SABAH",
    bumiputera_status: str = "Bumiputera",
    mof_code: str = "130201",
) -> dict[str, Any]:
    """Generates valid test supplier registration fields for ePerolehan account creation.

    Args:
        account_type: 'MOF' or 'Basic'.
        mof_supplier_type: e.g. 'Supplier' or 'Contractor'.
        business_type: e.g. 'Sole Proprietorship', 'Partnership', 'Private Limited (Sdn Bhd)'.
        state: Malaysian state/locality, e.g. 'SABAH', 'SARAWAK', 'SELANGOR'.
        bumiputera_status: 'Bumiputera' or 'Non-Bumiputera'.
        mof_code: 6-digit MOF category code, e.g. '130201'.
    """
    normalized_state = state.strip().upper()
    loc = _STATE_DATA.get(
        normalized_state,
        {"district": normalized_state, "postcode": "50000", "tel_prefix": "03"},
    )
    reg_no = f"{_random_digits(7)}-{random.choice(string.ascii_uppercase)}"
    est_date = (datetime.now() - timedelta(days=random.randint(400, 3000))).strftime(
        "%d/%m/%Y"
    )
    tag = _random_digits(4)

    return {
        "accountType": account_type,
        "mofSupplierType": mof_supplier_type,
        "businessType": business_type,
        "businessRegistrationNo": reg_no,
        "companyName": f"SYARIKAT AL-AIN TEST {tag} SDN BHD"
        if "Sdn" in business_type
        else f"PERNIAGAAN AL-AIN TEST {tag}",
        "establishmentDate": est_date,
        "incomeTaxNo": f"C{_random_digits(9)}0",
        "addressLine1": f"NO. {random.randint(1, 99)}, JALAN UJIAN {random.randint(1, 20)}",
        "addressLine2": "TAMAN AUTOMASI",
        "country": "MALAYSIA",
        "state": normalized_state,
        "district": loc["district"],
        "postcode": loc["postcode"],
        "telephoneNo": f"{loc['tel_prefix']}{_random_digits(7)}",
        "ownerName": f"PENGARAH UJIAN {tag}",
        "ownerIcNo": _random_ic(),
        "staffIcNo": _random_ic(),
        "bumiputeraStatus": bumiputera_status,
        "mofCode": mof_code,
    }


@mcp.tool()
def generate_quotation_tender_data(
    procurement_title: str = "",
    doc_type: str = "Quotation",
    open_for: str = "Bumiputera",
    state_zone: str = "SABAH",
    is_zonal: bool = True,
    pricing_type: str = "Standard",
    mof_code: str = "130201",
    indicative_price: float = 300000.0,
) -> dict[str, Any]:
    """Generates valid Quotation/Tender document creation fields and 24010301 committee defaults.

    Args:
        procurement_title: Optional custom title; auto-generated if empty.
        doc_type: 'Quotation' or 'Tender'.
        open_for: 'Bumiputera' or 'All'.
        state_zone: Required state/zone, e.g. 'SABAH' or 'SARAWAK'.
        is_zonal: True for Zonal procurement, False for non-zonal.
        pricing_type: 'Standard' or 'Tier Price'.
        mof_code: 6-digit MOF category code, e.g. '130201'.
        indicative_price: Expected total indicative price in MYR.
    """
    date_str = datetime.now().strftime("%Y%m%d")
    suffix = _random_digits(4)
    title = (
        procurement_title.strip()
        or f"{date_str}_{doc_type.upper()}_{state_zone.upper()}_{suffix}"
    )

    return {
        "docType": doc_type,
        "centralPanelContractItem": "No",
        "procurementTitle": title,
        "fileReferenceNo": f"{date_str}_FILE_{suffix}",
        "expectedTotalIndicativePrice": indicative_price,
        "openFor": open_for,
        "stateZone": state_zone.upper(),
        "isZonal": is_zonal,
        "pricingType": pricing_type,
        "procurementTypeCategory": "Supply & Services",
        "procurementCategory": "Bekalan" if doc_type.lower() == "quotation" else "Perkhidmatan",
        "contractType": "Single",
        "fulfilmentType": "One-Off",
        "contractCompletionPeriodMonth": 6,
        "categoryCode": mof_code,
        "committeeMembers_24010301": {
            "scChairperson": "SC CHAIRPERSON 24010301",
            "scSecretary": "SC SECRETARY 24010301",
            "scMember1": "SC MEMBER1 24010301",
            "scMember2": "SC MEMBER2 24010301",
            "ecChairperson": "EC CHAIRPERSON 24010301",
            "ecSecretary": "EC SECRETARY 24010301",
            "approver": "Committee Appointment Approver 24010301",
        },
    }


@mcp.tool()
def lookup_eperolehan_credentials(
    role_or_query: str = "all",
    environment: str = "UAT",
) -> dict[str, Any]:
    """Looks up known ePerolehan test officer and supplier credentials by role, alias, or locality.

    Args:
        role_or_query: Filter string like 'DO_MOF1', 'approver', 'sabah', 'sarawak', 'supplier', or 'all'.
        environment: 'UAT' or 'SIT'.
    """
    env_upper = environment.strip().upper()
    base_url = (
        "http://ngepuat.eperolehan.com.my"
        if env_upper == "UAT"
        else "http://ngepsit.eperolehan.com.my"
    )
    query = role_or_query.strip().lower()

    if query in ("", "all"):
        matches = _KNOWN_ACCOUNTS
    else:
        matches = [
            acc
            for acc in _KNOWN_ACCOUNTS
            if query in acc["alias"].lower()
            or query in acc["role"].lower()
            or query in acc["username"].lower()
            or query in acc.get("locality", "").lower()
            or query in acc.get("category", "").lower()
        ]

    return {
        "environment": env_upper,
        "baseUrl": base_url,
        "loginUrl": f"{base_url}/ssologin",
        "dashboardUrl": f"{base_url}/web/epapp/dashboard",
        "count": len(matches),
        "accounts": matches,
    }


@mcp.tool()
def get_workflow_selector_guide(workflow: str) -> dict[str, Any]:
    """Returns URLs, PrimeFaces form prefixes, selectors, and UI navigation steps for an ePerolehan workflow.

    Args:
        workflow: One of 'login', 'account_registration', 'quotation_tender_creation', 'notice_board_qualification'.
    """
    key = workflow.strip().lower()
    if key in _WORKFLOW_GUIDES:
        return _WORKFLOW_GUIDES[key]
    return {
        "error": f"Unknown workflow '{workflow}'.",
        "available_workflows": list(_WORKFLOW_GUIDES.keys()),
    }


def _resolve_playwright_module() -> str:
    env_pw = os.getenv("PLAYWRIGHT_MODULE_PATH", "").strip()
    if env_pw:
        return env_pw.replace("\\", "/")
    local_pw = Path(__file__).resolve().parent.parent / "node_modules" / "playwright"
    if local_pw.exists():
        return str(local_pw.resolve()).replace("\\", "/")
    legacy_pw = Path(r"C:\Users\User\Desktop\AlAin\CDC-Auto\node_modules\playwright")
    if legacy_pw.exists():
        return str(legacy_pw.resolve()).replace("\\", "/")
    return "playwright"


_PLAYWRIGHT_MODULE = _resolve_playwright_module()
_SCREENSHOT_DIR = Path(__file__).resolve().parent.parent / "screenshots"
_ASSETS_PDF = Path(__file__).resolve().parent.parent / "assets" / "dummy.pdf"
_ASSETS_IMG = Path(__file__).resolve().parent.parent / "assets" / "testingImg.png"
_ASSETS_BANK_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "maybank_template.pdf"


def _base_url(environment: str) -> str:
    return (
        "http://ngepuat.eperolehan.com.my"
        if environment.strip().upper() == "UAT"
        else "http://ngepsit.eperolehan.com.my"
    )


_JS_TIMEOUT_RETRY_HELPERS = """
async function safeGoto(page, url, maxRetries = 2, timeoutMs = 60000) {
  for (let attempt = 1; attempt <= maxRetries; attempt++) {
    try {
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: timeoutMs });
      return;
    } catch (err) {
      if (attempt === maxRetries) throw err;
      await page.waitForTimeout(2000);
    }
  }
}

async function dismissModalsAndOverlays(page, blockTimeoutMs = 25000) {
  await page.getByRole('button', { name: /^OK$/i }).first().click({ timeout: 1500 }).catch(() => {});
  await page.locator('.ui-dialog:visible a.ui-dialog-titlebar-close').first().click({ timeout: 1500 }).catch(() => {});
  await page.waitForSelector('.ui-blockui:visible, .ui-blockui-content:visible, .ui-widget-overlay:visible', { state: 'hidden', timeout: blockTimeoutMs }).catch(() => {});
}

async function executeStepWithRefresh(page, stepName, stepFn, maxRefreshes = 2) {
  for (let attempt = 0; attempt <= maxRefreshes; attempt++) {
    try {
      return await stepFn();
    } catch (err) {
      if (attempt === maxRefreshes) {
        throw new Error(`[${stepName}] failed after ${maxRefreshes} refreshes: ${err.message}`);
      }
      try {
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 45000 });
      } catch (reloadErr) {
        await page.waitForTimeout(2000);
      }
      await dismissModalsAndOverlays(page);
      await page.waitForTimeout(2000);
    }
  }
}
"""


async def _run_playwright_js(js_body: str, env_vars: dict[str, str], timeout_s: int = 300) -> dict[str, Any]:
    """Runs a self-contained Node Playwright script and parses its JSON output."""
    import tempfile

    _SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    node_cmd = shutil.which("node") or "node"
    env = os.environ.copy()
    env.update(env_vars)

    tmp_file = tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False)
    tmp_path = tmp_file.name
    try:
        tmp_file.write(js_body)
        tmp_file.close()
        proc = await asyncio.create_subprocess_exec(
            node_cmd,
            tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return {"status": "error", "error": f"Playwright workflow timed out after {timeout_s}s"}
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    out_text = stdout.decode("utf-8", errors="replace").strip()
    err_text = stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        return {
            "status": "error",
            "returncode": proc.returncode,
            "stdout": out_text,
            "stderr": err_text,
        }
    for line in reversed(out_text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                pass
    return {"status": "ok", "raw_output": out_text, "stderr": err_text}


@mcp.tool()
async def verify_account_profile_live(
    username: str,
    password: str = "P@ssw0rd1234",
    environment: str = "UAT",
    headless: bool = False,
) -> dict[str, Any]:
    """Logs into ePerolehan in 1 step, opens /web/epapp/user-profiles, captures a screenshot, and extracts profile/role details.

    Args:
        username: Account IC or user ID (e.g. '900512125543' or '100000000021').
        password: Login password (default 'P@ssw0rd1234').
        environment: 'UAT' or 'SIT'.
        headless: Run headless if True; visible browser window if False.
    """
    base_url = _base_url(environment)
    safe_user = "".join(c for c in username if c.isalnum() or c in ("-", "_")) or "user"
    shot_path = str((_SCREENSHOT_DIR / f"profile_{safe_user}.png").resolve()).replace("\\", "/")

    js = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  try {{
    await executeStepWithRefresh(page, 'verify_profile', async () => {{
      await safeGoto(page, '{base_url}/web/epapp/dashboard', 2, 60000);
      await dismissModalsAndOverlays(page);
      if (await page.locator('#username').isVisible().catch(() => false)) {{
        await page.locator('#username').fill(process.env.EP_USER);
        await page.locator('#password').fill(process.env.EP_PASS);
        await page.getByRole('button', {{ name: /Login|Log Masuk/i }}).click();
        await page.waitForURL(/(home|epapp)/, {{ timeout: 45000 }});
      }}
      await safeGoto(page, '{base_url}/web/epapp/user-profiles', 2, 60000);
      await page.waitForLoadState('domcontentloaded').catch(() => {{}});
      await dismissModalsAndOverlays(page);
      await page.waitForTimeout(2000);
    }}, 2);

    await page.screenshot({{ path: '{shot_path}', fullPage: true }});
    const body = await page.locator('body').innerText();
    const lines = body.split('\\n').map(l => l.trim()).filter(Boolean);
    const start = lines.findIndex(l => /User Name|Nama Pengguna|Profile|Profil|Role|Peranan/i.test(l));
    const snippet = start >= 0 ? lines.slice(Math.max(0, start - 2), start + 60) : lines.slice(0, 60);
    console.log(JSON.stringify({{
      status: 'ok',
      environment: '{environment.upper()}',
      username: process.env.EP_USER,
      url: page.url(),
      screenshot: '{shot_path}',
      profileLines: snippet
    }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    return await _run_playwright_js(js, {"EP_USER": username, "EP_PASS": password}, timeout_s=180)


@mcp.tool()
async def open_create_quotation_tender_live(
    officer_username: str = "100000000021",
    password: str = "P@ssw0rd1234",
    environment: str = "UAT",
    headless: bool = False,
) -> dict[str, Any]:
    """Logs in as Desk Officer in 1 step, opens Quotation/Tender Maintenance -> Create Quotation/Tender, and returns visible labels and side menu items.

    Args:
        officer_username: Officer login ID (default '100000000021' for DO_MOF1).
        password: Login password (default 'P@ssw0rd1234').
        environment: 'UAT' or 'SIT'.
        headless: Run headless if True; visible browser window if False.
    """
    base_url = _base_url(environment)
    safe_user = "".join(c for c in officer_username if c.isalnum() or c in ("-", "_")) or "officer"
    shot_path = str((_SCREENSHOT_DIR / f"create_qt_{safe_user}.png").resolve()).replace("\\", "/")

    js = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  try {{
    await executeStepWithRefresh(page, 'open_create_qt', async () => {{
      await safeGoto(page, '{base_url}/web/epapp/dashboard', 2, 60000);
      await dismissModalsAndOverlays(page);
      if (await page.locator('#username').isVisible().catch(() => false)) {{
        await page.locator('#username').fill(process.env.EP_USER);
        await page.locator('#password').fill(process.env.EP_PASS);
        await page.getByRole('button', {{ name: /Login|Log Masuk/i }}).click();
        await page.waitForURL(/(home|epapp)/, {{ timeout: 45000 }});
      }}
      await safeGoto(page, '{base_url}/web/epapp/quotation-tender-maintenance', 2, 60000);
      await dismissModalsAndOverlays(page);
      await page.waitForTimeout(2000);
      const createLink = page.getByRole('link', {{ name: /Create Quotation.*Tender|Wujudkan Sebut Harga/i }}).first();
      if (await createLink.isVisible().catch(() => false)) {{
        await createLink.click();
        await dismissModalsAndOverlays(page);
        await page.waitForTimeout(2500);
      }}
    }}, 2);

    await page.screenshot({{ path: '{shot_path}', fullPage: true }});
    const labels = (await page.locator('label').allInnerTexts()).map(l => l.trim()).filter(Boolean).slice(0, 60);
    const sideLinks = (await page.locator('a').allInnerTexts()).map(l => l.trim()).filter(Boolean).slice(0, 50);
    console.log(JSON.stringify({{
      status: 'ok',
      environment: '{environment.upper()}',
      officer: process.env.EP_USER,
      url: page.url(),
      screenshot: '{shot_path}',
      formLabels: labels,
      visibleLinksSample: sideLinks
    }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    return await _run_playwright_js(js, {"EP_USER": officer_username, "EP_PASS": password}, timeout_s=180)


@mcp.tool()
async def verify_quotation_qualification_live(
    supplier_username: str,
    quotation_title: str,
    password: str = "P@ssw0rd1234",
    environment: str = "UAT",
    headless: bool = False,
) -> dict[str, Any]:
    """Logs in as a supplier in 1 step, searches Notice Board for quotation_title, and checks supplier qualification criteria.

    Args:
        supplier_username: Supplier IC / username (e.g. '900512125543' or '920310135824').
        quotation_title: Partial or exact Quotation/Tender title on Notice Board.
        password: Login password (default 'P@ssw0rd1234').
        environment: 'UAT' or 'SIT'.
        headless: Run headless if True; visible browser window if False.
    """
    base_url = _base_url(environment)
    safe_user = "".join(c for c in supplier_username if c.isalnum() or c in ("-", "_")) or "supplier"
    shot_path = str((_SCREENSHOT_DIR / f"qual_{safe_user}.png").resolve()).replace("\\", "/")

    js = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  try {{
    await executeStepWithRefresh(page, 'notice_board_search', async () => {{
      await safeGoto(page, '{base_url}/web/epapp/dashboard', 2, 60000);
      await dismissModalsAndOverlays(page);
      if (await page.locator('#username').isVisible().catch(() => false)) {{
        await page.locator('#username').fill(process.env.EP_USER);
        await page.locator('#password').fill(process.env.EP_PASS);
        await page.getByRole('button', {{ name: /Login|Log Masuk/i }}).click();
        await page.waitForURL('**/web/epapp/dashboard**', {{ timeout: 45000 }});
      }}
      await safeGoto(page, '{base_url}/web/epapp/notice-board', 2, 60000);
      await dismissModalsAndOverlays(page);
      await page.waitForTimeout(2000);
      await page.getByRole('button', {{ name: /Cari|Search/i }}).first().click();
      await page.waitForTimeout(4000);
      await dismissModalsAndOverlays(page);
    }}, 2);

    const row = page.locator('[id*="nbsearchresults_data"] tr[data-ri]').filter({{ hasText: process.env.EP_QT_TITLE }}).first();
    if (!(await row.isVisible().catch(() => false))) {{
      await page.screenshot({{ path: '{shot_path}', fullPage: true }});
      console.log(JSON.stringify({{
        status: 'not_found',
        supplier: process.env.EP_USER,
        quotationTitle: process.env.EP_QT_TITLE,
        screenshot: '{shot_path}'
      }}));
      return;
    }}
    await row.locator('a[id*="chkQualIcon"]').first().click();
    await page.waitForTimeout(2500);
    const dialogText = await page.locator('.ui-dialog:visible').innerText().catch(() => '');
    const checkBtn = page.locator('[id*="nbCheckSupplierQualification"]').first();
    if (await checkBtn.isVisible().catch(() => false)) {{
      await checkBtn.click();
      await page.waitForTimeout(4000);
      await dismissModalsAndOverlays(page);
    }}
    await page.screenshot({{ path: '{shot_path}', fullPage: true }});
    const bodyText = await page.locator('body').innerText();
    const matchedLines = bodyText.split('\\n').map(l => l.trim()).filter(l =>
      /Qualified|Disqualified|Kriteria|Bumiputera|MOF|Sabah|Sarawak|Locality/i.test(l)
    ).slice(0, 40);
    console.log(JSON.stringify({{
      status: 'ok',
      supplier: process.env.EP_USER,
      quotationTitle: process.env.EP_QT_TITLE,
      screenshot: '{shot_path}',
      dialogCriteria: dialogText,
      qualificationSummary: matchedLines
    }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    return await _run_playwright_js(
        js,
        {"EP_USER": supplier_username, "EP_PASS": password, "EP_QT_TITLE": quotation_title},
        timeout_s=260,
    )


def _get_gmail_credentials() -> tuple[str, str]:
    """Reads Gmail address and App Password from environment / .env."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k in ("GMAIL_USER", "GMAIL_APP_PASSWORD") and k not in os.environ:
                os.environ[k] = v
    gmail_user = os.environ.get("GMAIL_USER", "").strip()
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        raise RuntimeError(
            "GMAIL_USER and GMAIL_APP_PASSWORD must be configured in .env to read activation emails via IMAP."
        )
    return gmail_user, gmail_pass


def _decode_mime_header(raw_value: str | None) -> str:
    if not raw_value:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw_value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="ignore"))
        else:
            parts.append(str(chunk))
    return " ".join("".join(parts).split())


def _extract_email_parts(raw_bytes: bytes) -> tuple[str, str, str, str]:
    msg = email_pkg.message_from_bytes(raw_bytes)
    subject = _decode_mime_header(msg.get("Subject"))
    to_addr = _decode_mime_header(msg.get("To"))
    plain_chunks: list[str] = []
    html_chunks: list[str] = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        decoded = payload.decode(charset, errors="ignore")
        if ctype == "text/plain":
            plain_chunks.append(decoded)
        else:
            html_chunks.append(decoded)
    return subject, to_addr, "\n".join(plain_chunks), "\n".join(html_chunks)


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def _poll_gmail_imap_sync(
    subject_keyword: str,
    extractor: Callable[[str, str, str], dict[str, Any] | None],
    max_wait_s: int = 180,
    poll_interval_s: int = 6,
) -> dict[str, Any]:
    """Polls Gmail INBOX via IMAP newest-to-oldest until extractor matches."""
    gmail_user, gmail_pass = _get_gmail_credentials()
    deadline = time.time() + max_wait_s
    last_error = ""

    while time.time() < deadline:
        client = None
        try:
            client = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            client.login(gmail_user, gmail_pass)
            client.select("INBOX")

            msg_ids: list[bytes] = []
            try:
                safe_kw = subject_keyword.replace('"', "")
                typ, data = client.search(None, f'(SUBJECT "{safe_kw}")')
                if typ == "OK" and data and data[0]:
                    msg_ids = data[0].split()
            except Exception:
                msg_ids = []

            if not msg_ids:
                typ, data = client.search(None, "ALL")
                if typ == "OK" and data and data[0]:
                    msg_ids = data[0].split()[-40:]

            for msg_id in reversed(msg_ids[-40:]):
                typ, msg_data = client.fetch(msg_id, "(RFC822)")
                if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                subject, _to_addr, plain_text, html_text = _extract_email_parts(msg_data[0][1])
                result = extractor(subject, plain_text, html_text)
                if result is not None:
                    result["matchedSubject"] = subject
                    result["mailbox"] = gmail_user
                    return result
        except Exception as exc:
            last_error = str(exc)
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass

        time.sleep(poll_interval_s)

    raise TimeoutError(
        f"Timed out after {max_wait_s}s waiting in {gmail_user} for '{subject_keyword}'. Last error: {last_error}"
    )


def _poll_activation_email_imap(
    company_name: str,
    max_wait_s: int = 300,
    poll_interval_s: int = 6,
) -> dict[str, Any]:
    needle = company_name.strip().lower()

    def _extract(subject: str, plain_text: str, html_text: str) -> dict[str, Any] | None:
        combined_raw = f"{subject}\n{html_text}\n{plain_text}"
        if needle not in combined_raw.lower():
            return None
        href_match = re.search(
            r"""href=["']?(https?://[^\s"'<>]*supplier-user-activation\?[^\s"'<>]*)["']?""",
            combined_raw,
            re.I,
        )
        bare_match = re.search(
            r"""(https?://[^\s"'<>]*supplier-user-activation\?[^\s"'<>]*)""",
            combined_raw,
            re.I,
        )
        raw_link = (href_match or bare_match).group(1) if (href_match or bare_match) else ""
        if not raw_link:
            return None
        activation_link = html.unescape(raw_link).rstrip('">).')

        searchable_text = f"{plain_text}\n{_strip_html(html_text)}"
        key_match = re.search(
            r"(?:Activation\s*Key?|Kod\s*Pengaktifan)\s*:\s*([A-Za-z0-9]+)",
            searchable_text,
            re.I,
        )
        if not key_match:
            return None
        return {
            "activationLink": activation_link,
            "activationKey": key_match.group(1).strip(),
        }

    return _poll_gmail_imap_sync(
        company_name,
        _extract,
        max_wait_s=max_wait_s,
        poll_interval_s=poll_interval_s,
    )


def _poll_first_login_password_imap(
    login_id: str,
    max_wait_s: int = 180,
    poll_interval_s: int = 6,
) -> dict[str, Any]:
    needle = login_id.strip().lower()

    def _extract(subject: str, plain_text: str, html_text: str) -> dict[str, Any] | None:
        searchable_text = f"{subject}\n{plain_text}\n{_strip_html(html_text)}"
        if needle not in searchable_text.lower():
            return None
        pw_match = re.search(
            r"(?:Temporary\s+Password|Kata\s+Laluan\s+Sementara)\s*:\s*([A-Za-z0-9@#$%^&*!_\-+.]{4,})",
            searchable_text,
            re.I,
        )
        if not pw_match:
            return None
        return {"temporaryPassword": pw_match.group(1).strip()}

    return _poll_gmail_imap_sync(
        login_id,
        _extract,
        max_wait_s=max_wait_s,
        poll_interval_s=poll_interval_s,
    )


def _poll_softcert_enrolment_email_imap(
    login_id: str,
    company_name: str = "",
    max_wait_s: int = 180,
    poll_interval_s: int = 6,
) -> dict[str, Any]:
    """Polls Gmail INBOX for PosDigicert or MSCTrustGate softcert enrolment email and returns the URL."""
    id_needle = login_id.strip().lower()
    co_needle = company_name.strip().lower()

    def _extract(subject: str, plain_text: str, html_text: str) -> dict[str, Any] | None:
        combined = f"{subject}\n{plain_text}\n{html_text}"
        low = combined.lower()
        if not ((id_needle and id_needle in low) or (co_needle and co_needle in low)):
            return None
        if "sijil digital" not in low and "softcert" not in low and "digital certificate" not in low:
            return None
        link_match = re.search(
            r"""href=["']?(https?://[^\s"'<>]*(?:CertNew\.aspx\?[^\s"'<>]*|certificate/enrolment/[^\s"'<>]+))["']?""",
            combined,
            re.I,
        ) or re.search(
            r"""(https?://[^\s"'<>]*(?:CertNew\.aspx\?[^\s"'<>]*|certificate/enrolment/[^\s"'<>]+))""",
            combined,
            re.I,
        )
        if not link_match:
            return None
        return {"enrolmentLink": html.unescape(link_match.group(1)).rstrip('">).')}

    return _poll_gmail_imap_sync(
        "Sijil Digital",
        _extract,
        max_wait_s=max_wait_s,
        poll_interval_s=poll_interval_s,
    )


def _ensure_dummy_pdf() -> str:
    """Ensures dummy.pdf exists in assets/ for mandatory supporting document uploads."""
    if not _ASSETS_PDF.exists():
        _ASSETS_PDF.parent.mkdir(parents=True, exist_ok=True)
        minimal_pdf = (
            b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
            b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] >>endobj\n"
            b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
            b"0000000058 00000 n \n0000000115 00000 n \n"
            b"trailer<< /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF\n"
        )
        _ASSETS_PDF.write_bytes(minimal_pdf)
    return str(_ASSETS_PDF.resolve()).replace("\\", "/")


def _ensure_dummy_img() -> str:
    """Ensures testingImg.png exists in assets/ for catalogue item image uploads."""
    if not _ASSETS_IMG.exists():
        _ASSETS_IMG.parent.mkdir(parents=True, exist_ok=True)
        src_img = Path(r"C:\Users\User\Desktop\AlAin\CDC-Auto\assets\testingImg.png")
        if src_img.exists():
            shutil.copyfile(src_img, _ASSETS_IMG)
        else:
            import base64

            _ASSETS_IMG.write_bytes(
                base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                )
            )
    return str(_ASSETS_IMG.resolve()).replace("\\", "/")


def _generate_custom_bank_statement_pdf(
    company_name: str,
    reg_no: str = "",
    account_no: str = "1234567890",
    address: str = "NO. 12, TAMAN AUTOMASI",
    postcode_city: str = "88000 BEAUFORT",
    state: str = "SABAH",
) -> str:
    """Generates a custom Maybank Islamic statement PDF from assets/maybank_template.pdf using PyMuPDF."""
    template_path = _ASSETS_BANK_TEMPLATE
    if not template_path.exists():
        fallback_dl = Path(r"C:\Users\User\Downloads\Maybank_Statement_BAYU_SAMUDERA_ENTERPRISE.pdf")
        if fallback_dl.exists():
            template_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(fallback_dl, template_path)
    if not template_path.exists():
        return _ensure_dummy_pdf()

    safe_co = "".join(c if c.isalnum() else "_" for c in (company_name or "company")).strip("_") or "company"
    out_path = _ASSETS_PDF.parent / f"Maybank_Statement_{safe_co}.pdf"

    try:
        import fitz  # PyMuPDF

        doc = fitz.open(str(template_path))
        co_text = (company_name or "SYARIKAT UJIAN").upper()
        reg_text = (reg_no or "56547574-L").upper()
        acct_text = account_no or "1234567890"
        stmt_date = datetime.now().strftime("%d/%m/%y")

        for page in doc:
            page.add_redact_annot(fitz.Rect(83, 75, 355, 160), fill=(1, 1, 1))
            page.add_redact_annot(fitz.Rect(415, 113, 515, 168), fill=(1, 1, 1))
            page.apply_redactions()

            page.insert_text((85.3, 85), "IBS KOTA KINABALU, SBH", fontname="helv", fontsize=7.5, color=(0, 0, 0))
            page.insert_text((85.3, 101), co_text, fontname="helv", fontsize=8.5, color=(0, 0, 0))
            page.insert_text((85.3, 113), reg_text, fontname="helv", fontsize=8, color=(0, 0, 0))
            page.insert_text((85.3, 125), address.upper(), fontname="helv", fontsize=8, color=(0, 0, 0))
            page.insert_text((85.3, 137), postcode_city.upper(), fontname="helv", fontsize=8, color=(0, 0, 0))
            page.insert_text((85.3, 149), state.upper(), fontname="helv", fontsize=8, color=(0, 0, 0))

            page.insert_text((448.7, 124), stmt_date, fontname="helv", fontsize=8.5, color=(0, 0, 0))
            page.insert_text((422.0, 158), acct_text, fontname="helv", fontsize=9, color=(0, 0, 0))

        doc.save(str(out_path))
        doc.close()
        return str(out_path.resolve()).replace("\\", "/")
    except Exception:
        return str(template_path.resolve()).replace("\\", "/")


_AP_PORTAL_LOCK: asyncio.Lock | None = None


async def _approve_softcert_ap_and_enrol_live(
    login_id: str,
    password: str,
    company_name: str,
    base_url: str,
    shot_final: str,
    softcert_pin: str = "123456Qw",
    challenge_answer: str = "Inde Navarette",
    ap_user: str = "cdcap4",
    ap_password: str = "Abcd@1234",
    headless: bool = True,
) -> dict[str, Any]:
    """Approves pending SoftCert in SIT (MSC Trustgate ePRA) or UAT (PosDigicert kmc-dev AP),
    completes email PIN/challenge enrolment for either CA, and re-captures dashboard.
    """
    is_sit = "ngepsit" in (base_url or "").lower()

    if is_sit:
        # SIT: MSC Trustgate ePRA (https://digitalid.msctrustgate.com/ePRA/login)
        js_ap = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const cfg = JSON.parse(process.env.EP_AP_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const ctx = await browser.newContext({{ ignoreHTTPSErrors: true, viewport: {{ width: 1400, height: 900 }} }});
  const page = await ctx.newPage();
  page.on('dialog', async d => {{ await d.accept().catch(() => {{}}); }});
  try {{
    let approvedNow = false;
    await executeStepWithRefresh(page, 'sit_epra_approve', async () => {{
      await safeGoto(page, 'https://digitalid.msctrustgate.com/ePRA/login', 2, 60000);
      if (await page.locator('input[name="username"]').isVisible({{ timeout: 10000 }}).catch(() => false)) {{
        await page.locator('input[name="username"]').fill(cfg.sitUser);
        await page.locator('input[name="password"]').fill(cfg.sitPass);
        await page.locator('button[type="submit"], input[type="submit"]').first().click();
        await page.waitForTimeout(3000);
      }}
      // Filter by User ID (IC / Login ID)
      const uidInp = page.locator('#userid');
      if (await uidInp.isVisible({{ timeout: 15000 }}).catch(() => false)) {{
        await uidInp.fill(cfg.loginId);
        await page.locator('#btn_filter').click();
        await page.waitForTimeout(2500);
      }}
      const row = page.locator('tr').filter({{ hasText: cfg.loginId }}).first();
      if (await row.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        await row.locator('a, button').filter({{ hasText: /Select/i }}).first().click();
        await page.waitForTimeout(2500);
        const approveBtn = page.locator('a.btn_update, button').filter({{ hasText: /^Approve$/i }}).first();
        if (await approveBtn.isVisible({{ timeout: 8000 }}).catch(() => false)) {{
          await approveBtn.click();
          await page.waitForTimeout(3500);
          approvedNow = true;
        }}
      }}
    }}, 2);

    console.log(JSON.stringify({{ status: 'ok', ca: 'MSCTrustGate_SIT', apApproved: approvedNow, url: page.url() }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', ca: 'MSCTrustGate_SIT', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
        ap_res = await _run_playwright_js(
            js_ap,
            {"EP_AP_CFG": json.dumps({"sitUser": "admin", "sitPass": "admin", "loginId": login_id, "companyName": company_name})},
            timeout_s=260,
        )
    else:
        # UAT: PosDigicert KMC-Dev AP (https://kmc-dev.digicert.com.my/AP/)
        js_ap = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const cfg = JSON.parse(process.env.EP_AP_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const ctx = await browser.newContext({{ ignoreHTTPSErrors: true, viewport: {{ width: 1400, height: 900 }} }});
  const page = await ctx.newPage();
  page.on('dialog', async d => {{ await d.accept().catch(() => {{}}); }});
  try {{
    let apFoundRow = false;
    await executeStepWithRefresh(page, 'ap_verify', async () => {{
      await safeGoto(page, 'https://kmc-dev.digicert.com.my/AP/', 2, 60000);
      await page.locator('#InternalUserID').fill(cfg.apUser);
      await page.locator('#InternalPin').fill(cfg.apPass);
      await page.locator('#submit').click();
      await page.waitForSelector('table.jtable', {{ timeout: 30000 }}).catch(() => {{}});
      await page.waitForTimeout(2000);

      let row = page.locator('table.jtable tbody tr').filter({{ hasText: cfg.loginId }}).first();
      let foundRow = await row.isVisible({{ timeout: 4000 }}).catch(() => false);
      for (let attempt = 0; attempt < 5 && !foundRow; attempt++) {{
        // Filter by ID No / keyword in case it is on page 2+ or took a few seconds to sync
        const searchBy = page.locator('#searchBy');
        const searchVal = page.locator('#searchValue');
        const btnFind = page.locator('#btnToFind');
        if (await searchVal.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await searchBy.selectOption({{ label: 'ID No' }}).catch(() => searchBy.selectOption('all').catch(() => {{}}));
          await searchVal.fill(cfg.loginId);
          await btnFind.click();
          await page.waitForTimeout(3500);
        }} else {{
          await page.reload({{ waitUntil: 'domcontentloaded' }}).catch(() => {{}});
          await page.waitForSelector('table.jtable', {{ timeout: 20000 }}).catch(() => {{}});
          await page.waitForTimeout(2500);
        }}
        row = page.locator('table.jtable tbody tr').filter({{ hasText: cfg.loginId }}).first();
        foundRow = await row.isVisible({{ timeout: 4000 }}).catch(() => false);
      }}

      if (foundRow) {{
        await row.locator('img[onclick*="getView"], img').last().click();
        await page.waitForSelector('button[data-target="#myModalVerify"], #button_LockApp', {{ timeout: 30000 }});
        await page.waitForTimeout(1000);
        const lockBtn = page.locator('#button_LockApp');
        const verifyBtn = page.locator('button[data-target="#myModalVerify"]');
        if ((await verifyBtn.isDisabled().catch(() => false)) && (await lockBtn.isVisible().catch(() => false))) {{
          await lockBtn.click();
          await page.waitForTimeout(2000);
          const okBtn = page.locator('.confirm, button:has-text("OK"), button:has-text("Yes")').filter({{ visible: true }}).first();
          if (await okBtn.isVisible({{ timeout: 2500 }}).catch(() => false)) {{
            await okBtn.click();
            await page.waitForTimeout(1000);
          }}
        }}
        await verifyBtn.click();
        await page.locator('#myModalVerify').waitFor({{ state: 'visible', timeout: 20000 }});
        const chks = page.locator('#myModalVerify #checkboxes input[type="checkbox"]');
        const cnt = await chks.count();
        for (let i = 0; i < cnt; i++) {{
          await chks.nth(i).check({{ force: true }});
        }}
        await page.locator('#myModalVerify #SignUserid').fill(cfg.apUser);
        await page.locator('#myModalVerify #password').fill(cfg.apPass);
        await page.locator('#buttonSigning').click();
        await page.waitForTimeout(4000);
        const okAfter = page.locator('.confirm, .swal2-confirm, button:has-text("OK"), button:has-text("Yes")').filter({{ visible: true }}).first();
        if (await okAfter.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await okAfter.click();
          await page.waitForTimeout(2000);
        }}
      }}
      apFoundRow = foundRow;
    }}, 2);

    console.log(JSON.stringify({{ status: 'ok', ca: 'PosDigicert_UAT', apApproved: apFoundRow, url: page.url() }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', ca: 'PosDigicert_UAT', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
        global _AP_PORTAL_LOCK
        if _AP_PORTAL_LOCK is None:
            _AP_PORTAL_LOCK = asyncio.Lock()
        async with _AP_PORTAL_LOCK:
            ap_res = await _run_playwright_js(
                js_ap,
                {"EP_AP_CFG": json.dumps({"apUser": ap_user, "apPass": ap_password, "loginId": login_id, "companyName": company_name})},
                timeout_s=260,
            )

    enrol_mail = await asyncio.to_thread(_poll_softcert_enrolment_email_imap, login_id, company_name, 300, 6)
    enrol_url = enrol_mail["enrolmentLink"]

    js_enrol = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const cfg = JSON.parse(process.env.EP_ENROL_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const ctx = await browser.newContext({{ ignoreHTTPSErrors: true, viewport: {{ width: 1400, height: 900 }} }});
  const page = await ctx.newPage();
  page.on('dialog', async d => {{ await d.accept().catch(() => {{}}); }});
  try {{
    await executeStepWithRefresh(page, 'ca_enrol', async () => {{
      await safeGoto(page, cfg.enrolUrl, 2, 60000);
      await page.waitForTimeout(2000);

      // Helper: pick matching non-duplicate challenge question option and fill custom answer
      async function fillChallengePairs(selectPrefix, ansPrefix, tabAfter) {{
        const plan = [
          {{ rx: /nickname/i, ans: 'nickname' }},
          {{ rx: /pet/i, ans: 'pets' }},
          {{ rx: /watch/i, ans: 'watch' }},
          {{ rx: /car|school|food|drink|city/i, ans: 'test' }},
          {{ rx: /actor|actress|celeb/i, ans: 'Inde_Navarette' }},
        ];
        const usedValues = new Set();
        for (let i = 0; i < plan.length; i++) {{
          const idx = i + 1;
          const sel = page.locator(`#${{selectPrefix}}${{idx}}`);
          const opts = await sel.evaluate((el) => Array.from(el.options).map((o, k) => ({{
            index: k,
            value: o.value,
            text: (o.textContent || '').trim(),
          }})));
          const valid = opts.filter(o => o.index > 0 && o.value && !/please select|pilih/i.test(o.text) && !usedValues.has(o.value));
          let chosen = valid.find(o => plan[i].rx.test(o.text));
          if (!chosen) chosen = valid[0];
          if (chosen) {{
            usedValues.add(chosen.value);
            await sel.selectOption({{ value: chosen.value }});
            await page.waitForTimeout(250);
          }}
          const ansInp = page.locator(`#${{ansPrefix}}${{idx}}`);
          await ansInp.fill(plan[i].ans);
          if (tabAfter) await ansInp.press('Tab').catch(() => {{}});
        }}
      }}

      // Branch 1: PosDigicert (UAT) -> #CR1..#CR5, #Ans1..#Ans5, #pin, #pin2, #Button1
      if (await page.locator('#CR1').isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        await fillChallengePairs('CR', 'Ans', true);
        await page.locator('#pin').fill(cfg.softcertPin);
        await page.locator('#pin').press('Tab').catch(() => {{}});
        await page.locator('#pin2').fill(cfg.softcertPin);
        await page.locator('#pin2').press('Tab').catch(() => {{}});
        await page.waitForTimeout(700);
        await page.locator('#Button1').click();
        await page.waitForTimeout(5000);
        await page.waitForLoadState('networkidle', {{ timeout: 5000 }}).catch(() => {{}});
      }}
      // Branch 2: MSC Trustgate (SIT) -> #quest1..#quest5, #questAns1..#questAns5, #pass1, #pass2
      // Note: HTML5 pattern requires >=1 lowercase letter, >=1 digit, and 8 chars (e.g. 123456Qw)!
      else if (await page.locator('#quest1').isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        const sitPin = (/[a-z]/.test(cfg.softcertPin) && /\\d/.test(cfg.softcertPin) && cfg.softcertPin.length === 8)
          ? cfg.softcertPin
          : '123456Qw';
        await fillChallengePairs('quest', 'questAns', false);
        await page.locator('#pass1').fill(sitPin);
        await page.locator('#pass2').fill(sitPin);
        await page.waitForTimeout(700);
        // MSC Trustgate's inline onclick calls document.getElementById("submit").submit() which can throw;
        // click Submit and if still on enrolment URL, submit the <form> directly!
        await page.locator('input[type="submit"][name="submit"], button[type="submit"], input[type="submit"]').first().click();
        await page.waitForTimeout(3000);
        if (page.url().includes('/certificate/enrolment/')) {{
          await page.evaluate(() => {{
            const f = document.querySelector('form');
            if (f) f.submit();
          }});
          await page.waitForTimeout(5000);
        }}
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}
    }}, 2);

    const enrolText = (await page.locator('body').innerText().catch(() => '')).trim();

    await safeGoto(page, cfg.baseUrl + '/web/epapp/dashboard', 2, 60000);
    await dismissModalsAndOverlays(page);
    await page.locator('#username, .user-avatar-link.dropdown-toggle').first().waitFor({{ state: 'visible', timeout: 45000 }}).catch(() => {{}});
    if (await page.locator('#username').isVisible().catch(() => false)) {{
      await page.locator('#username').fill(cfg.loginId);
      await page.locator('#password').fill(cfg.password);
      await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
      await page.waitForURL(u => u.toString().includes('/web/epapp/'), {{ timeout: 45000 }}).catch(() => {{}});
      await page.waitForTimeout(2500);
    }}
    await safeGoto(page, cfg.baseUrl + '/web/epapp/dashboard#!', 2, 60000);
    await dismissModalsAndOverlays(page);
    await page.waitForTimeout(2500);
    const enrolConfirmed = /has been successful(?:ly)? set|successfully|berjaya/i.test(enrolText);
    const stuckOnCertForm = /Set Certificate PIN|Please enter and remember the answer/i.test(enrolText);

    // Poll dashboard up to 6x (every 15s, max 90s) when CA confirmed PIN set so async UAT/SIT sync finishes before returning!
    let dashText = (await page.locator('body').innerText().catch(() => '')).slice(0, 600);
    let stillPendingSoftcert = /Pending for softcert issuance|Menunggu pengeluaran sijil/i.test(dashText);
    if (enrolConfirmed && stillPendingSoftcert) {{
      for (let syncTry = 1; syncTry <= 6; syncTry++) {{
        await page.waitForTimeout(15000);
        await safeGoto(page, cfg.baseUrl + '/web/epapp/dashboard#!', 2, 45000);
        await dismissModalsAndOverlays(page);
        await page.waitForTimeout(1500);
        dashText = (await page.locator('body').innerText().catch(() => '')).slice(0, 600);
        stillPendingSoftcert = /Pending for softcert issuance|Menunggu pengeluaran sijil/i.test(dashText);
        if (!stillPendingSoftcert) break;
      }}
    }}

    await page.screenshot({{ path: cfg.shotFinal, fullPage: true }});
    if (stuckOnCertForm || (!enrolConfirmed && stillPendingSoftcert)) {{
      console.log(JSON.stringify({{
        status: 'error',
        error: stuckOnCertForm
          ? 'CA enrolment form did not submit (validation error on CertNew/Enrolment form).'
          : 'CA enrolment did not complete — dashboard still shows Pending for softcert issuance.',
        enrolUrl: cfg.enrolUrl,
        enrolMessage: enrolText.slice(0, 300),
        dashboardSnippet: dashText,
      }}));
      process.exitCode = 1;
      return;
    }}
    console.log(JSON.stringify({{ status: 'ok', enrolConfirmed, enrolUrl: cfg.enrolUrl, enrolMessage: enrolText.slice(0, 300), dashboardSnippet: dashText }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ status: 'error', error: err.message, url: page.url() }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    enrol_res = await _run_playwright_js(
        js_enrol,
        {
            "EP_ENROL_CFG": json.dumps(
                {
                    "enrolUrl": enrol_url,
                    "softcertPin": softcert_pin,
                    "challengeAnswer": challenge_answer,
                    "loginId": login_id,
                    "password": password,
                    "baseUrl": base_url,
                    "shotFinal": shot_final,
                }
            )
        },
        timeout_s=260,
    )
    overall_ok = (enrol_res.get("status") == "ok")
    return {
        "status": "ok" if overall_ok else "error",
        "environment": "SIT" if is_sit else "UAT",
        "caProvider": "MSC Trustgate ePRA" if is_sit else "PosDigicert KMC-Dev",
        "apVerification": ap_res,
        "enrolment": enrol_res,
    }


@mcp.tool()
async def complete_mof_account_post_login_live(
    login_id: str,
    password: str = "P@ssw0rd1234",
    company_name: str = "",
    reg_no: str = "",
    bank_account_no: str = "1234567890",
    email: str = "testingredmagic@gmail.com",
    approve_with_officers: bool = True,
    complete_virtual_cert: bool = True,
    environment: str = "UAT",
    headless: bool = False,
    softcert_pin: str = "123456Qw",
    challenge_answer: str = "Inde Navarette",
    ap_user: str = "cdcap4",
    ap_password: str = "Abcd@1234",
) -> dict[str, Any]:
    """Completes all post-login MOF Supplier Account onboarding steps (Steps 1-7: Declare Application, Pay Processing Fee, Officer Approval, Pay Registration Fee, View Virtual Certificate, Upload Catalogue, Soft Certificate Application + AP Verify & PIN Enrolment).

    Args:
        login_id: Activated Supplier Admin Login ID (12-digit IC, e.g. '790803139334').
        password: Account password (default 'P@ssw0rd1234').
        company_name: Registered company name (auto-detected from dashboard if empty).
        reg_no: Business registration number printed on custom Bank Statement PDF (e.g. '56547574-L').
        bank_account_no: Bank account number printed on custom Bank Statement PDF (default '1234567890').
        email: Contact email used for added personnel (default 'testingredmagic@gmail.com').
        approve_with_officers: If True, dynamically finds assigned MOF officers via Task Status Search and runs Verify -> Review -> Escalated Approval.
        complete_virtual_cert: If True (requires approve_with_officers=True), pays registration fee and submits the customer satisfaction survey to unlock View Virtual Certificate.
        environment: 'UAT' or 'SIT'.
        headless: Run headless if True; visible browser window if False.
        softcert_pin: Soft Certificate PIN to set during email enrolment (default '1234567A').
        challenge_answer: Answer for all 5 security challenge questions (default 'indenaverette').
        ap_user: Digicert AP portal verifier username (default 'cdcap4').
        ap_password: Digicert AP portal verifier password (default 'Abcd@1234').
    """
    norm_env = "SIT" if "sit" in (environment or "").lower() else "UAT"
    base_url = _base_url(norm_env)
    pdf_path = _ensure_dummy_pdf()
    img_path = _ensure_dummy_img()
    bank_stmt_path = _generate_custom_bank_statement_pdf(
        company_name=company_name,
        reg_no=reg_no,
        account_no=bank_account_no,
    )
    safe_id = "".join(c for c in login_id if c.isalnum()) or "mof"
    shot_declare = str((_SCREENSHOT_DIR / f"mof_declare_ack_{safe_id}.png").resolve()).replace("\\", "/")
    shot_approved = str((_SCREENSHOT_DIR / f"mof_approved_ack_{safe_id}.png").resolve()).replace("\\", "/")
    shot_final = str((_SCREENSHOT_DIR / f"mof_completed_{safe_id}.png").resolve()).replace("\\", "/")

    js_complete = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
const BASE = '{base_url}';
const DASHBOARD_URL = BASE + '/web/epapp/dashboard#!';
const TASK_LIST_URL = BASE + '/web/epapp/task-list#!';
const VIRTUAL_CERT_URL = BASE + '/web/epapp/view-virtual-certification#!';
const PENDING_PROCESS_URL = BASE + '/NGeP-portlet/rest/sm/smpendingprocess';

async function waitAjax(page, pauseMs = 1000) {{
  await page.waitForSelector('.ui-blockui:visible, .ui-blockui-content:visible, .ui-widget-overlay:visible', {{ state: 'hidden', timeout: 25000 }}).catch(() => {{}});
  await page.waitForLoadState('networkidle').catch(() => {{}});
  if (pauseMs > 0) await page.waitForTimeout(pauseMs);
}}

async function dismissModalsAndEnglish(page) {{
  await page.getByRole('button', {{ name: /^OK$/i }}).first().click({{ timeout: 1500 }}).catch(() => {{}});
  await page.locator('.ui-dialog:visible a.ui-dialog-titlebar-close').first().click({{ timeout: 1500 }}).catch(() => {{}});
  await page.waitForSelector('.ui-blockui:visible, .ui-blockui-content:visible, .ui-widget-overlay:visible', {{ state: 'hidden', timeout: 25000 }}).catch(() => {{}});
  const lang = page.locator('[id="_82_languageId"]');
  if (await lang.isVisible().catch(() => false)) {{
    const val = await lang.inputValue().catch(() => '');
    if (val !== 'en_US') {{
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
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}
      if (!page.url().includes('/web/epapp/dashboard') && !page.url().includes('ssologin')) {{
        await safeGoto(page, DASHBOARD_URL, 2, 60000);
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}
      if (!page.url().includes('ssologin') && page.url().includes('/web/epapp/')) {{
        await dismissModalsAndEnglish(page);
        return;
      }}
    }} catch (loginErr) {{
      if (attempt === 3) throw loginErr;
      await page.waitForTimeout(2000);
    }}
  }}
  throw new Error('Login failed for ' + uid + ' (ended at ' + page.url() + ')');
}}

async function ensureDashboard(page, uid, pwd) {{
  for (let attempt = 1; attempt <= 2; attempt++) {{
    try {{
      await safeGoto(page, DASHBOARD_URL, 2, 60000);
      await waitAjax(page, 1800);
      if (page.url().includes('ssologin') || (await page.locator('#username').isVisible().catch(() => false))) {{
        await loginAs(page, uid, pwd);
        await safeGoto(page, DASHBOARD_URL, 2, 60000);
        await waitAjax(page, 1800);
      }}
      await dismissModalsAndEnglish(page);
      return;
    }} catch (dashErr) {{
      if (attempt === 2) throw dashErr;
      await page.reload({{ waitUntil: 'domcontentloaded', timeout: 45000 }}).catch(() => {{}});
      await page.waitForTimeout(2000);
    }}
  }}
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

function normStr(s) {{
  return String(s || '').toLowerCase().replace(/\\s+/g, ' ').trim();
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
  await waitAjax(page, 500);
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
    await waitAjax(page, 800);
  }}
}}

async function selectCatCode(page, suffix, val) {{
  const sel = page.locator(`[id$="${{suffix}}"]:visible`).first();
  for (let a = 1; a <= 4; a++) {{
    await sel.waitFor({{ state: 'visible', timeout: 20000 }});
    const hasOpt = await sel.locator(`option[value="${{val}}"]`).count().catch(() => 0);
    if (!hasOpt) {{
      await waitAjax(page, 1200);
      continue;
    }}
    await sel.selectOption(val);
    await waitAjax(page, 900);
    if ((await sel.inputValue().catch(() => '')) === val) return;
  }}
  throw new Error(`Category code ${{val}} failed in ${{suffix}}`);
}}

async function uploadMandatoryDocs(page, pdfPath, bankStmtPath) {{
  await page.locator('tbody[id$="mandatoryTableId_data"] tr[data-ri]').first().waitFor({{ state: 'visible', timeout: 30000 }}).catch(() => {{}});
  let rows = page.locator('tbody[id$="mandatoryTableId_data"] tr[data-ri]');
  if ((await rows.count()) === 0) {{
    const table = page.locator('table').filter({{ hasText: /Upload Document|Muat Naik/i }}).filter({{ hasText: /Document Name|Nama Dokumen/i }}).first();
    await table.waitFor({{ state: 'visible', timeout: 30000 }});
    rows = table.locator('tbody tr').filter({{ has: page.locator('img[src*="upload"]') }});
  }}
  const rowCount = await rows.count();
  for (let i = 0; i < rowCount; i++) {{
    const row = rows.nth(i);
    const uploadedLinkText = (await row.locator('a[id$=":file"], td:nth-child(4) a, td:nth-child(5) a').allInnerTexts().catch(() => [])).join(' ').trim();
    if (uploadedLinkText.length > 0) continue;

    const rowText = (await row.innerText().catch(() => '')).toUpperCase();
    const isAiIcon = (await row.locator('img[src*="/ai/"]').count().catch(() => 0)) > 0;
    const isBankStmtRow = isAiIcon || /PENYATA AKAUN BANK|SLIP DEPOSIT|BANK STATEMENT|CURRENT ACCOUNT/.test(rowText);
    const fileToUpload = (isBankStmtRow && bankStmtPath) ? bankStmtPath : pdfPath;

    const trigger = row.locator('img[src*="upload"]').first();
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
    await uploadBtn.waitFor({{ state: 'visible', timeout: 15000 }});
    await uploadBtn.click();
    await dialog.locator('tr.template-upload').first().waitFor({{ state: 'hidden', timeout: 30000 }}).catch(() => {{}});
    await waitAjax(page, 2500);

    const confirmBtn = page.locator('.ui-dialog:visible button:has-text("OK"), .ui-dialog:visible button:has-text("Confirm"), .ui-dialog:visible button:has-text("Sahkan"), .ui-dialog:visible button:has-text("Proceed"), .ui-dialog:visible button:has-text("Teruskan")').first();
    if (await confirmBtn.isVisible().catch(() => false)) {{
      await confirmBtn.click();
      await waitAjax(page, 1200);
    }}

    const closeBtn = dialog.locator('.ui-dialog-titlebar-close').first();
    if (await closeBtn.isVisible().catch(() => false)) {{
      await closeBtn.click();
    }}
    await dialog.waitFor({{ state: 'hidden', timeout: 10000 }}).catch(() => {{}});
    await waitAjax(page, 800);
  }}
}}

async function detectCompanyAndAppNo(page) {{
  await page.goto(DASHBOARD_URL, {{ timeout: 35000 }});
  await waitAjax(page, 1200);
  const overview = page.getByRole('menuitem', {{ name: /Overview|Paparan/i }}).first();
  if (await overview.isVisible().catch(() => false)) {{
    await overview.click();
    await waitAjax(page, 1200);
  }}
  const body = await page.locator('body').innerText();
  const appMatch = body.match(/(KN|JN|KB|KU|KA|KR|JA|JB|JU|JR)-\\d{{8}}-\\d{{4}}/);
  const appNo = appMatch ? appMatch[0] : '';
  let detectedName = '';
  const compTd = page.locator('td').filter({{ hasText: /Business.*Company Name|Nama Perniagaan/i }}).first();
  if (await compTd.isVisible().catch(() => false)) {{
    detectedName = (await compTd.locator('xpath=..').locator('td').nth(1).innerText().catch(() => '')).trim();
  }}
  return {{ appNo, detectedName }};
}}

async function getAssignedOfficer(page, applicationNo) {{
  await page.goto(DASHBOARD_URL, {{ timeout: 35000 }});
  await waitAjax(page, 1000);
  const overview = page.getByRole('menuitem', {{ name: /Overview|Paparan/i }}).first();
  if (await overview.isVisible().catch(() => false)) {{
    await overview.click();
    await waitAjax(page, 1000);
  }}
  const docInput = page.locator('[id="_taskStatusSearch_WAR_NGePportlet_:form:j_idt6"]');
  await docInput.waitFor({{ state: 'visible', timeout: 25000 }});
  await docInput.fill(applicationNo);
  await page.getByRole('button', {{ name: /^Search$|^Cari$/i }}).first().click();
  await waitAjax(page, 2000);
  const assignedRow = page.getByRole('row').filter({{ hasText: /\\[\\d{{12}}/ }}).filter({{ hasText: /Assigned|Ditugaskan|Diagihkan/i }}).last();
  await assignedRow.waitFor({{ state: 'visible', timeout: 25000 }});
  const text = await assignedRow.innerText();
  const matches = [...text.matchAll(/\\[(\\d{{12}})/g)].map(m => m[1]);
  if (!matches.length) throw new Error('No 12-digit officer ID found in assigned row: ' + text);
  return matches[0];
}}

(async () => {{
  const cfg = JSON.parse(process.env.EP_MOF_POST_CFG);
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  const completedStages = [];
  let applicationNo = '';
  let resolvedCompany = cfg.companyName || '';
  let approvalAck = '';

  try {{
    await loginAs(page, cfg.loginId, cfg.password);
    const info0 = await detectCompanyAndAppNo(page);
    if (!resolvedCompany && info0.detectedName) resolvedCompany = info0.detectedName;
    if (info0.appNo) applicationNo = info0.appNo;

    // Step 1 & Step 2: Declare Application -> Pay Processing Fee (only if Declare Application link is visible)
    const declareLink = page.getByRole('link', {{ name: /Declare Application|Isytihar Permohonan/i }}).first();
    if (await declareLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
      const annRev = page.locator('[id$="smSupAnnRev"]');
      await declareLink.click();
      await waitAjax(page, 1500);
      // If a draft application already exists, Declare Application redirects to Task List -> click draft link
      const draftTask = page.locator('[id$="taskListMyTaskId_data"] a').filter({{ hasText: /draft application|draf permohonan/i }}).first();
      if (await draftTask.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
        await draftTask.click();
        await waitAjax(page, 1800);
      }}
      if (!(await annRev.isVisible({{ timeout: 6000 }}).catch(() => false))) {{
        const coLink = page.getByRole('link', {{ name: /Company Info|Maklumat Syarikat/i }}).first();
        if (await coLink.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
          await coLink.click();
          await waitAjax(page, 1500);
        }} else if (await declareLink.isVisible().catch(() => false)) {{
          await declareLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      await annRev.waitFor({{ state: 'visible', timeout: 25000 }});

      // 1. Company Info
      await selectPfMenu(page, 'smSupAnnRev', 'RM500,001 -');
      await page.locator('[id$="bumiStf"]').first().fill('3');
      await page.locator('.ui-radiobutton-box').first().click();
      await waitAjax(page, 600);
      await page.getByRole('cell', {{ name: 'Business Office' }}).nth(1).click().catch(() => {{}});
      await waitAjax(page, 600);
      await page.getByRole('cell', {{ name: 'Owned' }}).nth(1).click().catch(() => {{}});
      await waitAjax(page, 600);
      await page.locator('[id$="fcltyOwnerName"]').fill('MAHMUD');
      await page.locator('[id$="purchaseDate"]').getByRole('button', {{ name: 'ui-button' }}).click();
      await page.getByRole('link', {{ name: '1', exact: true }}).click();
      await waitAjax(page, 600);
      await page.locator('[id$="purchasePrice"]').fill('10');
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1000);

      // 2. Assocs / Projects
      const okAssocs = page.getByRole('button', {{ name: /^OK$/i }}).first();
      if (await okAssocs.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
        await okAssocs.click();
        await waitAjax(page, 800);
      }}
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1200);

      // 3. Personnel / Branch helpers: ensure required roles (Management + 2 Equity Owners for partnerships)
      async function ensureRoleChecked(roleRx) {{
        const roleBox = page.locator('[id$="shrRolesPanel_content"] span, td span').filter({{ hasText: roleRx }}).first().locator('xpath=preceding::div[contains(@class,"ui-chkbox-box")][1]');
        if (await roleBox.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
          const isChecked = await roleBox.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
          if (!isChecked) {{
            await roleBox.click();
            await waitAjax(page, 800);
          }}
          return true;
        }}
        return false;
      }}

      async function ensureAddressCheckboxesChecked() {{
        const resiBoxes = page.locator('[id$="resiAddrPan"] .ui-chkbox-box, tr:has-text("Same as permanent address") .ui-chkbox-box, tr:has-text("Sama seperti alamat tetap") .ui-chkbox-box');
        const resiCount = await resiBoxes.count().catch(() => 0);
        for (let i = 0; i < resiCount; i++) {{
          const box = resiBoxes.nth(i);
          if (await box.isVisible().catch(() => false)) {{
            const active = await box.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
            if (!active) {{
              await box.click();
              await waitAjax(page, 600);
            }}
          }}
        }}

        const offcBoxes = page.locator('[id$="offcAddrPan"] .ui-chkbox-box, tr:has-text("Same as company address") .ui-chkbox-box, tr:has-text("Sama seperti alamat syarikat") .ui-chkbox-box');
        const offcCount = await offcBoxes.count().catch(() => 0);
        for (let i = 0; i < offcCount; i++) {{
          const box = offcBoxes.nth(i);
          if (await box.isVisible().catch(() => false)) {{
            const active = await box.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
            if (!active) {{
              await box.click();
              await waitAjax(page, 600);
            }}
          }}
        }}
      }}

      async function fillShareholderAddrBlocksIfEmpty() {{
        const blocks = [
          ['equiPersPermAddrLine', 'equiPersPermAddrPostCodeMy', 'shrPermState', 'shrPermDist', 'shrPermCity', 'No 1, Test', '12312'],
          ['equiPersMailAddrLine', 'equiPersMailAddrPostCodeMy', 'shrMailState', 'shrMailDist', 'shrMailCity', 'No 2, Test', '12312'],
          ['equiPersResiAddrLine', 'equiPersResdAddrPostCodeMy', 'shrResState', 'shrResDist', 'shrResCity', 'No 3, Test', '12312'],
          ['equiPersOffcAddrLine', 'equiPersOffcAddrPostCodeMy', 'shrOffState', 'shrOffDist', 'shrOffCity', 'No 4, Test', '12312'],
        ];
        for (const [addrSuf, postSuf, stSuf, distSuf, citySuf, addrVal, postVal] of blocks) {{
          const stVisible = await page.locator(`[id$="${{stSuf}}"]`).isVisible().catch(() => false);
          if (!stVisible) continue;
          const curAddr = await page.locator(`[id$="${{addrSuf}}"]:visible`).first().inputValue().catch(() => '');
          if (!curAddr.trim()) {{
            await fillAddrBlock(page, addrSuf, postSuf, stSuf, distSuf, citySuf, addrVal, postVal);
          }}
        }}
        await ensureAddressCheckboxesChecked();
      }}

      // Edit Row 0 (Owner) once to ensure Equity Owner + Management roles & addresses are saved
      const ownerEditBtn = page.locator('[id*="personDt_data"] tr[data-ri="0"] img[title="Edit"], [id*="personDt_data"] tr[data-ri="0"] img[title="Kemaskini"], [id*="personDt_data"] tr[data-ri="0"] img[src*="edit"]').first();
      if (await ownerEditBtn.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
        await ownerEditBtn.click();
        await waitAjax(page, 1500);
        if (await page.locator('[id$="equiPerRace"]').isVisible().catch(() => false)) {{
          await selectPfMenu(page, 'equiPerRace', 'MELAYU');
        }}
        await ensureRoleChecked(/^Equity Owner$|^Pemilik Ekuiti$/i);
        const mgmtChecked = await ensureRoleChecked(/^Management$|^Pengurusan$/i);
        if (!mgmtChecked) {{
          await page.locator('td:nth-child(2) > table > tbody > tr:nth-child(2) > td').first().click().catch(() => {{}});
          await waitAjax(page, 600);
        }}
        await fillShareholderAddrBlocksIfEmpty();
        await ensureAddressCheckboxesChecked();
        await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first().click();
        await waitAjax(page, 1500);
      }}

      // Ensure a 2nd Personnel row exists and ALSO holds Equity Owner + Staff roles (required by partnerships)
      const existingPersonRows = await page.locator('[id*="personDt_data"] tr[data-ri]').count();
      if (existingPersonRows < 2) {{
        const addEmpBtn = page.locator('button').filter({{ hasText: /^(Add|Tambah)$/i }}).first();
        await addEmpBtn.click();
        await waitAjax(page, 1500);
        const staffIc = String(Date.now()).slice(-12);
        await page.locator('[id$="equiPerNam"]').fill('Staff_' + staffIc.slice(-6));
        await selectPfMenu(page, 'equiPerSalutation', 'Cik');
        await page.getByRole('button', {{ name: 'ui-button' }}).first().click();
        await page.getByRole('combobox').nth(1).selectOption('1976');
        await page.getByRole('link', {{ name: '1', exact: true }}).click();
        await waitAjax(page, 600);
        await page.locator('[id$="equiEmail"]').fill(cfg.email);
        await page.locator('.ui-radiobutton-box').first().click();
        await waitAjax(page, 500);
        await selectPfMenu(page, 'equiPerRace', 'MELAYU');
        await page.locator('[id$="equiPerIcNum"]').fill(staffIc);
        await page.locator('[id$="smPerDesignation"]').fill('staff');
        await page.locator('[id$="equiPerMob:areaCodeCompId"]').fill('012');
        await page.locator('[id$="equiPerMob:phoneNoCompId"]').fill('1234567');
        await page.getByRole('cell', {{ name: 'Muslim' }}).nth(1).click().catch(() => {{}});
        await waitAjax(page, 400);
        await ensureRoleChecked(/^Equity Owner$|^Pemilik Ekuiti$/i);
        const staffChecked = await ensureRoleChecked(/^Staff$|^Kakitangan$/i);
        if (!staffChecked) {{
          await page.locator('td:nth-child(2) > table > tbody > tr:nth-child(2) > td:nth-child(3)').click().catch(() => {{}});
        }}
        await waitAjax(page, 400);
        await page.getByRole('cell', {{ name: 'Yes' }}).nth(4).click().catch(() => {{}});
        await waitAjax(page, 400);
        await selectPfMenu(page, 'smPersnEpRole', 'Supplier User (MOF)');
        await fillShareholderAddrBlocksIfEmpty();
        if (await page.locator('[id$="staffEquiPersPermState"]').isVisible().catch(() => false)) {{
          await fillAddrBlock(page, 'staffEquiPersPermAddrLine', 'staffEquiPersPermAddrPostCodeMy', 'staffEquiPersPermState', 'staffEquiPersPermDist', 'staffEquiPersPermCity', 'No 5, Test', '12312');
        }}
        if (await page.locator('[id$="staffEquiPersMailState"]').isVisible().catch(() => false)) {{
          await fillAddrBlock(page, 'staffEquiPersMailAddrLine', 'staffEquiPersMailAddrPostCodeMy', 'staffEquiPersMailState', 'staffEquiPersMailDist', 'staffEquiPersMailCity', 'No 6, Test', '12312');
        }}
        await ensureAddressCheckboxesChecked();
        await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first().click();
        await waitAjax(page, 1500);
      }} else {{
        const row1 = page.locator('[id*="personDt_data"] tr[data-ri="1"]');
        const row1Text = await row1.innerText().catch(() => '');
        if (!/Equity Owner|Pemilik Ekuiti/i.test(row1Text)) {{
          const row1Edit = row1.locator('img[title="Edit"], img[title="Kemaskini"], img[src*="edit"]').first();
          if (await row1Edit.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
            await row1Edit.click();
            await waitAjax(page, 1500);
            await ensureRoleChecked(/^Equity Owner$|^Pemilik Ekuiti$/i);
            await ensureRoleChecked(/^Staff$|^Kakitangan$/i);
            await fillShareholderAddrBlocksIfEmpty();
            if (await page.locator('[id$="staffEquiPersPermState"]').isVisible().catch(() => false)) {{
              const sAddr = await page.locator('[id$="staffEquiPersPermAddrLine"]:visible').first().inputValue().catch(() => '');
              if (!sAddr.trim()) {{
                await fillAddrBlock(page, 'staffEquiPersPermAddrLine', 'staffEquiPersPermAddrPostCodeMy', 'staffEquiPersPermState', 'staffEquiPersPermDist', 'staffEquiPersPermCity', 'No 5, Test', '12312');
              }}
            }}
            if (await page.locator('[id$="staffEquiPersMailState"]').isVisible().catch(() => false)) {{
              const mAddr = await page.locator('[id$="staffEquiPersMailAddrLine"]:visible').first().inputValue().catch(() => '');
              if (!mAddr.trim()) {{
                await fillAddrBlock(page, 'staffEquiPersMailAddrLine', 'staffEquiPersMailAddrPostCodeMy', 'staffEquiPersMailState', 'staffEquiPersMailDist', 'staffEquiPersMailCity', 'No 6, Test', '12312');
              }}
            }}
            await ensureAddressCheckboxesChecked();
            await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first().click();
            await waitAjax(page, 1500);
          }}
        }}
      }}

      // Close any stray personnel dialog before advancing
      await page.locator('.ui-dialog:visible a.ui-dialog-titlebar-close').first().click({{ timeout: 1000 }}).catch(() => {{}});

      // 4. Capital Info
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
      if (await okCap.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
        await okCap.click();
        await waitAjax(page, 800);
      }}
      const shrEditSelector = '[id*="shrPerDt"] img[title="Edit"], [id*="shrPerDt"] img[title="Kemaskini"], [id*="shrPerDt"] img[src*="edit"]';
      const shrRows = await page.locator(shrEditSelector).count();
      const shareAmtEach = String(Math.floor(50000 / Math.max(1, shrRows)));
      for (let sIdx = 0; sIdx < Math.max(1, shrRows); sIdx++) {{
        const sEdit = page.locator(shrEditSelector).nth(sIdx);
        if (!(await sEdit.isVisible({{ timeout: 3000 }}).catch(() => false))) break;
        await sEdit.click();
        await waitAjax(page, 1000);
        const shrInput = page.locator('input[id$="equiShrDetAmt"]');
        await shrInput.fill(sIdx === 0 ? String(50000 - Number(shareAmtEach) * (Math.max(1, shrRows) - 1)) : shareAmtEach);
        await page.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).filter({{ visible: true }}).first().click();
        await shrInput.waitFor({{ state: 'hidden', timeout: 15000 }}).catch(() => {{}});
        await waitAjax(page, 1800);
      }}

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
      await waitAjax(page, 1000);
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
        const isSelected = await item.evaluate(el =>
          el.classList.contains('ui-state-highlight') ||
          !!el.querySelector('.ui-state-active, .ui-icon-check')
        );
        if (!isSelected) {{
          await target.click();
          await page.waitForTimeout(350);
        }}
      }}
      await bankDlg.getByRole('button', {{ name: /^Save$|^Simpan$/i }}).click();
      await waitAjax(page, 1200);
      await bankDlg.waitFor({{ state: 'hidden', timeout: 15000 }}).catch(() => {{}});

      // 6. Category Codes (add only if empty)
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      const catAddBtn = page.locator('button').filter({{ hasText: /^(Add|Tambah)$/i }}).first();
      const hasCatRows = await page.locator('td:has-text("22 - PERKHIDMATAN"), td:has-text("Pending Verification"), tbody tr[data-ri]').first().isVisible({{ timeout: 2500 }}).catch(() => false);
      if (!hasCatRows && !(await catAddBtn.isVisible({{ timeout: 3000 }}).catch(() => false))) {{
        const catLink = page.getByRole('link', {{ name: /Category Codes|Kod Bidang/i }}).first();
        if (await catLink.isVisible().catch(() => false)) {{
          await catLink.click();
          await waitAjax(page, 1500);
        }}
      }}
      if (!hasCatRows) {{
        await page.getByRole('button', {{ name: /^(Add|Tambah)$/i }}).first().click();
        await waitAjax(page, 1200);
        await selectCatCode(page, 'catCodeLvl1', '22');
        await selectCatCode(page, 'catCodeLvl2', '95');
        await selectCatCode(page, 'catCodeLvl3', '230');
        await page.getByRole('button', {{ name: /^OK$/i }}).first().click();
        await waitAjax(page, 1200);
        const cancelCatBtn = page.locator('.ui-dialog:visible').getByRole('button', {{ name: /^Cancel$|^Batal$/i }}).first();
        if (await cancelCatBtn.isVisible().catch(() => false)) {{
          await cancelCatBtn.click();
          await waitAjax(page, 800);
        }}
      }}

      // 7. Supporting Documents
      await page.getByRole('button', {{ name: /Next Section|Seterusnya/i }}).click();
      await waitAjax(page, 1500);
      if (!(await page.locator('[id$="docDt_data"]').first().isVisible({{ timeout: 3000 }}).catch(() => false))) {{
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
      await page.getByRole('button', {{ name: /^Proceed$|^Teruskan$/i }}).first().click();
      await waitAjax(page, 3000);
      await page.screenshot({{ path: '{shot_declare}', fullPage: true }});
      completedStages.push('Declare Application & Pay Processing Fee');

      // Trigger smpendingprocess
      await page.goto(PENDING_PROCESS_URL, {{ timeout: 35000 }});
      await page.waitForTimeout(4000);
    }} else {{
      completedStages.push('Declare Application already submitted previously');
    }}

    const postDeclInfo = await detectCompanyAndAppNo(page);
    if (!applicationNo && postDeclInfo.appNo) applicationNo = postDeclInfo.appNo;
    if (!resolvedCompany && postDeclInfo.detectedName) resolvedCompany = postDeclInfo.detectedName;

    const escapedCo = (resolvedCompany || '').replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&');

    // Step 3: Officer Approval Flow (Verify -> Review -> Escalated Approval)
    if (cfg.approveWithOfficers && applicationNo) {{
      let didOfficerLogin = false;
      for (let step = 1; step <= 8; step++) {{
        let officerId = '';
        try {{
          officerId = await getAssignedOfficer(page, applicationNo);
        }} catch (_noOfficer) {{
          break;
        }}
        await logoutUser(page);
        await loginAs(page, officerId, cfg.password);
        didOfficerLogin = true;

        let taskType = '';
        for (let attempt = 1; attempt <= 3; attempt++) {{
          await page.goto(TASK_LIST_URL, {{ timeout: 35000 }});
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
            await page.goto(PENDING_PROCESS_URL, {{ timeout: 35000 }});
            await page.waitForTimeout(4000);
          }}
        }}
        if (!taskType) throw new Error(`Officer task not found for ${{resolvedCompany}} (${{applicationNo}})`);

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
          await page.getByRole('button', {{ name: /Receive All/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Verify$/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Yes$/i }}).first().click();
          await page.locator('.ui-messages-info').first().waitFor({{ state: 'visible', timeout: 25000 }});
          completedStages.push(`Officer Verify (${{officerId}})`);
        }} else if (taskType === 'review') {{
          const ensurePoTick = async () => {{
            const cb = page.locator('.ui-chkbox-box').first();
            if (await cb.isVisible({{ timeout: 3000 }}).catch(() => false)) {{
              const active = await cb.evaluate(el => el.classList.contains('ui-state-active')).catch(() => false);
              if (!active) {{
                await cb.click();
                await waitAjax(page, 1000);
              }}
            }}
          }};
          await ensurePoTick();
          await page.getByRole('link', {{ name: /Register Category Code/i }}).first().click();
          await waitAjax(page, 1200);
          await ensurePoTick();
          await page.getByRole('button', {{ name: /Approve All/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('link', {{ name: /Supporting Documents/i }}).first().click();
          await waitAjax(page, 1200);
          await ensurePoTick();
          await page.getByRole('button', {{ name: /All Valid/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('link', {{ name: /PO Decision/i }}).first().click();
          await waitAjax(page, 1200);
          await ensurePoTick();
          await page.getByRole('button', {{ name: /Recommend to Approve/i }}).first().click();
          await waitAjax(page, 1200);
          await page.locator("textarea[id$='rmrksForApprTxtArea']").first().fill('test');
          await page.getByRole('button', {{ name: /^Submit$/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Yes$/i }}).first().click();
          await page.locator('.ui-messages-info').first().waitFor({{ state: 'visible', timeout: 25000 }});
          completedStages.push(`Officer Review (${{officerId}})`);
        }} else if (taskType === 'escalated') {{
          await page.getByRole('link', {{ name: /Approver Decision/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Approve$/i }}).first().click();
          await waitAjax(page, 1200);
          await page.locator("textarea[id$='rmrksForApprTxtArea']").first().fill('test');
          await page.getByRole('button', {{ name: /^Submit$/i }}).first().click();
          await waitAjax(page, 1200);
          await page.getByRole('button', {{ name: /^Yes$/i }}).first().click();
          const ackMsg = page.locator('.ui-messages-info').first();
          await ackMsg.waitFor({{ state: 'visible', timeout: 25000 }});
          approvalAck = (await ackMsg.innerText()).trim();
          await page.screenshot({{ path: '{shot_approved}', fullPage: true }});
          completedStages.push(`Officer Escalated Approval (${{officerId}})`);
          break;
        }}

        await logoutUser(page);
        await loginAs(page, cfg.loginId, cfg.password);
        didOfficerLogin = false;
      }}

      if (didOfficerLogin) {{
        await logoutUser(page);
        await loginAs(page, cfg.loginId, cfg.password);
      }}
    }}

    // Step 4 & Step 5: Pay Registration Fee & View Virtual Certificate
    if (cfg.completeVirtualCert) {{
      await ensureDashboard(page, cfg.loginId, cfg.password);
      const payRegFlowVisible = await page.getByRole('link', {{ name: /Pay Registration Fee|Bayar Yuran Pendaftaran/i }}).first().isVisible({{ timeout: 4000 }}).catch(() => false);
      if (payRegFlowVisible && escapedCo) {{
        await page.goto(TASK_LIST_URL, {{ timeout: 35000 }});
        await waitAjax(page, 2000);
        const postTask = page.getByRole('link').filter({{ hasText: new RegExp(`New MOF registration.*${{escapedCo}}`, 'i') }}).first();
        if (await postTask.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
          await postTask.click();
          await waitAjax(page, 1500);
          await page.getByRole('button', {{ name: /^Proceed$|^Teruskan$/i }}).first().click();
          await waitAjax(page, 1500);
          await page.goto(PENDING_PROCESS_URL, {{ timeout: 35000 }});
          await page.waitForTimeout(4000);
          await page.goBack().catch(() => {{}});
          const hereLnk = page.getByRole('link', {{ name: /^(HERE|SINI)$/i }}).first();
          if (await hereLnk.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
            await hereLnk.click();
            await waitAjax(page, 2000);
          }}
          completedStages.push('Pay Registration Fee');
        }}
      }}

      await ensureDashboard(page, cfg.loginId, cfg.password);
      const vcLink = page.getByRole('link', {{ name: /View Virtual Certificate|Paparan Sijil Maya/i }}).first();
      if (await vcLink.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
        await page.goto(VIRTUAL_CERT_URL, {{ timeout: 35000 }});
        await waitAjax(page, 2000);
        if (await page.locator('.ui-radiobutton-box').first().isVisible({{ timeout: 6000 }}).catch(() => false)) {{
          await page.locator('.ui-radiobutton-box').first().click();
          await page.waitForTimeout(700);
          const q3 = page.locator('[id="_virtualCert_WAR_NGePportlet_:form:j_idt29:2:answerId"] > tbody > tr > td > .ui-radiobutton').first();
          if (await q3.isVisible().catch(() => false)) {{
            await q3.click();
            await page.waitForTimeout(700);
          }}
          await page.getByRole('button', {{ name: /^Submit$|^Serah$/i }}).first().click();
          await waitAjax(page, 1200);
          const yesConfirm = page.getByRole('button', {{ name: /^Yes$|^Ya$/i }}).first();
          if (await yesConfirm.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
            await yesConfirm.click();
            await waitAjax(page, 2000);
          }}
          completedStages.push('View Virtual Certificate Survey');
        }}
      }}

      // Step 6: Upload Catalogue
      await ensureDashboard(page, cfg.loginId, cfg.password);
      const catLink = page.getByRole('link', {{ name: /Upload Catalogue|Muat Naik Katalog/i }}).first();
      if (await catLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        await catLink.click();
        await waitAjax(page, 2000);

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

        const rowChk = page.locator('[id$=":draftSupplierItemID_data"] .ui-chkbox-box').first();
        if (await rowChk.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
          await rowChk.click();
        }} else {{
          await page.locator('.ui-chkbox-box').nth(1).click();
        }}
        await waitAjax(page, 800);

        await page.locator('[id$=":draftSupplierItemID:0:stdPrice"], [id$=":stdPrice"]').first().fill('100');
        await waitAjax(page, 500);

        // UOM LOV
        await page.locator('[id$=":draftUomLovIdlovLink"], [id*="draftUomLovIdlovLink"]').first().click();
        await waitAjax(page, 2000);
        const uomDlg = page.locator('.ui-dialog:visible').filter({{ hasText: /UOM|Packaging/i }}).last();
        await uomDlg.waitFor({{ state: 'visible', timeout: 15000 }});
        const auRow = uomDlg.locator('tbody tr[data-ri]').filter({{ hasText: /Activity unit|unit|piece|M-2/i }}).first();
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
          await waitAjax(page, 500);
          await selBtn.click();
        }}
        await waitAjax(page, 2000);

        // Upload image & basic specification
        await page.locator('a:has(img[title*="Upload image"]), img[title*="Upload image"], [id$=":draftSupplierItemID_data"] tr:first-child td:nth-child(6) a, [id$=":j_idt114"]').first().click();
        await waitAjax(page, 1500);
        const imgInput = page.locator('[id$=":uploadImageBasicDirect_input"], .ui-dialog:visible input[type="file"]').first();
        await imgInput.waitFor({{ state: 'attached', timeout: 15000 }});
        await imgInput.setInputFiles(cfg.imgPath);
        await waitAjax(page, 2500);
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
        const curEndVal = await endDateInput.inputValue().catch(() => '');
        if (!curEndVal.trim()) {{
          const secondCal = page.locator('[id$=":draftSupplierItemID_data"] button.ui-datepicker-trigger, button.ui-datepicker-trigger').nth(1);
          if (await secondCal.isVisible().catch(() => false)) {{
            await secondCal.click();
            await page.locator('#ui-datepicker-div').waitFor({{ state: 'visible', timeout: 10000 }});
            const yrSel = page.locator('#ui-datepicker-div select.ui-datepicker-year');
            if ((await yrSel.locator('option[value="2027"]').count().catch(() => 0)) > 0) {{
              await yrSel.selectOption('2027');
            }}
            await page.locator('#ui-datepicker-div td:not(.ui-datepicker-unselectable) a').first().click();
            await waitAjax(page, 1500);
          }}
        }}

        // Publish catalogue item
        await page.locator('[id$=":submitLink"], button:has-text("Publish"), a:has-text("Publish")').first().click();
        await waitAjax(page, 2000);
        const confDlg = page.locator('.ui-dialog:visible').filter({{ hasText: /declare|sah|pengesahan|confirm/i }}).first();
        if (await confDlg.isVisible({{ timeout: 5000 }}).catch(() => false)) {{
          const confirmChk = confDlg.locator('.ui-chkbox-box').first();
          if (await confirmChk.isVisible().catch(() => false)) {{
            await confirmChk.click();
            await waitAjax(page, 500);
          }}
        }} else {{
          const strayChk = page.locator('.ui-dialog:visible .ui-chkbox-box').first();
          if (await strayChk.isVisible().catch(() => false)) {{
            await strayChk.click();
            await waitAjax(page, 500);
          }}
        }}
        const catYesBtn = page.locator('[id$=":yesWithLoadId"], .ui-dialog:visible button:has-text("Yes"), .ui-dialog:visible button:has-text("Ya")').first();
        if (await catYesBtn.isVisible({{ timeout: 10000 }}).catch(() => false)) {{
          await catYesBtn.click();
          await waitAjax(page, 3000);
        }}
        completedStages.push('Upload Catalogue');
      }} else {{
        completedStages.push('Upload Catalogue already completed previously');
      }}

      // Step 7: Soft Certificate Application
      await ensureDashboard(page, cfg.loginId, cfg.password);
      const softCertLink = page.getByRole('link', {{ name: /Soft Certificate Application|Request Soft Cert|Permohonan Sijil Digital/i }}).first();
      if (await softCertLink.isVisible({{ timeout: 6000 }}).catch(() => false)) {{
        await softCertLink.click();
        await waitAjax(page, 2500);
        const proceedSc = page.locator('[id$=":proceedBtnId"]').first();
        await proceedSc.waitFor({{ state: 'visible', timeout: 20000 }});
        await proceedSc.click();
        await waitAjax(page, 2500);

        const uploadReqBtn = page.locator('[id$=":uploadRequestBtnId"]').first();
        await uploadReqBtn.waitFor({{ state: 'visible', timeout: 25000 }});
        await waitAjax(page, 1000);

        const scUploadTriggers = page.locator('[id*="softcertUploadDtlId"] a:has(img[src*="upload"]), a[id*=":softcertUploadDtlId:"][id$=":j_idt103"]');
        const scCount = await scUploadTriggers.count();
        for (let idx = 0; idx < scCount; idx++) {{
          const trig = scUploadTriggers.nth(idx);
          if (!(await trig.isVisible().catch(() => false))) continue;
          await trig.scrollIntoViewIfNeeded().catch(() => {{}});
          await trig.click();
          const scDialog = page.locator('[id$=":uploadDialog"]').first();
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
          await scUploadStart.waitFor({{ state: 'visible', timeout: 10000 }});
          await scUploadStart.click();
          await scDialog.locator('tr.template-upload').first().waitFor({{ state: 'hidden', timeout: 25000 }}).catch(() => {{}});
          await waitAjax(page, 2500);
          const scClose = scDialog.locator('.ui-dialog-titlebar-close').first();
          if (await scClose.isVisible().catch(() => false)) {{
            await scClose.click();
            await scDialog.waitFor({{ state: 'hidden', timeout: 8000 }}).catch(() => {{}});
            await page.waitForTimeout(1000);
          }}
        }}

        await uploadReqBtn.click();
        await waitAjax(page, 2500);
        const makePaySc = page.locator('[id$=":makePaymentBtnId"]').first();
        if (await makePaySc.isVisible({{ timeout: 8000 }}).catch(() => false)) {{
          await makePaySc.click();
          await waitAjax(page, 2500);
        }}
        const yesScBtn = page.locator('[id$=":btnYes"]').first();
        await yesScBtn.waitFor({{ state: 'visible', timeout: 20000 }});
        const scDeclChk = page.locator('.ui-dialog:visible .ui-chkbox-box').first();
        if (await scDeclChk.isVisible({{ timeout: 4000 }}).catch(() => false)) {{
          await scDeclChk.click();
        }} else {{
          await page.locator('.ui-chkbox-box').last().click();
        }}
        await page.waitForTimeout(1500);
        await yesScBtn.click();
        await waitAjax(page, 4000);
        completedStages.push('Soft Certificate Application');
      }}
    }}

    await ensureDashboard(page, cfg.loginId, cfg.password);
    await page.screenshot({{ path: '{shot_final}', fullPage: true }});

    console.log(JSON.stringify({{
      status: 'ok',
      environment: '{norm_env}',
      loginId: cfg.loginId,
      companyName: resolvedCompany,
      applicationNo,
      completedStages,
      approvalAcknowledgement: approvalAck,
      dashboardUrl: page.url(),
      screenshots: {{
        declareAck: '{shot_declare}',
        approvedAck: '{shot_approved}',
        finalDashboard: '{shot_final}'
      }}
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_final}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      loginId: cfg.loginId,
      companyName: resolvedCompany,
      applicationNo,
      completedStages,
      errorScreenshot: '{shot_final}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    cfg = json.dumps(
        {
            "loginId": login_id.strip(),
            "password": password,
            "companyName": company_name.strip(),
            "email": email.strip(),
            "pdfPath": pdf_path,
            "imgPath": img_path,
            "bankStmtPath": bank_stmt_path,
            "approveWithOfficers": bool(approve_with_officers),
            "completeVirtualCert": bool(complete_virtual_cert),
        }
    )
    res = await _run_playwright_js(js_complete, {"EP_MOF_POST_CFG": cfg}, timeout_s=1200)
    if (
        res.get("status") == "ok"
        and any("Soft Certificate Application" in s for s in res.get("completedStages", []))
    ):
        try:
            sc_post = await _approve_softcert_ap_and_enrol_live(
                login_id=login_id.strip(),
                password=password,
                company_name=res.get("companyName") or company_name.strip(),
                base_url=base_url,
                shot_final=shot_final,
                softcert_pin=softcert_pin,
                challenge_answer=challenge_answer,
                ap_user=ap_user,
                ap_password=ap_password,
                headless=headless,
            )
            res["softcertEnrolment"] = sc_post
            if sc_post.get("apVerification", {}).get("apApproved"):
                res.setdefault("completedStages", []).append("Soft Certificate AP Verification")
            if sc_post.get("enrolment", {}).get("status") == "ok":
                res.setdefault("completedStages", []).append("Soft Certificate PIN & Challenge Enrolment")
        except Exception as exc:
            res["softcertEnrolmentError"] = str(exc)
    return res


@mcp.tool()
async def activate_supplier_account_from_email_live(
    company_name: str,
    login_id: str = "",
    email_address: str = "testingredmagic@gmail.com",
    new_password: str = "P@ssw0rd1234",
    environment: str = "UAT",
    auto_complete_mof_steps: bool = True,
    reg_no: str = "",
    headless: bool = False,
) -> dict[str, Any]:
    """Reads activation & first-time-login emails from Gmail via IMAP, activates the account, sets the password, logs into the dashboard, and optionally completes post-login MOF steps.

    Args:
        company_name: Registered company name (used to match the activation email subject/body in Gmail).
        login_id: Desired Login ID (defaults to Owner IC or an auto-generated 12-char alphanumeric ID if empty).
        email_address: Mailbox address note (uses GMAIL_USER / GMAIL_APP_PASSWORD configured in .env).
        new_password: New password to set on first-time login (default 'P@ssw0rd1234').
        environment: 'UAT' or 'SIT'.
        auto_complete_mof_steps: If True, also runs Declare Application, Pay Processing Fee, Officer Approval, Pay Registration Fee, and View Virtual Certificate after login.
        headless: Run headless if True; visible browser window if False.
    """
    norm_env = "SIT" if "sit" in (environment or "").lower() else "UAT"
    base_url = _base_url(norm_env)
    final_login_id = (
        "".join(c for c in login_id.strip() if c.isalnum())
        or "".join(random.choices(string.ascii_uppercase + string.digits, k=12))
    )
    ts_tag = datetime.now().strftime("%Y%m%d%H%M%S")
    shot_activate = str((_SCREENSHOT_DIR / f"activate_ack_{ts_tag}.png").resolve()).replace("\\", "/")
    shot_dashboard = str((_SCREENSHOT_DIR / f"activated_dashboard_{final_login_id}.png").resolve()).replace("\\", "/")

    # Phase 1: Poll Gmail IMAP for Activation Email
    try:
        activation_info = await asyncio.to_thread(
            _poll_activation_email_imap, company_name, 360, 6
        )
    except Exception as exc:
        return {
            "status": "error",
            "stage": "poll_activation_email",
            "companyName": company_name,
            "error": str(exc),
        }

    # Phase 2: Open Activation Link, submit Activation Key + Login ID, and trigger createliferay
    js_activate = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  const cfg = JSON.parse(process.env.EP_ACT_CFG);
  try {{
    await executeStepWithRefresh(page, 'submit_activation', async () => {{
      await safeGoto(page, cfg.activationLink, 2, 60000);
      await dismissModalsAndOverlays(page);
      const keyInput = page.locator('[id$="j_idt20"]');
      if (await keyInput.waitFor({{ state: 'visible', timeout: 15000 }}).then(() => true).catch(() => false)) {{
        await keyInput.fill(cfg.activationKey);
        await page.locator('[id$="loginId"]').fill(cfg.loginId);
        await page.locator('button[onclick*="confirmDlg.show"]').click();
        const yesBtn = page.getByRole('button', {{ name: /^(Yes|Ya)$/i }}).first();
        await yesBtn.waitFor({{ state: 'visible', timeout: 20000 }});
        await yesBtn.click();
        await page.waitForTimeout(3000);
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }} else {{
        const pageMsg = await page.locator('body').innerText().catch(() => '');
        if (!/telah diaktifkan|already.*activat|sila log masuk|please login/i.test(pageMsg)) {{
          throw new Error('Activation key field [id$="j_idt20"] not visible and link not reported as already activated.');
        }}
      }}
    }}, 2);

    await page.screenshot({{ path: '{shot_activate}', fullPage: true }});
    const ackText = (await page.locator('body').innerText()).split('\\n').map(l => l.trim()).filter(l =>
      /activate|diaktifkan|berjaya|success|e-mail|email|error|invalid|exist/i.test(l)
    ).slice(0, 10).join(' | ');

    // Trigger createliferay so first-time login temporary password email dispatches immediately
    await safeGoto(page, '{base_url}/NGeP-portlet/rest/pm/createliferay', 2, 60000).catch(() => {{}});
    await page.waitForTimeout(4000);

    console.log(JSON.stringify({{
      status: 'ok',
      ackSummary: ackText,
      ackScreenshot: '{shot_activate}'
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_activate}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      errorScreenshot: '{shot_activate}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    act_cfg = json.dumps(
        {
            "activationLink": activation_info["activationLink"],
            "activationKey": activation_info["activationKey"],
            "loginId": final_login_id,
        }
    )
    act_step = await _run_playwright_js(js_activate, {"EP_ACT_CFG": act_cfg}, timeout_s=300)
    if act_step.get("status") != "ok":
        return {
            "status": "error",
            "stage": "submit_activation_page",
            "companyName": company_name,
            "loginId": final_login_id,
            "activationEmail": activation_info,
            "details": act_step,
        }

    # Phase 3: Poll Gmail IMAP for First-Time Login Temporary Password
    try:
        first_login_info = await asyncio.to_thread(
            _poll_first_login_password_imap, final_login_id, 300, 6
        )
    except Exception as exc:
        return {
            "status": "error",
            "stage": "poll_first_login_email",
            "companyName": company_name,
            "loginId": final_login_id,
            "activationKey": activation_info["activationKey"],
            "ackSummary": act_step.get("ackSummary"),
            "error": str(exc),
        }

    # Phase 4: First-Time Login -> Change Password -> Dashboard Screenshot
    js_first_login = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
(async () => {{
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  const cfg = JSON.parse(process.env.EP_FTL_CFG);
  try {{
    await executeStepWithRefresh(page, 'first_login_password_change', async () => {{
      await safeGoto(page, '{base_url}/home', 2, 60000);
      await dismissModalsAndOverlays(page);
      if (await page.locator('[id="_82_languageId"]').isVisible().catch(() => false)) {{
        await page.locator('[id="_82_languageId"]').selectOption('en_US');
        await page.waitForTimeout(2500);
      }}

      // Navigate to protected dashboard so OAM issues a valid SSO challenge (bmctx/resource_url)
      await safeGoto(page, '{base_url}/web/epapp/dashboard', 2, 60000);
      await page.waitForLoadState('domcontentloaded').catch(() => {{}});
      if (await page.locator('#username').waitFor({{ state: 'visible', timeout: 20000 }}).then(() => true).catch(() => false)) {{
        await page.locator('#username').fill(cfg.loginId);
        await page.locator('#password').fill(cfg.temporaryPassword);
        await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
        await page.waitForTimeout(3500);
        await page.waitForLoadState('networkidle').catch(() => {{}});

        // If already changed on a previous attempt, fallback to newPassword
        if (page.url().includes('p_error_code=OAM-2') && await page.locator('#username').isVisible().catch(() => false)) {{
          await page.locator('#username').fill(cfg.loginId);
          await page.locator('#password').fill(cfg.newPassword);
          await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
          await page.waitForTimeout(3500);
          await page.waitForLoadState('networkidle').catch(() => {{}});
        }}
      }}

      // Change Password screen on First-Time Login (ngepsso.eperolehan.com.my/identity/faces/firstlogin)
      const oldPwInput = page.getByRole('textbox', {{ name: /Old Password|Kata Laluan Lama/i }}).first();
      if (await oldPwInput.waitFor({{ state: 'visible', timeout: 15000 }}).then(() => true).catch(() => false)) {{
        await oldPwInput.fill(cfg.temporaryPassword);
        await page.getByRole('textbox', {{ name: /New Password/i }}).first().fill(cfg.newPassword);
        await page.getByRole('textbox', {{ name: /Re-Type New Password/i }}).first().fill(cfg.newPassword);
        const submitCtrl = page.getByRole('link', {{ name: /^(Submit|Hantar)$/i }}).or(page.getByRole('button', {{ name: /^(Submit|Hantar)$/i }})).first();
        await submitCtrl.click();
        await page.waitForTimeout(4500);
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}

      // Ensure authenticated landing on dashboard
      if (await page.locator('#username').isVisible().catch(() => false)) {{
        await page.locator('#username').fill(cfg.loginId);
        await page.locator('#password').fill(cfg.newPassword);
        await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
        await page.waitForTimeout(3500);
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}

      if (!page.url().includes('/web/epapp/')) {{
        await safeGoto(page, '{base_url}/web/epapp/dashboard', 2, 60000);
        await page.waitForTimeout(3000);
        await page.waitForLoadState('networkidle').catch(() => {{}});
        if (await page.locator('#username').isVisible().catch(() => false)) {{
          await page.locator('#username').fill(cfg.loginId);
          await page.locator('#password').fill(cfg.newPassword);
          await page.getByRole('button', {{ name: /^(Login|Log Masuk)$/i }}).first().click();
          await page.waitForURL('**/web/epapp/dashboard**', {{ timeout: 35000 }}).catch(() => {{}});
          await page.waitForTimeout(2500);
        }}
      }}
    }}, 2);

    await page.screenshot({{ path: '{shot_dashboard}', fullPage: true }});
    if (page.url().includes('ssologin')) {{
      throw new Error('Login did not reach /web/epapp/dashboard; stayed on SSO login: ' + page.url());
    }}
    const bodyText = (await page.locator('body').innerText()).split('\\n').map(l => l.trim()).filter(l =>
      /Declare Application|New MOF|Welcome|Selamat|Dashboard|ePerolehan/i.test(l)
    ).slice(0, 15).join(' | ');

    console.log(JSON.stringify({{
      status: 'ok',
      dashboardUrl: page.url(),
      dashboardSummary: bodyText,
      dashboardScreenshot: '{shot_dashboard}'
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_dashboard}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      errorScreenshot: '{shot_dashboard}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    ftl_cfg = json.dumps(
        {
            "loginId": final_login_id,
            "temporaryPassword": first_login_info["temporaryPassword"],
            "newPassword": new_password,
        }
    )
    ftl_step = await _run_playwright_js(js_first_login, {"EP_FTL_CFG": ftl_cfg}, timeout_s=300)
    if ftl_step.get("status") != "ok":
        return {
            "status": "error",
            "stage": "first_time_login_password_change",
            "companyName": company_name,
            "loginId": final_login_id,
            "temporaryPassword": first_login_info["temporaryPassword"],
            "activationKey": activation_info["activationKey"],
            "details": ftl_step,
        }

    result_payload: dict[str, Any] = {
        "status": "ok",
        "environment": norm_env,
        "companyName": company_name,
        "mailbox": activation_info.get("mailbox") or email_address,
        "loginId": final_login_id,
        "newPassword": new_password,
        "activationKey": activation_info["activationKey"],
        "temporaryPassword": first_login_info["temporaryPassword"],
        "ackSummary": act_step.get("ackSummary"),
        "dashboardUrl": ftl_step.get("dashboardUrl"),
        "dashboardSummary": ftl_step.get("dashboardSummary"),
        "screenshots": {
            "activationAck": shot_activate,
            "dashboard": shot_dashboard,
        },
    }
    if auto_complete_mof_steps:
        mof_res = await complete_mof_account_post_login_live(
            login_id=final_login_id,
            password=new_password,
            company_name=company_name,
            email=email_address,
            reg_no=reg_no,
            approve_with_officers=True,
            complete_virtual_cert=True,
            environment=norm_env,
            headless=headless,
        )
        result_payload["mofCompletion"] = mof_res
    return result_payload


@mcp.tool()
async def register_supplier_account_live(
    account_type: str = "MOF",
    supplier_type: str = "Contractor",
    business_type: str = "Business Registration in Sabah (partnership)",
    company_name: str = "",
    state: str = "SABAH",
    district: str = "BEAUFORT",
    city: str = "BEAUFORT",
    local_authority: str = "Majlis Perbandaran Tawau",
    email: str = "testingredmagic@gmail.com",
    environment: str = "UAT",
    submit_final: bool = True,
    auto_activate_via_email: bool = True,
    auto_complete_mof_steps: bool = True,
    new_password: str = "P@ssw0rd1234",
    headless: bool = False,
) -> dict[str, Any]:
    """Registers a Basic or MOF Supplier Account and optionally activates + completes post-login MOF steps in 1 uninterrupted step.

    Args:
        account_type: 'MOF' or 'Basic'.
        supplier_type: 'Contractor' or 'Consultant' (used when account_type is 'MOF').
        business_type: Business Type label, e.g. 'Business Registration in Sabah (Sole-Proprietorship)' or 'Business Registration in Sabah (partnership)'.
        company_name: Optional company name; auto-generated with timestamp if empty.
        state: State name, e.g. 'SABAH' or 'SARAWAK'.
        district: District matching the selected state, e.g. 'BEAUFORT'.
        city: City matching the selected district, e.g. 'BEAUFORT'.
        local_authority: Local authority for Sabah/Sarawak, e.g. 'Majlis Perbandaran Tawau'.
        email: Pollable non-Yahoo email address (e.g. 'testingredmagic@gmail.com').
        environment: 'UAT' or 'SIT'.
        submit_final: If True, clicks Submit -> T&C Proceed -> Final Submit; if False, stops at Admin page screenshot.
        auto_activate_via_email: If True (and submit_final=True), reads the Gmail activation & first-login emails, activates the account, sets new_password, and logs into the dashboard.
        auto_complete_mof_steps: If True (for MOF accounts when auto_activate_via_email=True), also runs Declare Application, Pay Processing Fee, Officer Approval, Pay Registration Fee, and View Virtual Certificate.
        new_password: Password to set during first-time login when auto_activate_via_email=True.
        headless: Run headless if True; visible browser window if False.
    """
    norm_env = "SIT" if "sit" in (environment or "").lower() else "UAT"
    base_url = _base_url(norm_env)

    norm_account_type = "Basic" if "basic" in (account_type or "").lower() else "MOF"
    norm_supplier_type = "Consultant" if "consult" in (supplier_type or "").lower() else "Contractor"

    bt = (business_type or "").lower()
    if "sabah" in bt and "sole" in bt:
        norm_business_type = "Business Registration in Sabah (Sole-Proprietorship)"
    elif "sabah" in bt:
        norm_business_type = "Business Registration in Sabah (partnership)"
    elif "sarawak" in bt and "sole" in bt:
        norm_business_type = "Business Registration in Sarawak (Sole-Proprietorship)"
    elif "sarawak" in bt:
        norm_business_type = "Business Registration in Sarawak (partnership)"
    elif "rob" in bt and "sole" in bt:
        norm_business_type = "ROB - Sole-Proprietorship"
    elif "rob" in bt:
        norm_business_type = "ROB - Partnership"
    elif "sdn" in bt:
        norm_business_type = "ROC - Sdn Bhd"
    elif "roc" in bt or "bhd" in bt:
        norm_business_type = "ROC - Bhd"
    else:
        norm_business_type = business_type or "Business Registration in Sabah (partnership)"

    ts_tag = datetime.now().strftime("%Y%m%d%H%M%S")
    final_company = company_name.strip() or f"ABC Tech {ts_tag}"
    reg_no = f"{random.randint(10000000, 99999999)}-{random.choice(string.ascii_uppercase)}"
    owner_ic = _random_ic()

    shot_page1 = str((_SCREENSHOT_DIR / f"register_page1_{ts_tag}.png").resolve()).replace("\\", "/")
    shot_admin = str((_SCREENSHOT_DIR / f"register_admin_{ts_tag}.png").resolve()).replace("\\", "/")
    shot_result = str((_SCREENSHOT_DIR / f"register_result_{ts_tag}.png").resolve()).replace("\\", "/")

    js = f"""
const {{ chromium }} = require('{_PLAYWRIGHT_MODULE}');
{_JS_TIMEOUT_RETRY_HELPERS}
const P = '_onlineRegistration_WAR_NGePportlet_:form:';

function normText(s) {{
  return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}}

async function waitCascade(page) {{
  await page.waitForSelector('.ui-blockui:visible, .ui-widget-overlay:visible', {{ state: 'hidden', timeout: 25000 }}).catch(() => {{}});
  await page.waitForLoadState('networkidle').catch(() => {{}});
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
  const browser = await chromium.launch({{ headless: {'true' if headless else 'false'} }});
  const context = await browser.newContext({{ viewport: {{ width: 1400, height: 900 }} }});
  const page = await context.newPage();
  const cfg = JSON.parse(process.env.EP_REG_CFG);
  try {{
    // Switch portal session language to English on /home, dismissing any announcement modal
    await safeGoto(page, '{base_url}/home', 2, 60000);
    await dismissModalsAndOverlays(page);
    if (await page.locator('[id="_82_languageId"]').isVisible().catch(() => false)) {{
      await page.locator('[id="_82_languageId"]').selectOption('en_US');
      await page.waitForTimeout(2500);
    }}

    // Navigate directly to /online-registration so /home modals cannot block navigation
    await safeGoto(page, '{base_url}/online-registration', 2, 60000);
    await dismissModalsAndOverlays(page);

    // Step 1 (Account Type) & Step 2 (Terms & Conditions) with retry loop up to 3 attempts
    const busTypeDiv = page.locator('div[id$="busTypeId"]');
    for (let attempt = 1; attempt <= 3; attempt++) {{
      try {{
        if (await busTypeDiv.isVisible().catch(() => false)) break;

        // Step 1: Account Type radio (if visible)
        const mofRadioText = page.getByText('MOF Account', {{ exact: true }}).first();
        const anyRadio = page.locator('.ui-radiobutton-box').first();
        if (await anyRadio.isVisible().catch(() => false)) {{
          if (cfg.accountType.toUpperCase() === 'MOF') {{
            if (await mofRadioText.isVisible().catch(() => false)) {{
              await mofRadioText.click();
            }} else {{
              await page.locator('.ui-radiobutton-box').nth(1).click();
            }}
          }} else {{
            await page.locator('.ui-radiobutton-box').first().click();
          }}
          await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click({{ timeout: 10000 }});
        }}

        // Step 2: Terms & Conditions checkbox
        const tncBox = page.locator(`[id="${{P}}chkTcId"] .ui-chkbox-box, .ui-chkbox-box`).first();
        await tncBox.waitFor({{ state: 'visible', timeout: 15000 }});
        await tncBox.click();
        await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click({{ timeout: 10000 }});

        await Promise.race([
          busTypeDiv.waitFor({{ state: 'visible', timeout: 12000 }}),
          page.waitForLoadState('networkidle', {{ timeout: 12000 }}),
        ]);
        await busTypeDiv.waitFor({{ state: 'visible', timeout: 15000 }});
        break;
      }} catch (stepErr) {{
        if (await busTypeDiv.isVisible().catch(() => false)) break;
        if (attempt === 3) throw stepErr;
        await page.goto('{base_url}/online-registration', {{ timeout: 35000 }});
        await page.waitForLoadState('networkidle').catch(() => {{}});
      }}
    }}

    // Step 3: Supplier Type (MOF) & Business Type
    if (cfg.accountType.toUpperCase() === 'MOF') {{
      await selectPfDropdown(page, 'suppTypeId', cfg.supplierType, false, 1);
    }}
    const selectedBusinessType = await selectPfDropdown(page, 'busTypeId', cfg.businessType, true, 1);

    // Handle SSM intermediate page if Company Name is not yet visible
    if (!(await page.locator(`[id="${{P}}companyNameId"]`).isVisible().catch(() => false))) {{
      await page.locator(`[id="${{P}}regNo"]`).fill(cfg.regNo);
      await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click();
      await page.waitForLoadState('networkidle').catch(() => {{}});
    }}

    // Step 4: Company Information
    await page.locator(`[id="${{P}}companyNameId"]`).waitFor({{ state: 'visible', timeout: 20000 }});
    await page.locator(`[id="${{P}}companyNameId"]`).fill(cfg.companyName);
    await pickDate(page, page.locator(`[id="${{P}}estDateCalId"] button.ui-datepicker-trigger`), 4, 2024, 15);
    await page.locator(`[id="${{P}}regNo"]`).fill(cfg.regNo);
    await page.locator(`[id="${{P}}compAdd1"]`).fill('No. 12, Taman Automasi');

    // Cascade: State -> (Division for Sarawak) -> District -> City -> Local Authority (if visible)
    await selectPfDropdown(page, 'busState', cfg.state, true, 1);
    if (cfg.state.toUpperCase() === 'SARAWAK' && await page.locator('div[id$="busDivision"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'busDivision', 'KUCHING', true, 1);
    }}
    await selectPfDropdown(page, 'busDistrict', cfg.district, true, 1);
    await selectPfDropdown(page, 'busCity', cfg.city, true, 1);
    if (await page.locator('div[id$="localAuthorityId"]').isVisible().catch(() => false)) {{
      await selectPfDropdown(page, 'localAuthorityId', cfg.localAuthority, true, 1);
    }}

    // Map coordinates (enable & fill)
    await page.$eval('input[name*="gmapInput:plat"]', el => el.removeAttribute('disabled')).catch(() => {{}});
    await page.fill('input[name*="gmapInput:plat"]', '5.980408').catch(() => {{}});
    await page.$$eval('input[name*="gmapInput:pl"]', els => els.forEach(el => el.removeAttribute('disabled'))).catch(() => {{}});
    await page.fill('input[name*="gmapInput:plng"]', '116.073457').catch(() => {{}});

    await page.locator(`[id="${{P}}compPostCodeMy"]`).fill('88000');
    await page.locator(`[id="${{P}}telNoId:areaCodeCompId"]`).fill('088');
    await page.locator(`[id="${{P}}telNoId:phoneNoCompId"]`).fill('1234567');

    // Business Network (Contractor only)
    if (cfg.accountType.toUpperCase() === 'MOF' && cfg.supplierType.toLowerCase() === 'contractor') {{
      const bnBox = page.locator('fieldset, div.ui-panel', {{ hasText: /Business Network/i }}).locator('.ui-chkbox-box').first();
      if (await bnBox.isVisible().catch(() => false)) {{
        await bnBox.scrollIntoViewIfNeeded();
        await bnBox.click();
      }}
    }}

    // Owner Info
    const ownerRow = page.locator('[id$="tableOwner_data"] tr[data-ri="0"]');
    await ownerRow.locator('input.ui-inputtext[type="text"]').first().fill('Pengarah Ujian');
    await ownerRow.locator('input.ui-inputtext[type="text"]').nth(1).fill(cfg.ownerIc);
    const ownerEquityBox = ownerRow.locator('.ui-chkbox-box').last();
    if (await ownerEquityBox.isVisible().catch(() => false)) {{
      await ownerEquityBox.click().catch(() => {{}});
    }}

    // Nature of Business (first row)
    await page.locator(`[id="${{P}}busiNatureId:busiNatureIdlovBtn"]`).click();
    const nobRow = page.locator('.ui-dialog:visible tbody[id$="_data"] tr[data-ri="0"] .ui-chkbox-box').first();
    await nobRow.waitFor({{ state: 'visible', timeout: 15000 }});
    await nobRow.click();
    await page.getByRole('button', {{ name: 'Select' }}).click();
    await waitCascade(page);

    // Bank Info
    await page.locator(`[id="${{P}}addBnkBtnId"]`).click();
    await selectPfDropdown(page, 'bankInfoId:0:bankNameId', 'AGROBANK', false, 1);
    await waitCascade(page);
    const accInput = page.locator(`[id="${{P}}bankInfoId:0:bankAccNoId"]`);
    await accInput.waitFor({{ state: 'visible', timeout: 15000 }});
    await accInput.click();
    await accInput.fill('');
    await accInput.pressSequentially('1234567890', {{ delay: 40 }});

    // Professional Body (Consultant only)
    if (cfg.accountType.toUpperCase() === 'MOF' && cfg.supplierType.toLowerCase() === 'consultant') {{
      const addProf = page.getByRole('button', {{ name: 'Add' }}).nth(2);
      if (await addProf.isVisible().catch(() => false)) {{
        await addProf.click();
        await waitCascade(page);
        await selectPfDropdown(page, 'profBodyId:0:profBodyName', 'Audit Test Professional', false, 1);
        await page.locator(`[id="${{P}}profBodyId:0:assocBodyRegNoId"]`).fill('12437654');
        await pickDate(page, page.locator(`[id="${{P}}profBodyId:0:assocBodyExpDateId"] button.ui-datepicker-trigger`), 11, 2027, 31);
      }}
    }}

    await page.screenshot({{ path: '{shot_page1}', fullPage: true }});

    // Next -> Supplier Administrator Page
    await page.getByRole('button', {{ name: /^(Next|Seterusnya)$/i }}).click();
    await page.locator('td:has-text("supplier administrator same as owner"), tr:has-text("supplier administrator same as owner")').first().waitFor({{ state: 'visible', timeout: 25000 }});

    await page.locator('td:has-text("supplier administrator same as owner") .ui-chkbox-box, tr:has-text("supplier administrator same as owner") .ui-chkbox-box').first().click();
    await page.waitForTimeout(1500);
    await waitCascade(page);

    const adminFullName = page.locator(`[id="${{P}}fullName"]`);
    if (!(await adminFullName.inputValue().catch(() => '')).trim()) {{
      await adminFullName.fill('Pengarah Ujian');
    }}
    const adminIdNo = page.locator(`[id="${{P}}txtIdNumber1"]`);
    if (!(await adminIdNo.inputValue().catch(() => '')).trim()) {{
      await adminIdNo.fill(cfg.ownerIc);
    }}
    const eqRoleBox = page.locator('td span:has-text("Equity Owner"), label:has-text("Equity Owner")').first().locator('xpath=preceding::div[contains(@class,"ui-chkbox-box")][1]');
    if (await eqRoleBox.isVisible().catch(() => false)) {{
      const isChecked = await eqRoleBox.evaluate(el => el.classList.contains('ui-state-active') || !!el.querySelector('.ui-icon-check')).catch(() => false);
      if (!isChecked) await eqRoleBox.click().catch(() => {{}});
    }}

    await selectPfDropdown(page, 'salutationId', 'Bintara Kanan', false, 1);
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
    await selectPfDropdown(page, 'cmbPermDistrict', cfg.district, true, 1);
    await selectPfDropdown(page, 'cmbPermCity', cfg.city, true, 1);

    await page.locator(`[id="${{P}}txtMobileNoId:areaCodeCompId"]`).fill('012');
    await page.locator(`[id="${{P}}txtMobileNoId:phoneNoCompId"]`).fill('1234567');
    await page.locator(`[id="${{P}}txtPermPostcodeMy"]`).fill('88000');
    await page.locator('[id$="usrEmail"]').fill(cfg.email);
    await page.locator('[id$="conEmail"]').fill(cfg.email);

    const sameAddrBox = page.locator(`[id="${{P}}chkAddMode"] .ui-chkbox-box, tr:has-text("Same as above") .ui-chkbox-box`).first();
    if (await sameAddrBox.isVisible().catch(() => false)) {{
      await sameAddrBox.click();
      await waitCascade(page);
    }}

    if (!(await adminFullName.inputValue().catch(() => '')).trim()) await adminFullName.fill('Pengarah Ujian');
    if (!(await adminIdNo.inputValue().catch(() => '')).trim()) await adminIdNo.fill(cfg.ownerIc);

    await page.screenshot({{ path: '{shot_admin}', fullPage: true }});

    let finalMessage = 'Stopped before final submit (submit_final=false).';
    if (cfg.submitFinal) {{
      await page.getByRole('button', {{ name: 'Submit' }}).click();
      const tncDialog = page.locator('.ui-dialog:visible').last();
      await tncDialog.waitFor({{ state: 'visible', timeout: 15000 }});
      const tncAgree = tncDialog.locator('.ui-chkbox-box').first();
      await tncAgree.waitFor({{ state: 'visible', timeout: 10000 }});
      await tncAgree.click();
      const proceedBtn = tncDialog.getByRole('button', {{ name: /Proceed|Seterusnya/i }}).first();
      await proceedBtn.waitFor({{ state: 'visible', timeout: 10000 }});
      await proceedBtn.click({{ timeout: 20000 }});
      await page.waitForTimeout(1500);
      const finalSubmitBtn = page.getByRole('button', {{ name: /^(Submit|Serah)$/i }}).first();
      if (await finalSubmitBtn.isVisible().catch(() => false)) {{
        await finalSubmitBtn.click({{ timeout: 20000, force: true }}).catch(() => {{}});
      }}
      await page.waitForTimeout(5000);
      await page.waitForLoadState('networkidle').catch(() => {{}});
      await page.screenshot({{ path: '{shot_result}', fullPage: true }});
      finalMessage = (await page.locator('body').innerText()).split('\\n').map(l => l.trim()).filter(l =>
        /accepted|application|activation|error|invalid|mandatory/i.test(l)
      ).slice(0, 15).join(' | ');
    }}

    console.log(JSON.stringify({{
      status: 'ok',
      environment: cfg.environment,
      accountType: cfg.accountType,
      supplierType: cfg.supplierType,
      businessType: selectedBusinessType || cfg.businessType,
      companyName: cfg.companyName,
      regNo: cfg.regNo,
      ownerIc: cfg.ownerIc,
      email: cfg.email,
      submitted: cfg.submitFinal,
      resultSummary: finalMessage,
      screenshots: {{ page1: '{shot_page1}', admin: '{shot_admin}', result: cfg.submitFinal ? '{shot_result}' : null }}
    }}));
  }} catch (err) {{
    await page.screenshot({{ path: '{shot_result}', fullPage: true }}).catch(() => {{}});
    console.log(JSON.stringify({{
      status: 'error',
      error: err.message,
      url: page.url(),
      companyName: cfg.companyName,
      regNo: cfg.regNo,
      errorScreenshot: '{shot_result}'
    }}));
    process.exitCode = 1;
  }} finally {{
    await browser.close();
  }}
}})();
"""
    cfg = json.dumps(
        {
            "environment": norm_env,
            "accountType": norm_account_type,
            "supplierType": norm_supplier_type,
            "businessType": norm_business_type,
            "companyName": final_company,
            "regNo": reg_no,
            "ownerIc": owner_ic,
            "state": state,
            "district": district,
            "city": city,
            "localAuthority": local_authority,
            "email": email,
            "submitFinal": submit_final,
        }
    )
    reg_res = await _run_playwright_js(js, {"EP_REG_CFG": cfg}, timeout_s=360)
    if reg_res.get("status") == "ok" and submit_final and auto_activate_via_email:
        activation_res = await activate_supplier_account_from_email_live(
            company_name=final_company,
            login_id=owner_ic,
            email_address=email,
            new_password=new_password,
            environment=norm_env,
            auto_complete_mof_steps=auto_complete_mof_steps,
            reg_no=reg_no,
            headless=headless,
        )
        reg_res["activation"] = activation_res
        if activation_res.get("status") == "ok":
            reg_res["loginId"] = activation_res["loginId"]
            reg_res["password"] = activation_res["newPassword"]
            reg_res["dashboardUrl"] = activation_res["dashboardUrl"]
    return reg_res


if __name__ == "__main__":
    mcp.run(transport="stdio")

