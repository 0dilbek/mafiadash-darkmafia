import json

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .shashka_auth import bot_authorized, read_telegram_user
from .shashka_service import (
    ShashkaError,
    accept_game,
    acknowledge,
    answer_draw,
    attach_message,
    cancel_game,
    create_game,
    games_to_sync,
    group_payload,
    offer_draw,
    open_for_player,
    play_move,
    player_state,
    reject_game,
    resign,
)


def _error(exc: ShashkaError):
    return JsonResponse({"ok": False, "error": exc.code, "message": exc.message}, status=exc.status)


def _body(request) -> dict:
    if not request.body:
        return {}
    try:
        payload = json.loads(request.body.decode() or "{}")
    except json.JSONDecodeError as exc:
        raise ShashkaError("So'rov JSON emas.") from exc
    if not isinstance(payload, dict):
        raise ShashkaError("So'rov JSON obyekt bo'lishi kerak.")
    return payload


def _require_bot(request):
    if not bot_authorized(request):
        raise ShashkaError("Ruxsat yo'q.", "unauthorized", 401)


def _coords(value, label: str) -> tuple[int, int]:
    if not isinstance(value, list) or len(value) != 2:
        raise ShashkaError(f"{label} noto'g'ri.")
    row, col = value
    if not isinstance(row, int) or not isinstance(col, int) or not (0 <= row < 8 and 0 <= col < 8):
        raise ShashkaError(f"{label} noto'g'ri.")
    return row, col


@xframe_options_exempt
@require_GET
def shashka_page(request):
    return render(request, "shashka/index.html")


@csrf_exempt
@require_POST
def shashka_create(request):
    try:
        _require_bot(request)
        payload = _body(request)
        game = create_game(
            chat_id=int(payload["chat_id"]),
            bot_id=int(payload["bot_id"]),
            challenger_id=int(payload["challenger_id"]),
            challenger_name=str(payload.get("challenger_name") or ""),
            opponent_id=int(payload["opponent_id"]),
            opponent_name=str(payload.get("opponent_name") or ""),
        )
    except KeyError:
        return _error(ShashkaError("Ma'lumot to'liq emas."))
    except (TypeError, ValueError):
        return _error(ShashkaError("Ma'lumot noto'g'ri."))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(group_payload(game))


@csrf_exempt
@require_POST
def shashka_message(request, public_id: str):
    try:
        _require_bot(request)
        payload = _body(request)
        game = attach_message(public_id, int(payload["bot_id"]), int(payload["message_id"]))
    except (KeyError, TypeError, ValueError):
        return _error(ShashkaError("Ma'lumot noto'g'ri."))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(group_payload(game))


def _bot_action(request, public_id: str, action):
    try:
        _require_bot(request)
        payload = _body(request)
        game = action(public_id, int(payload["user_id"]))
    except (KeyError, TypeError, ValueError):
        return _error(ShashkaError("Ma'lumot noto'g'ri."))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(group_payload(game))


@csrf_exempt
@require_POST
def shashka_accept(request, public_id: str):
    return _bot_action(request, public_id, accept_game)


@csrf_exempt
@require_POST
def shashka_reject(request, public_id: str):
    return _bot_action(request, public_id, reject_game)


@csrf_exempt
@require_POST
def shashka_cancel(request, public_id: str):
    return _bot_action(request, public_id, cancel_game)


@csrf_exempt
@require_GET
def shashka_sync(request):
    try:
        _require_bot(request)
        bot_id = int(request.GET.get("bot_id", "0"))
        if bot_id <= 0:
            raise ShashkaError("bot_id kerak.")
        now = timezone.now()
        games = games_to_sync(bot_id, now)
    except (TypeError, ValueError):
        return _error(ShashkaError("bot_id noto'g'ri."))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse({"ok": True, "games": [group_payload(game, now) for game in games]})


@csrf_exempt
@require_POST
def shashka_ack(request, public_id: str):
    try:
        _require_bot(request)
        payload = _body(request)
        acknowledge(
            public_id,
            int(payload["bot_id"]),
            int(payload["revision"]),
            failed=bool(payload.get("failed")),
        )
    except (KeyError, TypeError, ValueError):
        return _error(ShashkaError("Ma'lumot noto'g'ri."))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse({"ok": True})


def _player_game(request, public_id: str):
    user = read_telegram_user(request)
    game = open_for_player(public_id, int(user["id"]))
    return game, int(user["id"])


@csrf_exempt
@require_GET
def shashka_state(request, public_id: str):
    try:
        game, user_id = _player_game(request, public_id)
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(player_state(game, user_id))


@csrf_exempt
@require_POST
def shashka_move(request, public_id: str):
    try:
        user = read_telegram_user(request)
        payload = _body(request)
        start = _coords(payload.get("from"), "Yurish")
        raw_path = payload.get("path")
        if not isinstance(raw_path, list) or not raw_path or len(raw_path) > 12:
            raise ShashkaError("Yurish yo'li noto'g'ri.")
        path = tuple(_coords(step, "Yurish") for step in raw_path)
        game = play_move(public_id, int(user["id"]), start, path)
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(player_state(game, int(user["id"])))


@csrf_exempt
@require_POST
def shashka_resign(request, public_id: str):
    try:
        user = read_telegram_user(request)
        game = resign(public_id, int(user["id"]))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(player_state(game, int(user["id"])))


@csrf_exempt
@require_POST
def shashka_draw(request, public_id: str):
    try:
        user = read_telegram_user(request)
        game = offer_draw(public_id, int(user["id"]))
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(player_state(game, int(user["id"])))


@csrf_exempt
@require_POST
def shashka_draw_answer(request, public_id: str):
    try:
        user = read_telegram_user(request)
        payload = _body(request)
        if not isinstance(payload.get("accept"), bool):
            raise ShashkaError("Javob aniqlanmadi.")
        game = answer_draw(public_id, int(user["id"]), payload["accept"])
    except ShashkaError as exc:
        return _error(exc)
    return JsonResponse(player_state(game, int(user["id"])))
