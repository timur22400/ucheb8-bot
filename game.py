"""Огонёк, монеты, клан, питомец, главный экран и тест по теме."""
import hashlib, json, os, secrets, time
from datetime import datetime, timedelta, timezone

import study_map as m

NSK = timezone(timedelta(hours=7))
CLAN_PRICE, CLAN_SIZE, PRIZES = 500, 12, (10, 6, 3)
FOOD_PRICE, FOOD_GRAMS = 2, 100
# стартовый и наибольший вес в граммах
PETS = {"cat": (500, 1_500_000), "parrot": (40, 1_000_000), "hamster": (50, 2_000_000)}
BACKGROUNDS = ["black", "cat", "hamster", "parrot"]
TEST_SIZE, TEST_PASS = 5, 4
_ready = set()


def init():
    path = os.getenv("BOT_DB_PATH", "ucheb8_tutor.db")
    if path in _ready and os.path.exists(path):
        return
    for sql in (
        "CREATE TABLE IF NOT EXISTS players (user_id INTEGER PRIMARY KEY, name TEXT, tz INTEGER DEFAULT 420, coins INTEGER DEFAULT 0, bg TEXT DEFAULT 'black', pet TEXT DEFAULT '', clan TEXT, last_lesson TEXT)",
        "CREATE TABLE IF NOT EXISTS days (user_id INTEGER, day TEXT, PRIMARY KEY (user_id, day))",
        "CREATE TABLE IF NOT EXISTS paid (user_id INTEGER, key TEXT, PRIMARY KEY (user_id, key))",
        "CREATE TABLE IF NOT EXISTS xp_log (user_id INTEGER, xp INTEGER, created REAL)",
        "CREATE TABLE IF NOT EXISTS pet_food (user_id INTEGER, pet TEXT, grams INTEGER, PRIMARY KEY (user_id, pet))",
        "CREATE TABLE IF NOT EXISTS clans (code TEXT PRIMARY KEY, owner INTEGER, name TEXT)",
        "CREATE TABLE IF NOT EXISTS clan_payouts (code TEXT, day TEXT, PRIMARY KEY (code, day))",
        "CREATE TABLE IF NOT EXISTS topic_tests (user_id INTEGER, prefix TEXT, passed INTEGER DEFAULT 0, PRIMARY KEY (user_id, prefix))",
    ):
        m.query(sql)
    _ready.add(path)


def change(sql, args=()):
    """Выполняет запрос и говорит, сколько строк изменилось (нужно для честных покупок)."""
    conn = m.db()
    try:
        with conn:
            return conn.execute(sql, args).rowcount
    finally:
        conn.close()


def player(user_id, name=""):
    init()
    m.query("INSERT OR IGNORE INTO players (user_id, name) VALUES (?,?)", (user_id, name or "Ученик"))
    if name:
        m.query("UPDATE players SET name=? WHERE user_id=?", (name[:30], user_id))


def set_tz(user_id, minutes, name=""):
    player(user_id, name)
    if minutes is not None and -840 <= int(minutes) <= 840:
        m.query("UPDATE players SET tz=? WHERE user_id=?", (int(minutes), user_id))


def today(user_id):
    player(user_id)
    tz = m.query("SELECT tz FROM players WHERE user_id=?", (user_id,))[0][0]
    return datetime.now(timezone(timedelta(minutes=tz))).date()


def streak(user_id):
    """(сколько дней подряд, горит ли огонёк сегодня)."""
    day = today(user_id)
    days = {r[0] for r in m.query("SELECT day FROM days WHERE user_id=?", (user_id,))}
    lit = day.isoformat() in days
    cur, count = day if lit else day - timedelta(days=1), 0
    while cur.isoformat() in days:
        count, cur = count + 1, cur - timedelta(days=1)
    return count, lit


def reward(user_id, key, xp=0):
    """Монета за верно решённый пример; за один и тот же пример — только раз."""
    day = today(user_id).isoformat()
    m.query("INSERT OR IGNORE INTO days VALUES (?,?)", (user_id, day))
    digest = hashlib.sha256(str(key).encode()).hexdigest()
    if not change("INSERT OR IGNORE INTO paid VALUES (?,?)", (user_id, digest)):
        return 0
    m.query("UPDATE players SET coins=coins+1 WHERE user_id=?", (user_id,))
    if xp:
        m.query("INSERT INTO xp_log VALUES (?,?,?)", (user_id, xp, time.time()))
    return 1


def spend(user_id, price):
    if not change("UPDATE players SET coins=coins-? WHERE user_id=? AND coins>=?", (price, user_id, price)):
        raise m.AIError(f"Не хватает монет: нужно {price}")


def info(user_id):
    player(user_id)
    coins, bg, pet = m.query("SELECT coins, bg, pet FROM players WHERE user_id=?", (user_id,))[0]
    count, lit = streak(user_id)
    return {"coins": coins, "bg": bg, "animal": pet, "streak": count, "lit": lit}


# ---------- главный экран ----------
def remember_lesson(user_id, grade, subject, topic):
    player(user_id)
    row = m.query("SELECT last_lesson FROM players WHERE user_id=?", (user_id,))[0][0]
    items = [x for x in json.loads(row or "[]") if x != [grade, subject, topic]]
    m.query("UPDATE players SET last_lesson=? WHERE user_id=?",
            (json.dumps([[grade, subject, topic]] + items[:4], ensure_ascii=False), user_id))


def recent(user_id):
    player(user_id)
    row = m.query("SELECT last_lesson FROM players WHERE user_id=?", (user_id,))[0][0]
    out = []
    for grade, subject, topic in json.loads(row or "[]"):
        prefix = f"{grade}|{subject}|{topic}"
        if test_passed(user_id, prefix):
            continue
        done = sum(len(m.done_of(user_id, f"{prefix}|{n}")) for n in range(1, len(m.STEPS) + 1))
        out.append({"grade": grade, "subject": subject, "topic": topic, "done": done, "total": sum(m.STEPS)})
    return out


# ---------- питомец ----------
def pet_state(user_id):
    data = info(user_id)
    pet = data["animal"]
    grams = 0
    if pet:
        row = m.query("SELECT grams FROM pet_food WHERE user_id=? AND pet=?", (user_id, pet))
        grams = row[0][0] if row else PETS[pet][0]
    return {**data, "grams": grams, "max": PETS[pet][1] if pet else 0, "price": FOOD_PRICE, "portion": FOOD_GRAMS}


def pet_action(user_id, body):
    player(user_id)
    if "choose" in body:
        pet = body["choose"]
        if pet not in PETS:
            raise ValueError
        m.query("UPDATE players SET pet=? WHERE user_id=?", (pet, user_id))
    elif body.get("feed"):
        state = pet_state(user_id)
        if not state["animal"]:
            raise m.AIError("Сначала выбери питомца")
        if state["grams"] >= state["max"]:
            raise m.AIError("Питомец уже наелся до предела!")
        spend(user_id, FOOD_PRICE)
        m.query("INSERT OR IGNORE INTO pet_food VALUES (?,?,?)", (user_id, state["animal"], state["grams"]))
        m.query("UPDATE pet_food SET grams=MIN(grams+?, ?) WHERE user_id=? AND pet=?",
                (FOOD_GRAMS, state["max"], user_id, state["animal"]))
    return pet_state(user_id)


# ---------- клан ----------
def clan_of(user_id):
    player(user_id)
    return m.query("SELECT clan FROM players WHERE user_id=?", (user_id,))[0][0]


def day_xp(user_id, day):
    start = datetime(day.year, day.month, day.day, tzinfo=NSK).timestamp()
    return m.query("SELECT IFNULL(SUM(xp),0) FROM xp_log WHERE user_id=? AND created>=? AND created<?",
                   (user_id, start, start + 86400))[0][0]


def payouts():
    """Награды за вчерашний день (по Новосибирску). Безопасно вызывать сколько угодно раз."""
    init()
    day = datetime.now(NSK).date() - timedelta(days=1)
    won = []
    for (code,) in m.query("SELECT code FROM clans"):
        if not change("INSERT OR IGNORE INTO clan_payouts VALUES (?,?)", (code, day.isoformat())):
            continue
        scores = [(day_xp(u, day), u) for (u,) in m.query("SELECT user_id FROM players WHERE clan=?", (code,))]
        for place, ((xp, user_id), prize) in enumerate(zip(sorted(scores, reverse=True), PRIZES), 1):
            if xp > 0:
                m.query("UPDATE players SET coins=coins+? WHERE user_id=?", (prize, user_id))
                won.append((user_id, place, prize))
    return won


def clan_state(user_id):
    code = clan_of(user_id)
    if not code:
        return {**info(user_id), "clan": None, "price": CLAN_PRICE}
    owner, name = m.query("SELECT owner, name FROM clans WHERE code=?", (code,))[0]
    day = datetime.now(NSK).date()
    members = []
    for u, nick in m.query("SELECT user_id, name FROM players WHERE clan=?", (code,)):
        total = len(m.query("SELECT 1 FROM map_done WHERE user_id=?", (u,))) * m.XP_PER_EXAMPLE
        members.append({"name": nick, "today": day_xp(u, day), "xp": total, "me": u == user_id})
    members.sort(key=lambda x: (-x["today"], -x["xp"]))
    link = f"https://t.me/{os.getenv('BOT_USERNAME', '')}?start=clan_{code}" if owner == user_id else ""
    return {**info(user_id), "clan": name, "members": members, "link": link, "owner": owner == user_id,
            "size": CLAN_SIZE, "prizes": PRIZES}


def join_clan(user_id, code):
    player(user_id)
    if not m.query("SELECT 1 FROM clans WHERE code=?", (code,)):
        return "Такого клана уже нет."
    current = clan_of(user_id)
    if current:
        return "Ты уже в этом клане." if current == code else "Сначала выйди из своего клана."
    ok = change("UPDATE players SET clan=? WHERE user_id=? AND clan IS NULL AND (SELECT COUNT(*) FROM players WHERE clan=?)<?",
                (code, user_id, code, CLAN_SIZE))
    return "Ты в клане! Открой «Карту уроков» → «Клан»." if ok else "В клане уже 12 человек."


def clan_action(user_id, body):
    player(user_id)
    if "create" in body:
        name = str(body["create"]).strip()[:30]
        if not name:
            raise m.AIError("Придумай название клана")
        if clan_of(user_id):
            raise m.AIError("Ты уже в клане")
        spend(user_id, CLAN_PRICE)
        code = secrets.token_hex(5)
        m.query("INSERT INTO clans VALUES (?,?,?)", (code, user_id, name))
        m.query("UPDATE players SET clan=? WHERE user_id=?", (code, user_id))
    elif body.get("leave"):
        code = clan_of(user_id)
        if code and m.query("SELECT 1 FROM clans WHERE code=? AND owner=?", (code, user_id)):
            m.query("UPDATE players SET clan=NULL WHERE clan=?", (code,))
            m.query("DELETE FROM clans WHERE code=?", (code,))
        else:
            m.query("UPDATE players SET clan=NULL WHERE user_id=?", (user_id,))
    payouts()
    return clan_state(user_id)


# ---------- тест по теме ----------
def test_passed(user_id, prefix):
    init()
    return bool(m.query("SELECT 1 FROM topic_tests WHERE user_id=? AND prefix=? AND passed=1", (user_id, prefix)))


def _topic(body):
    grade, subject, topic, _, key = m.parse_lesson({**body, "step": 0})
    return grade, subject, topic, key.rsplit("|", 1)[0]


async def topic_test(user_id, body):
    grade, subject, topic, prefix = _topic(body)
    if not m.topic_done(user_id, prefix):
        raise m.AIError("Тест откроется, когда пройдёшь все ступени")
    raw = await m.gemini(
        f"Составь тест: {grade} класс, предмет «{subject}», тема «{topic}». Ровно {TEST_SIZE} вопросов по всей теме, "
        "у каждого короткий проверяемый ответ. Без Markdown и LaTeX. "
        'Верни только JSON-массив [{"q": "вопрос", "a": "ответ"}].', as_json=True)
    try:
        tasks = [{"q": str(x["q"]), "a": str(x["a"])} for x in raw][:TEST_SIZE]
    except (TypeError, KeyError) as exc:
        raise m.AIError("Тест получился неверным. Нажми ещё раз.") from exc
    if len(tasks) != TEST_SIZE:
        raise m.AIError("Тест получился неполным. Нажми ещё раз.")
    m.query("INSERT OR REPLACE INTO map_lessons VALUES (?,?,?)",
            (user_id, "test|" + prefix, json.dumps({"tasks": tasks}, ensure_ascii=False)))
    return {"tasks": [t["q"] for t in tasks], "need": TEST_PASS}


async def topic_test_check(user_id, body):
    _, subject, _, prefix = _topic(body)
    row = m.query("SELECT body FROM map_lessons WHERE user_id=? AND lesson=?", (user_id, "test|" + prefix))
    tasks = json.loads(row[0][0])["tasks"]
    answers, results = list(body["answers"]), []
    for i, task in enumerate(tasks):
        text = str(answers[i] if i < len(answers) else "").strip()[:500]
        ok = (await m.check(task["q"], task["a"], answer=text))[0] if text else False
        if ok:
            reward(user_id, f"test|{prefix}|{task['q']}")
        else:
            m.extras.add_mistake(user_id, subject, task)
        results.append(ok)
    passed = sum(results) >= TEST_PASS
    if passed:
        m.query("INSERT OR REPLACE INTO topic_tests VALUES (?,?,1)", (user_id, prefix))
    # неудачный тест при следующей попытке составляется заново
    m.query("DELETE FROM map_lessons WHERE user_id=? AND lesson=?", (user_id, "test|" + prefix))
    return {"results": results, "score": sum(results), "total": len(tasks), "passed": passed}
