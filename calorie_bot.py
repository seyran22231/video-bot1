"""
🥗 Калорийный Дневник — Телеграм Бот

Считает калории и БЖУ по тексту или фото еды, ведёт дневник на день.

Установка:
  pip install python-telegram-bot anthropic

Запуск:
  python calorie_bot.py
"""

import os
import json
import base64
import logging
from datetime import datetime, date
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from anthropic import Anthropic

# ─── Настройки ────────────────────────────────────────────────
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")

if not BOT_TOKEN:
    raise RuntimeError("Не найдена переменная окружения BOT_TOKEN! Задай её в Railway -> Variables")
if not ANTHROPIC_API_KEY:
    raise RuntimeError("Не найдена переменная окружения ANTHROPIC_API_KEY! Задай её в Railway -> Variables")

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

client = Anthropic(api_key=ANTHROPIC_API_KEY)

# ─── Хранилище дневников (в памяти; для постоянного хранения — нужна БД) ──
# Структура: {user_id: {date_str: {"entries": [...], "totals": {...}}}}
diaries = {}

DAILY_GOAL_DEFAULT = {"calories": 2000, "protein": 100, "fat": 65, "carbs": 250}
user_goals = {}  # {user_id: {"calories": int, "protein": int, ...}}


def today_key() -> str:
    return date.today().isoformat()


def get_today_diary(user_id: int) -> dict:
    if user_id not in diaries:
        diaries[user_id] = {}
    key = today_key()
    if key not in diaries[user_id]:
        diaries[user_id][key] = {"entries": [], "totals": {"calories": 0, "protein": 0, "fat": 0, "carbs": 0}}
    return diaries[user_id][key]


def get_goal(user_id: int) -> dict:
    return user_goals.get(user_id, DAILY_GOAL_DEFAULT)


# ─── ИИ анализ еды ─────────────────────────────────────────────

ANALYSIS_PROMPT = """Ты — эксперт-нутрициолог. Проанализируй описание еды и оцени калорийность и БЖУ.

Отвечай СТРОГО в формате JSON, без какого-либо текста до или после, без markdown разметки:

{
  "food_name": "короткое название блюда/продуктов",
  "calories": число,
  "protein": число (граммы),
  "fat": число (граммы),
  "carbs": число (граммы),
  "comment": "короткий дружелюбный комментарий 1 предложение, можно с emoji"
}

Если в сообщении несколько продуктов — посчитай их вместе как один общий приём пищи.
Если количество не указано — предположи разумную стандартную порцию и укажи это в comment.
Будь реалистичным в оценках, используй данные о типичной калорийности продуктов."""


def analyze_food_text(text: str) -> dict | None:
    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=500,
            system=ANALYSIS_PROMPT,
            messages=[{"role": "user", "content": f"Еда: {text}"}],
        )
        raw = response.content[0].text.strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        return json.loads(raw)
    except Exception as e:
        logger.error(f"Ошибка анализа текста: {e}")
        return None


def analyze_food_image(image_bytes: bytes, media_type: str = "image/jpeg") -> dict | None:
    try:
        b64_image = base64.b64encode(image_bytes).decode("utf-8")
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=500,
            system=ANALYSIS_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64_image}},
                        {"type": "text", "text": "Определи что за еда на фото и оцени калорийность с БЖУ."},
                    ],
                }
            ],
        )
        raw = response.content[0].text.strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        return json.loads(raw)
    except Exception as e:
        logger.error(f"Ошибка анализа фото: {e}")
        return None


# ─── Клавиатуры ───────────────────────────────────────────────

def main_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("📊 Дневник за сегодня"), KeyboardButton("🎯 Моя цель")],
            [KeyboardButton("🗑 Очистить сегодня"), KeyboardButton("ℹ️ Помощь")],
        ],
        resize_keyboard=True,
    )


def confirm_keyboard(entry_id: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Добавить", callback_data=f"add_{entry_id}"),
            InlineKeyboardButton("❌ Отмена", callback_data=f"cancel_{entry_id}"),
        ]
    ])


# ─── Команды ──────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🥗 *Привет! Я считаю калории.*\n\n"
        "Просто напиши что съел, например:\n"
        "_«2 яйца и тост с маслом»_\n"
        "_«100г гречки, куриная грудка 150г»_\n\n"
        "Или пришли *фото еды* 📷 — тоже посчитаю!\n\n"
        "Веду дневник за день и показываю прогресс к твоей цели.",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 *Как пользоваться:*\n\n"
        "1️⃣ Напиши текстом что съел, или пришли фото\n"
        "2️⃣ Я посчитаю калории и БЖУ\n"
        "3️⃣ Нажми «Добавить» — занесу в дневник\n\n"
        "*Команды:*\n"
        "/start — главное меню\n"
        "/goal — задать дневную цель по калориям\n"
        "/diary — дневник за сегодня\n"
        "/clear — очистить дневник за сегодня\n\n"
        "💡 Дневник сбрасывается каждый день автоматически (по дате).",
        parse_mode="Markdown",
    )


async def set_goal_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["awaiting_goal"] = True
    current = get_goal(update.effective_user.id)
    await update.message.reply_text(
        f"🎯 *Твоя текущая цель:* {current['calories']} ккал/день\n\n"
        "Напиши новое число калорий в день (например: 1800):",
        parse_mode="Markdown",
    )


async def show_diary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    diary = get_today_diary(user_id)
    goal = get_goal(user_id)

    if not diary["entries"]:
        await update.message.reply_text(
            "📊 Дневник за сегодня пуст.\n\nНапиши что съел или пришли фото еды!"
        )
        return

    text = "📊 *Дневник за сегодня:*\n\n"
    for i, entry in enumerate(diary["entries"], 1):
        text += f"{i}. {entry['food_name']} — {entry['calories']} ккал\n"

    t = diary["totals"]
    percent = int((t["calories"] / goal["calories"]) * 100) if goal["calories"] else 0
    bar_filled = min(int(percent / 10), 10)
    bar = "🟩" * bar_filled + "⬜" * (10 - bar_filled)

    text += (
        f"\n*Итого:*\n"
        f"🔥 Калории: {t['calories']} / {goal['calories']} ккал ({percent}%)\n"
        f"{bar}\n\n"
        f"🥩 Белки: {t['protein']:.0f} г\n"
        f"🧈 Жиры: {t['fat']:.0f} г\n"
        f"🍞 Углеводы: {t['carbs']:.0f} г"
    )

    if t["calories"] > goal["calories"]:
        text += "\n\n⚠️ Цель на сегодня превышена."
    elif percent >= 90:
        text += "\n\n✅ Почти у цели!"

    await update.message.reply_text(text, parse_mode="Markdown")


async def clear_diary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    key = today_key()
    if user_id in diaries and key in diaries[user_id]:
        diaries[user_id][key] = {"entries": [], "totals": {"calories": 0, "protein": 0, "fat": 0, "carbs": 0}}
    await update.message.reply_text("🗑 Дневник за сегодня очищен!")


# ─── Обработка ввода ───────────────────────────────────────────

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()

    # Кнопки клавиатуры
    if text == "📊 Дневник за сегодня":
        await show_diary(update, context)
        return
    elif text == "🎯 Моя цель":
        await set_goal_start(update, context)
        return
    elif text == "🗑 Очистить сегодня":
        await clear_diary(update, context)
        return
    elif text == "ℹ️ Помощь":
        await help_command(update, context)
        return

    # Ввод цели по калориям
    if context.user_data.get("awaiting_goal"):
        context.user_data["awaiting_goal"] = False
        if text.isdigit():
            cal = int(text)
            user_goals[update.effective_user.id] = {
                "calories": cal,
                "protein": round(cal * 0.3 / 4),
                "fat": round(cal * 0.3 / 9),
                "carbs": round(cal * 0.4 / 4),
            }
            await update.message.reply_text(f"✅ Цель установлена: {cal} ккал/день")
        else:
            await update.message.reply_text("❌ Введи просто число, например: 1800")
        return

    # Анализ еды
    msg = await update.message.reply_text("🔍 Считаю калории...")
    result = analyze_food_text(text)

    if not result:
        await msg.edit_text("❌ Не удалось распознать. Попробуй описать иначе, например: «150г куриной грудки»")
        return

    entry_id = str(len(context.user_data.get("pending_entries", {})) + 1)
    context.user_data.setdefault("pending_entries", {})[entry_id] = result

    text_reply = (
        f"🍽 *{result['food_name']}*\n\n"
        f"🔥 Калории: {result['calories']} ккал\n"
        f"🥩 Белки: {result['protein']} г\n"
        f"🧈 Жиры: {result['fat']} г\n"
        f"🍞 Углеводы: {result['carbs']} г\n\n"
        f"_{result.get('comment', '')}_"
    )

    await msg.edit_text(text_reply, parse_mode="Markdown", reply_markup=confirm_keyboard(entry_id))


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("📷 Анализирую фото...")

    try:
        photo = update.message.photo[-1]
        file = await photo.get_file()
        image_bytes = await file.download_as_bytearray()

        result = analyze_food_image(bytes(image_bytes))

        if not result:
            await msg.edit_text("❌ Не удалось распознать еду на фото. Попробуй сфотографировать ближе и при хорошем освещении.")
            return

        entry_id = str(len(context.user_data.get("pending_entries", {})) + 1)
        context.user_data.setdefault("pending_entries", {})[entry_id] = result

        text_reply = (
            f"🍽 *{result['food_name']}*\n\n"
            f"🔥 Калории: {result['calories']} ккал\n"
            f"🥩 Белки: {result['protein']} г\n"
            f"🧈 Жиры: {result['fat']} г\n"
            f"🍞 Углеводы: {result['carbs']} г\n\n"
            f"_{result.get('comment', '')}_\n\n"
            f"⚠️ _Оценка приблизительная — точность по фото ниже чем по описанию._"
        )

        await msg.edit_text(text_reply, parse_mode="Markdown", reply_markup=confirm_keyboard(entry_id))

    except Exception as e:
        logger.error(f"Ошибка обработки фото: {e}")
        await msg.edit_text("❌ Ошибка при обработке фото. Попробуй ещё раз.")


async def handle_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    action, entry_id = query.data.split("_", 1)
    pending = context.user_data.get("pending_entries", {})

    if entry_id not in pending:
        await query.edit_message_text("❌ Запись устарела, попробуй заново.")
        return

    entry = pending.pop(entry_id)

    if action == "cancel":
        await query.edit_message_text("❌ Отменено.")
        return

    # Добавляем в дневник
    user_id = query.from_user.id
    diary = get_today_diary(user_id)
    diary["entries"].append(entry)
    diary["totals"]["calories"] += entry["calories"]
    diary["totals"]["protein"] += entry["protein"]
    diary["totals"]["fat"] += entry["fat"]
    diary["totals"]["carbs"] += entry["carbs"]

    goal = get_goal(user_id)
    percent = int((diary["totals"]["calories"] / goal["calories"]) * 100) if goal["calories"] else 0

    await query.edit_message_text(
        f"✅ Добавлено в дневник!\n\n"
        f"Сегодня всего: {diary['totals']['calories']} / {goal['calories']} ккал ({percent}%)",
    )


# ─── Запуск ───────────────────────────────────────────────────

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("goal", set_goal_start))
    app.add_handler(CommandHandler("diary", show_diary))
    app.add_handler(CommandHandler("clear", clear_diary))
    app.add_handler(CallbackQueryHandler(handle_confirm, pattern="^(add|cancel)_"))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("🥗 Калорийный Дневник запущен!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
