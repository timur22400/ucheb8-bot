"""Панель создателя: монеты, опыт, вес питомца, энергия и права."""
import os

import game
import study_map as m


def is_owner(user_id):
    return str(user_id) == os.getenv("ADMIN_ID", "").strip()


def _number(value, low, high):
    try:
        number = float(str(value).replace(",", ".").strip())
    except ValueError as exc:
        raise m.AIError("Напиши число") from exc
    if not low <= number <= high:  # заодно отсекает nan и inf
        raise m.AIError(f"Число должно быть от {low} до {high}")
    return number


def card(user_id):
    data = game.info(user_id)
    nick, name, admin = m.query("SELECT nick, name, admin FROM players WHERE user_id=?", (user_id,))[0]
    pet = data["animal"]
    grams = game.pet_state(user_id)["grams"] if pet else 0
    return {"id": user_id, "name": nick or name, "coins": data["coins"], "xp": m.state_of(user_id)["xp"],
            "pet": pet, "kg": grams / 1000, "energy": data["energy"], "infinite": data["infinite"],
            "admin": bool(admin) or is_owner(user_id), "owner": is_owner(user_id)}


def handle(user_id, body):
    game.player(user_id)
    if not game.is_admin(user_id):
        raise m.AIError("Эта панель только для создателя бота")
    action = body.get("action", "list")
    if action == "list":
        wanted = game.nick_key(str(body.get("q", "")).strip())
        rows = m.query("SELECT user_id, IFNULL(nick, name), coins FROM players WHERE IFNULL(gone,0)=0 ORDER BY rowid DESC")
        players = [{"id": u, "name": n, "coins": c, "me": u == user_id} for u, n, c in rows
                   if not wanted or wanted in game.nick_key(n or "") or wanted == str(u)]
        done, every = m.prepared()
        return {"players": players[:50], "total": len(rows), "me": user_id, "prepared": done, "lessons": every}
    target = int(body["id"])
    if not m.query("SELECT 1 FROM players WHERE user_id=?", (target,)):
        raise m.AIError("Такого ученика нет")
    if action == "coins":
        amount = int(_number(body["value"], -10**9, 10**9))
        m.query("UPDATE players SET coins=MAX(0, coins+?) WHERE user_id=?", (amount, target))
    elif action == "xp":
        amount = int(_number(body["value"], -10**9, 10**9))
        earned = m.state_of(target)["xp"]
        m.query("UPDATE players SET bonus_xp=IFNULL(bonus_xp,0)+? WHERE user_id=?", (max(amount, -earned), target))
    elif action == "weight":
        pet = game.info(target)["animal"]
        if not pet:
            raise m.AIError("У этого ученика нет питомца")
        low, high = game.PETS[pet]
        grams = int(_number(body["value"], low / 1000, high / 1000) * 1000)
        m.query("INSERT OR IGNORE INTO pet_food (user_id, pet, grams) VALUES (?,?,?)", (target, pet, grams))
        m.query("UPDATE pet_food SET grams=? WHERE user_id=? AND pet=?", (grams, target, pet))
    elif action == "infinite":
        m.query("UPDATE players SET infinite=? WHERE user_id=?", (int(body["on"] is True), target))
    elif action == "admin":
        # раздавать и забирать панель может только сам создатель, чтобы её не отобрали
        if not is_owner(user_id):
            raise m.AIError("Выдавать и забирать панель может только создатель")
        m.query("UPDATE players SET admin=? WHERE user_id=?", (int(body["on"] is True), target))
    elif action != "get":
        raise ValueError
    return card(target)
