# Solar Bear: methane alert triage

**Live demo (mock data, always on): https://jaeyuneliza-lab.github.io/solarbear-methane/**

Hackathon demo, 2026-11-26. All 24 cases, the plant, its equipment and its people are synthetic. The page on GitHub Pages runs in demo mode and replays stored Upstage Studio results, so it works without a server or an API key.

## 1. How an alert is handled

```
HQ methane desk              Plant (SYN-GPA)                                   Plant engineer          Field
collects alerts and   ──▶    checks the cause against its documents   ──▶     approves the verdict ──▶ inspects if needed
routes each to a plant       (Upstage Studio workflow #9, this demo)          (no automatic close)     repair = work permit
                                                                                                        deferral = approval
```

1. **HQ routes the alert.** The HQ methane desk collects alerts from cameras and satellites and sends each one to its plant.
2. **The plant checks the cause.** The Studio workflow reads the plant's documents (permit to work, work order, blowdown record, shift log, equipment register, open case list) against the alert and returns a CLASS. This is the part this workflow does.
3. **A person approves.** The plant engineer confirms "this verdict is right, act on it". Nothing closes on its own, and the field brief can be sent only after approval.
4. **Field action if needed.** CLASS 3 sends a leak inspection. A repair goes under a work permit, and deferring a repair needs approval.

In this service, **approval** means the plant engineer confirms the verdict and the action, not that the system closes the case.

## 2. One site for HQ and plants

There is one set of screens. The **scope** (top bar) changes what they show, and the **role** changes the default scope and which buttons work.

| Role | Default scope | Can do |
| --- | --- | --- |
| HQ methane desk | All plants (HQ) | See every alert, the twin, case detail and verdicts. Read only. |
| Plant engineer, SYN-GPA | SYN-GPA gas plant (fixed) | Load evidence, run the Studio review, approve or return the verdict, send the field brief. |

The inbox, the 3D twin, the case detail and the workflow button are the same parts in both; only the filter and the allowed actions change. The synthetic data has one plant, SYN-GPA, so both scopes show the same 24 alerts today. The role switch stands in for sign-in in this demo.

## 3. Run it

```
cd bridge
copy .env.example .env      (put a key in UPSTAGE_API_KEY for live runs; leave it blank for mock)
python bridge.py            then open http://127.0.0.1:8770
```

Opened without the bridge (GitHub Pages or any static server), the page runs in **demo mode**. It reads `bridge/mock_cases.json`; **Review** replays the eight workflow stages on screen and then shows the stored setting #9 result. Approvals and sent briefs stay in that browser (localStorage).

With a key, the bridge runs in **live mode**: Review uploads the case PDF to Upstage Studio and runs agent `agt_CkeNnme9PUwFCpXJTWxqgK` with setting #9 (`cfg_EyePdyde4eocDytpUsd3un`). A live run of CASE-012 took about 40 s and 31k tokens.

## 4. Files

| File | What it is |
| --- | --- |
| `index.html` | The whole page (HTML, CSS, JS in one file). External: Pretendard font (jsDelivr) and three.js r128 (cdnjs) |
| `docs/CASE-0NN/pNN.jpg`, `docs/index.json` | Page images for the evidence cards and the page viewer (164 pages, about 9 MB) |
| `cases/` | The 24 case PDFs. Live Review sends these to Studio |
| `tools/render_pages.py` | `python tools/render_pages.py <folder of setNN PDFs>` builds `cases/` and `docs/` (needs PyMuPDF) |
| `tools/build_mock.py` | Turns a dump of Studio run results into `mock_cases.json` |
| `bridge/bridge.py` | The bridge server (Python standard library only) |
| `bridge/mock_cases.json` | Real setting #9 results for CASE-001 to 024: extracted values, pages, evidence check, verdict, action card, validation. All 24 match the expected class |
| `bridge/.env.example` | Settings template. Never commit `.env`; a key gives access to all of its owner's workflows |

## 5. Bridge API

| Method and path | What it does |
| --- | --- |
| `GET /api/health` | `{ok, mode: live/mock, config_label, webhook}` |
| `POST /api/run` | Body is the PDF, header `X-Filename`. Returns `{run}` and uploads and runs in the background |
| `GET /api/runs/{run}` | `{state: queued/uploading/studio/saving/done/error, stages[8], case, notice, error}` |
| `GET /api/cases` | Cases this server has run or signed off |
| `GET /api/archive` | The 24 stored setting #9 results (for the demo) |
| `POST /api/review/{CASE-NNN}` | The Review button. Starts the same run as `/api/run` with that case's PDF from `cases/` |
| `POST /api/cases/{id}/signoff` | `{decision: approve/return, by, note}` is stored on the case |
| `POST /api/cases/{id}/dispatch` | Send brief. Posts to the webhook (class channel first) and logs to `notifications.jsonl` |

Studio calls (Document Agent API v2):
1. `POST /v2/files` (multipart, `purpose=user_data`), then poll the file status until conversion ends
2. `POST /v2/responses` with `{model: agent ID, config_id, input: [input_file], background: true, include: ["all"]}` returns a job ID
3. `GET /v2/responses/{job}?include=all` every 3 s; when done, the results are picked out of the node outputs

## 6. Case data shape

```json
{
  "id": "CASE-002", "file": "CASE-002.pdf", "alert_id": "SYN-SAT-…", "job": "job_…", "config": "#9",
  "ex":       { "alert_card": {…}, "permit_to_work": {"permits": […]}, "work_order": {…}, "blowdown_record": {…},
                "shift_log": {"entries": […]}, "equipment_register": {…}, "open_case_list": {"cases": […]} },
  "evidence": { evidence check output: time_utc, candidates, matched_permit, log_hits, open_cases, … },
  "final":    { calculate-and-decide output: 9 trace_* fields and 10 scoring keys },
  "card":     { action card output: 10 keys plus owner, next_action, findings[], documents_to_supplement[] },
  "validate": { "verdict": "green|yellow|red", "checks": [{name, severity, passed}] },
  "signoff":  null | { "decision", "by", "note", "at" }
}
```

Node outputs are told apart **by their keys** (`classify` in `bridge.py`), so renaming a node only touches that function and `STAGES`: `final_class` + `trace_class` is the verdict, `owner` + `next_action` the action card, `candidates` + `open_cases` the evidence check, `verdict` + `checks` the validation, and the rest are matched to the seven extract schemas.

## 7. The screen

The background is a digital twin of the plant: a white, colourless 3D model in three.js r128. The inbox docks on the left and the case detail opens on the right.

1. **Plant model.** Units 210 (inlet separation), 230 (dehydration), 250 (compression) and 290 (relief and vent) sit along the pipe rack, with the tank farm, control building and cameras CAM-210-03, CAM-230-01 and CAM-250-02, on a 10 m survey grid. Units with unreviewed alerts ripple on the ground, MARS-style, and their labels carry the count. Click a label to keep only that unit's alerts. Drag to rotate, right-drag (or Shift-drag) to pan, wheel to zoom.
   - **Views and layers (top):** Aerial, Plan and Front views. Piping, camera view, equipment tags and trees layers.
   - **Equipment properties:** point at equipment to frame it and see a card. Every value comes from the case documents: unit, process links, flow meter and calibration due date from the equipment register; zone alerts from the cameras that watch it; work permits from the permits that name its tag.
   - **Timeline (bottom):** all alerts on one time axis. Bar height is the emission rate (log), dark bars are unreviewed, and clicking a bar opens that alert. **Play** replays the whole period in 12 s, rippling each unit as its alerts arrive. The compass and the pointer's coordinates (east, north, elevation in m) sit here too.
2. **Inbox (left):** 24 alert emails. Search, filter chips (all, unreviewed, each CLASS, starred, sent) and the verdict board tab.
3. **Open an alert (right):** the camera flies to the unit and the other units turn to glass (x-ray). A grey plume rises from the source equipment, the detecting camera's view lights up and the equipment tags in that camera zone appear. The detail shows the alert card and the four-step handling path, with the current step marked.
4. **Load site evidence:** the document units found by the classify node open as page-image cards. Click one for the page viewer (arrow keys, Esc).
5. **Review** (plant role): the eight nodes of workflow setting #9 light up as they finish. Mock mode replays stored results stage by stage; demo mode replays them on screen.
6. **Verdict and action:** CLASS, the action in plain words, owner, matched permit, the workflow's own text, items to check (each links to its source page), documents to supplement, checks C1 to C8, and the time axis. Then **Approve verdict** or **Return for re-check**; after approval, **Send brief** to the owner.
7. **Verdict board (left tab):** reviewed alerts grouped into CLASS 3 dispatch, 4 merge, 2 supplement and 1 close, each with its approval state.

**Restart demo** (bottom left) clears only this browser's review history. The plant layout and names come from the synthetic equipment register, not from a real facility.

Design rules: black and white only (CLASS 3 is the filled ink chip). The page follows the hallmark Floor rules and passes the `sloplint --scope app` static tier (the render tier was not run because puppeteer is not installed). The design decisions are in the first CSS comment.

## 8. Deployment

- **Site:** GitHub Pages from `main`, at the link above. Point it at a bridge with `<meta name="bridge" content="https://…">` in `index.html` or `?api=https://…`
- **Bridge:** any Python host (Render, Railway) running `python bridge.py` with `HOST=0.0.0.0`, `PORT`, `ALLOW_ORIGIN=https://<account>.github.io`, `SITE_URL` and the key
- **Storage:** JSON files in `results/` plus memory. Free hosts wipe the disk on restart, so a real deployment needs SQLite on a persistent disk or a small database (only `save_case`, `load_cases` and `sign_off` change)
- **Notifications:** `NOTIFY_WEBHOOK_URL` (Slack incoming webhook), or per class with `NOTIFY_WEBHOOK_CLASS3` and so on. The bridge sends them, not the workflow, so the validated setting stays untouched

## 9. Known limits and next steps

1. **New files:** the workflow reads only files in its Studio file list. A PDF it has never seen gets `No access to file`. The demo runs on case PDFs already in Studio (the bridge finds the original by content).
2. **Truncated node output:** in one live run the evidence check node returned JSON cut off before its closing brace, so the bridge dropped that node's output (the verdict and action card were unaffected). The bridge should repair or retry such output.
3. **Trigger flow (phase 2):** site upload, then the bridge saves to a Google Drive `methane-inbox` folder, a Studio Drive trigger runs, and the bridge fetches the result. The last step needs a "list jobs for a workflow" API, not yet confirmed. Triggers are in beta and can take up to 15 minutes.
4. **Gmail trigger:** v1 has no filter and runs on every mail in the inbox, including old ones. Use a dedicated account.
5. **Setting version:** the default is #9 (`cfg_EyePdyde4eocDytpUsd3un`, the default setting as of 2026-11-26). When the final setting is frozen, change the three lines in `.env`.
6. **No sign-in:** the role switch is a stand-in. A real service would sign people in and take the role from their account.
