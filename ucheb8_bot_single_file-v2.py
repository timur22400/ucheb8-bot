import asyncio
import html
import json
import os
import sqlite3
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
)

# ============================================================================== 
# НАСТРОЙКИ И КОНФИГУРАЦИЯ (@ucheb8_bot)
# ============================================================================== 
BOT_TOKEN = os.getenv("BOT_TOKEN", "9082629984:AAEgpxt62aXrjJyxmnpvZfvDG2XIVVDGQ6A")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ucheb8_bot")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
WEBAPP_PORT = int(os.getenv("PORT", os.getenv("WEBAPP_PORT", "8080")))
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "0.0.0.0")
CANVAS_WEBAPP_URL = os.getenv(
    "CANVAS_WEBAPP_URL",
    "https://example.com/canvas_app.html",
)
DB_PATH = os.getenv("BOT_DB_PATH", "ucheb8_tutor.db")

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
async def ask_gemini(prompt: str, system_prompt: str = "") -> str:
    if not GEMINI_API_KEY:
        return "Ошибка: не задан GEMINI_API_KEY"

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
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
        async with session.post(url, json=payload) as resp:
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
            return text or "Ошибка: пустой текст ответа"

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
                KeyboardButton(text="✏️ Открыть холст", web_app=WebAppInfo(url=CANVAS_WEBAPP_URL)),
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
    let scale = 1;
    let panX = 0;
    let panY = 0;
    let strokes = [];
    let currentStroke = null;
    let activePointers = new Map();
    let lastPinchDist = null;
    let lastPinchCenter = null;
    function resize() {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = window.innerWidth * dpr;
      canvas.height = window.innerHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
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
      ctx.save();
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      if (s.tool === "eraser") {
        ctx.strokeStyle = "#faf8f2"; ctx.lineWidth = 22;
      } else if (s.tool === "pencil") {
        ctx.strokeStyle = "rgba(55, 65, 81, 0.65)"; ctx.lineWidth = 2;
      } else {
        ctx.strokeStyle = "#111827"; ctx.lineWidth = 3;
      }
      if ((s.tool === "ruler") && s.points.length >= 2) {
        const a = s.points[0]; const b = s.points[s.points.length - 1];
        ctx.beginPath(); ctx.moveTo(a.x * scale + panX, a.y * scale + panY); ctx.lineTo(b.x * scale + panX, b.y * scale + panY); ctx.stroke();
      } else if ((s.tool === "compass") && s.points.length >= 2) {
        const c = s.points[0]; const edge = s.points[s.points.length - 1];
        const r = Math.hypot(edge.x - c.x, edge.y - c.y) * scale;
        ctx.beginPath(); ctx.arc(c.x * scale + panX, c.y * scale + panY, r, 0, Math.PI * 2); ctx.stroke();
      } else if (s.points.length > 0) {
        ctx.beginPath(); ctx.moveTo(s.points[0].x * scale + panX, s.points[0].y * scale + panY);
        for (let i = 1; i < s.points.length; i++) { ctx.lineTo(s.points[i].x * scale + panX, s.points[i].y * scale + panY); }
        ctx.stroke();
      }
      ctx.restore();
    }
    function render() {
      drawGrid();
      for (const s of strokes) drawStrokeItem(s);
      if (currentStroke) drawStrokeItem(currentStroke);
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
    document.getElementById("btn-undo").onclick = () => { strokes.pop(); render(); };
    document.getElementById("btn-clear").onclick = () => { strokes = []; render(); };
    document.getElementById("btn-send").onclick = () => {
      const payload = JSON.stringify({ type: "canvas_submission", strokesCount: strokes.length });
      if (window.Telegram && window.Telegram.WebApp) {
        window.Telegram.WebApp.sendData(payload);
        window.Telegram.WebApp.close();
      } else {
        alert("Холст готов (" + strokes.length + " штрихов).");
      }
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
async def handle_canvas(request: web.Request) -> web.Response:
    return web.Response(text=CANVAS_HTML, content_type="text/html", charset="utf-8")

async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")

async def start_web_server() -> web.AppRunner:
    app = web.Application()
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
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    task = get_task_for_index(user["task_index"])
    safe_name = html.escape(u.first_name or "друг")
    text = (
        f"Привет, {safe_name}! Это твой учебный бот @{html.escape(BOT_USERNAME)}.\n\n"
        + format_task_card(task, user)
    )
    await message.answer(text, reply_markup=main_reply_keyboard())
    await message.answer("Быстрые действия по текущему заданию:", reply_markup=task_inline_keyboard(task["id"]))

@dp.message(Command("pair"))
@dp.message(F.text == "🤝 Режим пары")
async def cmd_pair(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    invite_link = f"https://t.me/{BOT_USERNAME}?start=pair_{u.id}"
    await message.answer(
        f"Режим пары для @{html.escape(BOT_USERNAME)}:\n"
        f"Твой код: {html.escape(user['pair_code'])}\n"
        f"Ссылка для приглашения: {html.escape(invite_link)}"
    )

@dp.message(F.text == "📘 Текущее задание")
async def btn_current_task(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
    task = get_task_for_index(user["task_index"])
    await message.answer(format_task_card(task, user), reply_markup=task_inline_keyboard(task["id"]))

@dp.message(Command("next"))
@dp.message(F.text == "➡️ Следующее задание")
async def btn_next_task(message: Message) -> None:
    u = message.from_user
    user = ensure_user(u.id, u.username or "", u.first_name or "")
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
        strokes = parsed.get("strokesCount", 0)
    except Exception:
        strokes = 0
    feedback = await evaluate_answer(task, f"[Рисунок с холста, штрихов: {strokes}]")
    save_submission(u.id, task["id"], f"canvas_strokes={strokes}", feedback)
    await message.answer(f"Получил работу с холста (штрихов: {strokes}).\n\n{feedback}")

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
    while True:
        await asyncio.sleep(3600)
        for u in get_active_reminder_users():
            try:
                task = get_task_for_index(u["task_index"])
                await bot.send_message(
                    u["user_id"],
                    f"Напоминание по учёбе: загляни в задание #{task['id']} («{task['topic']}»), когда будет удобно.",
                )
            except Exception:
                pass

async def main() -> None:
    init_db(DB_PATH)
    runner = await start_web_server()
    bot = Bot(token=BOT_TOKEN)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Запустить бота и показать задание"),
            BotCommand(command="next", description="Перейти к следующему заданию"),
            BotCommand(command="pair", description="Открыть режим пары и ссылку"),
        ]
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
