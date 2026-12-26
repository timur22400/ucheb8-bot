import asyncio
import html
import json
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from aiohttp import web
import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
    MenuButtonWebApp,
)
import study_map
import rooms
import base64

# ============================================================================== 
# НАСТРОЙКИ И КОНФИГУРАЦИЯ (@ucheb8_bot)
# ============================================================================== 
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ucheb8_bot")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
WEBAPP_PORT = int(os.getenv("PORT", os.getenv("WEBAPP_PORT", "8080")))
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "0.0.0.0")
_PUBLIC_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN") or "stunning-presence-production-9cb3ced0.up.railway.app"
_CUSTOM_URL = os.getenv("CANVAS_WEBAPP_URL", "")
CANVAS_WEBAPP_URL = (_CUSTOM_URL if "example.com" not in _CUSTOM_URL else "") or f"https://{_PUBLIC_DOMAIN}/canvas_app.html"
DB_PATH = os.getenv("BOT_DB_PATH") or os.path.join(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", ""), "ucheb8_tutor.db")
os.environ["BOT_DB_PATH"] = DB_PATH

CURRICULUM = [
    {
        "id": 1,
        "topic": "Линейные уравнения и выражения",
        "prompt": "Реши уравнение: 3(2x - 4) + 5 = 2x + 9. Запиши ход решения и ответ.",
        "answer": "x = 3",
    },
    {
        "id": 2,
        "topic": "Степени и свойства",
        "prompt": "Упрости выражение: (a^3)^2 * a^-4 при a != 0.",
        "answer": "a^2",
    },
    {
        "id": 3,
        "topic": "Геометрия: углы и треугольники",
        "prompt": "В равнобедренном треугольнике угол при вершине равен 48°. Найди угол при основании.",
        "answer": "66°",
    },
    {
        "id": 4,
        "topic": "Пунктуация: обособление и однородные члены",
        "prompt": "Расставь запятые в предложении: Устав после долгой дороги ребята присели на скамейку огляделись и достали термосы.",
        "answer": "Устав после долгой дороги, ребята присели на скамейку, огляделись и достали термосы.",
    },
]

# ============================================================================== 
# БАЗА ДАННЫХ (SQLite)
# ============================================================================== 
def init_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            task_index INTEGER DEFAULT 0,
            partner_id INTEGER,
            pair_code TEXT,
            reminders_enabled INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            task_id INTEGER,
            user_answer TEXT,
            feedback TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()

def ensure_user(user_id: int, username: str = "", first_name: str = "") -> dict:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if row is None:
        pair_code = f"PAIR-{user_id}"
        cur.execute(
            """
            INSERT INTO users (user_id, username, first_name, task_index, pair_code)
            VALUES (?, ?, ?, 0, ?)
            """,
            (user_id, username or "", first_name or "Ученик", pair_code),
        )
        conn.commit()
        cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
    conn.close()
    return dict(row)

def get_task_for_index(idx: int) -> dict:
    return CURRICULUM[idx % len(CURRICULUM)]

def advance_user_task(user_id: int) -> dict:
    user = ensure_user(user_id)
    next_idx = (user["task_index"] + 1) % len(CURRICULUM)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE users SET task_index = ? WHERE user_id = ?", (next_idx, user_id))
    conn.commit()
    conn.close()
    return get_task_for_index(next_idx)

def save_submission(user_id: int, task_id: int, user_answer: str, feedback: str) -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO submissions (user_id, task_id, user_answer, feedback)
        VALUES (?, ?, ?, ?)
        """,
        (user_id, task_id, user_answer, feedback),
    )
    conn.commit()
    conn.close()

def toggle_reminders(user_id: int) -> bool:
    user = ensure_user(user_id)
    new_val = 0 if user["reminders_enabled"] else 1
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE users SET reminders_enabled = ? WHERE user_id = ?", (new_val, user_id))
    conn.commit()
    conn.close()
    return bool(new_val)

def get_active_reminder_users() -> list[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE reminders_enabled = 1")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

GRADES = ["8 класс", "9 класс", "10 класс", "11 класс"]

SUBJECTS = {
    "math": "Математика",
    "russian": "Русский язык",
    "physics": "Физика",
    "cs": "Информатика",
}

PRESET_TOPICS = {
    "math": [
        "Линейные и квадратные уравнения",
        "Функции и графики",
        "Геометрия: треугольники и четырёхугольники",
        "Производная и начала анализа",
    ],
    "russian": [
        "Пунктуация: однородные и обособленные члены",
        "Причастные и деепричастные обороты",
        "Сложносочинённые и сложноподчинённые предложения",
        "Орфография: корни, приставки, Н и НН",
    ],
    "physics": [
        "Механика: движение, силы, законы Ньютона",
        "Молекулярная физика и термодинамика",
        "Электродинамика и цепи постоянного тока",
        "Оптика и ядерная / термоядерная физика",
    ],
    "cs": [
        "Системы счисления и логика",
        "Алгоритмы и исполнители",
        "Программирование на Python",
        "Таблицы, базы данных и сети",
    ],
}


def ensure_study_columns(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(users)")
    existing = {row[1] for row in cur.fetchall()}
    migrations = {
        "grade": "ALTER TABLE users ADD COLUMN grade TEXT DEFAULT '8 класс'",
        "subject": "ALTER TABLE users ADD COLUMN subject TEXT DEFAULT 'Математика'",
        "topic": "ALTER TABLE users ADD COLUMN topic TEXT DEFAULT 'Общая тема'",
        "mode": "ALTER TABLE users ADD COLUMN mode TEXT DEFAULT 'explain'",
        "waiting_custom_topic": "ALTER TABLE users ADD COLUMN waiting_custom_topic INTEGER DEFAULT 0",
        "last_task": "ALTER TABLE users ADD COLUMN last_task TEXT DEFAULT ''",
    }
    for col, sql in migrations.items():
        if col not in existing:
            cur.execute(sql)
    conn.commit()
    conn.close()


def get_study_profile(db_path: str, user_id: int) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute(
        "SELECT grade, subject, topic, mode, waiting_custom_topic, last_task FROM users WHERE user_id = ?",
        (user_id,),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return {
            "grade": "8 класс",
            "subject": "Математика",
            "topic": "Общая тема",
            "mode": "explain",
            "waiting_custom_topic": 0,
            "last_task": "",
        }
    return dict(row)


def update_study_profile(db_path: str, user_id: int, **fields) -> None:
    if not fields:
        return
    allowed = {"grade", "subject", "topic", "mode", "waiting_custom_topic", "last_task"}
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return
    assignments = ", ".join(f"{k} = ?" for k in clean)
    values = list(clean.values()) + [user_id]
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(f"UPDATE users SET {assignments} WHERE user_id = ?", values)
    conn.commit()
    conn.close()


def grades_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=g, callback_data=f"pick_grade:{g}")]
        for g in GRADES
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subjects_keyboard(grade: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=name,
                callback_data=f"pick_subj:{grade}:{code}",
            )
        ]
        for code, name in SUBJECTS.items()
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Назад к классам", callback_data="back_grades")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def topics_keyboard(grade: str, subj_code: str) -> InlineKeyboardMarkup:
    topics = PRESET_TOPICS.get(subj_code, [])
    rows = [
        [
            InlineKeyboardButton(
                text=t[:60],
                callback_data=f"pick_topic:{subj_code}:{idx}",
            )
        ]
        for idx, t in enumerate(topics)
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести свою тему текстом",
                callback_data=f"custom_topic:{subj_code}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Назад к предметам",
                callback_data=f"pick_grade:{grade}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def mode_keyboard(mode: str) -> InlineKeyboardMarkup:
    exp_label = "✅ 📖 Объяснение" if mode == "explain" else "📖 Объяснение"
    prac_label = "✅ ✍️ Практика" if mode == "practice" else "✍️ Практика"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=exp_label, callback_data="set_mode:explain"),
                InlineKeyboardButton(text=prac_label, callback_data="set_mode:practice"),
            ],
            [InlineKeyboardButton(text="🎯 Новое задание", callback_data="gen_task")],
            [InlineKeyboardButton(text="📚 Сменить класс / предмет / тему", callback_data="back_grades")],
        ]
    )


async def generate_topic_task(profile: dict) -> str:
    system_prompt = (
        f"Ты репетитор для ученика ({profile['grade']}). "
        f"Предмет: {profile['subject']}. Тема: {profile['topic']}. "
        "Составь одно чёткое учебное задание по этой теме, подходящее по уровню класса. "
        "Не пиши сразу готовый ответ в начале — дай условие и короткую подсказку, куда смотреть."
    )
    prompt = (
        f"Сгенерируй одно задание по предмету «{profile['subject']}», "
        f"класс: {profile['grade']}, тема: «{profile['topic']}»."
    )
    return await ask_gemini(prompt=prompt, system_prompt=system_prompt)


async def handle_study_text_message(db_path: str, user_id: int, text: str) -> tuple[str, InlineKeyboardMarkup]:
    profile = get_study_profile(db_path, user_id)

    if profile.get("waiting_custom_topic"):
        topic_clean = text.strip()[:120] or "Своя тема"
        update_study_profile(db_path, user_id, topic=topic_clean, waiting_custom_topic=0)
        profile = get_study_profile(db_path, user_id)
        reply = (
            f"Тема сохранена:\n"
            f"• Класс: {profile['grade']}\n"
            f"• Предмет: {profile['subject']}\n"
            f"• Тема: {profile['topic']}\n\n"
            "Напиши вопрос для объяснения или нажми «🎯 Новое задание»."
        )
        return reply, mode_keyboard(profile["mode"])

    if profile["mode"] == "explain":
        system_prompt = (
            f"Ты понятный и бережный репетитор. Уровень: {profile['grade']}, "
            f"предмет: {profile['subject']}, выбранная тема: {profile['topic']}. "
            "Объясняй по шагам, простым языком, с наглядным примером и без лишней воды."
        )
        answer = await ask_gemini(prompt=text, system_prompt=system_prompt)
        return answer, mode_keyboard("explain")

    # Режим практики: проверяем ответ ученика на последнее задание
    last_task = profile.get("last_task") or f"Задание по теме «{profile['topic']}»"
    system_prompt = (
        f"Ты репетитор ({profile['grade']}, {profile['subject']}, тема: {profile['topic']}). "
        "Проверь ответ ученика на задание: скажи, что верно, где ошибка (если есть), "
        "разбери по шагам и предложи следующий шаг."
    )
    prompt = f"Задание:\n{last_task}\n\nОтвет ученика:\n{text}"
    feedback = await ask_gemini(prompt=prompt, system_prompt=system_prompt)
    return feedback, mode_keyboard("practice")
async def ask_gemini(prompt: str, system_prompt: str = "") -> str:
    if not GEMINI_API_KEY:
        return "Ошибка: не задан GEMINI_API_KEY"

    endpoint_url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    )
    payload: dict = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}],
            }
        ]
    }
    if system_prompt:
        payload["systemInstruction"] = {
            "parts": [{"text": system_prompt}]
        }

    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(endpoint_url, json=payload) as resp:
            data = await resp.json(content_type=None)
            if resp.status != 200:
                err_msg = (
                    data.get("error", {}).get("message")
                    if isinstance(data, dict)
                    else str(data)
                )
                return f"Ошибка Gemini API ({resp.status}): {err_msg}"

            candidates = data.get("candidates") if isinstance(data, dict) else None
            if not candidates:
                return "Ошибка: пустой ответ от Gemini API"

            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            return text[:3800] or "Ошибка: пустой текст ответа"

# ============================================================================== 
# ПРОВЕРКА ОТВЕТА (GEMINI API С ЗАПАСНЫМ ЛОКАЛЬНЫМ РАЗБОРОМ)
# ============================================================================== 
async def evaluate_answer(task: dict, user_answer: str) -> str:
    clean_ans = user_answer.strip()
    if not clean_ans:
        return "Напиши ответ текстом или отправь рисунок/решение с холста, чтобы я мог его проверить."

    if GEMINI_API_KEY:
        try:
            prompt = (
                "Ты бережный и понятный репетитор для ученика 8 класса. "
                "Проверь ответ ученика на учебное задание, объясни шаг за шагом без лишней воды "
                "и поддержи в конце.\n"
                f"Тема: {task['topic']}\n"
                f"Задание: {task['prompt']}\n"
                f"Эталон: {task['answer']}\n"
                f"Ответ ученика: {clean_ans}"
            )
            ai_text = await ask_gemini(prompt)
            if ai_text and not ai_text.startswith("Ошибка"):
                return ai_text.strip()
        except Exception as exc:
            return (
                f"Не удалось обратиться к Gemini API ({exc}). "
                f"Эталонный ответ по теме «{task['topic']}»: {task['answer']}. "
                f"Сверь свой ответ «{clean_ans}» с эталоном по шагам."
            )
    normalized_user = clean_ans.lower().replace(" ", "")
    normalized_expected = task["answer"].lower().replace(" ", "")
    if normalized_expected in normalized_user:
        return (
            f"Отлично! В твоём ответе есть верный результат ({task['answer']}). "
            "Можем переходить к следующему заданию."
        )
    return (
        f"Попробуем свериться по теме «{task['topic']}». "
        f"Ожидаемый ответ: {task['answer']}. "
        f"Твой вариант: {clean_ans}. Разбей решение на короткие шаги и проверь вычисления или знаки."
    )

# ============================================================================== 
# КЛАВИАТУРЫ И КАРТОЧКИ
# ============================================================================== 
def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="✏️ Открыть холст"),
                KeyboardButton(text="📚 Учебный центр"),
                KeyboardButton(text="📘 Текущее задание"),
            ],
            [
                KeyboardButton(text="➡️ Следующее задание"),
                KeyboardButton(text="🤝 Режим пары"),
            ],
            [
                KeyboardButton(text="🔔 Напоминания"),
            ],
        ],
        resize_keyboard=True,
    )

def apps_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📚 Карта уроков", web_app=WebAppInfo(url=build_study_webapp_url()))],
            [InlineKeyboardButton(text="✏️ Холст", web_app=WebAppInfo(url=CANVAS_WEBAPP_URL + "?v=6"))],
        ]
    )

def task_inline_keyboard(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💡 Подсказка", callback_data=f"hint:{task_id}"),
                InlineKeyboardButton(text="➡️ Дальше", callback_data="next_task"),
            ]
        ]
    )

def format_task_card(task: dict, user: dict) -> str:
    status_icon = "Т" if user.get("reminders_enabled", 1) else "ПТ"
    return (
        f"[{status_icon}] Тема: {task['topic']}\n"
        f"Задание #{task['id']}: {task['prompt']}\n\n"
        "Напиши ответ в чат или нажми «✏️ Открыть холст», чтобы порисовать и решить на клетчатом листе."
    )

# ============================================================================== 
# ВСТРОЕННЫЙ ИНТЕРАКТИВНЫЙ ХОЛСТ (CANVAS_HTML) ДЛЯ ПЛАНШЕТА И СТИЛУСА
# ============================================================================== 
CANVAS_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>Тетрадный холст — @ucheb8_bot</title>
  <script>
(function () {
  var data = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
  try { if (data) sessionStorage.setItem("tgData", data); else data = sessionStorage.getItem("tgData"); } catch (e) {}
  function post(type) {
    var msg = JSON.stringify({eventType: type, eventData: ""});
    try {
      if (window.TelegramWebviewProxy) window.TelegramWebviewProxy.postEvent(type, '""');
      else if (window.external && window.external.notify) window.external.notify(msg);
      else if (window.parent !== window) window.parent.postMessage(msg, "*");
    } catch (e) {}
  }
  window.Telegram = {WebApp: {initData: data || "",
    ready: function () { post("web_app_ready"); }, expand: function () { post("web_app_expand"); }}};
})();
</script>
  <style>
    * { box-sizing: border-box; touch-action: none; -webkit-user-select: none; user-select: none; }
    html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #16181d; font-family: system-ui, -apple-system, sans-serif; color: #f3f4f6; }
    #toolbar {
      position: fixed; top: 8px; left: 8px; right: 8px; z-index: 20;
      display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
      background: rgba(30, 33, 40, 0.94); padding: 8px 10px; border-radius: 14px;
      box-shadow: 0 6px 20px rgba(0,0,0,0.45);
    }
    button {
      background: #2b303c; color: #f3f4f6; border: 1px solid #3f4656;
      border-radius: 10px; padding: 6px 10px; font-size: 13px; cursor: pointer;
    }
    button.active { background: #3b82f6; border-color: #60a5fa; color: #fff; }
    #viewport { position: relative; width: 100%; height: 100%; overflow: hidden; }
    canvas { display: block; width: 100%; height: 100%; }
    #hint {
      max-width: 92%;
      position: fixed; bottom: 10px; left: 12px; z-index: 20;
      background: rgba(24, 27, 33, 0.85); color: #cbd5e1;
      padding: 6px 10px; border-radius: 10px; font-size: 12px; pointer-events: none;
    }
  </style>
</head>
<body>
  <div id="toolbar">
    <button id="tool-pen" class="active">✏️ Ручка</button>
    <button id="tool-pencil">✎ Карандаш</button>
    <button id="tool-ruler">📏 Линейка</button>
    <button id="tool-compass">⭕ Циркуль</button>
    <button id="tool-eraser">🧽 Ластик</button>
    <button id="btn-undo">↩️ Назад</button>
    <button id="btn-clear">🗑️ Очистить</button>
    <button id="btn-send">✅ Отправить в бота</button>
  </div>
  <div id="viewport">
    <canvas id="board"></canvas>
  </div>
  <div id="hint">Два пальца — масштаб и сдвиг • Один палец/стилус — рисование</div>
  <script>
    const canvas = document.getElementById("board");
    const ctx = canvas.getContext("2d");
    let tool = "pen";
    const layer = document.createElement("canvas");
    const ink = layer.getContext("2d");
    const ready = document.createElement("canvas");
    let readyKey = "", frame = 0;
    let scale = 1;
    let panX = 0;
    let panY = 0;
    let strokes = [];
    let currentStroke = null;
    let activePointers = new Map();
    let lastPinchDist = null;
    let lastPinchCenter = null;
    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = window.innerWidth * dpr;
      canvas.height = window.innerHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      layer.width = canvas.width; layer.height = canvas.height;
      ready.width = canvas.width; ready.height = canvas.height; readyKey = "";
      ink.setTransform(dpr, 0, 0, dpr, 0, 0);
      render();
    }
    function drawGrid() {
      const step = 28 * scale;
      ctx.save();
      ctx.fillStyle = "#faf8f2";
      ctx.fillRect(0, 0, window.innerWidth, window.innerHeight);
      ctx.strokeStyle = "rgba(59, 130, 246, 0.18)";
      ctx.lineWidth = 1;
      const startX = ((panX % step) + step) % step;
      const startY = ((panY % step) + step) % step;
      for (let x = startX; x < window.innerWidth; x += step) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, window.innerHeight); ctx.stroke();
      }
      for (let y = startY; y < window.innerHeight; y += step) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(window.innerWidth, y); ctx.stroke();
      }
      ctx.restore();
    }
    function toWorld(clientX, clientY) {
      return { x: (clientX - panX) / scale, y: (clientY - panY) / scale };
    }
    function drawStrokeItem(s) {
      ink.save();
      ink.lineCap = "round";
      ink.lineJoin = "round";
      if (s.tool === "eraser") {
        ink.globalCompositeOperation = "destination-out"; ink.strokeStyle = "#000"; ink.lineWidth = 22;
      } else if (s.tool === "pencil") {
        ink.strokeStyle = "rgba(55, 65, 81, 0.65)"; ink.lineWidth = 2;
      } else {
        ink.strokeStyle = "#111827"; ink.lineWidth = 3;
      }
      if ((s.tool === "ruler") && s.points.length >= 2) {
        const a = s.points[0]; const b = s.points[s.points.length - 1];
        ink.beginPath(); ink.moveTo(a.x * scale + panX, a.y * scale + panY); ink.lineTo(b.x * scale + panX, b.y * scale + panY); ink.stroke();
      } else if ((s.tool === "compass") && s.points.length >= 2) {
        const c = s.points[0]; const edge = s.points[s.points.length - 1];
        const r = Math.hypot(edge.x - c.x, edge.y - c.y) * scale;
        ink.beginPath(); ink.arc(c.x * scale + panX, c.y * scale + panY, r, 0, Math.PI * 2); ink.stroke();
      } else if (s.points.length > 0) {
        ink.beginPath(); ink.moveTo(s.points[0].x * scale + panX, s.points[0].y * scale + panY);
        for (let i = 1; i < s.points.length; i++) { ink.lineTo(s.points[i].x * scale + panX, s.points[i].y * scale + panY); }
        ink.stroke();
      }
      ink.restore();
    }
    function render() {
      if (!frame) frame = requestAnimationFrame(paint);
    }
    function paint() {
      frame = 0;
      const w = window.innerWidth, h = window.innerHeight;
      const key = [strokes.length, scale, panX, panY].join();
      ink.clearRect(0, 0, w, h);
      if (key !== readyKey) {
        for (const s of strokes) drawStrokeItem(s);
        const r = ready.getContext("2d");
        r.clearRect(0, 0, ready.width, ready.height);
        r.drawImage(layer, 0, 0);
        readyKey = key;
      } else {
        ink.drawImage(ready, 0, 0, w, h);
      }
      if (currentStroke) drawStrokeItem(currentStroke);
      drawGrid();
      ctx.drawImage(layer, 0, 0, w, h);
    }
    function setTool(nextTool) {
      tool = nextTool;
      document.querySelectorAll("#toolbar button[id^='tool-']").forEach(b => b.classList.remove("active"));
      const el = document.getElementById("tool-" + nextTool);
      if (el) el.classList.add("active");
    }
    document.getElementById("tool-pen").onclick = () => setTool("pen");
    document.getElementById("tool-pencil").onclick = () => setTool("pencil");
    document.getElementById("tool-ruler").onclick = () => setTool("ruler");
    document.getElementById("tool-compass").onclick = () => setTool("compass");
    document.getElementById("tool-eraser").onclick = () => setTool("eraser");
    document.getElementById("btn-undo").onclick = () => { strokes.pop(); readyKey = ""; render(); };
    document.getElementById("btn-clear").onclick = () => { strokes = []; readyKey = ""; render(); };
    const params = new URLSearchParams(location.search);
    if (params.get("q")) {
      document.getElementById("hint").textContent = params.get("q");
      const back = document.createElement("button");
      back.textContent = "⬅️ К урокам";
      back.onclick = () => { location.href = "study_app.html" + location.hash; };
      document.getElementById("toolbar").prepend(back);
    }
    const sendBtn = document.getElementById("btn-send");
    sendBtn.textContent = "✅ Проверить";
    sendBtn.onclick = async () => {
      if (!strokes.length) { alert("Сначала нарисуй решение"); return; }
      paint();
      const body = { initData: (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || "", image: canvas.toDataURL("image/jpeg", 0.7) };
      for (const k of ["grade", "subject", "topic", "step", "i", "lab"]) if (params.has(k)) body[k] = params.get(k);
      sendBtn.disabled = true; sendBtn.textContent = "Проверяю…";
      try {
        const r = await fetch("api/answer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const j = await r.json();
        if (!r.ok) throw new Error(j.error);
        alert((j.correct ? "🎉 Молодец! " : "Пока не так. ") + j.comment + (j.gained ? " +" + j.gained + " опыта" : ""));
        if (j.correct && params.get("q")) location.href = "study_app.html" + location.hash;
      } catch (e) { alert(e.message || "Не получилось отправить"); }
      sendBtn.disabled = false; sendBtn.textContent = "✅ Проверить";
    };
    canvas.addEventListener("pointerdown", (e) => {
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (activePointers.size === 1) {
        currentStroke = { tool, points: [toWorld(e.clientX, e.clientY)] };
      } else {
        currentStroke = null;
        const pts = Array.from(activePointers.values());
        lastPinchDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
        lastPinchCenter = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      }
      render();
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!activePointers.has(e.pointerId)) return;
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (activePointers.size === 1 && currentStroke) {
        currentStroke.points.push(toWorld(e.clientX, e.clientY));
        render();
      } else if (activePointers.size >= 2) {
        const pts = Array.from(activePointers.values());
        const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
        const center = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
        if (lastPinchDist && dist > 0) {
          const factor = Math.min(3.5, Math.max(0.5, dist / lastPinchDist));
          panX = center.x - (center.x - panX) * factor;
          panY = center.y - (center.y - panY) * factor;
          scale = Math.min(3.5, Math.max(0.5, scale * factor));
        }
        if (lastPinchCenter) {
          panX += center.x - lastPinchCenter.x;
          panY += center.y - lastPinchCenter.y;
        }
        lastPinchDist = dist;
        lastPinchCenter = center;
        render();
      }
    });
    function releasePointer(e) {
      activePointers.delete(e.pointerId);
      if (activePointers.size < 2) { lastPinchDist = null; lastPinchCenter = null; }
      if (currentStroke && currentStroke.points.length > 0) { strokes.push(currentStroke); }
      currentStroke = null;
      render();
    }
    canvas.addEventListener("pointerup", releasePointer);
    canvas.addEventListener("pointercancel", releasePointer);
    window.addEventListener("resize", resize);
    if (window.Telegram && window.Telegram.WebApp) {
      window.Telegram.WebApp.ready();
      window.Telegram.WebApp.expand();
    }
    resize();
  </script>
</body>
</html>"""

# ============================================================================== 
# HTTP-СЕРВЕР AIOHTTP (ОТДАЁТ ХОЛСТ /canvas_app.html И ЗДОРОВЬЕ /health)
# ============================================================================== 
def build_study_webapp_url() -> str:
    return CANVAS_WEBAPP_URL.rsplit("/", 1)[0] + "/study_app.html?v=6"

STUDY_LEVELS = [
    {"id": "theory", "title": "Теория и суть", "badge": "📖"},
    {"id": "base", "title": "Базовый уровень", "badge": "🌱"},
    {"id": "standard", "title": "Типовые задачи", "badge": "⚙️"},
    {"id": "hard", "title": "Усложнённый", "badge": "🔥"},
    {"id": "exam", "title": "Контроль / ОГЭ", "badge": "🏆"},
]

CURRICULUM_MAP = {
    ("8 класс", "Математика"): [
        "Алгебраические выражения и дроби",
        "Квадратные корни и действительные числа",
        "Квадратные уравнения и неравенства",
        "Степень с целым показателем и функции",
        "Четырёхугольники и площади",
        "Подобные треугольники и окружность",
    ],
    ("8 класс", "Русский язык"): [
        "Синтаксис и пунктуация простого предложения",
        "Обособленные члены предложения",
        "Обращения, вводные слова и вставные конструкции",
        "Сложное предложение (базовый блок)",
        "Культура речи, текст и сочинение",
    ],
    ("8 класс", "Информатика"): [
        "Системы счисления и элементы логики",
        "Алгоритмы и исполнители",
        "Программирование на Python",
        "Цифровая грамотность и безопасность",
    ],
    ("8 класс", "Физика"): [
        "Тепловые явления",
        "Электрические явления",
        "Электромагнитные явления",
        "Световые явления",
    ],
    ("9 класс", "Математика"): [
        "Функции, графики и последовательности",
        "Уравнения, неравенства и системы",
        "Комбинаторика, статистика и теория вероятностей",
        "Векторы и метод координат",
        "Соотношения в треугольнике и многоугольниках",
        "Практико-ориентированные задачи и ОГЭ",
    ],
    ("9 класс", "Русский язык"): [
        "Сложносочинённое и сложноподчинённое предложения",
        "Бессоюзное предложение и разные виды связи",
        "Синтаксический и пунктуационный анализ",
        "Сжатое изложение и сочинение-рассуждение (ОГЭ)",
    ],
    ("9 класс", "Информатика"): [
        "Моделирование и формализация",
        "Алгоритмизация и программирование",
        "Обработка информации и базы данных",
        "ИКТ и сетевые технологии",
    ],
    ("9 класс", "Физика"): [
        "Законы взаимодействия и движения тел (механика)",
        "Механические колебания и волны",
        "Электромагнитное поле и индукция",
        "Строение атома и атомного ядра",
    ],
}


async def handle_study_path_payload(message: Message, user_id: int, parsed: dict) -> bool:
    if parsed.get("app") != "study_path":
        return False

    grade = parsed.get("grade", "8 класс")
    subject = parsed.get("subject", "Математика")
    topic = parsed.get("topic", "")
    level_id = parsed.get("level", "base")
    level_title = parsed.get("level_title", "Базовый уровень")

    update_study_profile(DB_PATH, user_id, grade=grade, subject=subject, topic=topic, mode="practice")
    prompt_task = (
        f"Составь одно учебное задание для ученика ({grade}, предмет: {subject}, "
        f"тема: «{topic}», ступень: «{level_title}» [{level_id}]). "
        f"Сначала дай короткую подсказку/правило (2–3 строки), затем само задание."
    )
    task_text = await ask_gemini(prompt_task)
    update_study_profile(DB_PATH, user_id, last_task=task_text, waiting_custom_topic=0)
    await message.answer(
        f"🗺️ <b>{grade} · {subject}</b>\n"
        f"📌 Тема: <b>{html.escape(topic)}</b>\n"
        f"🎯 Ступень: <b>{level_title}</b>\n\n{html.escape(task_text)}",
        reply_markup=main_reply_keyboard(),
        parse_mode="HTML",
    )
    return True

async def process_study_webapp_payload(message: Message, user_id: int, parsed: dict) -> bool:
    if not isinstance(parsed, dict) or parsed.get("app") not in ("study", "study_path"):
        return False
    if await handle_study_path_payload(message, user_id, parsed):
        return True

    update_study_profile(
        DB_PATH,
        user_id,
        grade=parsed.get("grade", "8 класс"),
        subject=parsed.get("subject", "Математика"),
        topic=parsed.get("topic", "Общая тема"),
        mode=parsed.get("mode", "explain"),
        waiting_custom_topic=0,
    )
    profile = get_study_profile(DB_PATH, user_id)

    if profile["mode"] == "practice":
        task_text = await generate_topic_task(profile)
        update_study_profile(DB_PATH, user_id, last_task=task_text)
        await message.answer(
            f"✅ {profile['grade']} · {profile['subject']} · {profile['topic']}\n\n{task_text}",
            reply_markup=main_reply_keyboard(),
        )
    else:
        await message.answer(
            f"✅ {profile['grade']} · {profile['subject']} · {profile['topic']}\n"
            "Режим: 📖 Объяснение. Напиши свой вопрос — разберём по шагам.",
            reply_markup=main_reply_keyboard(),
        )
    return True

async def handle_canvas(request: web.Request) -> web.Response:
    return web.Response(text=CANVAS_HTML, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store"})

async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")

TG_SHIM = CANVAS_HTML[CANVAS_HTML.index("<script>"):CANVAS_HTML.index("</script>") + 9]
current_bot: Bot | None = None

async def send_message(user_id: int, text: str) -> None:
    if current_bot:
        await current_bot.send_message(user_id, text)

def free_canvas_task(user_id: int) -> tuple[str, str]:
    task = get_task_for_index(ensure_user(user_id)["task_index"])
    return task["prompt"], task["answer"]

async def start_web_server() -> web.AppRunner:
    app = web.Application(client_max_size=6 * 1024 * 1024)
    app["shim"] = TG_SHIM
    study_map.setup_routes(app, BOT_TOKEN, free_canvas_task, send_message)
    app.router.add_get("/", handle_canvas)
    app.router.add_get("/canvas_app.html", handle_canvas)
    app.router.add_get("/health", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, WEBAPP_HOST, WEBAPP_PORT)
    await site.start()
    return runner

# ============================================================================== 
# ОБРАБОТЧИКИ TELEGRAM (@ucheb8_bot)
# ============================================================================== 
dp = Dispatcher()

@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    tutor_sessions.pop(message.from_user.id, None)
    args = (message.text or "").split(maxsplit=1)
    if len(args) == 2 and args[1].startswith("pair_"):
        u, code = message.from_user, args[1][5:]
        ensure_user(u.id, u.username or "", u.first_name or "")
        if rooms.join_room(code, u.id, (u.first_name or "Друг")[:30]):
            await message.answer("Ты в паре! Открывай:", reply_markup=pair_keyboard(code))
        else:
            await message.answer("Эта комната уже занята или закрыта. Попроси новую ссылку.")
        return
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    update_study_profile(DB_PATH, u.id, mode="curriculum", waiting_custom_topic=0)
    task = get_task_for_index(user["task_index"])
    safe_name = html.escape(u.first_name or "друг")
    text = (
        f"Привет, {safe_name}! Это твой учебный бот @{html.escape(BOT_USERNAME)}.\n\n"
        + format_task_card(task, user)
    )
    await message.answer(text, reply_markup=main_reply_keyboard())
    await message.answer("Учёба и холст:", reply_markup=apps_keyboard())
    await message.answer("Быстрые действия по текущему заданию:", reply_markup=task_inline_keyboard(task["id"]))
@dp.callback_query(F.data == "back_grades")
async def cb_back_grades(call: CallbackQuery):
    await call.message.edit_text("Выбери класс:", reply_markup=grades_keyboard())
    await call.answer()

@dp.callback_query(F.data.startswith("pick_grade:"))
async def cb_pick_grade(call: CallbackQuery):
    grade = call.data.split(":", 1)[1]
    update_study_profile(DB_PATH, call.from_user.id, grade=grade, waiting_custom_topic=0)
    await call.message.edit_text(
        f"Класс: {grade}\nВыбери предмет:",
        reply_markup=subjects_keyboard(grade),
    )
    await call.answer()

@dp.callback_query(F.data.startswith("pick_subj:"))
async def cb_pick_subj(call: CallbackQuery):
    _, grade, subj_code = call.data.split(":", 2)
    subj_name = SUBJECTS.get(subj_code, "Математика")
    update_study_profile(DB_PATH, call.from_user.id, grade=grade, subject=subj_name, waiting_custom_topic=0)
    await call.message.edit_text(
        f"Класс: {grade}\nПредмет: {subj_name}\nВыбери тему:",
        reply_markup=topics_keyboard(grade, subj_code),
    )
    await call.answer()

@dp.callback_query(F.data.startswith("pick_topic:"))
async def cb_pick_topic(call: CallbackQuery):
    _, subj_code, idx_str = call.data.split(":", 2)
    topics = PRESET_TOPICS.get(subj_code, [])
    idx = int(idx_str)
    topic = topics[idx] if 0 <= idx < len(topics) else "Общая тема"
    update_study_profile(DB_PATH, call.from_user.id, topic=topic, waiting_custom_topic=0)
    profile = get_study_profile(DB_PATH, call.from_user.id)
    await call.message.edit_text(
        f"Выбрано:\n• Класс: {profile['grade']}\n• Предмет: {profile['subject']}\n• Тема: {profile['topic']}\n\n"
        "Напиши вопрос для объяснения или нажми «🎯 Новое задание».",
        reply_markup=mode_keyboard(profile["mode"]),
    )
    await call.answer()

@dp.callback_query(F.data.startswith("custom_topic:"))
async def cb_custom_topic(call: CallbackQuery):
    update_study_profile(DB_PATH, call.from_user.id, waiting_custom_topic=1)
    await call.message.edit_text("Напиши название своей темы следующим сообщением:")
    await call.answer()

@dp.callback_query(F.data.startswith("set_mode:"))
async def cb_set_mode(call: CallbackQuery):
    mode = call.data.split(":", 1)[1]
    update_study_profile(DB_PATH, call.from_user.id, mode=mode, waiting_custom_topic=0)
    profile = get_study_profile(DB_PATH, call.from_user.id)
    await call.message.edit_text(
        f"Режим переключён: {'📖 Объяснение' if mode == 'explain' else '✍️ Практика'}\n"
        f"Тема: {profile['topic']}",
        reply_markup=mode_keyboard(mode),
    )
    await call.answer()

@dp.callback_query(F.data == "gen_task")
async def cb_gen_task(call: CallbackQuery):
    await call.answer("Генерирую задание...")
    profile = get_study_profile(DB_PATH, call.from_user.id)
    task_text = await generate_topic_task(profile)
    update_study_profile(DB_PATH, call.from_user.id, last_task=task_text, mode="practice")
    await call.message.answer(task_text, reply_markup=mode_keyboard("practice"))

@dp.message(F.text.in_({"✏️ Открыть холст", "📚 Учебный центр"}))
async def btn_apps(message: Message) -> None:
    if "example.com" in CANVAS_WEBAPP_URL:
        await message.answer("У бота пока нет адреса сайта. В Railway: Settings → Networking → Generate Domain, затем Redeploy.")
        return
    await message.answer("Открывай:", reply_markup=apps_keyboard())

def pair_keyboard(code: str) -> InlineKeyboardMarkup:
    base = CANVAS_WEBAPP_URL.rsplit("/", 1)[0] + f"/room.html?room={code}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 Общий холст", web_app=WebAppInfo(url=base + "&mode=pair"))],
        [InlineKeyboardButton(text="⚔️ Дуэль на скорость", web_app=WebAppInfo(url=base + "&mode=duel"))],
    ])

@dp.message(Command("pair"))
@dp.message(F.text == "🤝 Режим пары")
async def cmd_pair(message: Message) -> None:
    u = message.from_user
    code = rooms.create_room(u.id, (u.first_name or "Ученик")[:30])
    await message.answer(f"Перешли другу эту ссылку, пусть нажмёт и запустит бота:\nhttps://t.me/{BOT_USERNAME}?start=pair_{code}")
    await message.answer("А ты открывай:", reply_markup=pair_keyboard(code))

@dp.message(F.text == "📘 Текущее задание")
async def btn_current_task(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    update_study_profile(DB_PATH, u.id, mode="curriculum", waiting_custom_topic=0)
    task = get_task_for_index(user["task_index"])
    await message.answer(format_task_card(task, user), reply_markup=task_inline_keyboard(task["id"]))

@dp.message(Command("next"))
@dp.message(F.text == "➡️ Следующее задание")
async def btn_next_task(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    update_study_profile(DB_PATH, u.id, mode="curriculum", waiting_custom_topic=0)
    task = advance_user_task(u.id)
    await message.answer(format_task_card(task, user), reply_markup=task_inline_keyboard(task["id"]))

@dp.message(F.text == "🔔 Напоминания")
async def btn_reminders(message: Message) -> None:
    enabled = toggle_reminders(message.from_user.id)
    state_text = "включены (режим Т)" if enabled else "выключены (режим ПТ)"
    await message.answer(f"Напоминания теперь {state_text}.")

@dp.callback_query(F.data == "next_task")
async def cb_next_task(callback: CallbackQuery) -> None:
    u = callback.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    update_study_profile(DB_PATH, u.id, mode="curriculum", waiting_custom_topic=0)
    task = advance_user_task(u.id)
    await callback.message.answer(format_task_card(task, user), reply_markup=task_inline_keyboard(task["id"]))
    await callback.answer()

@dp.callback_query(F.data.startswith("hint:"))
async def cb_hint(callback: CallbackQuery) -> None:
    task_id_str = callback.data.split(":", 1)[1]
    task = next((t for t in CURRICULUM if str(t["id"]) == task_id_str), CURRICULUM[0])
    await callback.message.answer(
        f"Подсказка по теме «{task['topic']}»: разбей условие на шаги и проверь знаки и порядок действий."
    )
    await callback.answer()

@dp.message(F.web_app_data)
async def handle_webapp_data(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    task = get_task_for_index(user["task_index"])
    raw = message.web_app_data.data if message.web_app_data else ""
    try:
        parsed = json.loads(raw)
        if await process_study_webapp_payload(message, u.id, parsed):
            return
        strokes = parsed.get("strokesCount", 0)
    except Exception:
        strokes = 0
    save_submission(u.id, task["id"], f"canvas_strokes={strokes}", "")
    await message.answer(
        "Проверять рисунки с холста я пока не умею: картинка до меня не доходит. "
        "Напиши ответ текстом."
    )


TUTOR_SYSTEM = (
    "Ты репетитор. На фото школьное задание. ГЛАВНОЕ ПРАВИЛО: пока ученик сам не получил ответ, "
    "ты никогда не называешь ни ответ, ни промежуточные результаты, не подставляешь числа в формулы за него "
    "и не решаешь похожий пункт вместо него — даже если он говорит «не знаю», «сдаюсь», «скажи ответ» или настаивает. "
    "В таком случае дай подсказку поменьше: напомни определение или формулу в буквах и спроси один простой вопрос. "
    "Каждое сообщение: не длиннее 3 предложений и ровно один вопрос. По-русски, без Markdown и LaTeX. "
    "Только когда ученик сам назвал верный ответ, похвали, повтори ответ, кратко перескажи его решение "
    "и напиши в самом конце [ГОТОВО]. Если на фото нет задания, скажи об этом и напиши [ГОТОВО]."
)
tutor_sessions: dict[int, list] = {}

def tutor_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💡 Ещё подсказка", callback_data="tutor:hint"),
        InlineKeyboardButton(text="✖️ Закончить", callback_data="tutor:stop"),
    ]])

async def tutor_step(message: Message, user_id: int, parts: list) -> None:
    history = tutor_sessions.get(user_id, []) + [{"role": "user", "parts": parts}]
    try:
        reply = await study_map.gemini(contents=history, system=TUTOR_SYSTEM)
    except study_map.AIError as exc:
        await message.answer(str(exc))
        return
    tutor_sessions[user_id] = history + [{"role": "model", "parts": [{"text": reply}]}]
    done = "[ГОТОВО]" in reply or len(history) > 40
    if done:
        tutor_sessions.pop(user_id, None)
    await message.answer(reply.replace("[ГОТОВО]", "").strip()[:4000] or "Готово!",
                         reply_markup=None if done else tutor_keyboard())

@dp.message(F.photo)
async def handle_photo(message: Message) -> None:
    buffer = await message.bot.download(message.photo[-1])
    image = base64.b64encode(buffer.read()).decode()
    tutor_sessions.pop(message.from_user.id, None)
    await message.answer("Смотрю задание…")
    await tutor_step(message, message.from_user.id, [
        {"text": message.caption or "Помоги мне решить это задание."},
        {"inlineData": {"mimeType": "image/jpeg", "data": image}},
    ])

@dp.callback_query(F.data.startswith("tutor:"))
async def cb_tutor(call: CallbackQuery) -> None:
    await call.answer()
    if call.data == "tutor:hint" and call.from_user.id in tutor_sessions:
        await tutor_step(call.message, call.from_user.id, [{"text": "Мне трудно. Дай ещё одну маленькую подсказку без ответа."}])
    else:
        tutor_sessions.pop(call.from_user.id, None)
        await call.message.answer("Разбор закончен. Пришли новое фото, когда понадобится.")

@dp.message(F.text, lambda m: m.from_user.id in tutor_sessions and not m.text.startswith("/"))
async def tutor_text(message: Message) -> None:
    await tutor_step(message, message.from_user.id, [{"text": message.text}])

@dp.message(F.text)
async def handle_text_answer(message: Message) -> None:
    if message.text.startswith("/"):
        return

    text = message.text.strip()
    lower = text.lower()
    topic_triggers = (
        "давай тему",
        "смени тему",
        "поменяй тему",
        "другая тема",
        "новый предмет",
        "объясни",
        "правило",
        "сочинение",
        "геометр",
        "алгебр",
        "русск",
    )

    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    task = get_task_for_index(user["task_index"])

    profile = get_study_profile(DB_PATH, u.id)
    if profile["waiting_custom_topic"] or profile["mode"] != "curriculum":
        reply, keyboard = await handle_study_text_message(DB_PATH, u.id, text)
        await message.answer(reply, reply_markup=keyboard)
        return

    if any(t in lower for t in topic_triggers):
        system_prompt = (
            "Ты дружелюбный репетитор для ученика 8 класса. "
            "Объясняй понятно, по шагам и с примерами по теме запроса (геометрия, алгебра, русский язык, сочинения), "
            "а в конце предложи небольшое тренировочное задание."
        )
        reply = await ask_gemini(text, system_prompt=system_prompt)
        await message.answer(reply, reply_markup=task_inline_keyboard(task["id"]))
        return

    feedback = await evaluate_answer(task, message.text)
    save_submission(u.id, task["id"], message.text, feedback)
    await message.answer(feedback, reply_markup=task_inline_keyboard(task["id"]))


# ============================================================================== 
# ФОНОВЫЙ ЦИКЛ НАПОМИНАНИЙ И ОСНОВНОЙ ЗАПУСК
# ============================================================================== 
async def reminder_loop(bot: Bot) -> None:
    nsk_tz = ZoneInfo("Asia/Novosibirsk")
    last_sent_date = None

    while True:
        now_nsk = datetime.now(nsk_tz)
        today_str = now_nsk.strftime("%Y-%m-%d")

        if now_nsk.hour == 21 and now_nsk.minute == 0 and last_sent_date != today_str:
            last_sent_date = today_str
            for u in get_active_reminder_users():
                try:
                    await bot.send_message(
                        u["user_id"],
                        "✏️ 21:00, время позаниматься! Открой холст или карту уроков и реши хотя бы один пример ⚡",
                        reply_markup=apps_keyboard(),
                    )
                except Exception:
                    pass

        await asyncio.sleep(20)

async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("Не задан BOT_TOKEN")
    init_db(DB_PATH)
    ensure_study_columns(DB_PATH)
    runner = await start_web_server()
    print(f"Адрес окон: {build_study_webapp_url()}", flush=True)
    global current_bot, BOT_USERNAME
    bot = current_bot = Bot(token=BOT_TOKEN)
    BOT_USERNAME = (await bot.get_me()).username
    print(f"База: {DB_PATH}; диск подключён: {study_map.PERSISTENT}", flush=True)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Запустить бота и показать задание"),
            BotCommand(command="next", description="Перейти к следующему заданию"),
            BotCommand(command="pair", description="Открыть режим пары и ссылку"),
        ]
    )
    if CANVAS_WEBAPP_URL.startswith("https://") and "example.com" not in CANVAS_WEBAPP_URL:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Учёба", web_app=WebAppInfo(url=build_study_webapp_url()))
        )
    reminder_task = asyncio.create_task(reminder_loop(bot))
    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        await bot.session.close()
        await runner.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
