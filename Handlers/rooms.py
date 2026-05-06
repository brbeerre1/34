"""Чат-комнаты ставочников.

Команда ``/rooms`` показывает список открытых комнат, позволяет
создать свою, зайти в существующую и общаться с другими членами
комнаты — сообщения внутри комнаты ретранслируются всем участникам
через ЛС бота.
"""
from __future__ import annotations

import logging
from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    db_room_create,
    db_room_join,
    db_room_leave,
    db_room_list,
    db_room_members,
    db_room_of_user,
)
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()


MAX_NAME_LEN = 24


class RoomsState(StatesGroup):
    waiting_name = State()
    chatting = State()


def _root_kb(rooms) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for room_id, name, _creator, min_bet, members in rooms[:15]:
        kb.button(
            text=f"#{name} · {members}/10 · от {min_bet:,}",
            callback_data=f"rm:join:{room_id}",
        )
    kb.button(text="➕ Создать комнату", callback_data="rm:new")
    kb.button(text="🚪 Выйти из комнаты", callback_data="rm:leave")
    kb.button(text="❌ Закрыть", callback_data="rm:close")
    kb.adjust(1)
    return kb.as_markup()


def _format_rooms(rooms) -> str:
    if not rooms:
        return "Открытых комнат нет — создай свою."
    lines = [f"#{name} · {members}/10 · мин ставка {min_bet:,} 💎"
             for _id, name, _cid, min_bet, members in rooms]
    return "\n".join(lines)


@router.message(Command("rooms"))
async def cmd_rooms(message: types.Message):
    if not await check_user(message):
        return
    rooms = db_room_list(limit=20)
    body = (
        "🛋 <b>Чат-комнаты</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{_format_rooms(rooms)}\n\n"
        "Зайди в комнату — сообщения будут видны всем её участникам через ЛС бота.\n"
        "Чтобы написать в комнату, отправь обычное сообщение боту."
    )
    await message.answer(body, reply_markup=_root_kb(rooms), parse_mode="HTML")


@router.callback_query(F.data == "rm:close")
async def rm_close(call: types.CallbackQuery):
    try:
        await call.message.edit_text("Комнаты скрыты.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "rm:new")
async def rm_new(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(RoomsState.waiting_name)
    body = (
        "Назови комнату одним словом без пробелов "
        f"(до {MAX_NAME_LEN} символов). "
        "Например: <code>highrollers</code>."
    )
    try:
        await call.message.edit_text(body, parse_mode="HTML")
    except Exception:
        await call.message.answer(body, parse_mode="HTML")
    await call.answer()


@router.message(RoomsState.waiting_name)
async def rm_create_input(message: types.Message, state: FSMContext):
    name = (message.text or "").strip().lstrip("#")
    if not name or " " in name or len(name) > MAX_NAME_LEN:
        return await message.answer("Имя должно быть одним словом без пробелов.")
    existing = db_room_of_user(message.from_user.id)
    if existing:
        await state.clear()
        return await message.answer("Ты уже в комнате — выйди из неё через /rooms.")
    room_id = db_room_create(name=name, creator_id=message.from_user.id, min_bet=0, max_members=10)
    await state.clear()
    if room_id is None:
        return await message.answer("Имя занято или некорректно.")
    await message.answer(
        f"🛋 Комната #{name} создана. Пиши сюда — сообщения улетят членам комнаты."
    )


@router.callback_query(F.data.startswith("rm:join:"))
async def rm_join(call: types.CallbackQuery):
    try:
        room_id = int(call.data.split(":")[-1])
    except ValueError:
        return await call.answer()
    existing = db_room_of_user(call.from_user.id)
    if existing and existing[0] != room_id:
        return await call.answer("Ты уже в другой комнате — выйди сначала.", show_alert=True)
    ok, msg = db_room_join(room_id, call.from_user.id)
    if not ok:
        return await call.answer(msg, show_alert=True)
    rooms = db_room_list(limit=20)
    await call.answer("Готово, ты в комнате.")
    try:
        await call.message.edit_text(
            "🛋 <b>Чат-комнаты</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_rooms(rooms)
            + "\n\nПиши обычным сообщением — улетит всем участникам.",
            reply_markup=_root_kb(rooms),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data == "rm:leave")
async def rm_leave(call: types.CallbackQuery):
    existing = db_room_of_user(call.from_user.id)
    if not existing:
        return await call.answer("Ты не в комнате.", show_alert=True)
    db_room_leave(existing[0], call.from_user.id)
    await call.answer("Ты вышел из комнаты.")
    rooms = db_room_list(limit=20)
    try:
        await call.message.edit_text(
            "🛋 <b>Чат-комнаты</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_rooms(rooms),
            reply_markup=_root_kb(rooms),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.message(F.chat.type == "private", F.text)
async def rm_chat(message: types.Message, state: FSMContext):
    """Ретранслирует сообщения в чат-комнату, если игрок в ней."""
    if not message.text or message.text.startswith("/"):
        return
    cur_state = await state.get_state()
    if cur_state is not None:
        return  # FSM ждёт другой ввод
    existing = db_room_of_user(message.from_user.id)
    if not existing:
        return
    room_id, name = existing
    members = db_room_members(room_id)
    author = (
        f"@{message.from_user.username}" if message.from_user.username
        else f"id{message.from_user.id}"
    )
    body = f"🛋 <b>#{name}</b> {author}:\n{message.text}"
    bot = message.bot
    sent = 0
    for mid in members:
        if mid == message.from_user.id:
            continue
        try:
            await bot.send_message(mid, body, parse_mode="HTML")
            sent += 1
        except Exception:
            continue
    if sent == 0 and len(members) > 1:
        await message.reply("Никто из членов комнаты сейчас не получает ЛС.")
