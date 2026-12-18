"""Custom ADK Web UI launcher with a built-in Account Builder toolbar.

Serves the official Google ADK Dev UI (`http://127.0.0.1:8000/dev-ui/`) untouched
and injects a sleek, collapsible dark-mode "Account Builder" overlay panel via
FastAPI middleware (zero changes to `.venv` packages).

Run with:
    .venv\\Scripts\\python.exe run_adk_ui.py
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


PHOENIX_TRACER_PROVIDER = None
PHOENIX_ENDPOINT = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://127.0.0.1:6006/v1/traces")


def _init_phoenix_tracing() -> str | None:
    """Wire Google ADK into local Arize Phoenix via OpenInference (no-op if disabled).

    MUST run BEFORE importing `google.adk` so ADK binds to Phoenix's TracerProvider.
    """
    global PHOENIX_TRACER_PROVIDER
    if os.getenv("PHOENIX_ENABLED", "1").strip().lower() in ("0", "false", "no", "off"):
        return None
    # Ensure local OTLP trace export bypasses any corporate/system HTTP proxy
    no_proxy = os.environ.get("NO_PROXY", "")
    for host in ("127.0.0.1", "localhost"):
        if host not in no_proxy:
            no_proxy = f"{no_proxy},{host}" if no_proxy else host
    os.environ["NO_PROXY"] = no_proxy
    os.environ["no_proxy"] = no_proxy

    endpoint = PHOENIX_ENDPOINT
    project_name = os.getenv("PHOENIX_PROJECT_NAME", "eperolehan-adk")
    try:
        from openinference.instrumentation.google_adk import GoogleADKInstrumentor
        from phoenix.otel import register

        tracer_provider = register(
            project_name=project_name,
            endpoint=endpoint,
            auto_instrument=False,
            batch=False,
        )
        PHOENIX_TRACER_PROVIDER = tracer_provider
        GoogleADKInstrumentor().instrument(tracer_provider=tracer_provider)
        return endpoint.replace("/v1/traces", "")
    except Exception as exc:
        print(f"[Phoenix] Tracing not enabled ({exc})")
        return None


def _reattach_phoenix_exporter() -> None:
    """Re-attach a filtered Phoenix SpanProcessor AFTER get_fast_api_app().

    1. Phoenix's TracerProvider replaces its default SpanProcessor on the first
       external `add_span_processor()` call (which ADK's `get_fast_api_app()`
       makes for its Dev UI trace viewer). Re-attaching keeps BOTH working.
    2. Filters out noisy FastAPI HTTP polling spans (`GET /config/telemetry`,
       `GET /list-apps`, `fastapi.*`, etc.) so 1 top-level row in Phoenix =
       1 clean agent run (`invocation [account_creation_agent]`).
    """
    if PHOENIX_TRACER_PROVIDER is None:
        return
    try:
        from phoenix.otel import HTTPSpanExporter, SimpleSpanProcessor

        class _AdkOnlySpanProcessor(SimpleSpanProcessor):
            _NOISE_PREFIXES = (
                "GET ",
                "POST ",
                "PUT ",
                "DELETE ",
                "OPTIONS ",
                "HEAD ",
                "fastapi.",
            )

            def on_end(self, span) -> None:
                name = getattr(span, "name", "") or ""
                attrs = getattr(span, "attributes", None) or {}
                has_oi_kind = "openinference.span.kind" in attrs
                if not has_oi_kind and name.startswith(self._NOISE_PREFIXES):
                    return
                super().on_end(span)

        PHOENIX_TRACER_PROVIDER.add_span_processor(
            _AdkOnlySpanProcessor(HTTPSpanExporter(endpoint=PHOENIX_ENDPOINT))
        )
    except Exception as exc:
        print(f"[Phoenix] Failed to re-attach span exporter ({exc})")


PHOENIX_UI_URL = _init_phoenix_tracing()

import uvicorn
from fastapi import Request
from fastapi.responses import Response
from google.adk.cli.fast_api import get_fast_api_app

ACCOUNT_BUILDER_JS = r"""
(function () {
  if (window.__EP_ACCOUNT_BUILDER_LOADED__) return;
  window.__EP_ACCOUNT_BUILDER_LOADED__ = true;

  const BUSINESS_TYPES = [
    { key: "sabah_partnership", label: "Business Registration in Sabah (partnership)", region: "sabah", basic: true, contractor: true, consultant: true },
    { key: "sabah_sole", label: "Business Registration in Sabah (Sole-Proprietorship)", region: "sabah", basic: true, contractor: true, consultant: true },
    { key: "sarawak_partnership", label: "Business Registration in Sarawak (partnership)", region: "sarawak", basic: true, contractor: true, consultant: true },
    { key: "sarawak_sole", label: "Business Registration in Sarawak (Sole-Proprietorship)", region: "sarawak", basic: true, contractor: true, consultant: true },
    { key: "rob_partnership", label: "ROB - Partnership", region: "peninsular", basic: true, contractor: true, consultant: true },
    { key: "rob_sole", label: "ROB - Sole-Proprietorship", region: "peninsular", basic: true, contractor: true, consultant: true },
    { key: "roc_bhd", label: "ROC - Bhd", region: "peninsular", basic: true, contractor: true, consultant: true },
    { key: "roc_sdn_bhd", label: "ROC - Sdn Bhd", region: "peninsular", basic: true, contractor: true, consultant: true },
    { key: "llp", label: "Limited Liability Partnership (LLP)", region: "peninsular", basic: true, contractor: true, consultant: true },
    { key: "cooperative", label: "Cooperative (Registered with SKM)", region: "peninsular", basic: true, contractor: true, consultant: false },
    { key: "society", label: "Society", region: "peninsular", basic: true, contractor: true, consultant: false },
    { key: "ros", label: "ROS - Organization (Registered with JPPM)", region: "peninsular", basic: true, contractor: true, consultant: false },
    { key: "organization", label: "Organization (Others)", region: "peninsular", basic: true, contractor: true, consultant: false },
    { key: "individual", label: "Individual", region: "peninsular", basic: true, contractor: false, consultant: false },
    { key: "professional_body", label: "Professional Body", region: "peninsular", basic: false, contractor: false, consultant: true },
  ];

  const STATES = [
    { val: "", label: "Auto (Default)" },
    { val: "JOHOR", label: "Johor" },
    { val: "KEDAH", label: "Kedah" },
    { val: "KELANTAN", label: "Kelantan" },
    { val: "MELAKA", label: "Melaka" },
    { val: "NEGERI SEMBILAN", label: "N. Sembilan" },
    { val: "PAHANG", label: "Pahang" },
    { val: "PERAK", label: "Perak" },
    { val: "PERLIS", label: "Perlis" },
    { val: "PULAU PINANG", label: "P. Pinang" },
    { val: "SABAH", label: "Sabah" },
    { val: "SARAWAK", label: "Sarawak" },
    { val: "SELANGOR", label: "Selangor" },
    { val: "TERENGGANU", label: "Terengganu" },
    { val: "WILAYAH PERSEKUTUAN KUALA LUMPUR", label: "W.P. KL" },
  ];

  const style = document.createElement("style");
  style.textContent = `
    #ep-ab-toggle {
      position: fixed;
      top: 7px;
      right: 60px;
      z-index: 99999;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 34px;
      padding: 0 14px;
      border-radius: 999px;
      border: 1px solid #3c4043;
      background: #1e293b;
      color: #d1e4ff;
      font-family: 'Google Sans', Roboto, sans-serif;
      font-size: 13px;
      font-weight: 500;
      cursor: pointer;
      box-shadow: 0 2px 8px rgba(0,0,0,0.4);
      transition: all 0.15s ease;
    }
    #ep-ab-toggle:hover {
      background: #004b8d;
      border-color: #7cc4ff;
      color: #ffffff;
    }
    #ep-ab-toggle.active {
      background: #004b8d;
      border-color: #7cc4ff;
      color: #ffffff;
    }
    #ep-ab-panel {
      position: fixed;
      top: 52px;
      right: 16px;
      width: 700px;
      max-width: calc(100vw - 32px);
      max-height: calc(100vh - 68px);
      overflow-y: auto;
      z-index: 99998;
      background: #1b1c1d;
      border: 1px solid #3c4043;
      border-radius: 14px;
      box-shadow: 0 12px 36px rgba(0,0,0,0.65);
      color: #e8eaed;
      font-family: 'Google Sans', Roboto, sans-serif;
      padding: 14px 16px;
      display: none;
    }
    #ep-ab-panel.open { display: block; }
    .ep-ab-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
      padding-bottom: 8px;
      border-bottom: 1px solid #2e3033;
    }
    .ep-ab-title {
      font-size: 14px;
      font-weight: 600;
      color: #7cc4ff;
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .ep-ab-badge {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: #263238;
      color: #90caf9;
      font-weight: 500;
    }
    .ep-ab-close {
      background: transparent;
      border: none;
      color: #9aa0a6;
      font-size: 18px;
      cursor: pointer;
      padding: 2px 6px;
      border-radius: 6px;
    }
    .ep-ab-close:hover { background: #2e3033; color: #fff; }
    .ep-ab-row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px 12px;
      margin-bottom: 10px;
    }
    .ep-ab-row.full { grid-template-columns: 1fr; }
    .ep-ab-field label {
      display: block;
      font-size: 11.5px;
      font-weight: 500;
      color: #bdc1c6;
      margin-bottom: 5px;
    }
    .ep-ab-req { color: #f28b82; margin-left: 2px; }
    .ep-ab-pills {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .ep-ab-pill {
      flex: 1;
      min-width: 96px;
      padding: 7px 10px;
      border-radius: 8px;
      border: 1px solid #3c4043;
      background: #252628;
      color: #d2d5d9;
      font-size: 12.5px;
      font-weight: 500;
      cursor: pointer;
      text-align: center;
      transition: all 0.12s ease;
      user-select: none;
    }
    .ep-ab-pill:hover { border-color: #7cc4ff; }
    .ep-ab-pill.selected {
      background: #004b8d;
      border-color: #7cc4ff;
      color: #ffffff;
    }
    .ep-ab-input-wrap {
      display: flex;
      gap: 6px;
    }
    .ep-ab-input, .ep-ab-select {
      width: 100%;
      box-sizing: border-box;
      padding: 7px 10px;
      border-radius: 8px;
      border: 1px solid #3c4043;
      background: #121314;
      color: #e8eaed;
      font-size: 12.5px;
      font-family: inherit;
      outline: none;
    }
    .ep-ab-input:focus, .ep-ab-select:focus {
      border-color: #7cc4ff;
    }
    .ep-ab-input:disabled, .ep-ab-select:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }
    .ep-ab-input.invalid {
      border-color: #f28b82;
      box-shadow: 0 0 0 1px rgba(242, 139, 130, 0.4);
    }
    .ep-ab-mini-btn {
      white-space: nowrap;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid #3c4043;
      background: #252628;
      color: #bdc1c6;
      font-size: 12px;
      cursor: pointer;
    }
    .ep-ab-mini-btn:hover { border-color: #7cc4ff; color: #fff; }
    .ep-ab-radio-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 6px;
    }
    .ep-ab-state-grid {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 5px;
    }
    .ep-ab-radio-opt.disabled {
      opacity: 0.45;
      pointer-events: none;
    }
    .ep-ab-radio-opt {
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 6px 8px;
      border-radius: 8px;
      border: 1px solid #3c4043;
      background: #252628;
      color: #d2d5d9;
      font-size: 11.5px;
      cursor: pointer;
      user-select: none;
      transition: all 0.12s ease;
    }
    .ep-ab-radio-opt:hover { border-color: #7cc4ff; }
    .ep-ab-radio-opt:has(input:checked) {
      background: #004b8d;
      border-color: #7cc4ff;
      color: #ffffff;
    }
    .ep-ab-radio-opt input { accent-color: #7cc4ff; cursor: pointer; margin: 0; }
    .ep-ab-checks {
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      margin: 8px 0 10px;
      padding: 8px 10px;
      border-radius: 8px;
      background: #222325;
      font-size: 12.5px;
    }
    .ep-ab-check-lbl {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      cursor: pointer;
      color: #d2d5d9;
      user-select: none;
    }
    .ep-ab-check-lbl input { accent-color: #7cc4ff; cursor: pointer; }
    .ep-ab-opt-toggle {
      margin-left: auto;
      background: transparent;
      border: none;
      color: #7cc4ff;
      font-size: 12px;
      cursor: pointer;
      padding: 2px 4px;
    }
    .ep-ab-opt-toggle:hover { text-decoration: underline; }
    #ep-ab-opt-box { display: none; margin-bottom: 10px; }
    #ep-ab-opt-box.open { display: grid; }
    .ep-ab-footer {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 6px;
    }
    .ep-ab-status {
      font-size: 11.5px;
      color: #9aa0a6;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      max-width: 340px;
    }
    .ep-ab-status.err { color: #f28b82; }
    .ep-ab-actions { display: flex; gap: 8px; }
    .ep-ab-btn-sec {
      padding: 8px 12px;
      border-radius: 8px;
      border: 1px solid #3c4043;
      background: #252628;
      color: #e8eaed;
      font-size: 12.5px;
      font-weight: 500;
      cursor: pointer;
    }
    .ep-ab-btn-sec:hover { border-color: #7cc4ff; }
    .ep-ab-btn-pri {
      padding: 8px 16px;
      border-radius: 8px;
      border: none;
      background: #7cc4ff;
      color: #003366;
      font-size: 12.5px;
      font-weight: 700;
      cursor: pointer;
    }
    .ep-ab-btn-pri:hover { background: #a8d8ff; }
  `;
  document.head.appendChild(style);

  // Toggle button in top header
  const toggleBtn = document.createElement("button");
  toggleBtn.id = "ep-ab-toggle";
  toggleBtn.type = "button";
  toggleBtn.innerHTML = "<span>&#9889;</span><span>Account Builder</span>";
  document.body.appendChild(toggleBtn);

  // Floating Builder Panel
  const panel = document.createElement("div");
  panel.id = "ep-ab-panel";
  panel.innerHTML = `
    <div class="ep-ab-head">
      <div class="ep-ab-title">
        <span>&#9889; Quick Account Builder</span>
        <span class="ep-ab-badge">Decision-Based &bull; Low API Cost</span>
      </div>
      <button type="button" class="ep-ab-close" id="ep-ab-close-btn" title="Collapse">&times;</button>
    </div>

    <div class="ep-ab-row full">
      <div class="ep-ab-field">
        <label>1. Account Type <span class="ep-ab-req">*</span></label>
        <div class="ep-ab-pills" id="ep-ab-acc-pills">
          <div class="ep-ab-pill" data-val="Basic">&#10003; Basic Account</div>
          <div class="ep-ab-pill selected" data-val="MOF Contractor">&#10003; MOF Contractor</div>
          <div class="ep-ab-pill" data-val="MOF Consultant">&#10003; MOF Consultant</div>
        </div>
      </div>
    </div>

    <div class="ep-ab-row">
      <div class="ep-ab-field">
        <label for="ep-ab-bt">2. Business Type <span class="ep-ab-req">*</span></label>
        <select id="ep-ab-bt" class="ep-ab-select"></select>
      </div>
      <div class="ep-ab-field">
        <label for="ep-ab-ic">3. Username / IC Number <span class="ep-ab-req">*</span></label>
        <div class="ep-ab-input-wrap">
          <input id="ep-ab-ic" class="ep-ab-input" type="text" placeholder="e.g. 040127101447" />
          <button type="button" class="ep-ab-mini-btn" id="ep-ab-rand-ic" title="Generate random 12-digit IC">Random</button>
        </div>
      </div>
    </div>

    <div class="ep-ab-row">
      <div class="ep-ab-field">
        <label for="ep-ab-cat">4. Registration Category Code (Kod Bidang)</label>
        <input id="ep-ab-cat" class="ep-ab-input" type="text" placeholder="Auto-default: 040101 (or e.g. 221501)" />
      </div>
      <div class="ep-ab-field">
        <label>Environment</label>
        <div class="ep-ab-pills" id="ep-ab-env-pills">
          <div class="ep-ab-pill selected" data-val="UAT">UAT</div>
          <div class="ep-ab-pill" data-val="SIT">SIT</div>
        </div>
      </div>
    </div>

    <div class="ep-ab-row">
      <div class="ep-ab-field">
        <label for="ep-ab-comp">Business / Company Name <span style="color:#9aa0a6;font-weight:400;">(Optional)</span></label>
        <input id="ep-ab-comp" class="ep-ab-input" type="text" placeholder="Auto-generated if left blank" />
      </div>
      <div class="ep-ab-field">
        <label for="ep-ab-owner">Account Holder Name <span style="color:#9aa0a6;font-weight:400;">(Optional)</span></label>
        <input id="ep-ab-owner" class="ep-ab-input" type="text" placeholder="Default: Pengarah Ujian" />
      </div>
    </div>

    <div class="ep-ab-row full">
      <div class="ep-ab-field">
        <label>Malaysian State <span style="color:#9aa0a6;font-weight:400;">(Optional &mdash; defaults to Auto if unchanged)</span></label>
        <div class="ep-ab-state-grid" id="ep-ab-my-state-radios"></div>
      </div>
    </div>

    <div class="ep-ab-row full">
      <div class="ep-ab-field">
        <label>Account Stage <span style="color:#9aa0a6;font-weight:400;">(Optional &mdash; defaults to Full Active if unchanged)</span></label>
        <div class="ep-ab-radio-grid" id="ep-ab-state-radios">
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="" checked /><span>Full Active (Default)</span></label>
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="registered" /><span>Registered Only</span></label>
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="activated" /><span>Activated Only</span></label>
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="declared" /><span>Pending MOF Approval</span></label>
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="mof_approved" /><span>Pending Reg Fee</span></label>
          <label class="ep-ab-radio-opt"><input type="radio" name="ep-ab-target-state" value="pending_softcert" /><span>Pending SoftCert</span></label>
        </div>
      </div>
    </div>

    <div class="ep-ab-checks">
      <label class="ep-ab-check-lbl">
        <input type="checkbox" id="ep-ab-headed" checked />
        Show Browser Window
      </label>
      <label class="ep-ab-check-lbl">
        <input type="checkbox" id="ep-ab-digicert" checked />
        Auto Digicert PIN Enrolment
      </label>
    </div>

    <div class="ep-ab-footer">
      <div class="ep-ab-status" id="ep-ab-status">Ready &bull; Sends straight into ADK chat below</div>
      <div class="ep-ab-actions">
        <button type="button" class="ep-ab-btn-sec" id="ep-ab-fill-only">Fill Chat Only</button>
        <button type="button" class="ep-ab-btn-pri" id="ep-ab-submit">&#9654; Create Account</button>
      </div>
    </div>
  `;
  document.body.appendChild(panel);

  // Populate dropdowns
  const btSel = document.getElementById("ep-ab-bt");
  BUSINESS_TYPES.forEach((b) => {
    const opt = document.createElement("option");
    opt.value = b.label;
    opt.dataset.region = b.region;
    opt.textContent = b.label;
    btSel.appendChild(opt);
  });
  btSel.value = "ROC - Sdn Bhd";

  const myStateBox = document.getElementById("ep-ab-my-state-radios");
  STATES.forEach((s, idx) => {
    const lbl = document.createElement("label");
    lbl.className = "ep-ab-radio-opt";
    lbl.innerHTML = `<input type="radio" name="ep-ab-my-state" value="${s.val}" ${idx === 0 ? "checked" : ""} /><span>${s.label}</span>`;
    myStateBox.appendChild(lbl);
  });

  function getSelectedMyState() {
    const el = document.querySelector('input[name="ep-ab-my-state"]:checked');
    return el ? el.value.trim() : "";
  }

  function setSelectedMyState(val, locked) {
    document.querySelectorAll('#ep-ab-my-state-radios .ep-ab-radio-opt').forEach((lbl) => {
      const inp = lbl.querySelector('input[type="radio"]');
      if (inp.value === val) inp.checked = true;
      inp.disabled = !!locked && inp.value !== val;
      lbl.classList.toggle("disabled", !!locked && inp.value !== val);
    });
  }

  let selectedAccType = "MOF Contractor";
  let selectedEnv = "UAT";

  const icInput = document.getElementById("ep-ab-ic");
  const catInput = document.getElementById("ep-ab-cat");
  const statusEl = document.getElementById("ep-ab-status");

  function setStatus(msg, isErr) {
    statusEl.textContent = msg;
    statusEl.className = "ep-ab-status" + (isErr ? " err" : "");
  }

  function isBusinessTypeAllowed(b, accType) {
    if (accType === "Basic") return b.basic;
    if (accType === "MOF Consultant") return b.consultant;
    return b.contractor;
  }

  function refreshBusinessTypesDropdown() {
    const prev = btSel.value;
    btSel.innerHTML = "";
    const allowed = BUSINESS_TYPES.filter((b) => isBusinessTypeAllowed(b, selectedAccType, selectedEnv));
    allowed.forEach((b) => {
      const opt = document.createElement("option");
      opt.value = b.label;
      opt.dataset.region = b.region;
      opt.textContent = b.label;
      btSel.appendChild(opt);
    });
    if (allowed.some((b) => b.label === prev)) {
      btSel.value = prev;
    } else if (allowed.some((b) => b.label === "ROC - Sdn Bhd")) {
      btSel.value = "ROC - Sdn Bhd";
    } else if (allowed.length > 0) {
      btSel.value = allowed[0].label;
    }
    syncBusinessTypeStateLock();
  }

  function refreshAccountStateRadios() {
    const allowedStates =
      selectedAccType === "Basic"
        ? new Set(["", "registered", "activated", "pending_softcert"])
        : selectedAccType === "MOF Consultant"
          ? new Set(["", "registered", "activated", "declared", "mof_approved"])
          : new Set(["", "registered", "activated", "declared", "mof_approved", "pending_softcert"]);

    document.querySelectorAll('#ep-ab-state-radios .ep-ab-radio-opt').forEach((lbl) => {
      const inp = lbl.querySelector('input[type="radio"]');
      const ok = allowedStates.has(inp.value);
      lbl.style.display = ok ? "flex" : "none";
      if (!ok && inp.checked) {
        const def = document.querySelector('#ep-ab-state-radios input[value=""]');
        if (def) def.checked = true;
      }
    });
  }

  function syncAccountTypeUI() {
    if (selectedAccType === "Basic") {
      catInput.value = "";
      catInput.disabled = true;
      catInput.placeholder = "N/A (Basic Account does not use Kod Bidang)";
    } else if (selectedAccType === "MOF Consultant") {
      catInput.disabled = false;
      catInput.placeholder = "Auto-default: 340101 (or e.g. 330101)";
    } else {
      catInput.disabled = false;
      catInput.placeholder = "Auto-default: 040101 (or e.g. 221501)";
    }
    refreshBusinessTypesDropdown();
    refreshAccountStateRadios();
  }

  let myStateLocked = false;
  function syncBusinessTypeStateLock() {
    const chosen = BUSINESS_TYPES.find((b) => b.label === btSel.value);
    if (chosen && chosen.region === "sabah") {
      setSelectedMyState("SABAH", true);
      myStateLocked = true;
    } else if (chosen && chosen.region === "sarawak") {
      setSelectedMyState("SARAWAK", true);
      myStateLocked = true;
    } else {
      if (myStateLocked) setSelectedMyState("", false);
      else setSelectedMyState(getSelectedMyState(), false);
      myStateLocked = false;
    }
  }

  document.querySelectorAll("#ep-ab-acc-pills .ep-ab-pill").forEach((el) => {
    el.addEventListener("click", () => {
      document.querySelectorAll("#ep-ab-acc-pills .ep-ab-pill").forEach((x) => x.classList.remove("selected"));
      el.classList.add("selected");
      selectedAccType = el.dataset.val;
      syncAccountTypeUI();
    });
  });

  document.querySelectorAll("#ep-ab-env-pills .ep-ab-pill").forEach((el) => {
    el.addEventListener("click", () => {
      document.querySelectorAll("#ep-ab-env-pills .ep-ab-pill").forEach((x) => x.classList.remove("selected"));
      el.classList.add("selected");
      selectedEnv = el.dataset.val;
      refreshBusinessTypesDropdown();
    });
  });

  btSel.addEventListener("change", syncBusinessTypeStateLock);

  document.getElementById("ep-ab-rand-ic").addEventListener("click", () => {
    const yy = String(85 + Math.floor(Math.random() * 15)).padStart(2, "0");
    const mm = String(1 + Math.floor(Math.random() * 12)).padStart(2, "0");
    const dd = String(1 + Math.floor(Math.random() * 28)).padStart(2, "0");
    const st = String(1 + Math.floor(Math.random() * 14)).padStart(2, "0");
    const tail = String(1000 + Math.floor(Math.random() * 9000));
    icInput.value = yy + mm + dd + st + tail;
    icInput.classList.remove("invalid");
    setStatus("Generated sample IC: " + icInput.value, false);
  });

  function togglePanel(forceOpen) {
    const shouldOpen = typeof forceOpen === "boolean" ? forceOpen : !panel.classList.contains("open");
    panel.classList.toggle("open", shouldOpen);
    toggleBtn.classList.toggle("active", shouldOpen);
  }

  toggleBtn.addEventListener("click", () => togglePanel());
  document.getElementById("ep-ab-close-btn").addEventListener("click", () => togglePanel(false));

  function buildPrompt() {
    const ic = icInput.value.trim().replace(/[\s-]+/g, "");
    if (!ic || ic.length < 6) {
      icInput.classList.add("invalid");
      icInput.focus();
      setStatus("Please enter Username / IC Number (at least 6 chars).", true);
      return null;
    }
    icInput.classList.remove("invalid");

    const parts = [
      `Create a ${selectedAccType} account on ${selectedEnv}:`,
      `- Account Type: ${selectedAccType}`,
      `- Business Type: ${btSel.value}`,
      `- Username / IC Number: ${ic}`,
    ];
    if (selectedAccType !== "Basic") {
      const cat = catInput.value.trim();
      parts.push(`- Category Code: ${cat || (selectedAccType === "MOF Consultant" ? "340101" : "040101")}`);
    }
    const targetStateEl = document.querySelector('input[name="ep-ab-target-state"]:checked');
    const targetStateVal = targetStateEl ? targetStateEl.value.trim() : "";
    if (targetStateVal) parts.push(`- Target State: ${targetStateVal}`);
    const stVal = getSelectedMyState();
    if (stVal) parts.push(`- State: ${stVal}`);
    const compVal = document.getElementById("ep-ab-comp").value.trim();
    if (compVal) parts.push(`- Company Name: ${compVal}`);
    const ownerVal = document.getElementById("ep-ab-owner").value.trim();
    if (ownerVal) parts.push(`- Account Holder / Owner Name: ${ownerVal}`);
    const headed = document.getElementById("ep-ab-headed").checked;
    parts.push(`- Headless: ${headed ? "false" : "true"}`);
    const digicert = document.getElementById("ep-ab-digicert").checked;
    if (!digicert) parts.push(`- Complete Digicert PIN: false`);

    return parts.join("\n");
  }

  function findChatControls() {
    const ta = document.querySelector('textarea.chat-input-box, textarea[placeholder*="Type a message"], textarea');
    const btns = Array.from(document.querySelectorAll("button"));
    const sendBtn = btns.find((b) => (b.innerText || "").trim().toLowerCase() === "send");
    return { ta, sendBtn };
  }

  function dispatchIntoAdkChat(promptText, autoSend) {
    const { ta, sendBtn } = findChatControls();
    if (!ta) {
      // App not selected yet — store pending prompt and navigate to account_creation_agent!
      sessionStorage.setItem("ep_ab_pending_prompt", JSON.stringify({ promptText, autoSend }));
      setStatus("Opening account_creation_agent...", false);
      window.location.href = "/dev-ui/?app=account_creation_agent";
      return;
    }
    ta.focus();
    const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set;
    nativeSetter.call(ta, promptText);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    ta.dispatchEvent(new Event("change", { bubbles: true }));

    if (autoSend) {
      setTimeout(() => {
        const latest = findChatControls();
        if (latest.sendBtn && !latest.sendBtn.disabled) {
          latest.sendBtn.click();
        } else {
          ta.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
        }
        togglePanel(false);
        setStatus("Sent to agent!", false);
      }, 150);
    } else {
      togglePanel(false);
      setStatus("Filled chat box — review & press Send.", false);
    }
  }

  document.getElementById("ep-ab-submit").addEventListener("click", () => {
    const prompt = buildPrompt();
    if (prompt) dispatchIntoAdkChat(prompt, true);
  });

  document.getElementById("ep-ab-fill-only").addEventListener("click", () => {
    const prompt = buildPrompt();
    if (prompt) dispatchIntoAdkChat(prompt, false);
  });

  // Auto-deliver pending prompt after auto-navigating to account_creation_agent
  const pendingRaw = sessionStorage.getItem("ep_ab_pending_prompt");
  if (pendingRaw) {
    try {
      const pending = JSON.parse(pendingRaw);
      let tries = 0;
      const timer = setInterval(() => {
        tries++;
        const { ta } = findChatControls();
        if (ta) {
          clearInterval(timer);
          sessionStorage.removeItem("ep_ab_pending_prompt");
          dispatchIntoAdkChat(pending.promptText, pending.autoSend);
        } else if (tries > 40) {
          clearInterval(timer);
          sessionStorage.removeItem("ep_ab_pending_prompt");
        }
      }, 250);
    } catch {
      sessionStorage.removeItem("ep_ab_pending_prompt");
    }
  }

  // Auto-open panel cleanly if user lands on account_creation_agent with no pending run
  if (window.location.search.includes("app=account_creation_agent") && !pendingRaw) {
    setTimeout(() => togglePanel(true), 600);
  }
  syncAccountTypeUI();
  syncBusinessTypeStateLock();
})();
"""


def create_app():
    app = get_fast_api_app(
        agents_dir=str(PROJECT_ROOT),
        web=True,
        host="127.0.0.1",
        port=8000,
    )
    _reattach_phoenix_exporter()

    @app.get("/account-builder.js")
    async def serve_account_builder_js():
        return Response(
            content=ACCOUNT_BUILDER_JS,
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @app.middleware("http")
    async def inject_account_builder(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        ctype = response.headers.get("content-type", "")
        if (path == "/dev-ui" or path == "/dev-ui/" or path == "/dev-ui/index.html") and "text/html" in ctype:
            chunks = [chunk async for chunk in response.body_iterator]
            body = b"".join(chunks).decode("utf-8", errors="replace")
            snippet = '<script src="/account-builder.js" defer></script></body>'
            if "</body>" in body and "/account-builder.js" not in body:
                body = body.replace("</body>", snippet, 1)
            headers = dict(response.headers)
            headers.pop("content-length", None)
            headers["cache-control"] = "no-store"
            return Response(content=body, status_code=response.status_code, headers=headers, media_type="text/html")
        return response

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("ADK_PORT", "8000"))
    print(f"+----------------------------------------------------------------------+")
    print(f"| ePerolehan ADK Dev UI + Quick Account Builder                        |")
    print(f"| ADK UI:     http://127.0.0.1:{port}/dev-ui/?app=account_creation_agent   |")
    if PHOENIX_UI_URL:
        print(f"| Phoenix UI: {PHOENIX_UI_URL:<56} |")
    print(f"+----------------------------------------------------------------------+")
    uvicorn.run(app, host="127.0.0.1", port=port)
