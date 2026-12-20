/* Doska koordinatasi oq tomondan: pastki chap katak qora, chunki (qator + ustun) toq. */
const DARK = (r, c) => (r + c) % 2 === 1;

const tg = window.Telegram && window.Telegram.WebApp;
const initData = tg ? tg.initData || "" : "";
const gameId = tg && tg.initDataUnsafe ? tg.initDataUnsafe.start_param || "" : "";

const els = {
  pill: document.getElementById("pill"),
  pillText: document.getElementById("pill-text"),
  draw: document.getElementById("draw"),
  flag: document.getElementById("flag"),
  notice: document.getElementById("notice"),
  noticeMark: document.getElementById("notice-mark"),
  noticeTitle: document.getElementById("notice-title"),
  noticeText: document.getElementById("notice-text"),
  noticeWait: document.getElementById("notice-wait"),
  boardWrap: document.getElementById("board-wrap"),
  board: document.getElementById("board"),
  clocks: document.getElementById("clocks"),
  clock: document.getElementById("clock"),
  offer: document.getElementById("offer"),
  sheet: document.getElementById("sheet"),
  sheetText: document.getElementById("sheet-text"),
  toast: document.getElementById("toast"),
  endcard: document.getElementById("endcard"),
  endTitle: document.getElementById("end-title"),
  endText: document.getElementById("end-text"),
  fx: document.getElementById("fx"),
};

let state = null;
let receivedAt = 0;
let selected = null;
let prefix = [];
let busy = false;
let celebrated = false;
let toastTimer = 0;
let sheetAction = null;
let expiryPulled = false;
let ownLanding = "";
let audioCtx = null;

if (tg) {
  tg.ready();
  tg.expand();
  if (tg.setHeaderColor) tg.setHeaderColor("#f6f3ee");
  if (tg.setBackgroundColor) tg.setBackgroundColor("#f6f3ee");
  if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();
}

document.getElementById("close").addEventListener("click", () => {
  if (tg) tg.close();
});
els.flag.addEventListener("click", () => ask("Taslim bo'lasizmi? Sherigingiz g'olib bo'ladi.", "resign"));
els.draw.addEventListener("click", () => ask("Sherigingizga durrang taklif qilasizmi?", "draw"));
document.getElementById("sheet-no").addEventListener("click", closeSheet);
document.getElementById("sheet-yes").addEventListener("click", confirmSheet);
document.getElementById("offer-yes").addEventListener("click", () => post("draw/answer/", { accept: true }));
document.getElementById("offer-no").addEventListener("click", () => post("draw/answer/", { accept: false }));

function ask(text, action) {
  sheetAction = action;
  els.sheetText.textContent = text;
  els.sheet.hidden = false;
}

function closeSheet() {
  els.sheet.hidden = true;
  sheetAction = null;
}

function confirmSheet() {
  const action = sheetAction;
  closeSheet();
  if (action === "resign") post("resign/", {});
  if (action === "draw") post("draw/", {});
}

function showToast(text) {
  els.toast.hidden = false;
  els.toast.textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { els.toast.hidden = true; }, 2400);
}

function clockText(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const min = String(Math.floor(total / 60)).padStart(2, "0");
  const sec = String(total % 60).padStart(2, "0");
  return `${min}:${sec}`;
}

function live(ms, running) {
  if (!running) return ms;
  return Math.max(0, ms - (Date.now() - receivedAt));
}

function same(a, b) {
  return a && b && a[0] === b[0] && a[1] === b[1];
}

function flipOn() {
  return state && state.you === "b";
}

function toBoard(row, col) {
  return flipOn() ? [7 - row, 7 - col] : [row, col];
}

function toDisplay(row, col) {
  return flipOn() ? [7 - row, 7 - col] : [row, col];
}

function audio() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  if (!audioCtx) audioCtx = new Ctx();
  if (audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}

function gainEnv(ctx, when, attack, dur, peak) {
  const amp = ctx.createGain();
  amp.gain.setValueAtTime(0.0001, when);
  amp.gain.exponentialRampToValueAtTime(Math.max(peak, 0.0002), when + attack);
  amp.gain.exponentialRampToValueAtTime(0.0001, when + dur);
  return amp;
}

function wood(ctx, when, freq, dur, peak) {
  const osc = ctx.createOscillator();
  osc.type = "triangle";
  osc.frequency.setValueAtTime(freq, when);
  osc.frequency.exponentialRampToValueAtTime(Math.max(freq * 0.5, 40), when + dur);
  const amp = gainEnv(ctx, when, 0.008, dur, peak);
  osc.connect(amp);
  amp.connect(ctx.destination);
  osc.start(when);
  osc.stop(when + dur + 0.02);
}

function clickNoise(ctx, when, dur, peak) {
  const length = Math.max(1, Math.floor(ctx.sampleRate * dur));
  const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i += 1) data[i] = (Math.random() * 2 - 1) * (1 - i / length);
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.value = 880;
  const amp = gainEnv(ctx, when, 0.004, dur, peak);
  source.connect(filter);
  filter.connect(amp);
  amp.connect(ctx.destination);
  source.start(when);
}

function playMoveSound() {
  const ctx = audio();
  if (!ctx) return;
  const now = ctx.currentTime;
  clickNoise(ctx, now, 0.04, 0.16);
  wood(ctx, now, 220, 0.08, 0.1);
  haptic("move");
}

function playCaptureSound(index) {
  const ctx = audio();
  if (!ctx) return;
  const now = ctx.currentTime;
  const freq = 150 + (index || 0) * 40;
  clickNoise(ctx, now, 0.07, 0.3);
  wood(ctx, now, freq, 0.13, 0.24);
  wood(ctx, now + 0.06, freq * 0.72, 0.11, 0.12);
  haptic("capture");
}

function playPromoteSound() {
  const ctx = audio();
  if (!ctx) return;
  const now = ctx.currentTime;
  [523, 659, 784, 1046].forEach((freq, index) => {
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.value = freq;
    const amp = gainEnv(ctx, now + index * 0.07, 0.012, 0.24, 0.15);
    osc.connect(amp);
    amp.connect(ctx.destination);
    osc.start(now + index * 0.07);
    osc.stop(now + index * 0.07 + 0.28);
  });
  haptic("promote");
}

function playStep(effect, index) {
  if (effect.capture) playCaptureSound(index);
  else playMoveSound();
  if (effect.promoted) setTimeout(playPromoteSound, effect.capture ? 130 : 40);
}

function haptic(kind) {
  const feedback = tg && tg.HapticFeedback;
  if (!feedback) return;
  if (kind === "promote") feedback.notificationOccurred("success");
  else feedback.impactOccurred(kind === "capture" ? "medium" : "light");
}

document.addEventListener("pointerdown", () => { audio(); });

async function api(path, options) {
  const response = await fetch(`/api/shashka/games/${gameId}/${path}`, {
    method: options && options.method ? options.method : "GET",
    headers: {
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": initData,
    },
    body: options && options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.message || "Xatolik");
    error.code = data.error;
    throw error;
  }
  return data;
}

function sameMove(a, b) {
  if (!a || !b) return false;
  return same(a.from, b.from) && same(a.to, b.to);
}

function countPieces(board) {
  return board.reduce((sum, row) => sum + [...row].filter((cell) => cell !== ".").length, 0);
}

function playArrival(prev, next) {
  const from = next.last_move.from;
  const to = next.last_move.to;
  const before = prev.board[from[0]][from[1]];
  const after = next.board[to[0]][to[1]];
  const taken = Math.max(0, countPieces(prev.board) - countPieces(next.board));
  const promoted = Boolean(before && after && before === before.toLowerCase() && after !== after.toLowerCase());
  if (taken > 0) {
    for (let index = 0; index < taken; index += 1) setTimeout(() => playCaptureSound(index), index * 140);
  } else playMoveSound();
  if (promoted) setTimeout(playPromoteSound, taken * 140 + 90);
}

function applyState(next) {
  const prev = state;
  const turnChanged = !state || state.turn !== next.turn || state.phase !== next.phase;
  state = next;
  receivedAt = Date.now();
  if (turnChanged) expiryPulled = false;
  if (state.phase !== "playing") {
    selected = null;
    prefix = [];
  }
  if (prev && prev.board && next.board && next.last_move && !sameMove(prev.last_move, next.last_move)) {
    const key = `${next.last_move.to[0]},${next.last_move.to[1]}`;
    if (ownLanding && ownLanding === key) ownLanding = "";
    else playArrival(prev, next);
  }
  render();
}

async function refresh() {
  if (!gameId || busy) return;
  try {
    applyState(await api("", { method: "GET" }));
  } catch (error) {
    if (!state) showFatal(error.message || "Bu o'yinda siz qatnashmayapsiz");
  }
}

async function post(path, body) {
  if (busy) return;
  busy = true;
  try {
    applyState(await api(path, { method: "POST", body }));
  } catch (error) {
    ownLanding = "";
    showToast(error.message);
  } finally {
    busy = false;
  }
}

function setNoticeMark(kind) {
  els.noticeMark.hidden = !kind;
  els.noticeMark.classList.toggle("is-wait", kind === "wait");
  els.noticeMark.classList.toggle("is-alert", kind === "alert");
}

function waitLeft() {
  if (!state || state.wait_ms == null || state.phase !== "waiting") return null;
  return Math.max(0, state.wait_ms - (Date.now() - receivedAt));
}

function renderWaitLine() {
  const left = waitLeft();
  if (left === null) {
    els.noticeWait.hidden = true;
    return;
  }
  els.noticeWait.hidden = false;
  els.noticeWait.textContent = `${clockText(left)} ichida qo'shilmasa, shashka bekor qilinadi.`;
}

function showFatal(message) {
  closeSheet();
  els.notice.hidden = false;
  setNoticeMark("alert");
  els.noticeTitle.textContent = "Shashka";
  els.noticeText.textContent = message;
  els.noticeWait.hidden = true;
  els.boardWrap.hidden = true;
  els.clock.hidden = true;
  els.clocks.hidden = true;
  els.pillText.textContent = "Shashka";
}

function nextSquares() {
  if (!selected || !state || !state.legal) return [];
  const squares = [];
  state.legal.forEach((move) => {
    if (!same(move.from, selected)) return;
    const followed = prefix.every((step, index) => same(step, move.path[index]));
    if (!followed || move.path.length <= prefix.length) return;
    const step = move.path[prefix.length];
    if (!squares.some((item) => same(item, step))) squares.push(step);
  });
  return squares;
}

function matchingMoves() {
  if (!state || !selected) return [];
  return (state.legal || []).filter((move) => (
    same(move.from, selected)
    && move.path.length >= prefix.length
    && prefix.every((step, index) => same(step, move.path[index]))
  ));
}

function exactMove() {
  return matchingMoves().find((move) => move.path.length === prefix.length);
}

function walkedPiece(upto) {
  let piece = state.board[selected[0]][selected[1]];
  for (let index = 0; index < upto; index += 1) {
    const row = prefix[index][0];
    if (piece === "w" && row === 0) piece = "W";
    if (piece === "b" && row === 7) piece = "B";
  }
  return piece;
}

function effectOfLastStep() {
  const index = prefix.length - 1;
  const before = walkedPiece(index);
  const row = prefix[index][0];
  return {
    capture: matchingMoves().some((move) => move.captures && move.captures[index]),
    promoted: (before === "w" && row === 0) || (before === "b" && row === 7),
  };
}

function previewRows() {
  const grid = state.board.map((row) => row.split(""));
  if (!selected || !prefix.length) return grid;
  const moves = matchingMoves();
  let piece = grid[selected[0]][selected[1]];
  grid[selected[0]][selected[1]] = ".";
  prefix.forEach((step, index) => {
    const keys = moves.map((move) => (
      move.captures && move.captures[index] ? move.captures[index].join(",") : ""
    ));
    if (keys.length && keys.every((key) => key && key === keys[0])) {
      const [victimRow, victimCol] = keys[0].split(",").map(Number);
      grid[victimRow][victimCol] = ".";
    }
    if (piece === "w" && step[0] === 0) piece = "W";
    if (piece === "b" && step[0] === 7) piece = "B";
  });
  const end = prefix[prefix.length - 1];
  grid[end[0]][end[1]] = piece;
  return grid;
}

function onSquare(row, col) {
  if (!state || !state.your_turn || busy) return;
  const targets = nextSquares();
  if (selected && targets.some((item) => same(item, [row, col]))) {
    prefix.push([row, col]);
    playStep(effectOfLastStep(), prefix.length - 1);
    const done = exactMove();
    const more = nextSquares();
    if (done && more.length === 0) {
      const end = done.path[done.path.length - 1];
      ownLanding = `${end[0]},${end[1]}`;
      selected = null;
      prefix = [];
      post("move/", { from: done.from, path: done.path });
      return;
    }
    render();
    return;
  }
  if (selected && (same(selected, [row, col]) || prefix.some((step) => same(step, [row, col])))) return;
  const mine = (state.legal || []).some((move) => same(move.from, [row, col]));
  if (mine) {
    selected = [row, col];
    prefix = [];
    render();
    return;
  }
  if (prefix.length) {
    prefix = [];
    render();
    return;
  }
  selected = null;
  render();
}

function pieceNode(code) {
  const node = document.createElement("span");
  node.className = `piece ${code.toLowerCase() === "w" ? "w" : "b"}`;
  if (code === "W" || code === "B") {
    node.insertAdjacentHTML("beforeend", `<svg class="crown" viewBox="0 0 24 16" aria-hidden="true"><path fill="#e6b325" d="M2 13 4 5l4 4 4-7 4 7 4-4 2 8H2z"/><rect fill="#f0cb5b" x="2" y="13" width="20" height="2.4" rx="1"/></svg>`);
  }
  return node;
}

function renderBoard() {
  const show = state && (state.phase === "playing" || state.phase === "finished") && state.board && state.board.length === 8;
  els.boardWrap.hidden = !show;
  els.board.replaceChildren();
  if (!show) return;
  const targets = nextSquares();
  const grid = previewRows();
  for (let displayRow = 0; displayRow < 8; displayRow += 1) {
    for (let displayCol = 0; displayCol < 8; displayCol += 1) {
      const [row, col] = toBoard(displayRow, displayCol);
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = `sq ${DARK(row, col) ? "dark" : "light"}`;
      cell.setAttribute("role", "gridcell");
      const code = grid[row][col];
      if (code !== ".") {
        const piece = pieceNode(code);
        if (prefix.length && same(prefix[prefix.length - 1], [row, col])) piece.classList.add("walking");
        cell.append(piece);
      }
      if (state.last_move && (same(state.last_move.from, [row, col]) || same(state.last_move.to, [row, col]))) {
        cell.classList.add("last");
      }
      if (selected && (same(selected, [row, col]) || prefix.some((step) => same(step, [row, col])))) {
        cell.classList.add("trail");
      }
      if (selected && same(selected, [row, col])) cell.classList.add("selected");
      if (targets.some((item) => same(item, [row, col]))) cell.classList.add("target");
      cell.addEventListener("click", () => onSquare(row, col));
      els.board.append(cell);
    }
  }
}

function renderClocks() {
  const active = state && (state.phase === "playing" || state.phase === "finished");
  els.clock.hidden = !active;
  els.clocks.hidden = !active;
  if (!active) return;
  const whiteRun = state.phase === "playing" && state.turn === "w";
  const blackRun = state.phase === "playing" && state.turn === "b";
  const white = live(state.white_ms, whiteRun);
  const black = live(state.black_ms, blackRun);
  const yours = state.you === "b" ? black : white;
  const theirs = state.you === "b" ? white : black;
  const big = state.your_turn || state.phase !== "playing" ? yours : theirs;
  els.clock.textContent = clockText(big);
  els.clock.classList.toggle("low", state.phase === "playing" && big < 30000);
  els.clock.classList.toggle("run", state.phase === "playing" && big < 30000);
  const youLabel = state.you === "b" ? "Siz (qora)" : "Siz (oq)";
  els.clocks.textContent = `${youLabel} ${clockText(yours)} · Sherik ${clockText(theirs)}`;
}

function renderStatus() {
  els.pill.classList.remove("you", "wait");
  els.flag.hidden = true;
  els.draw.hidden = true;
  els.offer.hidden = true;
  els.endcard.hidden = true;
  document.body.classList.remove("loss", "draw");
  if (!state) return;
  if (state.phase === "playing") {
    const choices = state.your_turn ? nextSquares() : [];
    const capturing = matchingMoves().some((move) => move.captures && move.captures.length);
    if (state.draw_offer === "outgoing") els.pillText.textContent = "Durrang taklifi yuborildi";
    else if (capturing && prefix.length && choices.length > 1) els.pillText.textContent = "Qaysi tarafga olasiz";
    else if (capturing && prefix.length && choices.length) els.pillText.textContent = "Yana oling";
    else if (capturing && choices.length > 1) els.pillText.textContent = "Qaysi tarafga olasiz";
    else els.pillText.textContent = state.your_turn ? "Sizning navbatingiz" : "Sherigingizning navbati";
    els.pill.classList.add(state.your_turn ? "you" : "wait");
    els.flag.hidden = false;
    els.draw.hidden = state.draw_offer !== null;
    els.offer.hidden = state.draw_offer !== "incoming";
    return;
  }
  if (state.phase === "waiting") {
    els.pillText.textContent = "Kutilmoqda";
    els.pill.classList.add("wait");
    return;
  }
  if (state.phase === "pending") {
    els.pillText.textContent = "Taklif";
    return;
  }
  if (state.view === "win") {
    els.pillText.textContent = "G'alaba";
    els.pill.classList.add("you");
    els.endcard.hidden = false;
    els.endTitle.textContent = "G'alaba!";
    els.endText.textContent = "Tabriklaymiz.";
    return;
  }
  if (state.view === "loss") {
    els.pillText.textContent = "Mag'lubiyat";
    els.endcard.hidden = false;
    els.endTitle.textContent = "Mag'lubiyat";
    els.endText.textContent = lossText(state.reason);
    document.body.classList.add("loss");
    return;
  }
  if (state.view === "draw") {
    els.pillText.textContent = "Durrang";
    els.endcard.hidden = false;
    els.endTitle.textContent = "Durrang";
    els.endText.textContent = "Ikkalangiz rozi bo'ldingiz.";
    document.body.classList.add("draw");
  }
}

function lossText(reason) {
  if (reason === "timeout") return "Vaqtingiz tugadi.";
  if (reason === "resign") return "Taslim bo'ldingiz.";
  if (reason === "no_pieces") return "Donalaringiz tugadi.";
  if (reason === "no_moves") return "Yurish qolmadi.";
  return "Sherigingiz g'olib bo'ldi.";
}

function renderNotice() {
  if (!state || state.phase === "playing" || state.phase === "finished") {
    els.notice.hidden = true;
    setNoticeMark(null);
    els.noticeWait.hidden = true;
    return;
  }
  els.notice.hidden = false;
  if (state.phase === "waiting") {
    setNoticeMark("wait");
    els.noticeTitle.textContent = "Sherigingizni kutyapmiz";
    els.noticeText.textContent = state.joined && state.joined.opponent
      ? "Ikkalangiz ham kirgansiz. Doska ochilmoqda."
      : `${state.opponent_name} mini ilovaga kirishi kerak.`;
    renderWaitLine();
    return;
  }
  els.noticeWait.hidden = true;
  if (state.phase === "pending") {
    setNoticeMark("wait");
    els.noticeTitle.textContent = "Taklif ochiq";
    els.noticeText.textContent = "Sherigingiz taklifni qabul qilgach o'yin shu yerda boshlanadi.";
    return;
  }
  setNoticeMark(null);
  els.noticeTitle.textContent = "O'yin yopildi";
  els.noticeText.textContent = "Bu partiya tugagan yoki bekor qilingan.";
}

function celebrate() {
  if (!state || celebrated) return;
  if (state.view !== "win" && state.view !== "loss" && state.view !== "draw") return;
  celebrated = true;
  if (state.view === "win" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    fireworks();
  }
}

function render() {
  renderStatus();
  renderNotice();
  renderBoard();
  renderClocks();
  celebrate();
}

function fireworks() {
  const canvas = els.fx;
  const ctx = canvas.getContext("2d");
  const sparks = [];
  let frame = 0;
  const resize = () => {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  };
  resize();
  const burst = (x, y) => {
    const colors = ["#f2d48a", "#fff7e8", "#e36b5a", "#7dcea0"];
    for (let i = 0; i < 28; i += 1) {
      const angle = (Math.PI * 2 * i) / 28;
      const speed = 1.5 + Math.random() * 3.2;
      sparks.push({
        x, y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed,
        life: 46 + Math.random() * 18,
        color: colors[i % colors.length],
      });
    }
  };
  const tick = () => {
    frame += 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (frame === 8 || frame === 28 || frame === 48) {
      burst(canvas.width * (0.3 + Math.random() * 0.4), canvas.height * (0.22 + Math.random() * 0.2));
    }
    sparks.forEach((spark) => {
      spark.x += spark.vx;
      spark.y += spark.vy;
      spark.vy += 0.035;
      spark.life -= 1;
      ctx.globalAlpha = Math.max(spark.life / 60, 0);
      ctx.fillStyle = spark.color;
      ctx.beginPath();
      ctx.arc(spark.x, spark.y, 2.4, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;
    for (let i = sparks.length - 1; i >= 0; i -= 1) {
      if (sparks[i].life <= 0) sparks.splice(i, 1);
    }
    if (frame < 150) requestAnimationFrame(tick);
    else ctx.clearRect(0, 0, canvas.width, canvas.height);
  };
  requestAnimationFrame(tick);
}

function loop() {
  const left = waitLeft();
  if (left !== null) {
    renderWaitLine();
    if (left <= 0 && !expiryPulled) {
      expiryPulled = true;
      refresh();
    }
  }
  if (!state || state.phase !== "playing") return;
  renderClocks();
  const running = state.turn === "w" ? state.white_ms : state.black_ms;
  if (live(running, true) <= 0 && !expiryPulled) {
    expiryPulled = true;
    refresh();
  }
}

if (!gameId || !initData) {
  showFatal("Bu sahifa faqat guruhdagi Boshlash tugmasi orqali ochiladi.");
} else {
  refresh();
  setInterval(refresh, 1000);
  setInterval(loop, 250);
}
