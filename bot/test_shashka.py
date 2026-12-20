import hashlib
import hmac
import json
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .shashka_rules import (
    CLOCK_MS,
    apply_move,
    counts,
    has_pieces,
    initial_board,
    is_dark,
    legal_moves,
)
from .shashka_service import (
    accept_game,
    answer_draw,
    attach_message,
    create_game,
    games_to_sync,
    group_payload,
    offer_draw,
    open_for_player,
    player_state,
    play_move,
    resign,
)

TOKEN = "test-token"
SECRET = "bot-secret"


def sign_init(user_id: int, token: str = TOKEN) -> str:
    user = json.dumps({"id": user_id, "first_name": "A"}, separators=(",", ":"))
    pairs = {"auth_date": str(int(time.time())), "query_id": "q", "user": user}
    check = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)


def blank_board() -> list[list[str]]:
    return [["."] * 8 for _ in range(8)]


def place(grid, row, col, piece) -> None:
    if not is_dark(row, col):
        raise AssertionError(f"{row},{col} qora katak emas")
    grid[row][col] = piece


def dump(grid) -> list[str]:
    return ["".join(row) for row in grid]


@override_settings(BOT_API_SECRET=SECRET, TELEGRAM_BOT_TOKEN=TOKEN)
class ShashkaRulesTests(TestCase):
    def test_opening_sits_only_on_dark_squares_with_twelve_each(self):
        board = initial_board()
        self.assertTrue(is_dark(7, 0))
        self.assertFalse(is_dark(7, 1))
        for row, line in enumerate(board):
            for col, piece in enumerate(line):
                if piece != ".":
                    self.assertTrue(is_dark(row, col))
                elif not is_dark(row, col):
                    self.assertEqual(piece, ".")
        self.assertEqual(counts(board, "w"), (12, 0))
        self.assertEqual(counts(board, "b"), (12, 0))

    def test_man_moves_forward_and_capture_is_mandatory(self):
        grid = blank_board()
        place(grid, 4, 1, "w")
        quiet = {(move.start, move.steps) for move in legal_moves(dump(grid), "w")}
        self.assertEqual(quiet, {((4, 1), ((3, 0),)), ((4, 1), ((3, 2),))})

        place(grid, 3, 2, "b")
        captures = legal_moves(dump(grid), "w")
        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0].steps, ((2, 3),))
        self.assertEqual(captures[0].captures, ((3, 2),))
        after = apply_move(dump(grid), captures[0])
        self.assertFalse(has_pieces(after, "b"))
        self.assertIn("w", after[2])

    def test_man_can_capture_backwards_and_must_finish_the_sequence(self):
        back = blank_board()
        place(back, 3, 2, "w")
        place(back, 4, 1, "b")
        backward = legal_moves(dump(back), "w")
        self.assertEqual([move.steps for move in backward], [((5, 0),)])

        grid = blank_board()
        place(grid, 5, 0, "w")
        place(grid, 4, 1, "b")
        place(grid, 2, 3, "b")
        moves = legal_moves(dump(grid), "w")
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].steps, ((3, 2), (1, 4)))
        self.assertEqual(moves[0].captures, ((4, 1), (2, 3)))
        self.assertNotIn(((3, 2),), {move.steps for move in moves})
        after = apply_move(dump(grid), moves[0])
        self.assertEqual(counts(after, "b"), (0, 0))
        self.assertEqual(after[1][4], "w")

    def test_player_chooses_each_capture_direction_and_must_continue(self):
        fork = blank_board()
        place(fork, 4, 3, "w")
        place(fork, 3, 2, "b")
        place(fork, 3, 4, "b")
        choices = {move.steps for move in legal_moves(dump(fork), "w")}
        self.assertEqual(choices, {((2, 1),), ((2, 5),)})

        chain = blank_board()
        place(chain, 5, 0, "w")
        place(chain, 4, 1, "b")
        place(chain, 2, 1, "b")
        place(chain, 2, 3, "b")
        paths = {move.steps for move in legal_moves(dump(chain), "w")}
        self.assertEqual(paths, {((3, 2), (1, 0)), ((3, 2), (1, 4))})
        self.assertTrue(all(len(move.captures) == 2 for move in legal_moves(dump(chain), "w")))

    def test_man_promotes_and_continues_the_capture_as_a_king(self):
        grid = blank_board()
        place(grid, 2, 1, "w")
        place(grid, 1, 2, "b")
        place(grid, 2, 5, "b")
        moves = legal_moves(dump(grid), "w")
        endings = {move.steps[-1] for move in moves}
        self.assertEqual(endings, {(3, 6), (4, 7)})
        self.assertTrue(all(move.piece == "W" and (0, 3) in move.steps for move in moves))
        self.assertTrue(all(len(move.captures) == 2 for move in moves))
        after = apply_move(dump(grid), moves[0])
        self.assertNotIn("w", "".join(after))
        self.assertIn("W", "".join(after))

    def test_king_flies_and_may_land_on_any_square_beyond_the_victim(self):
        grid = blank_board()
        place(grid, 7, 0, "W")
        place(grid, 5, 2, "b")
        landings = {move.steps[-1] for move in legal_moves(dump(grid), "w")}
        self.assertEqual(landings, {(4, 3), (3, 4), (2, 5), (1, 6), (0, 7)})
        quiet = blank_board()
        place(quiet, 7, 0, "W")
        self.assertIn(((7, 0), ((4, 3),)), {(move.start, move.steps) for move in legal_moves(dump(quiet), "w")})

    def test_no_moves_or_no_pieces_is_a_loss(self):
        grid = blank_board()
        place(grid, 7, 0, "b")
        place(grid, 5, 0, "w")
        self.assertEqual(legal_moves(dump(grid), "b"), [])


@override_settings(BOT_API_SECRET=SECRET, TELEGRAM_BOT_TOKEN=TOKEN)
class ShashkaGameTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.game = create_game(
            chat_id=-100,
            bot_id=7,
            challenger_id=1,
            challenger_name="Ali",
            opponent_id=2,
            opponent_name="Vali",
        )

    def headers(self, user_id: int) -> dict:
        return {"HTTP_X_TELEGRAM_INIT_DATA": sign_init(user_id)}

    def test_invite_accept_and_random_colors_only_after_both_join(self):
        self.assertEqual(group_payload(self.game)["keyboard"], "invite")
        now = timezone.now()
        accept_game(self.game.public_id, 2, now)
        one = open_for_player(self.game.public_id, 1, now)
        payload = group_payload(one)
        self.assertEqual(payload["keyboard"], "start")
        self.assertIn("1/2", payload["text"])
        self.assertEqual(payload["share_text"], "")
        self.assertEqual(group_payload(self.game)["share_text"], "")
        self.assertIsNone(one.white_user_id)

        with patch("bot.shashka_service.secrets.randbelow", return_value=0):
            both = open_for_player(self.game.public_id, 2, now)
        started = group_payload(both)
        self.assertEqual(started["keyboard"], "info")
        self.assertNotIn("Boshlash", started["text"])
        self.assertIn("oddiy", started["text"])
        self.assertIn("damka", started["text"])
        self.assertIn("Navbat", started["text"])
        self.assertNotIn("<script", started["share_text"])
        self.assertNotIn("<", started["share_text"])
        self.assertEqual(both.white_user_id, 1)
        self.assertEqual(both.black_user_id, 2)
        self.assertEqual(both.turn, "w")
        self.assertEqual(both.white_ms, CLOCK_MS)

    def test_partner_join_wait_is_five_minutes_then_the_game_is_cancelled(self):
        now = timezone.now()
        accept_game(self.game.public_id, 2, now)
        open_for_player(self.game.public_id, 1, now)
        almost = now + timedelta(minutes=4, seconds=59)
        still = open_for_player(self.game.public_id, 1, almost)
        self.assertEqual(still.status, "accepted")
        waiting = player_state(still, 1, almost)
        self.assertEqual(waiting["phase"], "waiting")
        self.assertGreater(waiting["wait_ms"], 0)
        self.assertLessEqual(waiting["wait_ms"], 1000)

        gone = open_for_player(self.game.public_id, 1, now + timedelta(minutes=5))
        self.assertEqual(gone.status, "expired")
        self.assertEqual(gone.result_reason, "lobby_timeout")
        text = group_payload(gone)["text"]
        self.assertIn("bekor qilindi", text)
        self.assertIn("5 daqiqa", text)
        self.assertEqual(group_payload(gone)["share_text"], "")

    def test_clock_shrinks_only_for_the_side_to_move_and_timeout_loses(self):
        now = timezone.now()
        accept_game(self.game.public_id, 2, now)
        open_for_player(self.game.public_id, 1, now)
        with patch("bot.shashka_service.secrets.randbelow", return_value=0):
            open_for_player(self.game.public_id, 2, now)
        moved = play_move(self.game.public_id, 1, (5, 0), ((4, 1),), now + timedelta(seconds=30))
        self.assertEqual(moved.white_ms, CLOCK_MS - 30_000)
        self.assertEqual(moved.black_ms, CLOCK_MS)
        self.assertEqual(moved.turn, "b")

        finished = open_for_player(self.game.public_id, 1, moved.turn_started_at + timedelta(seconds=601))
        self.assertEqual(finished.status, "finished")
        self.assertEqual(finished.result_reason, "timeout")
        self.assertEqual(finished.winner_user_id, 1)
        text = group_payload(finished)["text"]
        self.assertIn("G'olib", text)
        self.assertIn("Ali", text)

    def test_resign_draw_and_outsider(self):
        now = timezone.now()
        accept_game(self.game.public_id, 2, now)
        open_for_player(self.game.public_id, 1, now)
        with patch("bot.shashka_service.secrets.randbelow", return_value=0):
            open_for_player(self.game.public_id, 2, now)
        offered = offer_draw(self.game.public_id, 1, now)
        self.assertEqual(offered.pending_draw_user_id, 1)
        declined = answer_draw(self.game.public_id, 2, False, now)
        self.assertIsNone(declined.pending_draw_user_id)
        offer_draw(self.game.public_id, 2, now)
        drawn = answer_draw(self.game.public_id, 1, True, now)
        self.assertEqual(drawn.result, "draw")

        other = create_game(chat_id=-100, bot_id=7, challenger_id=3, challenger_name="A", opponent_id=4, opponent_name="B")
        accept_game(other.public_id, 4, now)
        open_for_player(other.public_id, 3, now)
        with patch("bot.shashka_service.secrets.randbelow", return_value=1):
            open_for_player(other.public_id, 4, now)
        lost = resign(other.public_id, 4, now)
        self.assertEqual(lost.winner_user_id, 3)
        self.assertEqual(lost.result_reason, "resign")

        response = self.client.get(f"/api/shashka/games/{other.public_id}/", **self.headers(99))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["message"], "Bu o'yinda siz qatnashmayapsiz.")

    def test_player_api_move_and_group_sync_until_ack(self):
        now = timezone.now()
        accept_game(self.game.public_id, 2, now)
        attach_message(self.game.public_id, 7, 55)
        open_for_player(self.game.public_id, 1, now)
        with patch("bot.shashka_service.secrets.randbelow", return_value=0):
            open_for_player(self.game.public_id, 2, now)
        response = self.client.post(
            f"/api/shashka/games/{self.game.public_id}/move/",
            data=json.dumps({"from": [5, 0], "path": [[4, 1]]}),
            content_type="application/json",
            **self.headers(1),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["your_turn"])
        state = self.client.get(f"/api/shashka/games/{self.game.public_id}/", **self.headers(2))
        self.assertTrue(state.json()["your_turn"])
        self.assertEqual(state.json()["you"], "b")
        due = games_to_sync(7, now + timedelta(seconds=5))
        self.assertTrue(any(game.public_id == self.game.public_id for game in due))
        kind = group_payload(due[0])
        self.assertIn("damka", kind["text"])
        self.assertIn("⏱", kind["text"])
        self.assertEqual(kind["keyboard"], "info")

    def test_page_and_board_geometry_marker(self):
        page = self.client.get("/shashka/")
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('id="flag"', html)
        self.assertIn('id="draw"', html)
        script = Path(__file__).resolve().parent.joinpath("static", "shashka", "app.js").read_text()
        self.assertIn("(r + c) % 2 === 1", script)
        self.assertIn("Sizning navbatingiz", script)
        self.assertIn("Sherigingizni kutyapmiz", script)
        self.assertIn("setNoticeMark", script)
        css = Path(__file__).resolve().parent.joinpath("static", "shashka", "app.css").read_text()
        self.assertIn(".sheet[hidden]", css)
        self.assertIn("sand-top", css)
        self.assertIn("@keyframes blink", css)
        self.assertIn("G'alaba", script)
        self.assertIn("Mag'lubiyat", script)

    def test_tampered_init_data_is_rejected(self):
        bad = sign_init(1) + "x"
        response = self.client.get(
            f"/api/shashka/games/{self.game.public_id}/",
            HTTP_X_TELEGRAM_INIT_DATA=bad,
        )
        self.assertEqual(response.status_code, 401)

    def test_bot_create_requires_secret_and_blocks_a_second_game(self):
        denied = self.client.post("/api/shashka/games/", data="{}", content_type="application/json")
        self.assertEqual(denied.status_code, 401)
        created = self.client.post(
            "/api/shashka/games/",
            data=json.dumps({
                "chat_id": -5,
                "bot_id": 7,
                "challenger_id": 8,
                "challenger_name": "A<b>",
                "opponent_id": 9,
                "opponent_name": "B",
            }),
            content_type="application/json",
            HTTP_X_BOT_SECRET=SECRET,
        )
        self.assertEqual(created.status_code, 200)
        self.assertIn("A&lt;b&gt;", created.json()["text"])
        self.assertNotIn("A<b>", created.json()["text"])
        again = self.client.post(
            "/api/shashka/games/",
            data=json.dumps({
                "chat_id": -5, "bot_id": 7,
                "challenger_id": 8, "challenger_name": "A",
                "opponent_id": 10, "opponent_name": "C",
            }),
            content_type="application/json",
            HTTP_X_BOT_SECRET=SECRET,
        )
        self.assertEqual(again.status_code, 409)
