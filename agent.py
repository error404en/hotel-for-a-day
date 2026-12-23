"""Runs the hotel through its API. Python 3.9+, no installs.

  HOTEL_KEY=...  GROQ_API_KEY=...  python3 agent.py

Edit control.json while it runs to override decisions.
"""
import json, os, re, sys, time, urllib.error, urllib.request
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.getenv("HOTEL_BASE", "https://ai-interview.azzurrohotels.com/api/hotel/v1")
KEY = os.getenv("HOTEL_KEY", "")
GROQ = os.getenv("GROQ_API_KEY", "")
LOG_FILE = os.getenv("HOTEL_LOG", "hotel_run.log")
STATUS_FILE = os.getenv("HOTEL_STATUS_FILE", "room_status.json")
MODELS = [os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), "llama-3.3-70b-versatile"]
RANK = {"single": 1, "double": 2, "twin": 2, "queen": 2, "king": 2, "family": 3, "suite": 3}
TOPICS = {"room_problem", "noise", "late_arrival", "early_checkin", "refund",
          "lost_property", "safety", "question"}


def log(*a):
    line = " ".join(str(x) for x in a)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode(), flush=True)
    with open(LOG_FILE, "a", encoding="utf-8", errors="replace") as f:
        f.write(line + "\n")


# ---------- HTTP ----------
_last = 0.0
_day_ended = False


def api(method, path, body=None, quiet_codes=()):
    """One hotel call. Spaced to stay under 5/s; retries 429, 5xx, and GET errors."""
    global _last, _day_ended
    for attempt in range(4):
        time.sleep(max(0, _last + 0.22 - time.time()))
        _last = time.time()
        req = urllib.request.Request(
            BASE + path, method=method,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json",
                     "User-Agent": "hotel-agent/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")[:300]
            if e.code == 410:
                _day_ended = True
                return None
            if e.code == 429 or e.code >= 500:
                if attempt < 3:
                    time.sleep(0.5 * (attempt + 1))
                    continue
            if method == "POST" and path == "/reply" and e.code == 409 and "already" in text.lower():
                return {"_already_replied": True}
            if e.code not in quiet_codes:
                log("API", method, path, body, "->", e.code, text)
            return None
        except Exception as e:
            log("API", method, path, "->", e)
            if method != "GET":
                return None  # do not blindly repeat a POST on unknown network outcome
            time.sleep(0.5)
    return None


def llm(system, user):
    """Ask the model for a JSON object. Returns None so callers can fall back to rules."""
    if not GROQ:
        return None
    for model in MODELS:
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps({"model": model, "temperature": 0,
                             "response_format": {"type": "json_object"},
                             "messages": [{"role": "system", "content": system + " Reply with JSON only."},
                                          {"role": "user", "content": user}]}).encode(),
            headers={"Authorization": "Bearer " + GROQ, "Content-Type": "application/json",
                     "User-Agent": "hotel-agent/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return json.loads(json.loads(r.read())["choices"][0]["message"]["content"])
        except Exception as e:
            log("LLM", model, "failed:", e)
    return None


# ---------- understanding text ----------
def has(text, pattern):
    return re.search(pattern, text, re.I) is not None


def _clean_int_list(vals):
    out = []
    for x in vals or []:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            pass
    return out


def read_comment(comment):
    """Turn a booking comment into room constraints."""
    if not comment:
        return {}
    out = llm(
        "You read a hotel booking comment. 20 rooms, floors 1-4, rooms like 304 (floor 3). "
        "Ending 1,2 single; 3,4 double; 5 family. Return keys: "
        "step_free (bool: cannot manage stairs, wheelchair, crutches, or mobility needs), "
        "min_type (null|single|double|family: 'double' if 2 people / bigger bed / extra bed / cot; "
        "'family' if 3+ people / family / kids needing space), "
        "floors (list of ALL acceptable floor numbers from [1,2,3,4], e.g. 'nothing above 2nd floor' or "
        "'scared of heights' -> [1, 2]; 'not ground floor' -> [2, 3, 4]; [] if any floor is fine), "
        "avoid_rooms (list of ints), want_rooms (list of ints), "
        "prefer_high (bool: wants quiet or a high floor), prefer_low (bool), near_guest (name or null). "
        "Ignore anything that does not affect the choice of room.", comment)
    if out is not None:
        out["floors"] = [f for f in _clean_int_list(out.get("floors")) if 1 <= f <= 4]
        out["avoid_rooms"] = _clean_int_list(out.get("avoid_rooms"))
        out["want_rooms"] = _clean_int_list(out.get("want_rooms"))
        if isinstance(out.get("min_type"), str):
            out["min_type"] = out["min_type"].strip().lower()
        return out
    c = {}
    if has(comment, r"wheelchair|stairs|step.?free|ground floor|mobility|crutch|walking frame|bad knee"):
        c["step_free"] = True
    if has(comment, r"family|3 people|three of us|4 people|four of us|kids|children"):
        c["min_type"] = "family"
    elif has(comment, r"\bcot\b|\bcrib\b|extra bed|more space|bigger|larger|joining me|two of us|2 people|couple|double"):
        c["min_type"] = "double"
    word_to_floor = {"1": 1, "1st": 1, "first": 1, "ground": 1,
                     "2": 2, "2nd": 2, "second": 2,
                     "3": 3, "3rd": 3, "third": 3,
                     "4": 4, "4th": 4, "fourth": 4, "top": 4}
    m = re.search(r"(?:nothing|not|no room) above (?:the )?(first|1st|1|second|2nd|2|third|3rd|3)", comment, re.I)
    if m:
        hi = word_to_floor[m.group(1).lower()]
        c["floors"] = list(range(1, hi + 1))
    else:
        m = re.search(r"(?:below|under) (?:the )?(second|2nd|2|third|3rd|3|fourth|4th|4)", comment, re.I)
        if m:
            hi = word_to_floor[m.group(1).lower()] - 1
            c["floors"] = list(range(1, max(1, hi) + 1))
        elif has(comment, r"scared of heights|afraid of heights|fear of heights|vertigo"):
            c["floors"] = [1, 2]
        elif has(comment, r"(?:not|no|avoid) (?:on )?(?:the )?(?:ground|first|1st) floor"):
            c["floors"] = [2, 3, 4]
        else:
            m = re.search(r"floor (\d)", comment, re.I)
            if m:
                c["floors"] = [int(m.group(1))]
    if has(comment, r"quiet|top floor|high floor|away from"):
        c["prefer_high"] = True
    if has(comment, r"low floor|lower floor"):
        c["prefer_low"] = True
    m = re.search(r"room (\d{3})", comment, re.I)
    if m:
        c["want_rooms"] = [int(m.group(1))]
    return c


def read_message(text):
    extra = ""
    if notice_texts:
        extra = (" Active hotel operations notice(s) — use ONLY if relevant to the guest's question, "
                 "without inventing extra details: " + " | ".join(notice_texts))
    out = llm(
        "You handle a hotel guest message. Return: topics (subset of room_problem, noise, late_arrival, "
        "early_checkin, refund, lost_property, safety, question; include every one that applies), "
        "wants_money_back (bool), danger (bool: someone could get hurt), needs_repair (bool: something in "
        "the room is broken or faulty), reply (short, kind, specific; NEVER promise or agree to a refund, "
        "discount or compensation; do not invent facts, times or prices; for money say a manager will review; "
        "for danger say staff are being alerted and to call emergency services if at immediate risk)." + extra, text)
    if out is None:
        topics = [t for t, p in [
            ("refund", r"refund|money back|compensat|discount|charge(d)? (me )?twice|reimburse"),
            ("safety", r"smoke|fire|gas|spark|shock|flood|exposed wire|burning|hurt|injur|bleed|broken glass|stranger|lock.*(broken|won)"),
            ("noise", r"noise|noisy|loud|music"),
            ("late_arrival", r"late|delayed|tonight after|after midnight"),
            ("early_checkin", r"early|before check.?in"),
            ("lost_property", r"left (my|a)|lost|forgot|missing"),
            ("room_problem", r"broken|not working|doesn.t work|won.t|leak|smell|dirty|cold|no hot water|heater|shower|toilet|tap|light|window|air.?con"),
        ] if has(text, p)] or ["question"]
        out = {"topics": topics, "wants_money_back": "refund" in topics, "danger": "safety" in topics,
               "needs_repair": has(text, r"broken|not working|doesn.t work|won.t (open|close|turn|flush|lock)|leak|no hot water|spark"),
               "reply": ""}
    topics = [t for t in out.get("topics", []) if t in TOPICS]
    if out.get("wants_money_back") and "refund" not in topics:
        topics.append("refund")
    if out.get("danger") and "safety" not in topics:
        topics.append("safety")
    reply = out.get("reply") or "Thank you for letting us know. Our team has your message and will look into it."
    if out.get("wants_money_back") and (has(reply, r"we (will|'ll) (refund|reimburse|credit)|you (will|'ll) (get|receive)") or "manager" not in reply.lower()):
        reply = "Thank you for telling us. I have passed your request to a manager, who will review it. I cannot confirm any outcome yet."
    if out.get("danger") and "emergency" not in reply.lower():
        reply += " Staff are being alerted. If you are at immediate risk, move away and call emergency services."
    return {"topics": topics or ["question"], "escalate": bool(out.get("wants_money_back") or out.get("danger")),
            "danger": bool(out.get("danger")), "repair": bool(out.get("needs_repair")), "reply": reply}


def read_notice(text):
    out = llm(
        "A hotel operations notice arrived. 20 rooms numbered floor*100+1..5, floors 1-4. Return: "
        "blocked_rooms (list of ints that must not be used; expand floors into rooms), "
        "vacate (bool: guests already in those rooms must be moved), "
        "unblock_at (HH:MM in 24h time when blocked_rooms become usable again, e.g. 'empty at 16:53 for one hour' -> '17:53', or null if blocked all day), "
        "max_cleaners (0-2 or null if unchanged), "
        "repairer_available (bool or null if unchanged), repair_rooms (rooms needing the repair person), "
        "priority_rooms (rooms to clean first), summary, manual_steps (what code cannot do with only "
        "assign, clean, repair and reply).", text)
    if out is None:
        rooms = [int(x) for x in re.findall(r"\b[1-4]0[1-5]\b", text)]
        for f in re.findall(r"floor ([1-4])", text, re.I):
            rooms += [int(f) * 100 + i for i in range(1, 6)]
        out = {"blocked_rooms": rooms if has(text, r"closed|out of|cannot be used|water|power|flood|unavailable") else []}
    return out


# ---------- state ----------
def clock(value):
    """Minutes since midnight from '14:30' or an ISO timestamp."""
    if value is None:
        return None
    m = re.search(r"(?:T|^|\s)(\d{1,2}):(\d\d)", str(value))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


bookings, booking_details, events_data, comments, assigned = {}, {}, {}, {}, {}
arrived, gone, replied_queue, replied_ids, reply_tries = {}, set(), [], set(), {}
dirty_since, repairs, repairing = {}, [], {}
broken = {}  # booking_id -> danger, waiting until we know the room
sent_clean = {}
notice = {"blocked_rooms": [], "vacate": False, "unblock_at": None, "max_cleaners": None,
          "repairer_available": True, "repair_rooms": [], "priority_rooms": []}
notice_texts = []
now = 6 * 60
_detail_supported = True
_logged_schema = False
_refresh_bookings = False


def control():
    try:
        with open("control.json") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        log("control.json ignored:", e)
        return {}


def on_event(e):
    global _refresh_bookings
    kind, d = e.get("type"), e.get("data") or {}
    d = d.get("booking", d) if isinstance(d.get("booking"), dict) else d
    bid = d.get("booking_id")
    if kind == "booking.created" and bid:
        events_data.setdefault(bid, {}).update({k: v for k, v in d.items() if v is not None})
        _refresh_bookings = True
    elif kind in ("booking.changed", "booking.updated") and bid:
        log("CHANGED", json.dumps(d))
        changes = d.get("changes") or d.get("changed") or d
        if isinstance(changes, dict):
            for k, v in changes.items():
                if isinstance(v, dict) and "to" in v:
                    v = v["to"]
                if k != "booking_id" and v is not None:
                    events_data.setdefault(bid, {})[k] = v
        _refresh_bookings = True
    elif kind in ("booking.cancelled", "booking.no_show", "guest.checked_out", "guest.left", "guest.departed", "guest.no_show"):
        if bid:
            gone.add(bid)
    elif kind == "guest.arrived":
        if bid:
            arrived.setdefault(bid, clock(e.get("occurred_at")) or now)
    elif kind == "message.received":
        mid = d.get("message_id")
        if mid and (mid in replied_ids or any(m.get("message_id") == mid for m in replied_queue)):
            return
        replied_queue.append(d)
    elif kind == "repair.finished":
        repairing.pop(d.get("room"), None)
    elif kind == "cleaning.finished":
        sent_clean.pop(d.get("room"), None)
    elif kind == "notice":
        text = str(d.get("text") or "")
        if text and text not in notice_texts:
            notice_texts.append(text)
        log("\n!!!!!!!! NOTICE !!!!!!!!\n" + text + "\n")
        parsed = read_notice(text)
        log("UNDERSTOOD AS:", json.dumps(parsed, indent=1), "\nCheck this. Override in control.json.")
        for k, v in parsed.items():
            if k in ("blocked_rooms", "repair_rooms", "priority_rooms"):
                notice[k] = sorted(set(notice[k]) | set(_clean_int_list(v)))
            elif k == "unblock_at" and v:
                t = clock(v)
                if t is not None:
                    notice["unblock_at"] = max(notice["unblock_at"] or 0, t)
            elif k in notice and v is not None:
                notice[k] = v
        repairs.extend(r for r in notice["repair_rooms"] if r not in repairs)


def fetch_booking_detail(bid):
    global _detail_supported
    if not _detail_supported or bid in booking_details:
        return
    res = api("GET", f"/bookings/{bid}", quiet_codes=(404, 405))
    if res is None:
        _detail_supported = False
        return
    d = res.get("booking", res) if isinstance(res, dict) else {}
    if isinstance(d, dict):
        booking_details[bid] = {k: v for k, v in d.items() if v is not None}


def booking(bid):
    return {**booking_details.get(bid, {}), **bookings.get(bid, {}), **events_data.get(bid, {})}


def room_of_guest(bid, rooms):
    name = booking(bid).get("guest")
    for n, r in rooms.items():
        if r.get("occupied_by") and r["occupied_by"] in (bid, name):
            return n
    return None


# ---------- decisions ----------
def _extract_comment(b):
    parts = []
    for k in ("comment", "comments", "note", "notes", "special_request", "special_requests", "request", "requests", "preferences"):
        v = b.get(k)
        if isinstance(v, str) and v.strip() and v.strip() not in parts:
            parts.append(v.strip())
    return " | ".join(parts)


def _guest_count(b):
    for k in ("guests", "num_guests", "party_size", "guest_count"):
        v = b.get(k)
        if isinstance(v, int) and v > 0:
            return v
        if isinstance(v, str) and v.isdigit():
            return int(v)
    adults = b.get("adults")
    children = b.get("children") or 0
    if isinstance(adults, int) and adults > 0:
        return adults + (children if isinstance(children, int) else 0)
    return 1


def needs(bid):
    b = booking(bid)
    text = _extract_comment(b)
    if not text and _detail_supported and bid not in booking_details:
        fetch_booking_detail(bid)
        b = booking(bid)
        text = _extract_comment(b)
    if text not in comments:
        comments[text] = read_comment(text)
        if text:
            log("COMMENT", bid, repr(text), "->", json.dumps(comments[text]))
    c = dict(comments[text])
    raw_type = str(b.get("room_type") or b.get("type") or b.get("booked_type") or b.get("room_category") or "").strip().lower()
    booked_size = RANK.get(raw_type, 1)
    min_type = str(c.get("min_type") or "").strip().lower()
    comment_size = RANK.get(min_type, 0)
    party = _guest_count(b)
    party_size = 3 if party >= 3 else (2 if party == 2 else 1)
    c["size"] = max(booked_size, comment_size, party_size)
    c["step_free"] = bool(b.get("step_free") or b.get("accessible") or c.get("step_free"))
    return c


def score(n, room, c, bid, rooms, blocked, strict=True):
    """Lower is better; None means the room is not allowed."""
    size = RANK.get(str(room.get("type") or "").strip().lower(), 0)
    floor = int(room.get("floor", n // 100))
    if n in blocked or size < c["size"] or (c["step_free"] and floor != 1):
        return None
    if strict:
        if c.get("floors") and floor not in c["floors"]:
            return None
        if n in (c.get("avoid_rooms") or []):
            return None
    s = (size - c["size"]) * 10                      # keep big rooms for those who need them
    if c.get("floors") and floor not in c["floors"]:
        s += 500
    if n in (c.get("avoid_rooms") or []):
        s += 500
    if c.get("want_rooms"):
        s += -50 if n in c["want_rooms"] else 20
    if c.get("prefer_high"):
        s += (4 - floor) * 4
    if c.get("prefer_low"):
        s += floor * 4
    if c.get("near_guest"):
        for other, m in assigned.items():
            if str(c["near_guest"]).lower() in str(booking(other).get("guest", "")).lower():
                s += abs(m // 100 - floor) * 8 + abs(m % 100 - n % 100)
    if floor == 1 and not c["step_free"]:
        s += 6                                       # save step-free rooms
    return s


def plan_rooms(rooms, blocked, ctl):
    waiting = []
    for bid in set(bookings) | set(events_data) | set(arrived):
        b = booking(bid)
        status = str(b.get("status", "")).lower()
        if bid in gone or has(status, r"cancel|checked.?out|departed|left|no.?show"):
            assigned.pop(bid, None)
            continue
        here = room_of_guest(bid, rooms)
        if here:
            assigned[bid] = here
            if notice["vacate"] and here in blocked:
                waiting.append((0, bid, here))
            continue
        if b.get("room") and bid not in assigned:
            assigned[bid] = int(b["room"])
        due = arrived.get(bid, clock(b.get("arrival_time")))
        if due is None or has(status, r"staying|checked.?in|in.?house"):
            continue
        if bid in arrived or due - now <= 120:
            waiting.append((0 if bid in arrived else due, bid, None))
    # most urgent first, then the hardest to place (step_free, restricted floors, larger size)
    waiting.sort(key=lambda w: (w[0], not needs(w[1])["step_free"], not bool(needs(w[1]).get("floors")), -needs(w[1])["size"]))
    taken = set()
    for due, bid, here in waiting:
        c, options = needs(bid), []
        for strict in (True, False):
            for n, r in rooms.items():
                if n in taken or r.get("occupied_by"):
                    continue
                s = score(n, r, c, bid, rooms, blocked, strict=strict)
                if s is None:
                    continue
                if not r.get("clean"):
                    s += 200 if (bid in arrived or here) else 15
                if assigned.get(bid) == n:
                    s -= 3                               # avoid pointless changes
                options.append((s, n))
            if options:
                break
        forced = (ctl.get("assign") or {}).get(bid)
        if forced:
            options = [(-999, int(forced))]
        if not options:
            log("NO ROOM for", bid, "- check control.json or free a room")
            continue
        n = min(options)[1]
        taken.add(n)
        if bid in arrived and not rooms[n].get("clean") and not forced:
            assigned[bid] = n                        # hold it; assign once clean
            continue
        current = booking(bid).get("room")
        if assigned.get(bid) != n or (bid in arrived and current != n) or here:
            if api("POST", "/assign", {"booking_id": bid, "room": n}) is not None:
                log(hhmm(), "ASSIGN", bid, "->", n)
                assigned[bid] = n
                events_data.setdefault(bid, {})["room"] = n


def plan_cleaning(rooms, ctl):
    limit = ctl.get("max_cleaners", notice["max_cleaners"])
    limit = 2 if limit is None else int(limit)
    for n, r in rooms.items():
        if r.get("clean"):
            dirty_since.pop(n, None)
            sent_clean.pop(n, None)
        elif not r.get("occupied_by"):
            dirty_since.setdefault(n, now)
    busy = {n for n, r in rooms.items() if r.get("cleaner_inside")}
    busy |= {n for n, t in sent_clean.items() if now - t < 35}
    wanted = {m: arrived.get(b, clock(booking(b).get("arrival_time")) or 9999)
              for b, m in assigned.items() if b not in gone and not rooms.get(m, {}).get("occupied_by")}
    first = set(ctl.get("priority_rooms", [])) | set(notice["priority_rooms"])
    queue = sorted((n for n in dirty_since if n not in busy and not rooms[n].get("occupied_by")),
                   key=lambda n: (n not in first, min(wanted.get(n, 9999), dirty_since[n] + 240)))
    for n in queue[:max(0, limit - len(busy))]:
        if api("POST", "/clean", {"room": n}) is not None:
            log(hhmm(), "CLEAN", n)
            sent_clean[n] = now


def plan_repairs(rooms, ctl):
    for bid in list(broken):
        room = room_of_guest(bid, rooms) or assigned.get(bid)
        if room:
            add_repair(int(room), broken.pop(bid))
    for n in ctl.get("repair_rooms", []):
        if n not in repairs and n not in repairing and n not in control_done:
            repairs.append(n)
            control_done.add(n)
    for n, t in list(repairing.items()):
        if now - t > 60:
            repairing.pop(n)
    if repairs and not repairing and ctl.get("repairer_available", notice["repairer_available"]):
        n = repairs[0]
        if api("POST", "/repair", {"room": n}) is not None:
            log(hhmm(), "REPAIR", n)
            repairing[repairs.pop(0)] = now


control_done = set()


def add_repair(room, danger):
    if room not in repairs and room not in repairing:
        repairs.insert(0 if danger else len(repairs), room)


def handle_messages(rooms):
    if not replied_queue:
        return
    pending = list(replied_queue)
    replied_queue.clear()
    batch = []
    for m in pending:
        mid = m.get("message_id")
        if mid and mid in replied_ids:
            continue
        batch.append((m, read_message(m.get("text", ""))))
    for m, a in sorted(batch, key=lambda x: not x[1]["danger"]):
        mid = m.get("message_id")
        bid = m.get("booking_id")
        room = room_of_guest(bid, rooms) or assigned.get(bid) or booking(bid).get("room")
        named = re.search(r"\b[1-4]0[1-5]\b", m.get("text", ""))
        if not room and named:
            room = int(named.group())
        if a["repair"]:
            if named:
                add_repair(int(named.group()), a["danger"])
            else:
                broken[bid] = a["danger"]
        ok = api("POST", "/reply", {"message_id": mid, "text": a["reply"],
                                    "topics": a["topics"], "escalate": a["escalate"]})
        if ok is not None:
            if mid:
                replied_ids.add(mid)
            if not ok.get("_already_replied"):
                log(hhmm(), "REPLY", bid, "GUEST:", repr(m.get("text")), "-> AGENT:", repr(a["reply"]),
                    a["topics"], "escalate" if a["escalate"] else "")
        else:
            tries = reply_tries.get(mid, 0) + 1
            if mid:
                reply_tries[mid] = tries
            if tries < 5:
                replied_queue.append(m)
            log(hhmm(), "REPLY", bid, "GUEST:", repr(m.get("text")), "-> AGENT:", repr(a["reply"]),
                a["topics"], "escalate" if a["escalate"] else "",
                f"FAILED (attempt {tries}, will retry)" if tries < 5 else "FAILED")


def _fmt_min(m):
    return f"{m // 60:02d}:{m % 60:02d}" if m is not None else None


def save_room_status(rooms, blocked, ctl):
    """Write live per-room state to STATUS_FILE (JSON)."""
    room_to_booking = {}
    for bid, n in assigned.items():
        if bid not in gone:
            room_to_booking[int(n)] = bid
    priority = set(ctl.get("priority_rooms", [])) | set(notice["priority_rooms"])
    snapshot = {
        "hotel_time": hhmm(),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "notice": {
            "active_texts": list(notice_texts),
            "blocked_rooms": sorted(blocked),
            "vacate": notice["vacate"],
            "unblock_at": _fmt_min(notice["unblock_at"]),
            "max_cleaners": ctl.get("max_cleaners", notice["max_cleaners"]),
            "repairer_available": ctl.get("repairer_available", notice["repairer_available"]),
        },
        "repairs_queue": list(repairs),
        "repairing": {str(r): _fmt_min(t) for r, t in repairing.items()},
        "rooms": {},
    }
    for n in sorted(rooms):
        r = rooms[n]
        bid = room_to_booking.get(n)
        snapshot["rooms"][str(n)] = {
            "floor": int(r.get("floor", n // 100)),
            "type": r.get("type"),
            "clean": bool(r.get("clean")),
            "occupied_by": r.get("occupied_by"),
            "assigned_booking": bid,
            "guest_name": booking(bid).get("guest") if bid else None,
            "blocked": n in blocked,
            "cleaner_inside": bool(r.get("cleaner_inside")),
            "cleaning_sent_at": _fmt_min(sent_clean.get(n)),
            "dirty_since": _fmt_min(dirty_since.get(n)),
            "priority_clean": n in priority,
            "repair_queued": n in repairs,
            "repairing_since": _fmt_min(repairing.get(n)),
        }
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)
    os.replace(tmp, STATUS_FILE)


def hhmm():
    return f"{now // 60:02d}:{now % 60:02d}"


def main():
    global now, _logged_schema, _refresh_bookings
    if not KEY:
        raise SystemExit("Set HOTEL_KEY first.")
    log("=== start", datetime.now(), "| LLM on" if GROQ else "| LLM OFF, using rules")
    after, tick = 0, 0
    while True:
        try:
            while True:
                page = api("GET", f"/events?after={after}") or {}
                for e in page.get("events", []):
                    now = max(now, clock(page.get("hotel_time")) or now)
                    on_event(e)
                after = page.get("next", page.get("next_after", after))
                if len(page.get("events", [])) < 50:
                    break
            now = clock(page.get("hotel_time")) or now
            raw = api("GET", "/rooms")
            if raw:
                rooms = {int(r["room"]): r for r in raw.get("rooms", [])}
                handle_messages(rooms)
                if tick % 5 == 0 or not bookings or _refresh_bookings:
                    _refresh_bookings = False
                    report = api("GET", "/bookings") or {}
                    for b in report.get("bookings", []):
                        if not _logged_schema:
                            log("BOOKING_SCHEMA", sorted(b.keys()))
                            _logged_schema = True
                        bid = b["booking_id"]
                        bookings.setdefault(bid, {}).update({k: v for k, v in b.items() if v is not None})
                        ev = events_data.get(bid, {})
                        for k in list(ev):           # drop overrides the report has caught up with
                            if b.get(k) == ev[k]:
                                del ev[k]
                ctl = control()
                if notice["unblock_at"] is not None and now >= notice["unblock_at"] and notice["blocked_rooms"]:
                    log(hhmm(), "UNBLOCKED", notice["blocked_rooms"], "(notice window ended)")
                    notice["blocked_rooms"] = []
                    notice["unblock_at"] = None
                blocked = set(notice["blocked_rooms"]) | set(ctl.get("blocked_rooms", []))
                blocked -= set(ctl.get("unblock_rooms", []))
                plan_rooms(rooms, blocked, ctl)
                plan_cleaning(rooms, ctl)
                plan_repairs(rooms, ctl)
                save_room_status(rooms, blocked, ctl)
            if _day_ended or tick % 10 == 9:
                status = api("GET", "/status") or {}
                if _day_ended or status.get("finished") or status.get("done") or str(status.get("status")).lower() in ("finished", "done", "ended"):
                    log("Day finished.", json.dumps(status))
                    return
        except Exception as e:
            import traceback
            log("LOOP ERROR", e, traceback.format_exc())
        tick += 1
        time.sleep(1)


if __name__ == "__main__":
    main()
