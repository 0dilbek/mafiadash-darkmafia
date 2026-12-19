"""Shashka partiyasining yagona manbai: qoidalar, soat va guruh matni."""

from __future__ import annotations

import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.html import escape

from .shashka_models import ShashkaGame
from .shashka_rules import (
    CLOCK_MS,
    apply_move,
    counts,
    find_move,
    has_pieces,
    initial_board,
    legal_moves,
)

INVITE_TTL = timedelta(minutes=10)
LOBBY_TTL = timedelta(minutes=30)
CLOCK_PUSH_SECONDS = 20
ACTIVE = ("pending", "accepted", "playing")
URGENT_EVENTS = {"accept", "start", "resign", "timeout", "draw", "expire", "cancel", "reject", "win"}

REASON_PHRASE = {
    "timeout": "vaqti tugagani uchun yutqazdi",
    "resign": "taslim bo'ldi",
    "no_pieces": "donalari tugadi",
    "no_moves": "yura olmadi",
    "agreement": "durrangga rozi bo'ldi",
}


class ShashkaError(Exception):
    def __init__(self, message: str, code: str = "error", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def clean_name(value: str) -> str:
    name = " ".join(str(value or "").replace("\n", " ").split())
    return (name or "Noma'lum")[:80]


def html_mention(user_id: int, name: str) -> str:
    return f'<a href="tg://user?id={int(user_id)}">{escape(clean_name(name))}</a>'


def _clock_label(ms: int) -> str:
    total = max(0, int(ms)) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"


def _live_ms(game: ShashkaGame, color: str, now) -> int:
    base = game.white_ms if color == "w" else game.black_ms
    if game.status == "playing" and game.turn == color and game.turn_started_at is not None:
        elapsed = int((now - game.turn_started_at).total_seconds() * 1000)
        if elapsed > 0:
            base -= elapsed
    return max(0, base)


def _color_of(game: ShashkaGame, user_id: int) -> str | None:
    if game.white_user_id == user_id:
        return "w"
    if game.black_user_id == user_id:
        return "b"
    return None


def _name(game: ShashkaGame, user_id: int | None) -> str:
    if user_id == game.challenger_id:
        return game.challenger_name
    if user_id == game.opponent_id:
        return game.opponent_name
    return "Noma'lum"


def _mention(game: ShashkaGame, user_id: int | None) -> str:
    if user_id == game.challenger_id:
        return html_mention(game.challenger_id, game.challenger_name)
    if user_id == game.opponent_id:
        return html_mention(game.opponent_id, game.opponent_name)
    return "Noma'lum"


def _bump(game: ShashkaGame, event: str) -> None:
    game.last_event = event
    game.revision += 1


def _freeze_clock(game: ShashkaGame, now) -> None:
    if game.status != "playing" or game.turn_started_at is None:
        return
    remain = _live_ms(game, game.turn, now)
    if game.turn == "w":
        game.white_ms = remain
    else:
        game.black_ms = remain
    game.turn_started_at = None


def _finish(game: ShashkaGame, *, result: str, reason: str, winner_id: int | None, event: str, now) -> None:
    _freeze_clock(game, now)
    game.status = "finished"
    game.result = result
    game.result_reason = reason
    game.winner_user_id = winner_id
    game.pending_draw_user_id = None
    game.finished_at = now
    _bump(game, event)


def _settle_locked(game: ShashkaGame, now) -> bool:
    """Muddati o'tgan taklif, lobbi yoki soatni yopadi. O'zgarish bo'lsa True."""
    if game.status == "pending" and now - game.created_at >= INVITE_TTL:
        game.status = "expired"
        game.result_reason = "invite_timeout"
        game.finished_at = now
        _bump(game, "expire")
        return True
    if game.status == "accepted" and game.white_user_id is None and game.accepted_at and now - game.accepted_at >= LOBBY_TTL:
        game.status = "expired"
        game.result_reason = "lobby_timeout"
        game.finished_at = now
        _bump(game, "expire")
        return True
    if game.status == "playing" and _live_ms(game, game.turn, now) <= 0:
        winner = game.black_user_id if game.turn == "w" else game.white_user_id
        result = "black" if game.turn == "w" else "white"
        if game.turn == "w":
            game.white_ms = 0
        else:
            game.black_ms = 0
        game.turn_started_at = None
        _finish(game, result=result, reason="timeout", winner_id=winner, event="timeout", now=now)
        # _finish soatni qayta hisoblamasligi uchun turn_started_at allaqachon bo'sh.
        return True
    return False


def _player_lost_after_move(board: list[str], color: str) -> str | None:
    if not has_pieces(board, color):
        return "no_pieces"
    if not legal_moves(board, color):
        return "no_moves"
    return None


def _lock(public_id: str) -> ShashkaGame:
    try:
        return ShashkaGame.objects.select_for_update().get(public_id=public_id)
    except ShashkaGame.DoesNotExist as exc:
        raise ShashkaError("O'yin topilmadi.", "not_found", 404) from exc


def create_game(*, chat_id: int, bot_id: int, challenger_id: int, challenger_name: str, opponent_id: int, opponent_name: str) -> ShashkaGame:
    if challenger_id == opponent_id:
        raise ShashkaError("O'zingiz bilan o'ynay olmaysiz.")
    if challenger_id <= 0 or opponent_id <= 0:
        raise ShashkaError("O'yinchi aniqlanmadi.")
    busy = ShashkaGame.objects.filter(status__in=ACTIVE).filter(
        Q(challenger_id__in=(challenger_id, opponent_id)) | Q(opponent_id__in=(challenger_id, opponent_id))
    )
    if busy.exists():
        raise ShashkaError("O'yinchilardan birida faol shashka bor.", "busy", 409)
    return ShashkaGame.objects.create(
        chat_id=chat_id,
        bot_id=bot_id,
        challenger_id=challenger_id,
        challenger_name=clean_name(challenger_name),
        opponent_id=opponent_id,
        opponent_name=clean_name(opponent_name),
        last_event="invite",
    )


def attach_message(public_id: str, bot_id: int, message_id: int) -> ShashkaGame:
    with transaction.atomic():
        game = _lock(public_id)
        if game.bot_id != bot_id:
            raise ShashkaError("Bu o'yin boshqa botga tegishli.", "forbidden", 403)
        game.message_id = message_id
        game.save(update_fields=["message_id"])
        return game


def accept_game(public_id: str, user_id: int, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        _settle_locked(game, now)
        if game.status != "pending":
            raise ShashkaError("Bu taklif endi ochiq emas.", "closed", 409)
        if user_id != game.opponent_id:
            raise ShashkaError("Bu taklif sizga emas.", "forbidden", 403)
        game.status = "accepted"
        game.accepted_at = now
        _bump(game, "accept")
        game.save()
        return game


def reject_game(public_id: str, user_id: int, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        if game.status != "pending":
            raise ShashkaError("Bu taklif endi ochiq emas.", "closed", 409)
        if user_id != game.opponent_id:
            raise ShashkaError("Bu taklifni faqat chaqirilgan odam rad eta oladi.", "forbidden", 403)
        game.status = "rejected"
        game.finished_at = now
        _bump(game, "reject")
        game.save()
        return game


def cancel_game(public_id: str, user_id: int, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        if game.status != "pending":
            raise ShashkaError("Bu taklifni endi bekor qilib bo'lmaydi.", "closed", 409)
        if user_id != game.challenger_id:
            raise ShashkaError("Taklifni faqat chaqirgan odam bekor qila oladi.", "forbidden", 403)
        game.status = "cancelled"
        game.finished_at = now
        _bump(game, "cancel")
        game.save()
        return game


def _assign_colors(game: ShashkaGame, now) -> None:
    if secrets.randbelow(2) == 0:
        white, black = game.challenger_id, game.opponent_id
    else:
        white, black = game.opponent_id, game.challenger_id
    game.white_user_id = white
    game.black_user_id = black
    game.board = initial_board()
    game.turn = "w"
    game.white_ms = CLOCK_MS
    game.black_ms = CLOCK_MS
    game.turn_started_at = now
    game.status = "playing"
    _bump(game, "start")


def open_for_player(public_id: str, user_id: int, now=None) -> ShashkaGame:
    """Mini ilovani ochish. Ikkalasi ham kirsa ranglar shu yerda tanlanadi."""
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        changed = _settle_locked(game, now)
        if user_id not in (game.challenger_id, game.opponent_id):
            raise ShashkaError("Bu o'yinda siz qatnashmayapsiz.", "not_participant", 403)
        if game.status == "accepted":
            if user_id == game.challenger_id and game.challenger_joined_at is None:
                game.challenger_joined_at = now
                changed = True
                if game.last_event != "start":
                    game.last_event = "join"
            elif user_id == game.opponent_id and game.opponent_joined_at is None:
                game.opponent_joined_at = now
                changed = True
                if game.last_event != "start":
                    game.last_event = "join"
            if game.challenger_joined_at and game.opponent_joined_at and game.white_user_id is None:
                _assign_colors(game, now)
                changed = True
            elif changed:
                _bump(game, "join")
        if changed:
            game.save()
        return game


def play_move(public_id: str, user_id: int, start: tuple[int, int], path: tuple[tuple[int, int], ...], now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        _settle_locked(game, now)
        if user_id not in (game.challenger_id, game.opponent_id):
            raise ShashkaError("Bu o'yinda siz qatnashmayapsiz.", "not_participant", 403)
        if game.status != "playing":
            game.save()
            return game
        color = _color_of(game, user_id)
        if color != game.turn:
            raise ShashkaError("Hozir sherigingizning navbati.")
        move = find_move(game.board, color, start, path)
        if move is None:
            raise ShashkaError("Bu yurish mumkin emas.")
        elapsed = 0
        if game.turn_started_at is not None:
            elapsed = max(0, int((now - game.turn_started_at).total_seconds() * 1000))
        remain = (game.white_ms if color == "w" else game.black_ms) - elapsed
        if remain <= 0:
            _settle_locked(game, now)
            game.save()
            return game
        if color == "w":
            game.white_ms = remain
        else:
            game.black_ms = remain
        game.board = apply_move(game.board, move)
        game.last_move = {"from": [start[0], start[1]], "to": [path[-1][0], path[-1][1]]}
        game.pending_draw_user_id = None
        opponent = "b" if color == "w" else "w"
        reason = _player_lost_after_move(game.board, opponent)
        if reason:
            winner = user_id
            result = "white" if color == "w" else "black"
            game.turn = opponent
            game.turn_started_at = None
            _finish(game, result=result, reason=reason, winner_id=winner, event="win", now=now)
        else:
            game.turn = opponent
            game.turn_started_at = now
            _bump(game, "move")
        game.save()
        return game


def resign(public_id: str, user_id: int, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        _settle_locked(game, now)
        if user_id not in (game.challenger_id, game.opponent_id):
            raise ShashkaError("Bu o'yinda siz qatnashmayapsiz.", "not_participant", 403)
        if game.status != "playing":
            game.save()
            return game
        color = _color_of(game, user_id)
        winner = game.black_user_id if color == "w" else game.white_user_id
        result = "black" if color == "w" else "white"
        _finish(game, result=result, reason="resign", winner_id=winner, event="resign", now=now)
        game.save()
        return game


def offer_draw(public_id: str, user_id: int, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        _settle_locked(game, now)
        if user_id not in (game.challenger_id, game.opponent_id):
            raise ShashkaError("Bu o'yinda siz qatnashmayapsiz.", "not_participant", 403)
        if game.status != "playing":
            raise ShashkaError("O'yin davom etmayapti.", "closed", 409)
        if game.pending_draw_user_id == user_id:
            raise ShashkaError("Durrang taklifi allaqachon yuborilgan.")
        if game.pending_draw_user_id and game.pending_draw_user_id != user_id:
            raise ShashkaError("Sherigingizning taklifiga javob bering.")
        game.pending_draw_user_id = user_id
        _bump(game, "draw_offer")
        game.save()
        return game


def answer_draw(public_id: str, user_id: int, accept: bool, now=None) -> ShashkaGame:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        _settle_locked(game, now)
        if user_id not in (game.challenger_id, game.opponent_id):
            raise ShashkaError("Bu o'yinda siz qatnashmayapsiz.", "not_participant", 403)
        if game.status != "playing" or not game.pending_draw_user_id:
            raise ShashkaError("Durrang taklifi yo'q.", "closed", 409)
        if game.pending_draw_user_id == user_id:
            raise ShashkaError("O'z taklifingizga o'zingiz javob bera olmaysiz.")
        if accept:
            _finish(game, result="draw", reason="agreement", winner_id=None, event="draw", now=now)
        else:
            game.pending_draw_user_id = None
            _bump(game, "draw_no")
        game.save()
        return game


def acknowledge(public_id: str, bot_id: int, revision: int, failed: bool = False, now=None) -> None:
    now = now or timezone.now()
    with transaction.atomic():
        game = _lock(public_id)
        if game.bot_id != bot_id:
            raise ShashkaError("Bu o'yin boshqa botga tegishli.", "forbidden", 403)
        if failed:
            game.delivery_failed = True
            game.save(update_fields=["delivery_failed"])
            return
        if game.announced_revision < revision <= game.revision:
            game.announced_revision = revision
        game.announced_at = now
        game.save(update_fields=["announced_revision", "announced_at"])


def games_to_sync(bot_id: int, now=None) -> list[ShashkaGame]:
    now = now or timezone.now()
    due = []
    with transaction.atomic():
        queryset = (
            ShashkaGame.objects.select_for_update()
            .filter(bot_id=bot_id, delivery_failed=False, message_id__isnull=False)
            .filter(Q(status__in=ACTIVE) | Q(announced_revision__lt=F("revision")))
            .order_by("id")[:80]
        )
        for game in queryset:
            if _settle_locked(game, now):
                game.save()
            if _needs_push(game, now):
                due.append(game)
            if len(due) >= 20:
                break
    return due


def _needs_push(game: ShashkaGame, now) -> bool:
    if game.delivery_failed or not game.message_id:
        return False
    if game.announced_revision != game.revision:
        return True
    if game.status == "playing" and (
        game.announced_at is None or (now - game.announced_at).total_seconds() >= CLOCK_PUSH_SECONDS
    ):
        return True
    return False


def push_kind(game: ShashkaGame) -> str:
    if game.announced_revision != game.revision and game.last_event in URGENT_EVENTS:
        return "urgent"
    if game.announced_revision != game.revision:
        return "state"
    return "clock"


def keyboard_kind(game: ShashkaGame) -> str:
    if game.status == "pending":
        return "invite"
    if game.status == "accepted" and game.white_user_id is None:
        return "start"
    return "info"


def _piece_line(label: str, mention: str, men: int, kings: int, clock: str) -> str:
    return f"{label} {mention}\noddiy <b>{men}</b> · damka <b>{kings}</b> · ⏱ <b>{clock}</b>"


def group_payload(game: ShashkaGame, now=None) -> dict:
    now = now or timezone.now()
    white_ms = _live_ms(game, "w", now)
    black_ms = _live_ms(game, "b", now)
    text, share = _render(game, white_ms, black_ms)
    return {
        "public_id": game.public_id,
        "chat_id": game.chat_id,
        "bot_id": game.bot_id,
        "message_id": game.message_id,
        "revision": game.revision,
        "status": game.status,
        "keyboard": keyboard_kind(game),
        "push": push_kind(game),
        "text": text,
        "share_text": share,
    }


def _render(game: ShashkaGame, white_ms: int, black_ms: int) -> tuple[str, str]:
    challenger = _mention(game, game.challenger_id)
    opponent = _mention(game, game.opponent_id)
    if game.status == "pending":
        text = (
            "♟ <b>Shashka</b>\n\n"
            f"{challenger} {opponent}ni shashkaga chaqiryapti.\n\n"
            "Har bir o'yinchida o'ylash uchun jami 10 daqiqa bor. "
            "Vaqt tugasa, o'sha o'yinchi yutqazadi."
        )
        share = (
            "♟ Shashka taklifi\n"
            f"{game.challenger_name} {game.opponent_name}ni o'yinga chaqiryapti.\n"
            "Har birida 10 daqiqa bor."
        )
        return text, share
    if game.status == "rejected":
        text = f"❌ <b>Shashka taklifi rad etildi</b>\n\n{opponent} taklifni rad etdi."
        return text, f"Shashka taklifi rad etildi. {game.opponent_name} o'ynamadi."
    if game.status == "cancelled":
        text = f"🚫 <b>Shashka taklifi bekor qilindi</b>\n\n{challenger} taklifni yopdi."
        return text, f"Shashka taklifini {game.challenger_name} bekor qildi."
    if game.status == "expired":
        if game.result_reason == "lobby_timeout":
            text = "⌛ <b>Shashka boshlanmadi</b>\n\nIkkalangiz vaqtida kirmadingiz."
            share = "Shashka boshlanmadi. O'yinchilar vaqtida kirmadi."
        else:
            text = "⌛ <b>Shashka taklifining muddati tugadi</b>"
            share = "Shashka taklifining muddati tugadi."
        return text, share
    if game.status == "accepted":
        joined = int(game.challenger_joined_at is not None) + int(game.opponent_joined_at is not None)
        text = (
            "♟ <b>Shashka</b>\n\n"
            f"{challenger} va {opponent}\n\n"
            f"Kirganlar: <b>{joined}/2</b>\n"
            "Boshlash orqali mini ilovaga kiring. Ikkalangiz kirgach ranglar "
            "tasodifiy tanlanadi va Boshlash tugmasi yopiladi."
        )
        share = (
            f"♟ Shashka\n{game.challenger_name} va {game.opponent_name}\n"
            f"Kirganlar: {joined}/2"
        )
        return text, share

    white_men, white_kings = counts(game.board, "w")
    black_men, black_kings = counts(game.board, "b")
    white_name = _name(game, game.white_user_id)
    black_name = _name(game, game.black_user_id)
    white_mention = _mention(game, game.white_user_id)
    black_mention = _mention(game, game.black_user_id)
    lines = [
        _piece_line("⚪", white_mention, white_men, white_kings, _clock_label(white_ms)),
        _piece_line("⚫", black_mention, black_men, black_kings, _clock_label(black_ms)),
    ]
    score = "\n\n".join(lines)
    if game.status == "finished" and game.result == "draw":
        text = (
            "🤝 <b>Shashka — durrang</b>\n\n"
            f"{white_mention} va {black_mention} durrangga kelishdi.\n\n"
            f"{score}"
        )
        share = (
            "🤝 Shashka — durrang\n"
            f"{white_name} va {black_name} durrangga kelishdi.\n"
            f"Oq: oddiy {white_men}, damka {white_kings}. "
            f"Qora: oddiy {black_men}, damka {black_kings}."
        )
        return text, share
    if game.status == "finished":
        winner_id = game.winner_user_id
        loser_id = game.black_user_id if winner_id == game.white_user_id else game.white_user_id
        phrase = REASON_PHRASE.get(game.result_reason, "yutqazdi")
        text = (
            "🏆 <b>Shashka yakunlandi</b>\n\n"
            f"G'olib: {_mention(game, winner_id)}\n"
            f"{_mention(game, loser_id)} {phrase}.\n\n"
            f"Tabriklaymiz, {_mention(game, winner_id)}!\n\n"
            f"{score}"
        )
        share = (
            "🏆 Shashka yakunlandi\n"
            f"G'olib: {_name(game, winner_id)}\n"
            f"{_name(game, loser_id)} {phrase}.\n"
            f"Oq {white_name}: oddiy {white_men}, damka {white_kings}, {_clock_label(white_ms)}\n"
            f"Qora {black_name}: oddiy {black_men}, damka {black_kings}, {_clock_label(black_ms)}"
        )
        return text, share

    mover_id = game.white_user_id if game.turn == "w" else game.black_user_id
    color_name = "oq" if game.turn == "w" else "qora"
    draw_line = "\n\n🤝 Durrang taklifi bor." if game.pending_draw_user_id else ""
    text = (
        "♟ <b>Shashka</b>\n\n"
        f"Navbat: {_mention(game, mover_id)} ({color_name})\n\n"
        f"{score}{draw_line}"
    )
    share = (
        "♟ Shashka\n"
        f"Navbat: {_name(game, mover_id)} ({color_name})\n"
        f"Oq {white_name}: oddiy {white_men}, damka {white_kings}, vaqt {_clock_label(white_ms)}\n"
        f"Qora {black_name}: oddiy {black_men}, damka {black_kings}, vaqt {_clock_label(black_ms)}"
    )
    if game.pending_draw_user_id:
        share += "\nDurrang taklifi bor."
    return text, share


def player_state(game: ShashkaGame, user_id: int, now=None) -> dict:
    now = now or timezone.now()
    you = _color_of(game, user_id)
    phase = _phase(game)
    white_ms = _live_ms(game, "w", now) if game.white_user_id else CLOCK_MS
    black_ms = _live_ms(game, "b", now) if game.black_user_id else CLOCK_MS
    your_turn = bool(game.status == "playing" and you and you == game.turn)
    legal = [move.as_dict() for move in legal_moves(game.board, you)] if your_turn and game.board else []
    if game.pending_draw_user_id == user_id:
        draw_offer = "outgoing"
    elif game.pending_draw_user_id:
        draw_offer = "incoming"
    else:
        draw_offer = None
    view = "playing"
    if game.result == "draw":
        view = "draw"
    elif game.winner_user_id:
        view = "win" if game.winner_user_id == user_id else "loss"
    elif game.status in {"rejected", "cancelled", "expired"}:
        view = "ended"
    return {
        "ok": True,
        "public_id": game.public_id,
        "phase": phase,
        "view": view,
        "you": you,
        "your_turn": your_turn,
        "turn": game.turn if game.status == "playing" else None,
        "board": game.board if game.status in {"playing", "finished"} else [],
        "legal": legal,
        "white_ms": white_ms,
        "black_ms": black_ms,
        "white_name": _name(game, game.white_user_id) if game.white_user_id else None,
        "black_name": _name(game, game.black_user_id) if game.black_user_id else None,
        "you_name": _name(game, user_id),
        "opponent_name": game.opponent_name if user_id == game.challenger_id else game.challenger_name,
        "draw_offer": draw_offer,
        "reason": game.result_reason,
        "winner_name": _name(game, game.winner_user_id) if game.winner_user_id else None,
        "last_move": game.last_move,
        "server_now": int(now.timestamp() * 1000),
        "joined": {
            "you": bool(
                (user_id == game.challenger_id and game.challenger_joined_at)
                or (user_id == game.opponent_id and game.opponent_joined_at)
            ),
            "opponent": bool(
                (user_id == game.challenger_id and game.opponent_joined_at)
                or (user_id == game.opponent_id and game.challenger_joined_at)
            ),
        },
    }


def _phase(game: ShashkaGame) -> str:
    if game.status == "playing":
        return "playing"
    if game.status == "accepted":
        return "waiting"
    if game.status == "pending":
        return "pending"
    if game.status == "finished":
        return "finished"
    return "closed"
