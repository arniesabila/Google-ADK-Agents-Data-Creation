"""MySQL/MariaDB persistence for the account decision MCP server (XAMPP).

Never raises. stdout is the MCP protocol channel, so everything logs to stderr,
and any DB failure degrades to a no-op so the pipeline keeps running.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import sys
from typing import Any

try:
    import pymysql
    import pymysql.cursors
except ImportError:
    pymysql = None

_PHASE_KEYS = {
    "phase1Result": "phase1_registered",
    "phase2Result": "phase2_activated",
    "phase3Result": "phase3_post_login",
    "phase4DigicertResult": "phase4_digicert_enroled",
}
_TARGETS = {"full", "registered", "activated", "declared", "mof_approved", "pending_softcert"}
_OVERALL = {"in_progress", "pending_softcert_issuance", "fully_completed", "incomplete", "failed"}
_CAT_MODES = {"not_applicable", "default", "exact_code", "explicit_parts"}
_RUN_STATUS = {"ok", "partial_success", "error", "validation_error"}

_PENDING: dict[str, dict] = {}   # run params, keyed by clean username/IC
_RUNS: dict[str, int] = {}       # active pipeline_runs.id, keyed by clean username/IC


def _log(msg: str) -> None:
    line = f"[db] {msg}"
    print(line, file=sys.stderr, flush=True)
    try:
        log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db_errors.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _enabled() -> bool:
    return pymysql is not None and os.getenv("DB_ENABLED", "1") != "0"


def _connect(autocommit: bool = True):
    return pymysql.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "eperolehan_accounts"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=autocommit,
        connect_timeout=5,
    )


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not _enabled():
            return None
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            _log(f"{fn.__name__} failed: {exc}")
            return None
    return wrapper


def begin_run(username_ic: str, params: dict) -> None:
    """Called by the tool wrapper. The pipeline_runs row is created at the first save."""
    _PENDING[username_ic] = params
    _RUNS.pop(username_ic, None)


@_safe
def save_job(username_ic: str, job: dict[str, Any]) -> None:
    uid = str(job.get("usernameIc") or username_ic)
    env_code = "SIT" if str(job.get("environment", "")).upper() == "SIT" else "UAT"
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM environments WHERE code=%s", (env_code,))
        env = cur.fetchone()
        cur.execute("SELECT id FROM account_types WHERE type_key=%s", (job.get("accountTypeKey"),))
        at = cur.fetchone()
        cur.execute("SELECT id FROM business_types WHERE type_key=%s", (job.get("businessTypeKey"),))
        bt = cur.fetchone()
        if not (env and at and bt):
            _log(f"unknown lookup for {uid}: env={env_code} "
                 f"type={job.get('accountTypeKey')} biz={job.get('businessTypeKey')}")
            return

        target = job.get("targetState") if job.get("targetState") in _TARGETS else "full"
        overall = job.get("overallStatus") if job.get("overallStatus") in _OVERALL else "in_progress"
        snapshot = {k: v for k, v in job.items() if k != "password"}

        cur.execute(
            """INSERT INTO accounts
                 (environment_id, account_type_id, business_type_id, username_ic, company_name,
                  owner_name, reg_no, state_name, email, application_no, target_state,
                  overall_status, job_snapshot)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON DUPLICATE KEY UPDATE
                 account_type_id=VALUES(account_type_id), business_type_id=VALUES(business_type_id),
                 company_name=VALUES(company_name), owner_name=VALUES(owner_name),
                 reg_no=VALUES(reg_no), state_name=VALUES(state_name), email=VALUES(email),
                 application_no=COALESCE(VALUES(application_no), application_no),
                 target_state=VALUES(target_state), overall_status=VALUES(overall_status),
                 job_snapshot=VALUES(job_snapshot)""",
            (env["id"], at["id"], bt["id"], uid,
             job.get("companyName") or "", job.get("ownerName") or "Pengarah Ujian",
             job.get("regNo") or "", job.get("state") or "", job.get("email") or "",
             job.get("applicationNo") or None, target, overall,
             json.dumps(snapshot, default=str)),
        )
        cur.execute("SELECT id FROM accounts WHERE environment_id=%s AND username_ic=%s",
                    (env["id"], uid))
        account_id = cur.fetchone()["id"]

        cat = job.get("categoryCode")
        if isinstance(cat, dict):
            mode = cat.get("mode") if cat.get("mode") in _CAT_MODES else "default"
            cur.execute(
                """INSERT INTO account_category_codes
                     (account_id, mode, requested_code, lvl1, lvl2, lvl3, selected_category)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     mode=VALUES(mode), requested_code=VALUES(requested_code),
                     lvl1=VALUES(lvl1), lvl2=VALUES(lvl2), lvl3=VALUES(lvl3),
                     selected_category=COALESCE(VALUES(selected_category), selected_category)""",
                (account_id, mode, str(cat.get("raw") or ""), cat.get("lvl1") or None,
                 cat.get("lvl2") or None, cat.get("lvl3") or None,
                 job.get("pickedCategory") or None),
            )

        if job.get("password"):
            cur.execute(
                """INSERT INTO account_credentials (account_id, password) VALUES (%s,%s)
                   ON DUPLICATE KEY UPDATE password=VALUES(password)""",
                (account_id, job["password"]),
            )

        run_id = _RUNS.get(uid)
        if run_id is None:
            p = _PENDING.get(uid, {})
            cur.execute(
                """INSERT INTO pipeline_runs
                     (account_id, target_state, headless, complete_digicert_pin, resume_from_checkpoint)
                   VALUES (%s,%s,%s,%s,%s)""",
                (account_id, p.get("target_state") or target, int(bool(p.get("headless", False))),
                 int(bool(p.get("complete_digicert_pin", True))),
                 int(bool(p.get("resume_from_checkpoint", True)))),
            )
            run_id = cur.lastrowid
            _RUNS[uid] = run_id

        for key, phase in _PHASE_KEYS.items():
            res = job.get(key)
            if not isinstance(res, dict) or not res.get("status"):
                continue
            status = res["status"] if res["status"] in ("ok", "skipped") else "error"
            blob = json.dumps(res, sort_keys=True, default=str)
            digest = hashlib.md5(blob.encode("utf-8")).hexdigest()
            cur.execute(
                "SELECT 1 FROM phase_runs WHERE account_id=%s AND phase=%s AND result_hash=%s LIMIT 1",
                (account_id, phase, digest),
            )
            if cur.fetchone():
                continue  # same result already logged (e.g. carried over on resume)
            err = str(res.get("error") or "")[:60000] if status == "error" else None
            cur.execute(
                """INSERT INTO phase_runs
                     (run_id, account_id, phase, status, error_message, result_json, result_hash, finished_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,NOW())
                   ON DUPLICATE KEY UPDATE
                     status=VALUES(status), error_message=VALUES(error_message),
                     result_json=VALUES(result_json), result_hash=VALUES(result_hash),
                     finished_at=NOW()""",
                (run_id, account_id, phase, status, err, blob, digest),
            )
            cur.execute("SELECT id FROM phase_runs WHERE run_id=%s AND phase=%s", (run_id, phase))
            phase_run_id = cur.fetchone()["id"]

            shots: list[tuple[str, str]] = []
            if isinstance(res.get("screenshots"), dict):
                shots += [(str(k), str(v)) for k, v in res["screenshots"].items() if v]
            if res.get("errorScreenshot"):
                shots.append(("error", str(res["errorScreenshot"])))
            for kind, path in shots:
                cur.execute(
                    """INSERT INTO screenshots (account_id, phase_run_id, kind, file_path)
                       SELECT %s,%s,%s,%s FROM DUAL
                       WHERE NOT EXISTS (SELECT 1 FROM screenshots WHERE account_id=%s AND file_path=%s)""",
                    (account_id, phase_run_id, kind[:30], path[:500], account_id, path[:500]),
                )
    finally:
        conn.close()


@_safe
def finish_run(username_ic: str, result: dict | None, error: str | None = None) -> None:
    run_id = _RUNS.pop(username_ic, None)
    _PENDING.pop(username_ic, None)
    if run_id is None:
        return
    result = result or {}
    status = "error" if error else result.get("status")
    status = status if status in _RUN_STATUS else "error"
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """UPDATE pipeline_runs
               SET status=%s, failed_phase=%s, warnings=%s, checkpoint_file=%s, finished_at=NOW()
               WHERE id=%s""",
            (status, result.get("failed_phase"),
             json.dumps(result.get("warnings") or [], default=str),
             result.get("checkpointFile") or result.get("checkpoint_file"), run_id),
        )
        if status == "error":
            cur.execute(
                """UPDATE accounts a JOIN pipeline_runs r ON r.account_id=a.id
                   SET a.overall_status='failed' WHERE r.id=%s""", (run_id,))
        pin = result.get("softcertPin")
        if pin and not str(pin).startswith("NOT SET"):
            cur.execute(
                """UPDATE account_credentials c JOIN pipeline_runs r ON r.account_id=c.account_id
                   SET c.softcert_pin=%s WHERE r.id=%s""", (str(pin), run_id))
    finally:
        conn.close()


@_safe
def load_job(username_ic: str, environment: str | None = None) -> dict[str, Any]:
    """Returns the saved job dict, or {} if not found. (None means the DB is unavailable.)"""
    sql = """SELECT a.job_snapshot, c.password
             FROM accounts a
             JOIN environments e ON e.id = a.environment_id
             LEFT JOIN account_credentials c ON c.account_id = a.id
             WHERE a.username_ic=%s"""
    args: list[Any] = [username_ic]
    if environment:
        sql += " AND e.code=%s"
        args.append(environment.upper())
    sql += " ORDER BY a.updated_at DESC LIMIT 1"
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row["job_snapshot"]:
        return {}
    snap = row["job_snapshot"]
    if isinstance(snap, (str, bytes)):
        snap = json.loads(snap)
    if row["password"]:
        snap["password"] = row["password"]
    return snap


@_safe
def sync_lookups(account_type_map, business_type_matrix, state_defaults, allowed_by_account) -> None:
    """Makes the lookup tables mirror the Python dicts. Safe to run on every startup."""
    conn = _connect(autocommit=False)
    try:
        cur = conn.cursor()
        for v in account_type_map.values():
            cur.execute(
                """INSERT INTO account_types
                     (type_key, display_name, portal_account_type, portal_supplier_type,
                      requires_category_code, recommended_bidang_range)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     display_name=VALUES(display_name), portal_account_type=VALUES(portal_account_type),
                     portal_supplier_type=VALUES(portal_supplier_type),
                     requires_category_code=VALUES(requires_category_code),
                     recommended_bidang_range=VALUES(recommended_bidang_range)""",
                (v["key"], v["display_name"], v["portal_account_type"], v["portal_supplier_type"],
                 int(v["requires_category_code"]), v.get("recommended_bidang_range")),
            )
        for v in business_type_matrix.values():
            cur.execute(
                """INSERT INTO business_types
                     (type_key, label, region, reg_no_rule, personnel_shape, capital_shape,
                      default_state, default_division, default_district, default_city,
                      default_postcode, default_local_authority)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     label=VALUES(label), region=VALUES(region), reg_no_rule=VALUES(reg_no_rule),
                     personnel_shape=VALUES(personnel_shape), capital_shape=VALUES(capital_shape),
                     default_state=VALUES(default_state), default_division=VALUES(default_division),
                     default_district=VALUES(default_district), default_city=VALUES(default_city),
                     default_postcode=VALUES(default_postcode),
                     default_local_authority=VALUES(default_local_authority)""",
                (v["key"], v["label"], v["region"], v["reg_no_rule"], v["personnel_shape"],
                 v["capital_shape"], v["default_state"], v.get("default_division") or None,
                 v["default_district"], v["default_city"], v["default_postcode"],
                 v.get("default_local_authority") or None),
            )
        for name, d in state_defaults.items():
            cur.execute(
                """INSERT INTO state_defaults
                     (state_name, division, district, city, postcode, tel_area, local_authority)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     division=VALUES(division), district=VALUES(district), city=VALUES(city),
                     postcode=VALUES(postcode), tel_area=VALUES(tel_area),
                     local_authority=VALUES(local_authority)""",
                (name, d.get("division") or None, d["district"], d["city"], d["postcode"],
                 d["tel_area"], d.get("local_authority") or None),
            )

        cur.execute("DELETE FROM business_type_availability")
        cur.execute("SELECT id, code FROM environments")
        envs = {r["code"]: r["id"] for r in cur.fetchall()}
        for acc_key, bt_keys in allowed_by_account.items():
            for bt_key in bt_keys:
                prof = business_type_matrix.get(bt_key)
                if not prof:
                    continue
                for env_code, env_id in envs.items():
                    if acc_key == "mof_contractor" and env_code == "SIT" \
                            and not prof.get("sit_contractor_available", True):
                        continue
                    cur.execute(
                        """INSERT INTO business_type_availability
                             (account_type_id, business_type_id, environment_id)
                           SELECT a.id, b.id, %s FROM account_types a, business_types b
                           WHERE a.type_key=%s AND b.type_key=%s""",
                        (env_id, acc_key, bt_key),
                    )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

if pymysql is None:
    _log(f"pymysql not installed for {sys.executable}; database sync disabled")