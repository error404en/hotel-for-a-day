# Hotel day agent
Runs a 20-room hotel through its API: assigns rooms, schedules cleaning and repairs, answers messages and reacts to notices.

## Run
    export HOTEL_KEY=your_key
    export GROQ_API_KEY=your_key   # optional; keyword rules are used without it
    python3 agent.py

## Override while running (control.json, re-read every second)
- "blocked_rooms": [401, 402]      do not use these
- "unblock_rooms": [401]           undo a block read from a notice
- "repair_rooms": [203]            send the repair person
- "priority_rooms": [105]          clean first
- "assign": {"BOOKING_ID": 101}    force a room
- "max_cleaners": 1
- "repairer_available": false




## Agents & Architecture
- `hotel_agent.py` — **Recommended deterministic-core agent** (single-instance lock, pre-mutation `/rooms` refresh, `children` + `step_free` + lower-floor conservation solver, deterministic tie-breaking, `hotel_deterministic.log`, and `state_map.json`).
- `SYSTEM_DESIGN.md` — System architecture, 5-tier constraint hierarchy, failure-mode fixes, and explicit engineering trade-offs.
- `agent.py` — Original baseline agent (`hotel_run.log` / `room_status.json`).

## PowerShell example
    $env:HOTEL_KEY="your_hotel_key"
    $env:GROQ_API_KEY="your_groq_key"
    python hotel_agent.py
