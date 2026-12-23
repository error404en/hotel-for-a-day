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




## Logs & Live Status
- `hotel_run.log` — full run log including incoming guest messages, the agent's exact replies, room assignments, cleaning, repairs, and notices.
- `room_status.json` — live JSON snapshot of every room's status (floor, type, clean/dirty, occupant, assigned booking, blocked, cleaning, and repair state), updated every tick.

## PowerShell example
    $env:HOTEL_KEY="your_hotel_key"
    $env:GROQ_API_KEY="your_groq_key"
    python agent.py
