# ePerolehan ADK Account Creation Agent

A decision-based **Google ADK (`google-adk`)** + **FastMCP** + **Playwright** automation agent for creating **Basic**, **MOF Contractor**, and **MOF Consultant** supplier accounts on ePerolehan (**UAT** & **SIT**) with a built-in **Quick Account Builder** UI, automatic checkpoint resuming, and automated CA SoftCert verification & PIN enrolment.

---

## Architecture

```text
Browser (ADK Dev UI + Quick Account Builder toolbar)
   │  http://127.0.0.1:8000/dev-ui/?app=account_creation_agent
   ▼
run_adk_ui.py                         (FastAPI wrapper injecting Account Builder UI)
   │
   ▼
account_creation_agent/agent.py       (Single Gemini LlmAgent — zero sub-agent transfer overhead)
   │  MCP (stdio)
   ▼
mcp_server/account_decision_mcp.py    (Decision matrix, validator, checkpointing, Phases 1 & 3)
   │  shared helpers
   ▼
mcp_server/eperolehan_mcp_server.py   (Playwright runner, Phase 2 Gmail IMAP, Phase 4 CA portals)
```

---

## Supported Account Types & Flows

| Account Type | Business Types | Pipeline Flow |
|---|---|---|
| **Basic Account** | 14 types (Sabah/Sarawak, ROB, ROC, LLP, Cooperative, Society, ROS, Organization, Individual) | Register → Activate & 1st Login → Upload Catalogue → SoftCert Application → CA Verify & PIN Enrolment |
| **MOF Contractor** | 13 types (Sabah/Sarawak, ROB, ROC, LLP, Cooperative, Society, ROS, Organization) | Register → Activate & 1st Login → Declare + Processing Fee → 3-Stage MOF Officer Approval → Pay Registration Fee → View Virtual Cert → Upload Catalogue → SoftCert Application → CA Verify & PIN Enrolment |
| **MOF Consultant** | 10 types (Sabah/Sarawak, ROB, ROC, LLP, Professional Body) | Register → Activate & 1st Login → Declare (3 sub-tables + 4-tier staff) + Processing Fee → 3-Stage MOF Officer Approval → Pay Registration Fee → View Virtual Cert *(Fully Active — no SoftCert step)* |

### Supported Environments & CA Portals
- **UAT** (`http://ngepuat.eperolehan.com.my`) — PosDigicert KMC-Dev (`kmc-dev.digicert.com.my`)
- **SIT** (`http://ngepsit.eperolehan.com.my`) — MSC Trustgate ePRA (`digitalid.msctrustgate.com/ePRA`)

### Optional Controls in Quick Account Builder
- **Registration Category Code (`Kod Bidang`)**: Auto-defaults (`040101` Contractor, `340101` Consultant, `N/A` Basic) or any custom 6-digit code.
- **Business / Company Name & Account Holder Name**: Optional (auto-defaults if blank).
- **Malaysian State**: Optional radio selection (`Auto` or any of the 14 states; auto-locks Sabah/Sarawak for Sabah/Sarawak business types).
- **Account Stage**: Optional stop-at stage (`Full Active (Default)`, `Registered Only`, `Activated Only`, `Pending MOF Approval`, `Pending Reg Fee`, `Pending SoftCert`).
- **Checkpoint Resume**: Progress is saved per IC in `account_jobs/job_<ic>.json`. Send `<IC> complete this account` to resume from the last completed phase.

---

## Setup (For Anyone Cloning This Repo)

1. **Clone the repo**:
   ```powershell
   git clone https://github.com/ijassahmad/ePerolehan-ADK-Agent.git
   cd ePerolehan-ADK-Agent
   ```

2. **Install Python dependencies**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```

3. **Install Playwright (Node.js required)**:
   ```powershell
   npm install
   npx playwright install chromium
   ```

4. **Configure environment variables**:
   ```powershell
   copy account_creation_agent\.env.example account_creation_agent\.env
   ```
   Open `account_creation_agent\.env` and paste your `GOOGLE_API_KEY` (Gemini API key).

---

## Running the Agent

**Option 1 — One-click launcher (starts server + auto-opens browser):**
Double-click `start_adk.bat` (or run `.\start_adk.bat` in PowerShell).

**Option 2 — PowerShell command:**
```powershell
.\.venv\Scripts\python.exe run_adk_ui.py
```

Then open **http://127.0.0.1:8000/dev-ui/?app=account_creation_agent** and click **⚡ Account Builder** in the top-right bar.
