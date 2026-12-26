"""Парный режим: общий холст и дуэль на скорость. Комнаты живут в памяти сервера."""
import random, secrets, time

ROOMS: dict = {}
CURRENT: dict = {}  # в какой комнате ученик сейчас
DUEL_SECONDS = 60


def create_room(user_id, name):
    now = time.time()
    for code in [c for c, r in ROOMS.items() if now - r["used"] > 6 * 3600]:
        del ROOMS[code]
    code = secrets.token_hex(4)
    ROOMS[code] = {"used": now, "players": {user_id: name}, "strokes": [], "epoch": 0, "duel": None}
    CURRENT[user_id] = code
    return code


def join_room(code, user_id, name):
    room = ROOMS.get(code)
    if not room or (user_id not in room["players"] and len(room["players"]) >= 2):
        return None
    room["players"][user_id] = name
    room["used"] = time.time()
    CURRENT[user_id] = code
    return room


def my_room(code, user_id, name):
    """Комната по коду, иначе текущая комната ученика, иначе новая."""
    for c in (code, CURRENT.get(user_id)):
        if c in ROOMS and user_id in ROOMS[c]["players"]:
            return c
    return create_room(user_id, name)


def make_task():
    a, b, x = random.randint(2, 12), random.randint(2, 12), random.randint(-9, 12)
    kind = random.randrange(5)
    if kind == 0:
        return f"{a * 3} × {b}", a * 3 * b
    if kind == 1:
        return f"{a * b} : {a} + {x}", b + x
    if kind == 2:
        return f"Найди x: {a}x + {b} = {a * x + b}", x
    if kind == 3:
        return f"{a}² − {b}²", a * a - b * b
    return f"√{a * a} + {b}", a + b


def clean_stroke(s):
    points = [{"x": float(p["x"]), "y": float(p["y"])} for p in s["points"][:600]]
    return {"eraser": bool(s.get("eraser")), "points": points}


def handle(user_id, body):
    """Общий опрос комнаты: принимает новые штрихи или ответ, возвращает состояние."""
    code = my_room(str(body.get("room") or ""), user_id, "Ты")
    room = ROOMS[code]
    now = room["used"] = time.time()
    if body.get("clear"):
        room["strokes"], room["epoch"] = [], room["epoch"] + 1
    for s in body.get("strokes", [])[:20]:
        if len(room["strokes"]) < 3000:
            room["strokes"].append(clean_stroke(s))
    duel = room["duel"]
    if body.get("start") and len(room["players"]) == 2 and (not duel or now > duel["end"]):
        duel = room["duel"] = {"begin": now + 3, "end": now + 3 + DUEL_SECONDS, "tasks": [],
                               "score": {u: 0 for u in room["players"]}, "pos": {u: 0 for u in room["players"]}}
    since = int(body.get("since", 0)) if body.get("epoch") == room["epoch"] else 0
    out = {"room": code, "players": list(room["players"].values()), "epoch": room["epoch"],
           "strokes": room["strokes"][since:], "total": len(room["strokes"]), "duel": None}
    if duel:
        running = duel["begin"] <= now <= duel["end"]

        def task(n):
            while len(duel["tasks"]) <= n:
                duel["tasks"].append(make_task())
            return duel["tasks"][n]

        if running and "answer" in body:
            answer = str(body["answer"]).strip().replace("−", "-")
            out["right"] = answer == str(task(duel["pos"][user_id])[1])
            if out["right"]:
                duel["score"][user_id] += 1
            duel["pos"][user_id] += 1
        out["duel"] = {
            "wait": max(0, duel["begin"] - now), "left": max(0, duel["end"] - max(now, duel["begin"])),
            "task": task(duel["pos"][user_id])[0] if running else "",
            "me": duel["score"].get(user_id, 0),
            "other": sum(v for u, v in duel["score"].items() if u != user_id),
        }
    return out
