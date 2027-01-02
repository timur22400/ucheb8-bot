"""Огонёк, монеты, клан, питомец, главный экран и тест по теме."""
import asyncio, hashlib, json, os, random, re, secrets, sqlite3, time
from datetime import date, datetime, timedelta, timezone

import study_map as m

NSK = timezone(timedelta(hours=7))
CLAN_PRICE, CLAN_SIZE, PRIZES = 500, 12, (10, 6, 3)
FOOD_PRICE, FOOD_GRAMS = 2, 100
# стартовый и наибольший вес в граммах
PETS = {"cat": (500, 1_500_000), "parrot": (40, 1_000_000), "hamster": (50, 2_000_000)}
BACKGROUNDS = ["black", "cat", "hamster", "parrot", "space"]
# скины котика: price — цена в монетах, level — вместо покупки выдаётся за уровень
SKINS = {
    "gray": {"name": "Британская короткошёрстная", "price": 50},
    "home": {"name": "Домашняя", "price": 100},
    "metis": {"name": "Метис", "price": 200},
    "fold": {"name": "Шотландская вислоухая", "level": 25},
}
LEVEL_COINS = 5
MENTORS = ("musk", "hawking", "einstein", "tesla")
# (похвала, поддержка после ошибки) — это слова приложения по мотивам их дел, а не цитаты
MENTOR_PHRASES = {
    "musk": (["Отличный старт: прямо на Марс! 🚀", "Есть взлёт! Следующая ступень пошла 🚀", "Точная посадка, ответ верный! 🛰️"],
             ["Ракеты тоже взлетают не с первого раза. Пробуй ещё! 🚀", "Чиним и запускаем снова 🔧"]),
    "hawking": (["Ещё одна тайна раскрыта! 🌌", "Ты разгадал это, как загадку чёрной дыры ✨", "Смотри на звёзды: ты к ним всё ближе 🌠"],
                ["Большие загадки решаются не сразу. Подумай ещё 🌌", "Любопытство важнее скорости. Ещё попытка ✨"]),
    "einstein": (["Гениально! E = mc², а ты = молодец 🧠", "Относительно всех задач эту ты решил отлично! 💡", "Мысль со скоростью света! ⚡"],
                 ["Ошибка — это тоже опыт. Посмотри с другой стороны 💡", "Всё относительно, и эта задача тебе по силам 🧠"]),
    "tesla": (["Есть искра! Заряд знаний растёт ⚡", "Ток пошёл: мозг работает на полную! ⚡", "Яркая мысль, прямо как молния 🌩️"],
              ["Контакт пока не замкнулся. Проверь ещё раз 🔌", "Изобретения не получаются с первого раза. Ещё разряд! ⚡"]),
}  # помощники-люди: только хвалят, кормить их не надо
ENERGY = 30
ENERGY_GAIN, ENERGY_PERIOD, REFILL_PRICE = 15, 12 * 3600, 12
TRANSFER_MIN, TRANSFER_MAX = 50, 250
FAT_STEP, FAT_STAGES = 25_000, 4  # каждые 25 кг набранного веса кот становится толще
AWAKE_FROM, AWAKE_TO = 12, 23  # ночью (с 23:00 до 12:00) голод не считается
SURPRISE_CHANCE, SURPRISE_SIZE, SURPRISE_PASS, SURPRISE_SECONDS = 0.08, 4, 3, 120
# каждые 12 часов без еды: предупреждение и −500 г. На 4-м есть час, на каждом следующем — 15 минут,
# иначе весь набранный вес сгорает. Счёт предупреждений общий: кормление его не обнуляет.
HUNGER_STEP, WARNINGS, LAST_HOUR, SHORT_DEADLINE, SLIM_GRAMS = 12 * 3600, 4, 3600, 15 * 60, 500
TEST_SIZE, TEST_PASS = 5, 4
WEEKLY_FROM = date(2026, 12, 28)
THAW_FROM = date(2026, 12, 29)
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
        "CREATE TABLE IF NOT EXISTS contacts (user_id INTEGER, other INTEGER, PRIMARY KEY (user_id, other))",
        "CREATE TABLE IF NOT EXISTS clans (code TEXT PRIMARY KEY, owner INTEGER, name TEXT)",
        "CREATE TABLE IF NOT EXISTS clan_payouts (code TEXT, day TEXT, PRIMARY KEY (code, day))",
        "CREATE TABLE IF NOT EXISTS topic_tests (user_id INTEGER, prefix TEXT, passed INTEGER DEFAULT 0, PRIMARY KEY (user_id, prefix))",
        "CREATE TABLE IF NOT EXISTS surprise (user_id INTEGER, prefix TEXT, body TEXT, started REAL, done INTEGER DEFAULT 0, PRIMARY KEY (user_id, prefix))",
    ):
        m.query(sql)
    have = {r[1] for r in m.query("PRAGMA table_info(players)")}
    for column, kind in (("skin", "TEXT DEFAULT ''"), ("fed_at", "REAL"), ("warned", "INTEGER DEFAULT 0"),
                         ("dead", "TEXT DEFAULT ''"), ("energy", "INTEGER DEFAULT 20"), ("energy_day", "TEXT"), ("code", "TEXT"),
                         ("nick", "TEXT"), ("nick_key", "TEXT"), ("lost", "INTEGER DEFAULT 0"), ("skin_owned", "INTEGER DEFAULT 0"),
                         ("skins", "TEXT DEFAULT ''"), ("level_paid", "INTEGER"),
                         ("mentor", "TEXT DEFAULT ''"), ("elo", "INTEGER DEFAULT 0"),
                         ("energy_at", "REAL"), ("warned_at", "REAL"), ("infinite", "INTEGER DEFAULT 0"),
                         ("free", "INTEGER DEFAULT 0"), ("wiped", "INTEGER DEFAULT 0"), ("gone", "INTEGER DEFAULT 0"), ("diag", "INTEGER DEFAULT 0"), ("admin", "INTEGER DEFAULT 0"), ("bonus_xp", "INTEGER DEFAULT 0")):
        if column not in have:
            m.query(f"ALTER TABLE players ADD COLUMN {column} {kind}")
            if column == "skin_owned":  # кто уже носит скин, у того он остаётся бесплатно
                m.query("UPDATE players SET skin_owned=1 WHERE skin='gray'")
            if column == "wiped":  # новые правила голода: счёт начинается с нуля
                m.query("UPDATE players SET warned=0, warned_at=NULL, lost=0")
            if column == "skins":  # купленный раньше скин остаётся у хозяина
                m.query("UPDATE players SET skins='gray' WHERE skin_owned=1 OR skin='gray'")
    m.query("CREATE UNIQUE INDEX IF NOT EXISTS players_nick ON players(nick_key)")
    if "spent" not in {r[1] for r in m.query("PRAGMA table_info(pet_food)")}:
        m.query("ALTER TABLE pet_food ADD COLUMN spent INTEGER DEFAULT 0")
        for pet, (start, _) in PETS.items():  # уже потраченное восстанавливаем по набранному весу
            m.query("UPDATE pet_food SET spent=MAX(0, (grams-?)/?*?) WHERE pet=?", (start, FOOD_GRAMS, FOOD_PRICE, pet))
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
    m.query("INSERT OR IGNORE INTO players (user_id, name, level_paid) VALUES (?,?,1)", (user_id, name or "Ученик"))
    if name:
        m.query("UPDATE players SET name=? WHERE user_id=?", (name[:30], user_id))


def set_tz(user_id, minutes, name=""):
    player(user_id, name)
    if minutes is not None and -840 <= int(minutes) <= 840:
        m.query("UPDATE players SET tz=? WHERE user_id=?", (int(minutes), user_id))
    m.query("UPDATE players SET gone=0 WHERE user_id=? AND gone=1", (user_id,))


def today(user_id):
    player(user_id)
    tz = m.query("SELECT tz FROM players WHERE user_id=?", (user_id,))[0][0]
    return datetime.now(timezone(timedelta(minutes=tz))).date()


def streak(user_id):
    """(дней в серии, горит ли огонёк сегодня, заледенел ли он).

    Один пропущенный день замораживает огонёк: серия цела, если зажечь его на следующий.
    Два пропущенных дня подряд — серия начинается заново."""
    day = today(user_id)
    days = sorted((r[0] for r in m.query("SELECT day FROM days WHERE user_id=?", (user_id,))), reverse=True)
    lit, frozen, count, newer = day.isoformat() in days, False, 0, day
    dates = [datetime.strptime(x, "%Y-%m-%d").date() for x in days]
    for i, text in enumerate(days):
        cur = datetime.strptime(text, "%Y-%m-%d").date()
        if (newer - cur).days > 2:
            break
        if i == 0:
            frozen = (day - cur).days == 2
        # день, которым разморозили огонёк, только спасает серию: число растёт со следующего дня
        thaw = cur >= THAW_FROM and i + 1 < len(dates) and (cur - dates[i + 1]).days == 2
        count, newer = count + (not thaw), cur
    return count, lit, frozen


def energy(user_id):
    """Энергия примеров: каждые 12 часов восстанавливается 15, но не больше 30."""
    now = time.time()
    value, at = m.query("SELECT energy, energy_at FROM players WHERE user_id=?", (user_id,))[0]
    if at is None:
        value, at = ENERGY, now
    periods = int((now - at) // ENERGY_PERIOD)
    value, at = min(ENERGY, value + ENERGY_GAIN * periods), at + ENERGY_PERIOD * periods
    if value >= ENERGY:  # полная батарея: отсчёт начнётся с первой траты
        at = now
    m.query("UPDATE players SET energy=?, energy_at=? WHERE user_id=?", (value, at, user_id))
    return value


def flag(user_id, column):
    return bool(m.query(f"SELECT {column} FROM players WHERE user_id=?", (user_id,))[0][0])


def is_admin(user_id):
    player(user_id)
    return str(user_id) == os.getenv("ADMIN_ID", "").strip(" \"'") or flag(user_id, "admin")


def has_energy(user_id):
    return flag(user_id, "infinite") or energy(user_id) > 0


def refill(user_id):
    player(user_id)
    if flag(user_id, "infinite") or energy(user_id) >= ENERGY:
        raise m.AIError("Батарея уже полная")
    spend(user_id, REFILL_PRICE)
    m.query("UPDATE players SET energy=?, energy_at=? WHERE user_id=?", (ENERGY, time.time(), user_id))
    return info(user_id)


def _energy_key(key):
    return hashlib.sha256(f"energy|{key}".encode()).hexdigest()


def energy_paid(user_id, key):
    return bool(m.query("SELECT 1 FROM paid WHERE user_id=? AND key=?", (user_id, _energy_key(key))))


def use_energy(user_id, key):
    """Одна единица энергии за каждый пример; повторные попытки того же примера бесплатны."""
    energy(user_id)
    if change("INSERT OR IGNORE INTO paid VALUES (?,?)", (user_id, _energy_key(key))) and not flag(user_id, "infinite"):
        change("UPDATE players SET energy=energy-1 WHERE user_id=? AND energy>0", (user_id,))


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
    """Списывает монеты и возвращает, сколько списано."""
    if not change("UPDATE players SET coins=coins-? WHERE user_id=? AND coins>=?", (price, user_id, price)):
        raise m.AIError(f"Не хватает монет: нужно {price}")
    return price


def stages(user_id):
    """Насколько растолстел каждый питомец: 0..4."""
    grams = dict(m.query("SELECT pet, grams FROM pet_food WHERE user_id=?", (user_id,)))
    return {pet: max(0, min(FAT_STAGES, (grams.get(pet, start) - start) // FAT_STEP)) for pet, (start, _) in PETS.items()}


def level_bonus(user_id):
    """+5 монет за каждый новый уровень; возвращает, сколько начислено сейчас."""
    player(user_id)
    level = m.state_of(user_id)["level"]
    paid = m.query("SELECT level_paid FROM players WHERE user_id=?", (user_id,))[0][0]
    if level == paid:
        return 0
    if paid is None:  # за уровни, набранные до появления награды, не платим
        m.query("UPDATE players SET level_paid=? WHERE user_id=?", (level, user_id))
    elif level > paid:
        m.query("UPDATE players SET coins=coins+?, level_paid=? WHERE user_id=?",
                (LEVEL_COINS * (level - paid), level, user_id))
        return LEVEL_COINS * (level - paid)
    return 0


def owned_skins(user_id):
    bought = m.query("SELECT skins FROM players WHERE user_id=?", (user_id,))[0][0] or ""
    level = m.state_of(user_id)["level"]
    return {k for k, v in SKINS.items() if k in bought.split(",") or ("level" in v and level >= v["level"])}


def info(user_id):
    player(user_id)
    level_bonus(user_id)
    starve(user_id)
    coins, bg, pet, skin, dead, nick, mentor = m.query(
        "SELECT coins, bg, pet, skin, dead, nick, mentor FROM players WHERE user_id=?", (user_id,))[0]
    owned = owned_skins(user_id)
    count, lit, frozen = streak(user_id)
    praise, support = MENTOR_PHRASES.get(mentor, ([""], [""]))
    return {"mentor": mentor or "", "praise": random.choice(praise), "support": random.choice(support), "coins": coins, "bg": bg, "animal": pet, "skin": skin or "", "dead": dead or "",
            "skins": [{"id": k, "owned": k in owned, **v} for k, v in SKINS.items()], "stages": stages(user_id), "nick": nick or "",
            "streak": count, "lit": lit, "frozen": frozen, **energy_state(user_id)}


def energy_state(user_id):
    value = energy(user_id)
    at = m.query("SELECT energy_at FROM players WHERE user_id=?", (user_id,))[0][0]
    return {"energy": value, "energy_max": ENERGY, "energy_gain": ENERGY_GAIN, "refill_price": REFILL_PRICE,
            "energy_next": max(0, int(at + ENERGY_PERIOD - time.time())) if value < ENERGY else 0,
            "infinite": flag(user_id, "infinite"), "admin": is_admin(user_id)}


def set_gone(user_id, gone):
    init()
    m.query("UPDATE players SET gone=? WHERE user_id=?", (int(gone), user_id))


# ---------- имена и перевод монет ----------
def nick_key(name):
    return name.casefold().replace("ё", "е")


def nick_of(user_id):
    player(user_id)
    return m.query("SELECT nick FROM players WHERE user_id=?", (user_id,))[0][0] or ""


def set_nick(user_id, name):
    player(user_id)
    name = str(name).strip()
    if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_]{3,16}", name):
        raise m.AIError("Имя: от 3 до 16 букв, цифр или _ без пробелов")
    try:
        m.query("UPDATE players SET nick=?, nick_key=? WHERE user_id=?", (name, nick_key(name), user_id))
    except sqlite3.IntegrityError as exc:
        raise m.AIError("Такое имя уже занято, придумай другое") from exc
    return {"nick": name}


def transfer(user_id, body):
    """Без "amount" просто сообщает своё имя. Возвращает ещё id получателя и текст для него."""
    state = {"min": TRANSFER_MIN, "max": TRANSFER_MAX}
    if "search" in body:
        return {"names": find_names(user_id, str(body["search"]))}, None
    if "amount" not in body:
        state["friends"] = friends(user_id)
        return {**state, **info(user_id)}, None
    text = str(body["amount"]).strip()
    if not text.isdigit() or not TRANSFER_MIN <= int(text) <= TRANSFER_MAX:
        raise m.AIError(f"Перевести можно от {TRANSFER_MIN} до {TRANSFER_MAX} монет")
    sender = nick_of(user_id)
    if not sender:
        raise m.AIError("Сначала выбери себе имя")
    row = m.query("SELECT user_id, nick FROM players WHERE nick_key=?", (nick_key(str(body.get("to", "")).strip()),))
    if not row:
        raise m.AIError("Нет ученика с таким именем")
    other, name = row[0]
    if other == user_id:
        raise m.AIError("Себе переводить нельзя")
    amount = int(text)
    spend(user_id, amount)
    m.query("UPDATE players SET coins=coins+? WHERE user_id=?", (amount, other))
    meet(user_id, other)
    return {**state, **info(user_id), "sent": f"{name}: +{amount} монет"}, (other, f"💸 {sender} перевёл тебе {amount} монет 🪙")


# ---------- знакомые и рейтинг дуэлей ----------
ELO_MAX, ELO_WIN = 1000, (5, 9)


def meet(a, b):
    """Запоминаем, с кем ученик играл или кому переводил: их имена предлагаются при переводе."""
    init()
    m.query("INSERT OR IGNORE INTO contacts VALUES (?,?),(?,?)", (a, b, b, a))


def friends(user_id):
    player(user_id)
    rows = m.query(
        "SELECT nick FROM players WHERE user_id<>? AND IFNULL(nick,'')<>'' AND IFNULL(gone,0)=0 AND ("
        "user_id IN (SELECT other FROM contacts WHERE user_id=?) OR "
        "clan=(SELECT clan FROM players WHERE user_id=? AND IFNULL(clan,'')<>'')) ORDER BY nick_key LIMIT 30",
        (user_id, user_id, user_id))
    return [r[0] for r in rows]


def find_names(user_id, text):
    key = nick_key(text.strip())
    if not key:
        return []
    rows = m.query("SELECT nick FROM players WHERE user_id<>? AND IFNULL(gone,0)=0 AND substr(nick_key,1,?)=? ORDER BY nick_key LIMIT 100",
                   (user_id, len(key), key))
    return [r[0] for r in rows]


def win_duel(user_id):
    """Начисляет победителю 5–9 очков рейтинга, не выше 1000; возвращает, сколько добавилось."""
    player(user_id)
    before = m.query("SELECT elo FROM players WHERE user_id=?", (user_id,))[0][0] or 0
    after = min(ELO_MAX, before + random.randint(*ELO_WIN))
    m.query("UPDATE players SET elo=? WHERE user_id=?", (after, user_id))
    return after - before


def rating(user_id):
    player(user_id)
    mine = m.query("SELECT elo FROM players WHERE user_id=?", (user_id,))[0][0] or 0
    rows = m.query("SELECT nick, elo, user_id FROM players WHERE elo>0 AND IFNULL(gone,0)=0 ORDER BY elo DESC, nick_key LIMIT 100")
    place = m.query("SELECT COUNT(*) FROM players WHERE elo>? AND IFNULL(gone,0)=0", (mine,))[0][0] + 1 if mine else 0
    return {"top": [{"nick": n or "Ученик", "elo": e, "me": u == user_id} for n, e, u in rows], "elo": mine, "place": place}


# ---------- голод питомца ----------
PET_NAMES = {"cat": "Котик", "parrot": "Попугай", "hamster": "Хомяк"}


def awake_hour(user_id, now):
    """Час по местному времени ученика, если он сейчас не спит, иначе None."""
    tz = m.query("SELECT tz FROM players WHERE user_id=?", (user_id,))[0][0]
    hour = datetime.fromtimestamp(now, timezone(timedelta(minutes=tz))).hour
    return hour if AWAKE_FROM <= hour < AWAKE_TO else None


def awake_seconds(user_id, start, end):
    """Сколько секунд между двумя моментами пришлось на дневное время ученика."""
    if end <= start:
        return 0
    zone = timezone(timedelta(minutes=m.query("SELECT tz FROM players WHERE user_id=?", (user_id,))[0][0]))
    day, total = datetime.fromtimestamp(start, zone).replace(hour=0, minute=0, second=0, microsecond=0), 0
    while day.timestamp() < end:
        low, high = day.replace(hour=AWAKE_FROM).timestamp(), day.replace(hour=AWAKE_TO).timestamp()
        total += max(0, min(end, high) - max(start, low))
        day += timedelta(days=1)
    return total


def starve(user_id, now=None):
    """Не покормил в срок после 4-го и следующих предупреждений — набранный вес сгорает."""
    now = now or time.time()
    pet, fed, warned, warned_at = m.query(
        "SELECT pet, fed_at, warned, warned_at FROM players WHERE user_id=?", (user_id,))[0]
    if not pet:
        return False
    if fed is None:  # у тех, кто завёл питомца раньше, отсчёт начинается сейчас
        m.query("UPDATE players SET fed_at=?, lost=0 WHERE user_id=?", (now, user_id))
        return False
    warned = warned or 0
    limit = LAST_HOUR if warned == WARNINGS else SHORT_DEADLINE
    if warned < WARNINGS or not warned_at or fed > warned_at or awake_seconds(user_id, warned_at, now) < limit:
        return False
    if not change("UPDATE players SET warned=0, wiped=1 WHERE user_id=? AND warned=?", (user_id, warned)):
        return False
    m.query("UPDATE pet_food SET grams=? WHERE user_id=? AND pet=?", (PETS[pet][0], user_id, pet))
    return True


def hunger(now=None):
    """Кому и что написать про голодных питомцев. Ночные предупреждения ждут 12:00."""
    init()
    now = now or time.time()
    out = []
    for (user_id,) in m.query("SELECT user_id FROM players WHERE pet<>'' AND IFNULL(gone,0)=0"):
        starve(user_id, now)
        pet, fed, warned, warned_at, lost, wiped = m.query(
            "SELECT pet, fed_at, warned, warned_at, lost, wiped FROM players WHERE user_id=?", (user_id,))[0]
        if wiped:
            m.query("UPDATE players SET wiped=0 WHERE user_id=?", (user_id,))
            out.append((user_id, f"😿 {PET_NAMES[pet]}: тебя не дождались, весь набранный вес сгорел. Покорми и набирай снова!"))
            continue
        warned = warned or 0
        hungry = awake_seconds(user_id, fed, now)
        # lost — сколько предупреждений было после последнего кормления
        if awake_hour(user_id, now) is None or hungry < HUNGER_STEP or (
                lost and warned_at and awake_seconds(user_id, warned_at, now) < HUNGER_STEP):
            continue
        level = warned + 1
        m.query("UPDATE players SET warned=?, warned_at=?, lost=IFNULL(lost,0)+1 WHERE user_id=?", (level, now, user_id))
        m.query("UPDATE pet_food SET grams=MAX(?, grams-?) WHERE user_id=? AND pet=?", (PETS[pet][0], SLIM_GRAMS, user_id, pet))
        tail = ("" if level < WARNINGS else
                " Покорми за 1 час, иначе весь набранный вес сгорит!" if level == WARNINGS else
                " Покорми за 15 минут, иначе весь набранный вес сгорит!")
        out.append((user_id, f"🍖 Ты не покормил питомца ({PET_NAMES[pet]}). Предупреждение {level}, вес −{SLIM_GRAMS} г.{tail}"))
    return out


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
    for grade, subject, topic in json.loads(row or "[]")[:1]:
        prefix = f"{grade}|{subject}|{topic}"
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
    fed = m.query("SELECT fed_at FROM players WHERE user_id=?", (user_id,))[0][0]
    spent = m.query("SELECT spent FROM pet_food WHERE user_id=? AND pet=?", (user_id, pet))
    return {**data, "fed_ago": int(awake_seconds(user_id, fed, time.time())) if pet and fed else 0, "spent": (spent[0][0] or 0) if spent else 0, "grams": grams, "max": PETS[pet][1] if pet else 0, "price": FOOD_PRICE, "portion": FOOD_GRAMS}


def pet_action(user_id, body):
    player(user_id)
    starve(user_id)
    if "skin" in body:
        skin = body["skin"]
        if skin and skin not in SKINS:
            raise ValueError
        if skin and skin not in owned_skins(user_id):
            if "level" in SKINS[skin]:
                raise m.AIError(f"Этот скин выдаётся за {SKINS[skin]['level']} уровень")
            spend(user_id, SKINS[skin]["price"])
            m.query("UPDATE players SET skins=IFNULL(skins,'') || ? WHERE user_id=?", ("," + skin, user_id))
        m.query("UPDATE players SET skin=? WHERE user_id=?", (skin, user_id))
    elif "choose" in body:
        pet = body["choose"]
        if pet not in PETS:
            raise ValueError
        # смена питомца не сбрасывает время кормления
        m.query("UPDATE players SET lost=CASE WHEN pet='' THEN 0 ELSE lost END WHERE user_id=?", (user_id,))
        m.query("UPDATE players SET fed_at=CASE WHEN pet='' THEN ? ELSE fed_at END, "
                "warned_at=CASE WHEN pet='' THEN NULL ELSE warned_at END, pet=? WHERE user_id=?", (time.time(), pet, user_id))
    elif body.get("feed"):
        state = pet_state(user_id)
        if not state["animal"]:
            raise m.AIError("Сначала выбери питомца")
        paid = spend(user_id, FOOD_PRICE)
        m.query("UPDATE players SET fed_at=?, warned_at=NULL, lost=0 WHERE user_id=?", (time.time(), user_id))
        m.query("INSERT OR IGNORE INTO pet_food (user_id, pet, grams) VALUES (?,?,?)", (user_id, state["animal"], state["grams"]))
        m.query("UPDATE pet_food SET spent=IFNULL(spent,0)+? WHERE user_id=? AND pet=?", (paid, user_id, state["animal"]))
        m.query("UPDATE pet_food SET grams=MIN(grams+?, ?) WHERE user_id=? AND pet=?",
                (FOOD_GRAMS, state["max"], user_id, state["animal"]))
    return pet_state(user_id)


# ---------- клан ----------
def clan_of(user_id):
    player(user_id)
    return m.query("SELECT clan FROM players WHERE user_id=?", (user_id,))[0][0]


def week_start(day):
    return day - timedelta(days=day.weekday())


def week_xp(user_id, monday):
    start = datetime(monday.year, monday.month, monday.day, tzinfo=NSK).timestamp()
    return m.query("SELECT IFNULL(SUM(xp),0) FROM xp_log WHERE user_id=? AND created>=? AND created<?",
                   (user_id, start, start + 7 * 86400))[0][0]


def payouts():
    """Награды за прошлую неделю, с понедельника по воскресенье (по Новосибирску).
    Безопасно вызывать сколько угодно раз."""
    init()
    monday = week_start(datetime.now(NSK).date()) - timedelta(days=7)
    won = []
    if monday < WEEKLY_FROM:  # более ранние дни уже оплачены по старому, ежедневному правилу
        return won
    for (code,) in m.query("SELECT code FROM clans"):
        if not change("INSERT OR IGNORE INTO clan_payouts VALUES (?,?)", (code, "w" + monday.isoformat())):
            continue
        scores = [(week_xp(u, monday), u) for (u,) in m.query("SELECT user_id FROM players WHERE clan=?", (code,))]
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
    monday = week_start(datetime.now(NSK).date())
    members = []
    for u, nick in m.query("SELECT user_id, IFNULL(nick, name) FROM players WHERE clan=?", (code,)):
        total = m.state_of(u)["xp"]
        members.append({"name": nick, "week": week_xp(u, monday), "xp": total, "me": u == user_id})
    members.sort(key=lambda x: (-x["week"], -x["xp"]))
    link = f"https://t.me/{os.getenv('BOT_USERNAME', '')}?start=clan_{code}" if owner == user_id else ""
    return {**info(user_id), "clan": name, "members": members, "link": link, "owner": owner == user_id,
            "size": CLAN_SIZE, "prizes": PRIZES, "days_left": 7 - datetime.now(NSK).weekday()}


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


async def check_all(tasks, answers):
    async def one(i, task):
        text = str(answers[i] if i < len(answers) else "").strip()[:500]
        return (await m.check(task["q"], task["a"], answer=text))[0] if text else False
    return await asyncio.gather(*(one(i, t) for i, t in enumerate(tasks)))


async def topic_test_check(user_id, body):
    _, subject, _, prefix = _topic(body)
    row = m.query("SELECT body FROM map_lessons WHERE user_id=? AND lesson=?", (user_id, "test|" + prefix))
    tasks = json.loads(row[0][0])["tasks"]
    results = await check_all(tasks, list(body["answers"]))
    for task, ok in zip(tasks, results):
        if ok:
            reward(user_id, f"test|{prefix}|{task['q']}")
        else:
            m.extras.add_mistake(user_id, subject, task)
    passed = sum(results) >= TEST_PASS
    if passed:
        m.query("INSERT OR REPLACE INTO topic_tests VALUES (?,?,1)", (user_id, prefix))
    # неудачный тест при следующей попытке составляется заново
    m.query("DELETE FROM map_lessons WHERE user_id=? AND lesson=?", (user_id, "test|" + prefix))
    return {"results": results, "score": sum(results), "total": len(tasks), "passed": passed}


# ---------- внезапный мини-тест по пройденной теме ----------
def surprise_due(user_id):
    """Ждущий мини-тест или новый с шансом 8%. На каждую тему он бывает только один раз."""
    player(user_id)
    row = m.query("SELECT prefix FROM surprise WHERE user_id=? AND done=0 AND started IS NULL", (user_id,))
    if row:
        return row[0][0]
    if random.random() >= SURPRISE_CHANCE:
        return None
    seen = {r[0] for r in m.query("SELECT prefix FROM surprise WHERE user_id=?", (user_id,))}
    lessons = {r[0].rsplit("|", 1)[0] for r in m.query("SELECT DISTINCT lesson FROM map_done WHERE user_id=?", (user_id,))}
    ready = sorted(p for p in lessons if p.count("|") == 2 and p not in seen and m.topic_done(user_id, p))
    if not ready:
        return None
    prefix = random.choice(ready)
    m.query("INSERT INTO surprise (user_id, prefix) VALUES (?,?)", (user_id, prefix))
    return prefix


async def surprise(user_id, body):
    action = body.get("action")
    if not action:
        prefix = surprise_due(user_id)
        if not prefix:
            return {"due": False}
        grade, subject, topic = prefix.split("|")
        return {"due": True, "grade": grade, "subject": subject, "topic": topic}
    row = m.query("SELECT prefix, body, started FROM surprise WHERE user_id=? AND done=0 ORDER BY started IS NULL LIMIT 1"
                  if action == "start" else
                  "SELECT prefix, body, started FROM surprise WHERE user_id=? AND done=0 AND started IS NOT NULL ORDER BY started DESC LIMIT 1",
                  (user_id,))
    if not row:
        raise m.AIError("Этот мини-тест уже закрыт")
    prefix, saved, started = row[0]
    grade, subject, topic = prefix.split("|")
    if action == "start":
        if started is not None:
            raise m.AIError("Этот мини-тест уже начат")
        raw = await m.gemini(
            f"Составь мини-тест: {grade} класс, предмет «{subject}», тема «{topic}». Ровно {SURPRISE_SIZE} коротких вопроса "
            "обычного школьного уровня, ответ — число или одно-два слова. Без Markdown и LaTeX. "
            'Верни только JSON-массив [{"q": "вопрос", "a": "ответ"}].', as_json=True)
        try:
            tasks = [{"q": str(x["q"]), "a": str(x["a"])} for x in raw][:SURPRISE_SIZE]
        except (TypeError, KeyError) as exc:
            raise m.AIError("Тест получился неверным. Нажми ещё раз.") from exc
        if len(tasks) != SURPRISE_SIZE:
            raise m.AIError("Тест получился неполным. Нажми ещё раз.")
        m.query("UPDATE surprise SET body=?, started=? WHERE user_id=? AND prefix=?",
                (json.dumps(tasks, ensure_ascii=False), time.time(), user_id, prefix))
        return {"tasks": [t["q"] for t in tasks], "seconds": SURPRISE_SECONDS}
    tasks = json.loads(saved)
    # небольшой запас на отправку; ответы после времени не засчитываются
    late = time.time() - started > SURPRISE_SECONDS + 20
    if not change("UPDATE surprise SET done=1 WHERE user_id=? AND prefix=? AND done=0", (user_id, prefix)):
        raise m.AIError("Этот мини-тест уже закрыт")
    results = await check_all(tasks, [] if late else list(body["answers"]))
    return {"results": results, "score": sum(results), "total": len(tasks), "passed": sum(results) >= SURPRISE_PASS,
            "late": late, "grade": grade, "subject": subject, "topic": topic}


# ---------- стартовая проверка: что получается и что подтянуть ----------
DIAG_SIZE = 6


def diag_done(user_id):
    player(user_id)
    return flag(user_id, "diag")


async def diag(user_id, body):
    player(user_id)
    action = body.get("action")
    if action == "skip":
        m.query("UPDATE players SET diag=1 WHERE user_id=?", (user_id,))
        return {}
    if action == "start":
        grade, subject = str(body["grade"]), str(body["subject"])
        topics = m.CATALOG[grade][subject]
        picked = [topics[i * len(topics) // DIAG_SIZE] for i in range(DIAG_SIZE)] if len(topics) >= DIAG_SIZE else (topics * DIAG_SIZE)[:DIAG_SIZE]
        raw = await m.gemini(
            f"Ученик {grade} класса, предмет «{subject}». Составь быструю проверку на 2–3 минуты: ровно {DIAG_SIZE} несложных вопросов, "
            f"по одному на каждую тему по порядку: {json.dumps(picked, ensure_ascii=False)}. Ответ — число или одно-два слова. "
            'Без Markdown и LaTeX. Верни только JSON-массив [{"q": "вопрос", "a": "ответ"}].', as_json=True)
        try:
            tasks = [{"q": str(x["q"]), "a": str(x["a"]), "topic": t} for x, t in zip(raw, picked)]
        except (TypeError, KeyError) as exc:
            raise m.AIError("Вопросы получились неверными. Нажми ещё раз.") from exc
        if len(tasks) != DIAG_SIZE:
            raise m.AIError("Вопросы получились неполными. Нажми ещё раз.")
        m.query("INSERT OR REPLACE INTO map_lessons VALUES (?,?,?)",
                (user_id, "diag", json.dumps({"grade": grade, "subject": subject, "tasks": tasks}, ensure_ascii=False)))
        return {"tasks": [t["q"] for t in tasks]}
    row = m.query("SELECT body FROM map_lessons WHERE user_id=? AND lesson='diag'", (user_id,))
    if not row:
        raise m.AIError("Эта проверка уже закрыта, начни заново")
    saved = json.loads(row[0][0])
    results = await check_all(saved["tasks"], list(body["answers"]))
    good, weak = [], []
    answers = list(body["answers"])
    wrong = [{"topic": t["topic"], "q": t["q"], "right": t["a"], "mine": str(answers[n] if n < len(answers) else "").strip()[:200]}
             for n, (t, ok) in enumerate(zip(saved["tasks"], results)) if not ok]
    for task, ok in zip(saved["tasks"], results):
        if not ok and task["topic"] not in weak:
            weak.append(task["topic"])
    good = [t for t in dict.fromkeys(x["topic"] for x in saved["tasks"]) if t not in weak]
    m.query("DELETE FROM map_lessons WHERE user_id=? AND lesson='diag'", (user_id,))
    m.query("UPDATE players SET diag=1 WHERE user_id=?", (user_id,))
    return {"grade": saved["grade"], "subject": saved["subject"], "good": good, "weak": weak, "mistakes": wrong}
