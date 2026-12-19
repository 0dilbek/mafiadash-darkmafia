"""Rus shashkasi (8×8).

Doska oq o'yinchi nuqtai nazaridan saqlanadi: 0-qator tepada (qora tomoni),
7-qator pastda (oq tomoni). Qora kataklar (qator + ustun) toq bo'lgan joylar.
Pastki chap katak qora. Oddiy dona oldinga yuradi, urishda orqaga ham sakraydi.
Damka diagonal bo'ylab istalgan masofaga yuradi va uradi. Urish majburiy.
Urilgan dona yurish tugaguncha doskada qoladi.
"""

from __future__ import annotations

from dataclasses import dataclass

CLOCK_MS = 10 * 60 * 1000
DIRS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


@dataclass(frozen=True)
class Move:
    start: tuple[int, int]
    steps: tuple[tuple[int, int], ...]
    captures: tuple[tuple[int, int], ...]
    piece: str

    def as_dict(self) -> dict:
        return {
            "from": [self.start[0], self.start[1]],
            "path": [[r, c] for r, c in self.steps],
            "captures": [[r, c] for r, c in self.captures],
        }


def initial_board() -> list[str]:
    rows = [["."] * 8 for _ in range(8)]
    for row in range(8):
        for col in range(8):
            if (row + col) % 2 == 0:
                continue
            if row <= 2:
                rows[row][col] = "b"
            elif row >= 5:
                rows[row][col] = "w"
    return ["".join(row) for row in rows]


def is_dark(row: int, col: int) -> bool:
    return 0 <= row < 8 and 0 <= col < 8 and (row + col) % 2 == 1


def parse_board(board: list[str]) -> list[list[str]]:
    if len(board) != 8 or any(len(row) != 8 for row in board):
        raise ValueError("Doska 8×8 bo'lishi kerak")
    return [list(row) for row in board]


def dump_board(grid: list[list[str]]) -> list[str]:
    return ["".join(row) for row in grid]


def side_of(piece: str) -> str:
    return piece.lower()


def counts(board: list[str], color: str) -> tuple[int, int]:
    men = kings = 0
    for row in board:
        men += row.count(color)
        kings += row.count(color.upper())
    return men, kings


def _on(row: int, col: int) -> bool:
    return 0 <= row < 8 and 0 <= col < 8


def _promote(piece: str, row: int) -> str:
    if piece == "w" and row == 0:
        return "W"
    if piece == "b" and row == 7:
        return "B"
    return piece


def _enemy(piece: str, color: str) -> bool:
    return piece != "." and piece.lower() != color


def _man_jumps(grid, row, col, color, captured: frozenset):
    jumps = []
    for dr, dc in DIRS:
        victim_r, victim_c = row + dr, col + dc
        land_r, land_c = row + 2 * dr, col + 2 * dc
        if not _on(victim_r, victim_c) or not _on(land_r, land_c):
            continue
        if (victim_r, victim_c) in captured or not _enemy(grid[victim_r][victim_c], color):
            continue
        if grid[land_r][land_c] != ".":
            continue
        jumps.append((land_r, land_c, victim_r, victim_c))
    return jumps


def _king_jumps(grid, row, col, color, captured: frozenset):
    jumps = []
    for dr, dc in DIRS:
        cursor_r, cursor_c = row + dr, col + dc
        while _on(cursor_r, cursor_c) and grid[cursor_r][cursor_c] == ".":
            cursor_r += dr
            cursor_c += dc
        if not _on(cursor_r, cursor_c):
            continue
        if (cursor_r, cursor_c) in captured or not _enemy(grid[cursor_r][cursor_c], color):
            continue
        land_r, land_c = cursor_r + dr, cursor_c + dc
        while _on(land_r, land_c) and grid[land_r][land_c] == ".":
            jumps.append((land_r, land_c, cursor_r, cursor_c))
            land_r += dr
            land_c += dc
    return jumps


def _capture_moves(grid, row: int, col: int) -> list[Move]:
    piece = grid[row][col]
    color = side_of(piece)
    start = (row, col)
    found: list[Move] = []

    def walk(cur_r, cur_c, cur_piece, captured, steps, victims):
        raw = _king_jumps(grid, cur_r, cur_c, color, captured) if cur_piece.isupper() else _man_jumps(grid, cur_r, cur_c, color, captured)
        options = [jump for jump in raw if (jump[0], jump[1]) not in steps and (jump[0], jump[1]) != start]
        if not options:
            if steps:
                found.append(Move(start, tuple(steps), tuple(victims), cur_piece))
            return
        for land_r, land_c, victim_r, victim_c in options:
            landed = _promote(cur_piece, land_r)
            walk(
                land_r,
                land_c,
                landed,
                captured | {(victim_r, victim_c)},
                steps + [(land_r, land_c)],
                victims + [(victim_r, victim_c)],
            )

    walk(row, col, piece, frozenset(), [], [])
    return found


def _quiet_moves(grid, row: int, col: int) -> list[Move]:
    piece = grid[row][col]
    color = side_of(piece)
    moves = []
    if piece.isupper():
        for dr, dc in DIRS:
            cursor_r, cursor_c = row + dr, col + dc
            while _on(cursor_r, cursor_c) and grid[cursor_r][cursor_c] == ".":
                moves.append(Move((row, col), ((cursor_r, cursor_c),), (), piece))
                cursor_r += dr
                cursor_c += dc
        return moves
    direction = -1 if color == "w" else 1
    for dc in (-1, 1):
        land_r, land_c = row + direction, col + dc
        if _on(land_r, land_c) and grid[land_r][land_c] == ".":
            moves.append(Move((row, col), ((land_r, land_c),), (), _promote(piece, land_r)))
    return moves


def legal_moves(board: list[str], color: str) -> list[Move]:
    grid = parse_board(board)
    captures: list[Move] = []
    for row in range(8):
        for col in range(8):
            piece = grid[row][col]
            if piece == "." or side_of(piece) != color:
                continue
            captures.extend(_capture_moves(grid, row, col))
    if captures:
        return captures
    quiet: list[Move] = []
    for row in range(8):
        for col in range(8):
            piece = grid[row][col]
            if piece == "." or side_of(piece) != color:
                continue
            quiet.extend(_quiet_moves(grid, row, col))
    return quiet


def find_move(board: list[str], color: str, start: tuple[int, int], path: tuple[tuple[int, int], ...]) -> Move | None:
    for move in legal_moves(board, color):
        if move.start == start and move.steps == path:
            return move
    return None


def apply_move(board: list[str], move: Move) -> list[str]:
    grid = parse_board(board)
    start_r, start_c = move.start
    grid[start_r][start_c] = "."
    for victim_r, victim_c in move.captures:
        grid[victim_r][victim_c] = "."
    end_r, end_c = move.steps[-1]
    grid[end_r][end_c] = move.piece
    return dump_board(grid)


def has_pieces(board: list[str], color: str) -> bool:
    return any(char.lower() == color for row in board for char in row)
