# Autonomous Hotel Operations Agent

A zero-dependency Python agent that runs a 20-room hotel through its REST API—assigning rooms, scheduling cleaning and repairs, replying to guests (with safety/refund escalation guardrails), and handling mid-day operational notices.

## How It Works

- **Hybrid Deterministic Architecture:** Uses a **Groq LLM (`temperature=0`)** strictly as a bounded semantic parser to read unstructured guest comments, multilingual messages, and mid-day notices into JSON, while **fixed Python rules** handle all room selection, SLA scheduling, and safety/refund guardrails.
- **Resilience Against Legacy API Quirks:** Handles multi-page `/bookings` pagination (`page=1..4`), mixed 12h AM/PM and 24h timestamps, `event_id` deduplication for replayed events, rate-limit pacing (`<5 req/s`), `429`/`5xx` retries, pre-mutation `/rooms` freshness checks, and a single-instance PID lockfile.
- **Live Observability & Overrides:** Writes live room pools and per-decision `why` / `rejected` explanations to `state_map.json`, logs every event and reply to `hotel_deterministic.log`, and hot-reloads `control.json` every second for manual overrides without restarting.

## Quick Start

Requires Python 3.9+ (standard library only, no `pip install` needed).

**Linux / macOS:**
```bash
export HOTEL_KEY="your_hotel_key"
export GROQ_API_KEY="your_groq_key"   # optional; deterministic rule fallback used if unset
python3 hotel_agent.py
```

**Windows (PowerShell):**
```powershell
$env:HOTEL_KEY="your_hotel_key"
$env:GROQ_API_KEY="your_groq_key"     # optional; deterministic rule fallback used if unset
python hotel_agent.py
```

## Live Overrides (`control.json`, re-read every 1s)

```json
{
  "blocked_rooms": [401, 402],
  "unblock_rooms": [401],
  "repair_rooms": [203],
  "priority_rooms": [105],
  "assign": {"B7244": 203},
  "max_cleaners": 1,
  "repairer_available": false
}
```

## Repository Structure

| File | Description |
| :--- | :--- |
| `hotel_agent.py` | Main deterministic-core hotel agent (multi-page sync, 5-tier room solver, SLA schedulers, guardrails, forensic logging). |
| `SYSTEM_DESIGN.md` | System architecture, 5-tier constraint hierarchy, failure-mode table, and engineering trade-offs. |
| `control.json` | Live hot-reloaded operator override file. |
| `state_map.json` | Latest atomic snapshot of room states, pools, active notice, and explainable assignment decisions. |
| `hotel_deterministic.log` | Chronological audit log of practice and final runs (events, bookings, replies, assignments, cleans, repairs). |
| `agent.py` | Initial baseline prototype (`hotel_run.log` / `room_status.json`). |

## Final Run Reflection (`73 / 100`) & Planned Next Iteration

- **What worked well:** Notice (`25/25`), Cleaning (`10/10`), and Messages & Repairs (`18.2/20`, including ~1-minute safety escalations for a guest slipping on wet stairs and water dripping from a flickering ceiling light).
- **Root cause of room allocation loss:** The mid-day lift notice only restricted Floors 3–4 for guests with children, but the notice parser globally blocked Floors 3–4 for all guests (cutting capacity in half). Additionally, `hotel_agent.py` treated bookings with children as requiring larger rooms than booked, which wasn't required by the hotel rules.
- **Next fixes (post-submission):**
  1. Model notice restrictions as **guest-by-guest conditional predicates** (e.g., restrict Floors 3–4 only when `children > 0`) instead of global room blocks.
  2. Follow only the stated room-size rules without inventing extra size upsizing for children.
  3. Protect existing pre-assigned reservations during vacate moves, and test against simulated conditional notices before production use.
