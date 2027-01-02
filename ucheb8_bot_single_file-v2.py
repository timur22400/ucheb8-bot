import asyncio
import base64
import html
import os
import sqlite3
import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand, CallbackQuery, ChatMemberUpdated, ErrorEvent, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, MenuButtonWebApp, Message, ReplyKeyboardMarkup, WebAppInfo,
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ucheb8_bot")
WEBAPP_PORT = int(os.getenv("PORT", os.getenv("WEBAPP_PORT", "8080")))
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "0.0.0.0")
_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN") or "stunning-presence-production-9cb3ced0.up.railway.app"
_CUSTOM = os.getenv("CANVAS_WEBAPP_URL", "")
BASE_URL = _CUSTOM.rsplit("/", 1)[0] if _CUSTOM and "example.com" not in _CUSTOM else f"https://{_DOMAIN}"
DB_PATH = os.getenv("BOT_DB_PATH") or os.path.join(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", ""), "ucheb8_tutor.db")
os.environ["BOT_DB_PATH"] = DB_PATH
VERSION = "v=10"

import study_map  # noqa: E402  (после BOT_DB_PATH)
import extras  # noqa: E402
import game  # noqa: E402
import rooms  # noqa: E402

NSK = ZoneInfo("Asia/Novosibirsk")


def db(sql: str, args: tuple = ()) -> list:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        with conn:
            return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def init_db() -> None:
    db("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, "
       "reminders_enabled INTEGER DEFAULT 1)")
    columns = {row[1] for row in db("PRAGMA table_info(users)")}
    if "remind_time" not in columns:
        db("ALTER TABLE users ADD COLUMN remind_time TEXT DEFAULT '21:00'")
    if "reminded_on" not in columns:
        db("ALTER TABLE users ADD COLUMN reminded_on TEXT DEFAULT ''")
    db("CREATE TABLE IF NOT EXISTS app_msgs (chat_id INTEGER PRIMARY KEY, message_id INTEGER)")
    extras.init()


def ensure_user(user) -> None:
    db("INSERT OR IGNORE INTO users (user_id, username, first_name) VALUES (?,?,?)",
       (user.id, user.username or "", user.first_name or "Ученик"))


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
  function post(type, value) {
    if (value === undefined) value = "";
    var msg = JSON.stringify({eventType: type, eventData: value});
    try {
      if (window.TelegramWebviewProxy) window.TelegramWebviewProxy.postEvent(type, JSON.stringify(value));
      else if (window.external && window.external.notify) window.external.notify(msg);
      else if (window.parent !== window) window.parent.postMessage(msg, "*");
    } catch (e) {}
  }
  post("web_app_setup_swipe_behavior", {allow_vertical_swipe: false});
  window.Telegram = {WebApp: {initData: data || "",
    confirmClose: function (on) { post("web_app_setup_closing_behavior", {need_confirmation: on}); },
    fullscreen: function (on) { post(on ? "web_app_request_fullscreen" : "web_app_exit_fullscreen"); },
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
    #panel {
      position: fixed; left: 12px; right: 12px; bottom: 12px; z-index: 30; max-height: 45%; overflow: auto;
      max-width: 640px; margin: 0 auto; background: rgba(24, 27, 33, 0.97); padding: 14px; border-radius: 14px;
      line-height: 1.5; font-size: 15px; text-align: center; touch-action: pan-y;
    }
    #panel * { touch-action: pan-y; }
    #panel[hidden] { display: none; }
    #panel-face { font-size: 60px; }
    #panel-face img { width: 96px; height: 96px; border-radius: 50%; object-fit: cover; }
  </style>
</head>
<body>
  <div id="panel" hidden><div id="panel-face"></div><div id="panel-text"></div><button id="panel-ok">Понятно</button></div>
  <div id="toolbar">
    <button id="tool-pen" class="active">✏️ Ручка</button>
    <button id="tool-pencil">✎ Карандаш</button>
    <button id="tool-ruler">📏 Линейка</button>
    <button id="tool-compass">⭕ Циркуль</button>
    <button id="tool-eraser">🧽 Ластик</button>
    <button id="btn-zoom-out">➖</button>
    <button id="btn-zoom-in">➕</button>
    <button id="btn-full">⛶ Во весь экран</button>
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
    const base = ready.getContext("2d");
    let readyKey = "", frame = 0, penId = null;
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
      base.setTransform(dpr, 0, 0, dpr, 0, 0);
      render();
    }
    function drawGrid() {
      let step = 28 * scale;
      while (step < 14) step *= 2;
      ctx.save();
      ctx.fillStyle = "#faf8f2";
      ctx.fillRect(0, 0, window.innerWidth, window.innerHeight);
      ctx.strokeStyle = "rgba(59, 130, 246, 0.18)";
      ctx.lineWidth = 1;
      const startX = ((panX % step) + step) % step;
      const startY = ((panY % step) + step) % step;
      ctx.beginPath();
      for (let x = startX; x < window.innerWidth; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, window.innerHeight); }
      for (let y = startY; y < window.innerHeight; y += step) { ctx.moveTo(0, y); ctx.lineTo(window.innerWidth, y); }
      ctx.stroke();
      ctx.restore();
    }
    function zoom(factor, x, y) {
      const next = Math.min(3.5, Math.max(0.12, scale * factor)), real = next / scale;
      panX = x - (x - panX) * real;
      panY = y - (y - panY) * real;
      scale = next;
      render();
    }
    function toWorld(clientX, clientY) {
      return { x: (clientX - panX) / scale, y: (clientY - panY) / scale };
    }
    function drawStrokeItem(ink, s) {
      ink.save();
      ink.lineCap = "round";
      ink.lineJoin = "round";
      const z = scale / (s.z || 1);  // толщина растёт и уменьшается вместе с листом
      if (s.tool === "eraser") {
        ink.globalCompositeOperation = "destination-out"; ink.strokeStyle = "#000"; ink.lineWidth = 36 * z;
      } else if (s.tool === "pencil") {
        ink.strokeStyle = "rgba(55, 65, 81, 0.65)"; ink.lineWidth = Math.max(.6, 2 * z);
      } else {
        ink.strokeStyle = "#111827"; ink.lineWidth = Math.max(.8, 3 * z);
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
      // готовые линии лежат на отдельном листе и перерисовываются только при сдвиге и масштабе
      const key = [scale, panX, panY].join();
      if (key !== readyKey) {
        base.clearRect(0, 0, w, h);
        for (const s of strokes) drawStrokeItem(base, s);
        readyKey = key;
      }
      ink.clearRect(0, 0, w, h);
      ink.drawImage(ready, 0, 0, w, h);
      if (currentStroke) drawStrokeItem(ink, currentStroke);
      drawGrid();
      ctx.drawImage(layer, 0, 0, w, h);
    }
    // на проверку уходит только сам рисунок без клеток и пустых полей: так быстрее и понятнее нейросети
    function snapshot() {
      const xs = [], ys = [];
      for (const s of strokes) {
        if (s.tool === "eraser" || !s.points.length) continue;
        let points = s.points;
        if (s.tool === "compass" && points.length >= 2) {
          const c = points[0], e = points[points.length - 1], r = Math.hypot(e.x - c.x, e.y - c.y);
          points = [{ x: c.x - r, y: c.y - r }, { x: c.x + r, y: c.y + r }];
        }
        for (const p of points) { xs.push(p.x * scale + panX); ys.push(p.y * scale + panY); }
      }
      if (!xs.length) { xs.push(0, 100); ys.push(0, 100); }
      const x = Math.min(...xs) - 24, y = Math.min(...ys) - 24;
      const w = Math.max(...xs) + 24 - x, h = Math.max(...ys) + 24 - y;
      const k = Math.min(1.5 / scale, 1400 / Math.max(w, h));
      const sheet = document.createElement("canvas"), pen = sheet.getContext("2d");
      sheet.width = Math.ceil(w * k); sheet.height = Math.ceil(h * k);
      pen.setTransform(k, 0, 0, k, -x * k, -y * k);
      for (const s of strokes) drawStrokeItem(pen, s);
      pen.setTransform(1, 0, 0, 1, 0, 0);
      pen.globalCompositeOperation = "destination-over";
      pen.fillStyle = "#fff"; pen.fillRect(0, 0, sheet.width, sheet.height);
      return sheet.toDataURL("image/jpeg", 0.7);
    }
    function commit(s) {
      strokes.push(s);
      if (readyKey) drawStrokeItem(base, s);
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
    document.getElementById("btn-zoom-out").onclick = () => zoom(1 / 1.4, innerWidth / 2, innerHeight / 2);
    document.getElementById("btn-zoom-in").onclick = () => zoom(1.4, innerWidth / 2, innerHeight / 2);
    let full = false;
    document.getElementById("btn-full").onclick = (e) => {
      full = !full;
      window.Telegram.WebApp.fullscreen(full);
      e.target.textContent = full ? "🗗 Обычный размер" : "⛶ Во весь экран";
      document.getElementById("toolbar").style.top = full ? "64px" : "8px";
      setTimeout(resize, 400);
    };
    document.getElementById("btn-undo").onclick = () => { strokes.pop(); readyKey = ""; render(); };
    document.getElementById("btn-clear").onclick = () => { strokes = []; readyKey = ""; keep(); render(); };
    const PETS = {cat: "Мур! Отлично!", parrot: "Молодец! Мо-ло-дец!", hamster: "Ура, у тебя получилось!"};
    function face(state) {
      const kind = state.animal || state.pet, box = document.getElementById("panel-face");
      if (state.mentor) {
        const person = document.createElement("img"); person.src = "mentor/" + state.mentor;
        box.replaceChildren(person);
        return kind;
      }
      const stage = (state.stages || {})[kind] || 0, img = document.createElement("img");
      img.src = kind === "cat" && state.skin ? "skin/" + (stage && state.skin === "gray" ? "fat" + stage : state.skin) : "pet/" + kind + stage;
      box.replaceChildren(img);
      return kind;
    }
    function show(text, then) {
      document.getElementById("panel-face").replaceChildren();
      document.getElementById("panel-text").textContent = text;
      document.getElementById("panel").hidden = false;
      document.getElementById("panel-ok").onclick = () => { document.getElementById("panel").hidden = true; if (then) then(); };
    }
    async function call(name, body) {
      const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 90000);
      try {
        const r = await fetch("api/" + name, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: stop.signal });
        const j = await r.json();
        if (!r.ok) throw new Error(j.error);
        return j;
      } catch (e) {
        if (e.name === "AbortError") throw new Error("Сервер долго не отвечает. Нажми ещё раз.");
        throw e;
      } finally { clearTimeout(timer); }
    }
    const params = new URLSearchParams(location.search);
    const drawKey = "draw" + location.search;
    // рисунок по примеру сохраняется, пока ученик ходит посмотреть условие
    function keep() { try { sessionStorage.setItem(drawKey, JSON.stringify(strokes)); localStorage.setItem(drawKey, JSON.stringify({strokes, scale, panX, panY, at: Date.now()})); } catch (e) {} }
    // если телефон закрыл окно в фоне, рисунок вернётся при следующем открытии
    function restore() {
      try {
        const saved = JSON.parse(localStorage.getItem(drawKey));
        if (saved && Date.now() - saved.at < 6 * 3600 * 1000) ({strokes, scale, panX, panY} = saved);
      } catch (e) {}
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        keep();
        // освобождаем память, пока окно свёрнуто, чтобы система реже его выгружала
        canvas.width = layer.width = ready.width = 0;
      } else resize();
    });
    function reopen(i) { try { sessionStorage.setItem("reopen", JSON.stringify({ step: +params.get("step"), i })); } catch (e) {} }
    restore();
    if (params.get("q")) {
      document.getElementById("hint").textContent = params.get("q");
      const back = document.createElement("button");
      back.textContent = params.has("i") ? "⬅️ К примеру" : "⬅️ К урокам";
      back.onclick = () => {
        keep();
        if (params.has("i")) reopen(+params.get("i"));
        location.href = "study_app.html" + location.hash;
      };
      document.getElementById("toolbar").prepend(back);
    } else {
      const home = document.createElement("button");
      home.textContent = "⬅️ Домой";
      home.onclick = () => { location.href = "study_app.html" + location.hash; };
      document.getElementById("toolbar").prepend(home);
    }
    if (params.has("i")) {
      const hint = document.createElement("button");
      hint.textContent = "💡 Подсказка";
      hint.onclick = async () => {
        const body = { initData: window.Telegram.WebApp.initData };
        for (const k of ["grade", "subject", "topic", "step", "i"]) body[k] = params.get(k);
        hint.disabled = true; show("Придумываю подсказку…");
        try { show("💡 " + (await call("hint", body)).text); } catch (e) { show(e.message); }
        hint.disabled = false;
      };
      document.getElementById("toolbar").append(hint);
    }
    const sendBtn = document.getElementById("btn-send");
    sendBtn.textContent = "✅ Проверить";
    sendBtn.onclick = async () => {
      if (!strokes.length) { show("Сначала нарисуй решение"); return; }
      const body = { tz: -new Date().getTimezoneOffset(), initData: (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || "", image: snapshot() };
      for (const k of ["grade", "subject", "topic", "step", "i", "lab"]) if (params.has(k)) body[k] = params.get(k);
      sendBtn.disabled = true; sendBtn.textContent = "Проверяю…";
      try {
        const j = await call("answer", body);
        const rewards = (j.gained ? " +" + j.gained + " опыта ⚡" : "") + (j.coins_gained ? " +1 монета 🪙" : "") + (j.level_coins ? " · новый уровень: +" + j.level_coins + " монет 🪙" : "");
        const next = j.correct && params.get("q") ? () => {
          if (params.has("i")) { try { sessionStorage.removeItem(drawKey); localStorage.removeItem(drawKey); } catch (e) {} strokes = []; reopen(null); }
          location.href = "study_app.html" + location.hash;
        } : null;
        if (j.state && params.has("i")) {
          // пример из карты уроков: питомец хвалит или поправляет
          const kind = j.state.animal || j.state.pet;
          show((j.correct ? (j.state.mentor ? j.state.praise : PETS[kind]) + " " + j.comment : "Давай поправим. " + j.comment + (j.state.mentor ? " " + j.state.support : "")) + rewards + " · энергии осталось: " + j.state.energy + " 🔋", next);
          face(j.state);
        } else {
          show((j.correct ? "🎉 Молодец! " : "Пока не так. ") + j.comment + rewards, next);
        }
      } catch (e) { show(e.message || "Не получилось отправить"); }
      sendBtn.disabled = false; sendBtn.textContent = "✅ Проверить";
    };
    canvas.addEventListener("pointerdown", (e) => {
      // пока пишут стилусом, ладонь не считается
      if (penId !== null && e.pointerType === "touch") return;
      if (e.pointerType === "pen") { penId = e.pointerId; activePointers.clear(); currentStroke = null; }
      // первое касание: забываем пальцы, отпускание которых потерялось, иначе холст «зависает»
      else if (e.isPrimary) activePointers.clear();
      try { canvas.setPointerCapture(e.pointerId); } catch (err) {}
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (activePointers.size === 1) {
        currentStroke = { tool, z: scale, points: [toWorld(e.clientX, e.clientY)] };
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
          zoom(factor, center.x, center.y);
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
      if (e.pointerId === penId) penId = null;
      if (!activePointers.delete(e.pointerId)) return;
      if (activePointers.size < 2) { lastPinchDist = null; lastPinchCenter = null; }
      if (currentStroke && currentStroke.points.length > 0) { commit(currentStroke); }
      currentStroke = null;
      render();
    }
    canvas.addEventListener("pointerup", releasePointer);
    canvas.addEventListener("pointercancel", releasePointer);
    canvas.addEventListener("lostpointercapture", releasePointer);
    document.addEventListener("touchmove", (e) => { if (e.target === canvas) e.preventDefault(); }, { passive: false });
    window.addEventListener("resize", resize);
    if (window.Telegram && window.Telegram.WebApp) {
      window.Telegram.WebApp.ready();
      window.Telegram.WebApp.expand();
      window.Telegram.WebApp.confirmClose(true);
    }
    resize();
    // при заходе на холст: выбор имени и внезапный мини-тест живут на карте уроков
    if (!params.get("q")) {
      call("enter", { initData: window.Telegram.WebApp.initData }).then(j => {
        if (j.nick && !j.due) return;
        if (!j.nick) sessionStorage.setItem("after", location.href);
        location.href = "study_app.html" + location.hash;
      }).catch(() => {});
    }
  </script>
</body>
</html>"""

# ---------- веб-сервер ----------
TG_SHIM = CANVAS_HTML[CANVAS_HTML.index("<script>"):CANVAS_HTML.index("</script>") + 9]
current_bot: Bot | None = None


async def send_message(user_id: int, text: str) -> None:
    if current_bot:
        await current_bot.send_message(user_id, text)


def free_canvas_task(user_id: int) -> tuple[str, str]:
    return ("Задание, которое ученик сам записал на листе вместе с решением. Проверь это решение.",
            "Верное решение записанного задания")


async def handle_canvas(request: web.Request) -> web.Response:
    return web.Response(text=CANVAS_HTML, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store"})


async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def start_web_server() -> web.AppRunner:
    app = web.Application(client_max_size=6 * 1024 * 1024)
    app["shim"] = TG_SHIM
    study_map.setup_routes(app, BOT_TOKEN, free_canvas_task, send_message)
    app.router.add_get("/", handle_canvas)
    app.router.add_get("/canvas_app.html", handle_canvas)
    app.router.add_get("/health", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, WEBAPP_HOST, WEBAPP_PORT).start()
    return runner


# ---------- клавиатуры ----------
def web_button(text: str, page: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=f"{BASE_URL}/{page}"))


def remember_apps(sent):
    db("INSERT OR REPLACE INTO app_msgs VALUES (?,?)", (sent.chat.id, sent.message_id))
    return sent


async def refresh_keyboards(bot) -> None:
    """После обновления бота меняет кнопки в последнем сообщении у каждого, без /start и без новых сообщений."""
    for chat_id, message_id in db("SELECT chat_id, message_id FROM app_msgs"):
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=apps_keyboard(chat_id))
        except Exception:  # кнопки не изменились, сообщение удалено или бот заблокирован
            pass
        await asyncio.sleep(0.1)


def apps_keyboard(user_id: int = 0) -> InlineKeyboardMarkup:
    # кнопку панели видит только создатель и те, кому он её выдал
    extra = [[web_button("🛠 Панель создателя", f"admin.html?{VERSION}")]] if user_id and game.is_admin(user_id) else []
    return InlineKeyboardMarkup(inline_keyboard=extra + [
        [web_button("📚 Карта уроков", f"study_app.html?{VERSION}")],
        [web_button("✏️ Холст", f"canvas_app.html?{VERSION}")],
        [web_button("👥 Общий холст", f"room.html?mode=pair&{VERSION}"),
         web_button("⚔️ Дуэль", f"room.html?mode=duel&{VERSION}")],
        [web_button("🎲 Найти соперника", f"room.html?mode=duel&find=1&{VERSION}")],
        [InlineKeyboardButton(text="💡 Идеи для бота", callback_data="idea"),
         InlineKeyboardButton(text="⚠️ Ошибка", callback_data="report")],
    ])


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="📚 Учёба и холсты"), KeyboardButton(text="⏰ Напоминания")],
        [KeyboardButton(text="⚠️ Сообщить об ошибке")],
    ])


def tutor_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💡 Ещё подсказка", callback_data="tutor:hint"),
        InlineKeyboardButton(text="✖️ Закончить", callback_data="tutor:stop"),
    ]])


def time_keyboard() -> InlineKeyboardMarkup:
    times = ["07:00", "15:00", "18:00", "19:00", "20:00", "21:00"]
    rows = [[InlineKeyboardButton(text=t, callback_data=f"time:{t}") for t in times[i:i + 3]] for i in (0, 3)]
    rows.append([InlineKeyboardButton(text="🔕 Выключить", callback_data="time:off")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- нейросеть ----------
AI_DOWN = "Нейросеть не отвечает, попробуй через минуту."


async def ask_gemini(prompt: str, system_prompt: str = "") -> str:
    """Вопросы в чате: с повторами и запасной моделью."""
    try:
        return (await study_map.gemini(prompt, system=system_prompt))[:3800] or AI_DOWN
    except study_map.AIError:
        return AI_DOWN


TUTOR_SYSTEM = (
    study_map.EDU_ONLY +
    "Ты репетитор. На фото школьное задание. ГЛАВНОЕ ПРАВИЛО: пока ученик сам не получил ответ, "
    "ты никогда не называешь ни ответ, ни промежуточные результаты, не подставляешь числа в формулы за него "
    "и не решаешь похожий пункт вместо него — даже если он говорит «не знаю», «сдаюсь», «скажи ответ» или настаивает. "
    "В таком случае дай подсказку поменьше: напомни определение или формулу в буквах и спроси один простой вопрос. "
    "Каждое сообщение: не длиннее 3 предложений и ровно один вопрос. По-русски, без Markdown и LaTeX. "
    "Только когда ученик сам назвал верный ответ, похвали, повтори ответ, кратко перескажи его решение "
    "и напиши в самом конце [ГОТОВО]. Если на фото не учебное задание или его нет, скажи об этом и напиши [ГОТОВО]."
)
tutor_sessions: dict[int, list] = {}
waiting_report: set[int] = set()
waiting_idea: set[int] = set()
LIMIT_SECONDS = 10
last_request: dict[int, float] = {}


async def too_fast(message: Message, user_id: int) -> bool:
    """Не чаще одного вопроса в 30 секунд."""
    now = time.monotonic()
    left = LIMIT_SECONDS - (now - last_request.get(user_id, -LIMIT_SECONDS))
    if left > 0:
        await message.answer(f"Подожди ещё {int(left) + 1} с: можно один вопрос в {LIMIT_SECONDS} секунд.")
        return True
    last_request[user_id] = now
    return False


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


# ---------- обработчики ----------
dp = Dispatcher()


@dp.errors()
async def on_error(event: ErrorEvent) -> bool:
    traceback.print_exception(event.exception)
    update = event.update
    message = update.message or (update.callback_query.message if update.callback_query else None)
    if message:
        try:
            await message.answer("Что-то сломалось. Попробуй ещё раз через минуту.")
        except Exception:
            traceback.print_exc()
    return True


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    u = message.from_user
    ensure_user(u)
    game.set_gone(u.id, False)
    tutor_sessions.pop(u.id, None)
    waiting_report.discard(u.id)
    waiting_idea.discard(u.id)
    game.player(u.id, u.first_name or "")
    args = (message.text or "").split(maxsplit=1)
    if len(args) == 2 and args[1].startswith("clan_"):
        remember_apps(await message.answer(game.join_clan(u.id, args[1][5:]), reply_markup=apps_keyboard(u.id)))
        return
    if len(args) == 2 and args[1].startswith("pair_"):
        if rooms.join_room(args[1][5:], u.id, (u.first_name or "Друг")[:30]):
            remember_apps(await message.answer("Ты в паре! Открывай «Общий холст» или «Дуэль».", reply_markup=apps_keyboard(u.id)))
        else:
            remember_apps(await message.answer("Эта комната занята или закрыта. Попроси новую ссылку.", reply_markup=apps_keyboard(u.id)))
        return
    await message.answer(
        f"Привет, {html.escape(u.first_name or 'друг')}! Задания теперь в карте уроков.\n"
        "Можно прислать фото задания или задать вопрос прямо сюда.",
        reply_markup=main_reply_keyboard())
    remember_apps(await message.answer("Открывай:", reply_markup=apps_keyboard(u.id)))


@dp.message(Command("pair", "next"))
@dp.message(F.text.in_({"📚 Учёба и холсты", "✏️ Открыть холст", "📚 Учебный центр", "🤝 Режим пары",
                        "📘 Текущее задание", "➡️ Следующее задание"}))
async def open_apps(message: Message) -> None:
    ensure_user(message.from_user)
    tutor_sessions.pop(message.from_user.id, None)
    remember_apps(await message.answer("Всё здесь:", reply_markup=apps_keyboard(message.from_user.id)))
    await message.answer("Кнопки снизу обновлены.", reply_markup=main_reply_keyboard())


@dp.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not game.is_admin(message.from_user.id):
        mine = message.from_user.id
        if not os.getenv("ADMIN_ID", "").strip():
            text = (f"Панель ещё не привязана. Твой ID: {mine}\n\nЕсли ты создатель: Railway → сервис бота → "
                    f"Variables → New Variable, имя ADMIN_ID, значение {mine} → Deploy. Потом снова напиши /admin.")
        else:
            text = f"Эта команда только для создателя бота. Твой ID: {mine}, а в ADMIN_ID указан другой."
        await message.answer(text)
        return
    await message.answer("Панель создателя:", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[[web_button("🛠 Открыть панель", f"admin.html?{VERSION}")]]))


@dp.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    await message.answer(f"Твой ID: {message.from_user.id}")


@dp.callback_query(F.data == "idea")
async def cb_idea(call: CallbackQuery) -> None:
    await call.answer()
    waiting_report.discard(call.from_user.id)
    waiting_idea.add(call.from_user.id)
    await call.message.answer("Напиши свою идею одним сообщением. Или напиши «отмена».")


@dp.channel_post(F.text.startswith("/id"))
async def channel_id(message: Message) -> None:
    """Номер канала для идей: его вписывают в Railway как IDEAS_CHAT_ID."""
    await message.answer(f"ID этого канала: {message.chat.id}")


@dp.message(Command("ideas"))
async def cmd_ideas(message: Message) -> None:
    if str(message.from_user.id) != os.getenv("ADMIN_ID", ""):
        await message.answer("Эта команда только для автора бота.")
        return
    await message.answer(extras.ideas_list()[:4000])


@dp.message(Command("report"))
@dp.message(F.text == "⚠️ Сообщить об ошибке")
async def ask_report(message: Message) -> None:
    waiting_report.add(message.from_user.id)
    await message.answer("Опиши одним сообщением, что сломалось. Или напиши «отмена».")


@dp.callback_query(F.data == "report")
async def cb_report(call: CallbackQuery) -> None:
    await call.answer()
    waiting_report.add(call.from_user.id)
    await call.message.answer("Опиши одним сообщением, что сломалось. Или напиши «отмена».")


@dp.message(Command("time"))
@dp.message(F.text.in_({"⏰ Напоминания", "🔔 Напоминания"}))
async def cmd_time(message: Message) -> None:
    ensure_user(message.from_user)
    parts = (message.text or "").split()
    if parts and parts[0].startswith("/time") and len(parts) == 2:
        try:
            value = datetime.strptime(parts[1], "%H:%M").strftime("%H:%M")
        except ValueError:
            await message.answer("Напиши так: /time 19:30")
            return
        await set_time(message, message.from_user.id, value)
        return
    enabled, value = db("SELECT reminders_enabled, remind_time FROM users WHERE user_id=?", (message.from_user.id,))[0]
    state = f"в {value}" if enabled else "выключено"
    await message.answer(f"Сейчас напоминание: {state} (Новосибирск).\nВыбери время или напиши /time 19:30",
                         reply_markup=time_keyboard())


async def set_time(message: Message, user_id: int, value: str) -> None:
    if value == "off":
        db("UPDATE users SET reminders_enabled=0 WHERE user_id=?", (user_id,))
        await message.answer("Напоминания выключены.")
        return
    db("UPDATE users SET reminders_enabled=1, remind_time=?, reminded_on='' WHERE user_id=?", (value, user_id))
    await message.answer(f"Буду напоминать каждый день в {value} по Новосибирску.")


@dp.callback_query(F.data.startswith("time:"))
async def cb_time(call: CallbackQuery) -> None:
    await call.answer()
    ensure_user(call.from_user)
    await set_time(call.message, call.from_user.id, call.data.split(":", 1)[1])


@dp.my_chat_member(F.chat.type == "private")
async def left_or_back(event: ChatMemberUpdated) -> None:
    """Кто заблокировал или удалил бота, не показывается в панели и рейтингах."""
    game.set_gone(event.chat.id, event.new_chat_member.status == "kicked")


@dp.message(F.voice | F.audio)
async def set_meow(message: Message) -> None:
    """Создатель присылает голосовое или аудио, и кот мяукает этим звуком."""
    if not game.is_admin(message.from_user.id):
        return
    sound = message.voice or message.audio
    if (sound.duration or 0) > 5 or (sound.file_size or 0) > 1_000_000:
        await message.answer("Нужен короткий звук: до 5 секунд.")
        return
    await message.bot.download(sound, destination=study_map.custom_meow())
    await message.answer("Готово: теперь кот мяукает этим звуком 🐱 Открой питомца и покорми его.")


async def check_gone(bot) -> None:
    """Раз в 6 часов проверяет, кто заблокировал бота или удалил аккаунт."""
    while True:
        try:
            for (user_id,) in db("SELECT user_id FROM players"):
                try:
                    await bot.send_chat_action(user_id, "typing")
                    game.set_gone(user_id, False)
                except TelegramForbiddenError as exc:
                    # тех, кто просто ещё не писал боту, не трогаем
                    if "blocked" in str(exc) or "deactivated" in str(exc):
                        game.set_gone(user_id, True)
                except Exception:
                    pass
                await asyncio.sleep(0.2)
        except Exception:
            traceback.print_exc()
        await asyncio.sleep(6 * 3600)


@dp.message(F.photo)
async def handle_photo(message: Message) -> None:
    if await too_fast(message, message.from_user.id):
        return
    buffer = await message.bot.download(message.photo[-1])
    image = base64.b64encode(buffer.read()).decode()
    tutor_sessions.pop(message.from_user.id, None)
    waiting_report.discard(message.from_user.id)
    await message.answer("Смотрю фото…")
    try:
        result = await extras.check_photo(image, message.caption or "")
    except study_map.AIError as exc:
        await message.answer(str(exc))
        return
    if result["kind"] != "task":
        await message.answer(result["text"])
        return
    await tutor_step(message, message.from_user.id, [
        {"text": message.caption or "Помоги мне решить это задание."},
        {"inlineData": {"mimeType": "image/jpeg", "data": image}},
    ])


@dp.callback_query(F.data.startswith("tutor:"))
async def cb_tutor(call: CallbackQuery) -> None:
    await call.answer()
    if call.data == "tutor:hint" and call.from_user.id in tutor_sessions:
        await tutor_step(call.message, call.from_user.id,
                         [{"text": "Мне трудно. Дай ещё одну маленькую подсказку без ответа."}])
    else:
        tutor_sessions.pop(call.from_user.id, None)
        await call.message.answer("Разбор закончен. Пришли новое фото, когда понадобится.")


@dp.callback_query()
async def cb_old(call: CallbackQuery) -> None:
    """Кнопки из старых сообщений."""
    await call.answer()
    remember_apps(await call.message.answer("Эта кнопка устарела. Задания теперь в карте уроков.", reply_markup=apps_keyboard(call.from_user.id)))


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    u = message.from_user
    if message.text.startswith("/"):
        return
    ensure_user(u)
    if u.id in waiting_idea:
        waiting_idea.discard(u.id)
        if message.text.strip().lower() == "отмена":
            await message.answer("Отменил.")
            return
        await extras.idea(u.id, u.first_name or "", message.text, send_message)
        await message.answer("Спасибо! Идея записана 💡")
    elif u.id in waiting_report:
        waiting_report.discard(u.id)
        if message.text.strip().lower() == "отмена":
            await message.answer("Отменил.")
            return
        await extras.report(u.id, message.text, send_message)
        await message.answer("Спасибо! Жалоба сохранена.")
    elif u.id in tutor_sessions:
        await tutor_step(message, u.id, [{"text": message.text}])
    else:
        if await too_fast(message, u.id):
            return
        reply = await ask_gemini(message.text, "Ты дружелюбный репетитор для школьника 1–11 класса. "
                                 "Объясняй по-русски кратко и по шагам, без Markdown и LaTeX. " + study_map.EDU_ONLY)
        await message.answer(reply, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [web_button("📚 Порешать в карте уроков", f"study_app.html?{VERSION}")]]))


# ---------- напоминания и запуск ----------
async def reminder_loop(bot: Bot) -> None:
    while True:
        try:
            now = datetime.now(NSK)
            for user_id, place, prize in game.payouts():
                try:
                    await bot.send_message(user_id, f"🛡️ На прошлой неделе ты занял {place} место в клане: +{prize} монет 🪙")
                except Exception as exc:
                    print(f"Награда без сообщения: {type(exc).__name__}", flush=True)
            for user_id, text in game.hunger():
                try:
                    remember_apps(await bot.send_message(user_id, text, reply_markup=apps_keyboard(user_id)))
                except Exception as exc:
                    print(f"Про питомца не отправлено: {type(exc).__name__}", flush=True)
            for user_id, mistake_id, text in extras.due_reminders():
                try:
                    await bot.send_message(user_id, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [web_button("✅ Да, исправить", f"study_app.html?fix={mistake_id}&{VERSION}")]]))
                except Exception as exc:
                    print(f"Про ошибку не отправлено: {type(exc).__name__}", flush=True)
            today, clock = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
            for (user_id,) in db("SELECT user_id FROM users WHERE reminders_enabled=1 AND remind_time=? "
                                 "AND IFNULL(reminded_on,'')<>?", (clock, today)):
                db("UPDATE users SET reminded_on=? WHERE user_id=?", (today, user_id))
                try:
                    remember_apps(await bot.send_message(user_id, "✏️ Время позаниматься! Открой холст или карту уроков и реши хотя бы один пример ⚡",
                                           reply_markup=apps_keyboard(user_id)))
                except Exception as exc:
                    print(f"Напоминание не отправлено: {type(exc).__name__}", flush=True)
        except Exception:
            traceback.print_exc()
        await asyncio.sleep(20)


async def main() -> None:
    global current_bot, BOT_USERNAME
    if not BOT_TOKEN:
        raise SystemExit("Не задан BOT_TOKEN")
    init_db()
    runner = await start_web_server()
    bot = current_bot = Bot(token=BOT_TOKEN)
    BOT_USERNAME = (await bot.get_me()).username
    os.environ["BOT_USERNAME"] = BOT_USERNAME
    print(f"Сайт: {BASE_URL}; база: {DB_PATH}; диск подключён: {study_map.PERSISTENT}", flush=True)
    await bot.set_my_commands([
        BotCommand(command="start", description="Учёба и холсты"),
        BotCommand(command="time", description="Время напоминания"),
        BotCommand(command="report", description="Сообщить об ошибке"),
    ])
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
        text="Учёба", web_app=WebAppInfo(url=f"{BASE_URL}/study_app.html?{VERSION}")))
    reminder_task = asyncio.create_task(reminder_loop(bot))
    refresh_task = asyncio.create_task(refresh_keyboards(bot))
    gone_task = asyncio.create_task(check_gone(bot))
    prefill_task = asyncio.create_task(study_map.prefill_loop())
    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        refresh_task.cancel()
        gone_task.cancel()
        prefill_task.cancel()
        await bot.session.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
