"""Solar Bear bridge — methane alert triage.

Runs the Upstage Studio workflow (Document Agent API v2) on a case PDF, stores the
result, sends a notification for each case, and serves the service page. Every
judgement is made by the Studio workflow; this file only uploads, waits, stores,
shows and notifies.

Python standard library only.

Usage:  python bridge.py            then open http://127.0.0.1:8770
Config: .env next to this file (see .env.example). Without UPSTAGE_API_KEY the
        bridge runs in mock mode and replays stored setting #9 outputs.
"""
import datetime as dt
import http.server
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_env(path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env(HERE / ".env")
API = os.environ.get("UPSTAGE_API_BASE", "https://api.upstage.ai/v2").rstrip("/")
KEY = os.environ.get("UPSTAGE_API_KEY", "").strip()
AGENT = os.environ.get("STUDIO_AGENT_ID", "agt_CkeNnme9PUwFCpXJTWxqgK")
CONFIG = os.environ.get("STUDIO_CONFIG_ID", "cfg_EyePdyde4eocDytpUsd3un")  # setting #9
CONFIG_LABEL = os.environ.get("STUDIO_CONFIG_LABEL", "#9")
MOCK = os.environ.get("MOCK", "").lower() in ("1", "true", "yes") or not KEY
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8770"))
ALLOW_ORIGIN = os.environ.get("ALLOW_ORIGIN", "").strip()
SITE_URL = os.environ.get("SITE_URL", "").strip()
WEBHOOK = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
POLL_S = 3
JOB_LIMIT_S = 20 * 60
MAX_PDF = 50 * 1024 * 1024

RESULTS = HERE / "results"
NOTIFS = HERE / "notifications.jsonl"
# the service page sits one level up (repo layout: index.html at the root, bridge/ below it)
STATIC = HERE / "static" if (HERE / "static" / "index.html").exists() else HERE.parent
RESULTS.mkdir(exist_ok=True)

RUNS = {}
RUNS_LOCK = threading.Lock()
CASES_LOCK = threading.Lock()


def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------- Studio API ----------

class StudioError(Exception):
    pass


def api(method, path, body=None, ctype="application/json", timeout=120):
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + KEY)
    if data is not None:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise StudioError(f"{method} {path} -> HTTP {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise StudioError(f"{method} {path} -> {e.reason}") from None


def upload_pdf(pdf, name, run):
    boundary = "----solarbear" + uuid.uuid4().hex
    safe = re.sub(r'[\r\n"]', "_", name)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\nContent-Type: application/pdf\r\n\r\n'.encode(),
        pdf,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    f = api("POST", "/files", b"".join(parts), "multipart/form-data; boundary=" + boundary, timeout=300)
    fid = f.get("id")
    if not fid:
        raise StudioError("upload returned no file id: " + json.dumps(f)[:300])
    run["file_id"] = fid
    # page conversion runs after upload; a job on a PROCESSING file is refused (409)
    t0 = time.time()
    while time.time() - t0 < 300:
        st = api("GET", f"/files/{fid}?view=status&pages=none")
        s = str(st.get("status", "")).upper()
        if s in ("UPLOADED", "READY", ""):
            # The workflow reads only files in its Studio file list. An upload whose
            # content matches an earlier file points at it via source_file_id, and
            # repeat uploads chain (new -> earlier upload -> Studio copy): follow to the end.
            root, seen = fid, {fid}
            src = st.get("source_file_id")
            while src and src not in seen and len(seen) < 10:
                root = src
                seen.add(src)
                src = api("GET", f"/files/{src}?view=status&pages=none").get("source_file_id")
            run["file_id"] = root
            return root
        if s == "FAILED":
            raise StudioError("file conversion failed: " + json.dumps(st)[:300])
        time.sleep(3)
    raise StudioError("file still processing after 5 minutes")


def run_job(fid, run):
    body = {
        "model": AGENT,
        "input": [{"role": "user", "content": [{"type": "input_file", "file_id": fid}]}],
        "config_id": CONFIG,
        "background": True,
        "include": ["all"],
    }
    try:
        job = api("POST", "/responses", body)
    except StudioError as e:
        if "No access to file" in str(e):
            raise StudioError("This PDF is not in the workflow's Studio file list. Upload it there first, then "
                              "run it here again (the bridge finds the same file by content).") from None
        raise
    jid = job.get("id")
    if not jid:
        raise StudioError("job creation returned no id: " + json.dumps(job)[:300])
    run["job"] = jid
    t0 = time.time()
    while job.get("status") in ("queued", "in_progress", "cancelling", None):
        if time.time() - t0 > JOB_LIMIT_S:
            raise StudioError(f"job {jid} still running after {JOB_LIMIT_S // 60} minutes")
        time.sleep(POLL_S)
        job = api("GET", f"/responses/{jid}?include=all")
        run["studio_status"] = job.get("status")
        run["stages"] = stage_view(job)
    if job.get("status") != "completed":
        raise StudioError(f"job {jid} {job.get('status')}: {json.dumps(job.get('error'))[:300]}")
    run["stages"] = stage_view(job)
    return job


# ---------- node progress for the page ----------

# The setting #9 graph in order: key, label, how an output item is recognised (step_type or a name fragment)
STAGES = [
    ("parse", "Parse", "document-parse"),
    ("classify", "Classify", "document-classify"),
    ("extract", "Extract ×7", "information-extract"),
    ("merge", "Merge per alert", "merge"),
    ("evidence", "Evidence check", "증빙 대조"),
    ("final", "Calculate and decide", "최종 판정"),
    ("card", "Action card", "액션 카드"),
    ("validate", "Validate", "validate"),
]


def stage_of(item):
    t, name = item.get("step_type") or "", item.get("model") or ""
    for key, _, sign in STAGES:
        if t == sign or (t == "instruct" and sign in name):
            return key
    return None


def stage_detail(key, items):
    texts = [c.get("text") for it in items for c in it.get("content") or []]
    objs = [d for t in texts for o in loose_json(t) for d in flatten(o)]
    if key == "parse":
        pr = next((it.get("progress") for it in items if it.get("progress")), None)
        return f"{pr['total']} pages" if pr and pr.get("total") else ""
    if key == "classify":
        kinds = sorted({t for t in texts if isinstance(t, str) and re.fullmatch(r"[a-z_]+", t)})
        return f"{len(kinds)} document types" if kinds else ""
    if key == "extract":
        return f"{len(items)} docs"
    if key == "evidence":
        d = next((d for d in objs if "candidates" in d), None)
        return f"Permit {d.get('matched_permit') or 'None'}" if d else ""
    if key in ("final", "card"):
        d = next((d for d in objs if "final_class" in d), None)
        return d["final_class"] if d else ""
    return ""


def stage_view(job):
    """[{key, label, state: pending|running|done, secs, detail}] from the outputs so far."""
    groups = {}
    for it in job.get("output") or []:
        k = stage_of(it)
        if k:
            groups.setdefault(k, []).append(it)
    out = []
    finished = job.get("status") == "completed"
    for key, label, _ in STAGES:
        items = groups.get(key, [])
        done = bool(items) and (finished or all(it.get("status") == "completed" for it in items))
        st = {"key": key, "label": label, "state": "pending", "secs": None, "detail": ""}
        if items:
            st["state"] = "done" if done else "running"
            t0 = min(it.get("created_at") or 0 for it in items)
            t1 = max(it.get("updated_at") or 0 for it in items)
            st["secs"] = max(0, t1 - t0) if t0 else None
            st["detail"] = stage_detail(key, items) if done else ""
        out.append(st)
    # the first stage without output is the one Studio is working on now
    if not finished and not any(st["state"] == "running" for st in out):
        for st in out:
            if st["state"] == "pending":
                st["state"] = "running"
                break
    return out


def mock_stages(case, elapsed):
    """Paced stage view for mock mode, using the stored outputs for the details."""
    pace = [2, 2, 3, 1, 4, 3, 2, 1]
    ex, ev, fin = case.get("ex") or {}, case.get("evidence") or {}, case.get("final") or {}
    details = {
        "parse": f"{max((p['end'] for d in case.get('docs') or [] for p in d['pages']), default=0)} pages",
        "classify": f"{len(case.get('docs') or [])} docs",
        "extract": f"{sum(len(v) for v in ex.values())} docs", "merge": "",
        "evidence": f"Permit {ev.get('matched_permit') or 'None'}",
        "final": fin.get("final_class", ""), "card": (case.get("card") or {}).get("owner", ""),
        "validate": (case.get("validate") or {}).get("verdict", ""),
    }
    out, t = [], 0
    for (key, label, _), d in zip(STAGES, pace):
        st = {"key": key, "label": label, "state": "pending", "secs": None, "detail": ""}
        if elapsed >= t + d:
            st.update(state="done", secs=d, detail=details[key])
        elif elapsed >= t:
            st["state"] = "running"
        out.append(st)
        t += d
    return out, t


# ---------- turning step outputs into a case ----------

# top-level keys of each of the seven extract schemas
EXTRACT_SIGNS = {
    "alert_card": {"alert_id", "alert_source", "rate_kgh"},
    "permit_to_work": {"permits"},
    "work_order": {"order_id", "status_history"},
    "blowdown_record": {"record_id", "duration_min", "est_ch4_to_atm_kg"},
    "shift_log": {"entries"},
    "equipment_register": {"equipment", "camera_zones"},
    "open_case_list": {"cases"},
}


def loose_json(text):
    """Every JSON object in a step's text (it may be wrapped in prose, code fences or citation marks)."""
    if not isinstance(text, str):
        return [text] if isinstance(text, (dict, list)) else []
    t = re.sub(r"【[^】]*】", "", text).strip()
    t = re.sub(r"^```(?:json)?", "", t).rstrip("`").strip()
    try:
        v = json.loads(t)
        # Instruct nodes return their JSON as a JSON-encoded string
        return loose_json(v) if isinstance(v, str) and v.strip()[:1] in "{[" else [v]
    except ValueError:
        pass
    out, depth, start, in_s, esc = [], 0, -1, False, False
    for i, ch in enumerate(t):
        if in_s:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_s = False
            continue
        if ch == '"':
            in_s = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    out.append(json.loads(t[start:i + 1]))
                except ValueError:
                    pass
    return out


def flatten(o):
    if isinstance(o, list):
        for v in o:
            yield from flatten(v)
    elif isinstance(o, dict):
        if set(o) == {"output"}:
            yield from flatten(o["output"])
        else:
            yield o


def classify(objs, case):
    """Sort node outputs by the shape of their keys (names of nodes are not in every output)."""
    for o in objs:
        for d in flatten(o):
            keys = set(d)
            if "final_class" in keys and "trace_class" in keys:
                case["final"] = d
            elif "owner" in keys and "next_action" in keys:
                case["card"] = d
            elif "candidates" in keys and "open_cases" in keys:
                case["evidence"] = d
            elif "verdict" in keys and "checks" in keys:
                case["validate"] = d
            else:
                for doc, sign in EXTRACT_SIGNS.items():
                    if len(keys & sign) >= min(2, len(sign)):
                        case["ex"].setdefault(doc, []).append(d)
                        break


def case_from_job(job):
    case = {"ex": {}}
    for item in job.get("output") or []:
        for c in item.get("content") or []:
            classify(loose_json(c.get("text")), case)
            if c.get("additional_values"):
                classify(loose_json(c.get("additional_values")), case)
    return case


# ---------- storage and notification ----------

def save_case(case):
    cid = re.sub(r"[^A-Za-z0-9_.-]", "_", case["id"])
    with CASES_LOCK:
        (RESULTS / f"{cid}.json").write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")


def load_cases():
    out = []
    for p in sorted(RESULTS.glob("*.json")):
        if p.name.startswith("_"):   # raw responses kept for debugging
            continue
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            pass
    return out


def archive():
    return json.loads((HERE / "mock_cases.json").read_text(encoding="utf-8"))


def sign_off(cid, decision, by, note):
    """Record an engineer's approve/return on a case. Stored results are copied in first."""
    path = RESULTS / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', cid)}.json"
    with CASES_LOCK:
        if path.exists():
            case = json.loads(path.read_text(encoding="utf-8"))
        else:
            lib = archive()
            if cid not in lib:
                return None
            case = dict(lib[cid], id=cid, archived=True)
        case["signoff"] = {"decision": decision, "by": by, "note": note, "at": now_iso()}
        path.write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return case


def notify(case):
    f, card = case.get("final") or {}, case.get("card") or {}
    cls = f.get("final_class") or card.get("final_class")
    msg = {
        "time": now_iso(), "case_id": case["id"], "job": case.get("job"), "final_class": cls,
        "matched_permit": f.get("matched_permit"), "owner": card.get("owner"), "next_action": card.get("next_action"),
    }
    hook = os.environ.get("NOTIFY_WEBHOOK_" + str(cls or "").replace(" ", "").upper(), "").strip() or WEBHOOK
    if hook:
        head = "Leak inspection first: " if cls == "CLASS 3" else ""
        link = f" {SITE_URL}#{case['id']}" if SITE_URL else ""
        text = (f"[Solar Bear] {head}{case['id']} {cls}, permit {msg['matched_permit']}, "
                f"owner {msg['owner']}\nNext action:{msg['next_action']}{link}")
        try:
            req = urllib.request.Request(hook, data=json.dumps({"text": text}).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            msg["webhook"] = "sent"
        except Exception as e:
            msg["webhook"] = f"failed: {e}"
    with NOTIFS.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(msg, ensure_ascii=False) + "\n")
    return msg


# ---------- a run ----------

def mock_job(name):
    """Pick the stored setting #9 output for an uploaded file (no API key): CASE-012 or set12 in the name."""
    lib = archive()
    m = re.search(r"CASE-(\d{3})", name or "") or re.search(r"set(\d{2})", name or "")
    key = f"CASE-{int(m.group(1)):03d}" if m else None
    if key not in lib:
        key = sorted(lib)[sum(map(ord, name or "")) % len(lib)]
    return key, lib[key]


def do_run(rid, pdf, name):
    run = RUNS[rid]
    try:
        if MOCK:
            run.update(state="uploading"); time.sleep(1.5)
            key, stored = mock_job(name)
            run.update(state="studio", studio_status="in_progress")
            t0 = time.time()
            while True:
                run["stages"], total = mock_stages(stored, time.time() - t0)
                if time.time() - t0 >= total:
                    break
                time.sleep(0.5)
            case = {k: stored.get(k) for k in ("ex", "pages", "docs", "evidence", "final", "card", "validate")}
            case.update(id=key, job=stored.get("job"), mock=True)
        else:
            run.update(state="uploading")
            fid = upload_pdf(pdf, name, run)
            run.update(state="studio", studio_status="in_progress")
            job = run_job(fid, run)
            case = case_from_job(job)
            m = re.search(r"CASE-(\d{3})", name) or re.search(r"set(\d{2})", name)
            case["id"] = f"CASE-{int(m.group(1)):03d}" if m else Path(name).stem
            case["job"] = job.get("id")
            case["usage"] = job.get("usage")
            if not case.get("final"):
                (RESULTS / f"_raw_{job.get('id')}.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
                raise StudioError("The job finished, but no calculate-and-decide output was found (the raw response is saved in results/)")
        run.update(state="saving")
        case.update(file=name, t0=run["started"], t1=now_iso(), live=True, config=CONFIG_LABEL, signoff=None)
        save_case(case)
        if case.get("final", {}).get("final_class") == "CLASS 3":   # unexplained emission: alert right away
            run["notice"] = notify(case)
        run.update(state="done", case=case)
    except Exception as e:  # report every failure to the page
        run.update(state="error", error=str(e))


# ---------- HTTP ----------

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "SolarBearBridge/2.0"

    def log_message(self, fmt, *args):
        print("[bridge]", self.address_string(), fmt % args, flush=True)

    def cors(self):
        if ALLOW_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", ALLOW_ORIGIN)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, ctype):
        if not path.exists():
            return self.send_json({"error": "not found"}, 404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def do_GET(self):
        p = self.path.split("?", 1)[0]
        if p in ("/", "/index.html"):
            return self.send_file(STATIC / "index.html", "text/html; charset=utf-8")
        if p == "/favicon.svg":
            return self.send_file(STATIC / "favicon.svg", "image/svg+xml")
        if p == "/bridge/mock_cases.json":
            return self.send_file(HERE / "mock_cases.json", "application/json; charset=utf-8")
        m = re.fullmatch(r"/(docs/CASE-\d{3}/p\d{2}\.jpg|docs/index\.json|symbol\.svg)", p)
        if m:
            ctype = {"jpg": "image/jpeg", "json": "application/json; charset=utf-8", "svg": "image/svg+xml"}[p.rsplit(".", 1)[1]]
            return self.send_file(STATIC / m.group(1), ctype)
        if p == "/api/health":
            return self.send_json({"ok": True, "mode": "mock" if MOCK else "live", "agent": AGENT,
                                   "config": CONFIG, "config_label": CONFIG_LABEL, "webhook": bool(WEBHOOK)})
        if p == "/api/cases":
            return self.send_json(load_cases())
        if p == "/api/archive":
            return self.send_json(archive())
        m = re.fullmatch(r"/api/runs/([a-f0-9]{32})", p)
        if m:
            run = RUNS.get(m.group(1))
            return self.send_json(run if run else {"error": "unknown run"}, 200 if run else 404)
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        p = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        m = re.fullmatch(r"/api/cases/([A-Za-z0-9_.-]+)/signoff", p)
        if m:
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self.send_json({"error": "send JSON"}, 400)
            decision = body.get("decision")
            if decision not in ("approve", "return"):
                return self.send_json({"error": "decision must be approve or return"}, 400)
            case = sign_off(m.group(1), decision, str(body.get("by") or "")[:80], str(body.get("note") or "")[:1000])
            return self.send_json(case if case else {"error": "unknown case"}, 200 if case else 404)
        m = re.fullmatch(r"/api/cases/(CASE-\d{3})/dispatch", p)
        if m:
            # send the field brief: webhook when configured, always logged in notifications.jsonl
            case = next((c for c in load_cases() if c["id"] == m.group(1)), None) or archive().get(m.group(1))
            if not case:
                return self.send_json({"error": "unknown case"}, 404)
            return self.send_json(notify(dict(case, id=m.group(1))))
        m = re.fullmatch(r"/api/review/(CASE-\d{3})", p)
        if m:
            # review a case from the inbox: its PDF is the one already in the Studio file list (cases/)
            idx = json.loads((STATIC / "docs" / "index.json").read_text(encoding="utf-8"))
            if m.group(1) not in idx:
                return self.send_json({"error": "unknown case"}, 404)
            name = idx[m.group(1)]["file"]
            return self.start_run((STATIC / "cases" / name).read_bytes(), name)
        if p != "/api/run":
            return self.send_json({"error": "not found"}, 404)
        if n <= 0 or n > MAX_PDF:
            return self.send_json({"error": "Send a PDF of 50 MB or less"}, 400)
        pdf = self.rfile.read(n)
        if not pdf.startswith(b"%PDF"):
            return self.send_json({"error": "Not a PDF file"}, 400)
        name = urllib.request.unquote(self.headers.get("X-Filename") or "upload.pdf")
        return self.start_run(pdf, name)

    def start_run(self, pdf, name):
        rid = uuid.uuid4().hex
        with RUNS_LOCK:
            RUNS[rid] = {"id": rid, "file": name, "state": "queued", "started": now_iso(), "mock": MOCK}
        threading.Thread(target=do_run, args=(rid, pdf, name), daemon=True).start()
        return self.send_json({"run": rid, "mock": MOCK})


def main():
    # no address reuse: on Windows it lets a second bridge share the port and answer with stale code
    http.server.ThreadingHTTPServer.allow_reuse_address = False
    http.server.ThreadingHTTPServer.allow_reuse_port = False
    try:
        srv = http.server.ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Port {PORT} is already in use: a bridge is probably running already. Close its window first.", flush=True)
        return
    mode = "MOCK (no UPSTAGE_API_KEY; replaying stored setting #9 outputs)" if MOCK else f"LIVE  {AGENT} / {CONFIG} ({CONFIG_LABEL})"
    print(f"Solar Bear bridge on http://{HOST}:{PORT}  mode: {mode}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
