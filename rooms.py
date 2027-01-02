"""Парный режим: общий холст и дуэль на скорость. Комнаты живут в памяти сервера."""
import random, re, secrets, time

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


def find_room(code, user_id, name):
    """Подбор соперника: своя комната с соперником, иначе чужая ждущая, иначе ждём сами."""
    now = time.time()
    own = ROOMS.get(code)
    if own and own.get("find") and user_id in own["players"]:
        if len(own["players"]) == 2:
            return code
    else:
        own, code = None, ""
    for other, room in ROOMS.items():
        # ждущий опрашивает сервер каждую секунду; кто молчит дольше, тот ушёл
        if room.get("find") and other != code and len(room["players"]) == 1 \
                and user_id not in room["players"] and now - room["used"] < 5:
            if own:
                del ROOMS[code]
            join_room(other, user_id, name)
            start_duel(ROOMS[other])
            return other
    if not own:
        code = create_room(user_id, name)
        ROOMS[code]["find"] = True
    return code


def start_duel(room):
    now = time.time()
    room["duel"] = {"begin": now + 3, "end": now + 3 + DUEL_SECONDS, "tasks": [],
                    "score": {u: 0 for u in room["players"]}, "pos": {u: 0 for u in room["players"]}}


def make_task():
    a, b, x = random.randint(2, 12), random.randint(2, 12), random.randint(-9, 12)
    kind = random.randrange(5)
    if kind == 0:
        return f"{a * 3} × {b}", a * 3 * b
    if kind == 1:
        return f"{a * b} : {a} + {x if x >= 0 else f'(−{-x})'}", b + x
    if kind == 2:
        return f"Найди x: {a}x + {b} = {a * x + b}", x
    if kind == 3:
        return f"{a}² − {b}²", a * a - b * b
    return f"√{a * a} + {b}", a + b


def clean_stroke(s):
    points = [{"x": float(p["x"]), "y": float(p["y"])} for p in s["points"][:600]]
    return {"eraser": bool(s.get("eraser")), "points": points}


def handle(user_id, body, name="Ты"):
    """Общий опрос комнаты: принимает новые штрихи или ответ, возвращает состояние."""
    import game  # здесь, а не сверху: game сам зависит от study_map, который подключает rooms
    pick = find_room if body.get("find") else my_room
    code = pick(str(body.get("room") or ""), user_id, name)
    room = ROOMS[code]
    room["players"][user_id] = name
    now = room["used"] = time.time()
    seen = room.setdefault("seen", {})
    seen[user_id] = now
    if body.get("clear"):
        room["strokes"], room["epoch"] = [], room["epoch"] + 1
    for s in body.get("strokes", [])[:20]:
        if len(room["strokes"]) < 3000:
            room["strokes"].append(clean_stroke(s))
    duel = room["duel"]
    if body.get("start") and len(room["players"]) == 2 and (not duel or now > duel["end"]):
        start_duel(room)
        duel = room["duel"]
    since = int(body.get("since", 0)) if body.get("epoch") == room["epoch"] else 0
    others = [u for u in room["players"] if u != user_id]
    out = {"room": code, "players": list(room["players"].values()), "epoch": room["epoch"],
           "rival": room["players"][others[0]] if others else "",
           "left_game": bool(others) and others[0] in seen and now - seen[others[0]] > 10,
           "strokes": room["strokes"][since:], "total": len(room["strokes"]), "duel": None}
    if len(room["players"]) == 2 and room.get("met") != set(room["players"]):
        room["met"] = set(room["players"])
        game.meet(*room["players"])
    if duel:
        running = duel["begin"] <= now <= duel["end"]
        if now > duel["end"] and "winner" not in duel:  # рейтинг начисляется один раз
            (first, a), (second, b) = duel["score"].items()
            duel["winner"] = None if a == b else first if a > b else second
            duel["gain"] = game.win_duel(duel["winner"]) if duel["winner"] else 0

        def task(n):
            while len(duel["tasks"]) <= n:
                duel["tasks"].append(make_task())
            return duel["tasks"][n]

        if running and "answer" in body:
            # принимаем «x = 3», «+5», пробелы и любые знаки минуса
            answer = re.sub(r"[−–—]", "-", str(body["answer"]).lower().replace(" ", ""))
            answer = re.sub(r"^[xх]=", "", answer).rstrip(".").lstrip("+")
            pos = duel["pos"][user_id]
            if body.get("n", pos) == pos:  # повторная отправка старого примера не считается за следующий
                right = str(task(pos)[1])
                out["right"], out["was"] = answer == right, f"{task(pos)[0]} → {right}"
                if out["right"]:
                    duel["score"][user_id] += 1
                duel["pos"][user_id] += 1
        out["duel"] = {
            "wait": max(0, duel["begin"] - now), "left": max(0, duel["end"] - max(now, duel["begin"])),
            "task": task(duel["pos"][user_id])[0] if running else "", "n": duel["pos"][user_id],
            "gain": duel.get("gain", 0) if duel.get("winner") == user_id else 0,
            "me": duel["score"].get(user_id, 0),
            "other": sum(v for u, v in duel["score"].items() if u != user_id),
        }
    return out
