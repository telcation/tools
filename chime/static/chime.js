/*
 * チャイム表示画面（デスクトップ版 chimeApp.py の Web 版）
 *  ・時計／次のチャイム
 *  ・最初の時刻より前は「準備中画面」：準備中の画像＋その日の「テキスト」「ツール」＋準備中BGM
 *  ・時刻になったらチャイム音 → 表示文字・画像に切り替え → BGM（次の時刻の2秒前からフェードアウト）
 *  ・手動切替（次のチャイムまで表示）
 *  ・「チャイム音は常駐プログラムで鳴らす」設定のときは、チャイム音は教室PCの chime_agent.py に任せ、
 *    この画面では表示の切り替えとBGMだけを行う（ブラウザの省電力機能や自動再生の制限で鳴らないことを防ぐ）
 *  ・休憩中のニュースは、休憩の時刻になるたびにサーバーから新しい内容を取り直す
 *  ・「メモ」（左上・画面中央・右上）は講師用のチャイム設定で書き換えられ、30秒ごとにサーバーから取り直す（教室PCの操作は不要）
 * 日程・設定はページに埋め込まれている。日付が変わったら、サーバーにつながることを確かめてから読み込み直す。
 */
import { isTrainingDay, isOffDay, defaultSchedule, infoFor, todayIso, mediaUrl, readJson,
  applyStage, showPicture as drawPicture, showCenter as drawCenter, showSlots as drawSlots, showToday as drawToday,
  showNews as drawNews, isNewsTime, showMemos, layoutCenter } from "./chime_common.js";

const $ = (id) => document.getElementById(id);
const WD = ["日", "月", "火", "水", "木", "金", "土"];
const plan = readJson("planData", { days: [], timetable: [] });
const cfg = readJson("chimeData", {});
const style = cfg.style || {};
const schedule = ((cfg.schedule && cfg.schedule.length) ? cfg.schedule : defaultSchedule(plan.timetable))
  .slice().sort((a, b) => a.time.localeCompare(b.time));

const loadedIso = todayIso();
const today = (plan.days || []).find((d) => d.iso === loadedIso) || null;
const planRegistered = (plan.days || []).length > 0;
// チャイムを鳴らす日か（日程未登録のときは毎日鳴らす。「チャイムなし（講義なし）」の日は鳴らさない）
const offDay = isOffDay(cfg, loadedIso);
const active = !offDay && (!planRegistered || cfg.training_days_only === false || isTrainingDay(today));
const info = infoFor(cfg, today);
const agentSound = cfg.agent_sound === true;  // チャイム音は常駐プログラムが鳴らす

let audioReady = false;
let audioCtx = null;
let mode = "schedule";        // "schedule" | "manual"
let lastMinute = "";
const played = new Set();
const bgm = new Audio(); bgm.loop = true;
let fadeTimer = null, fadeIv = null;
let chimeAudio = null;

// ---------------- 見た目 ----------------
applyStage({ stage: $("stage"), clock: $("clock"), next: $("next"), status: $("status") }, style);
const showPicture = (name) => drawPicture($("picture"), name, style);
const placeCenter = () => layoutCenter($("stage"), $("center"), $("clock"), $("memoCenter"));
const showCenter = (text, color, size) => { drawCenter($("center"), text, color, size); placeCenter(); };
window.addEventListener("resize", () => placeCenter());
const todayInfo = readJson("todayData", null);
let newsInfo = readJson("newsData", null);
// 「休憩」など、設定の語を含む表示のときだけニュースを出す（それ以外の画面では消す）
const showNewsFor = (text) => drawNews($("news"), newsInfo, cfg.news, isNewsTime(text, cfg.news));
let shownText = null;  // 今表示している時刻の表示文字（ニュースが届いたときに、まだ同じ画面か確かめる）
// 休憩の画面になったら、サーバーから新しいニュースを取り直す（届くまでは前の内容を表示。失敗したら前の内容のまま）
function refreshNews(text) {
  if (!isNewsTime(text, cfg.news)) return;
  fetch(new URL("news.json", location.href), { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((d) => {
      if (!d || !Array.isArray(d.items) || !d.items.length) return;
      newsInfo = d;
      if (shownText === text) showNewsFor(text);
    })
    .catch(() => {});
}
const showSlots = (on) => {
  drawSlots($("slotTop"), $("slotBtm"), info, style, on);
  drawToday($("today"), todayInfo, style, on);  // 「今日は何の日？」も準備中画面だけに出す
};

// ---------------- 音 ----------------
function stopBgm() {
  clearTimeout(fadeTimer); clearInterval(fadeIv);
  bgm.pause(); bgm.volume = 1;
}
function playBgm(name, fromTime) {
  stopBgm();
  if (!name || !audioReady) return;
  bgm.src = mediaUrl(name); bgm.currentTime = 0; bgm.volume = 1;
  bgm.play().catch(() => {});
  // 次のチャイムの2秒前からフェードアウト
  const next = schedule.find((e) => e.time > fromTime);
  if (!next) return;
  const [h, m] = next.time.split(":").map(Number);
  const at = new Date(); at.setHours(h, m, 0, 0);
  const ms = at - Date.now() - 2000;
  if (ms < 0) return;
  fadeTimer = setTimeout(() => {
    const t0 = Date.now();
    fadeIv = setInterval(() => {
      const r = 1 - (Date.now() - t0) / 2000;
      if (r <= 0) { clearInterval(fadeIv); bgm.pause(); bgm.volume = 1; } else bgm.volume = r;
    }, 50);
  }, ms);
}

// 標準のチャイム（素材がないとき）：キンコンカンコン
function synthChime() {
  return new Promise((resolve) => {
    if (!audioCtx) { resolve(); return; }
    const notes = [659.3, 523.3, 587.3, 392.0, 392.0, 587.3, 659.3, 523.3];
    const t0 = audioCtx.currentTime + 0.05, step = 0.62;
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t0 + i * step);
      g.gain.exponentialRampToValueAtTime(0.5, t0 + i * step + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + i * step + 1.6);
      o.connect(g).connect(audioCtx.destination);
      o.start(t0 + i * step); o.stop(t0 + i * step + 1.7);
    });
    setTimeout(resolve, (notes.length * step + 1.2) * 1000);
  });
}
const SYNTH_SECONDS = 8 * 0.62 + 1.2;  // 標準の電子音の長さ
// チャイム音は開いたときに読み込んでおく（鳴らす瞬間にサーバーから取りに行くと、通信の具合で鳴らないことがあるため）
if (cfg.chime_sound) { chimeAudio = new Audio(mediaUrl(cfg.chime_sound)); chimeAudio.preload = "auto"; }
const wait = (sec) => new Promise((r) => setTimeout(r, sec * 1000));
async function playChime() {
  // 常駐プログラムが鳴らす設定：音は出さず、チャイムが鳴り終わるまで待ってからBGMへ
  if (agentSound) {
    const d = chimeAudio && Number.isFinite(chimeAudio.duration) ? chimeAudio.duration : SYNTH_SECONDS;
    return wait(Math.min(d, 30));
  }
  if (!audioReady) return;
  if (audioCtx && audioCtx.state !== "running") { try { await audioCtx.resume(); } catch (_) { /* 次へ */ } }
  if (!chimeAudio) return synthChime();
  const ok = await new Promise((resolve) => {
    chimeAudio.onended = () => resolve(true);
    chimeAudio.onerror = () => resolve(false);
    try { chimeAudio.currentTime = 0; } catch (_) { /* 読み込み前 */ }
    chimeAudio.play().catch(() => resolve(false));
  });
  if (!ok) return synthChime();  // 素材を鳴らせなかったときは標準の電子音で鳴らす
}

// ---------------- 表示の切り替え ----------------
function currentEntry(hhmm) {
  let cur = null;
  schedule.forEach((e) => { if (e.time <= hhmm) cur = e; });
  return cur;
}
function showStandby(withSound) {
  shownText = null;
  showNewsFor("");
  showPicture(cfg.standby_image);
  showCenter("");
  showSlots(active);
  drawToday($("today"), todayInfo, style, true);
  if (withSound && active) playBgm(cfg.standby_bgm, "00:00"); else stopBgm();
}
function showEntry(e) {
  shownText = e.text;
  showSlots(false);
  showNewsFor(e.text);
  showPicture(e.image);
  showCenter(e.text, e.color, e.size);
}
// 今の時刻の表示に戻す（チャイムは鳴らさない）
function returnToSchedule() {
  mode = "schedule";
  const hhmm = hhmmNow();
  const e = active ? currentEntry(hhmm) : null;
  if (e) { showEntry(e); playBgm(e.bgm, e.time); } else showStandby(true);
}
async function fire(e) {
  mode = "schedule";
  stopBgm();
  showEntry(e);
  refreshNews(e.text);
  if (e.chime !== false) await playChime();
  if (mode === "schedule") playBgm(e.bgm, e.time);
}

// ---------------- メモ ----------------
const MEMO_POLL_MS = 30000;
let memoInfo = readJson("memoData", null);
const pageVersion = memoInfo && memoInfo.app_v;  // このページを開いたときのプログラムの版
const memoEls = { left: $("memoLeft"), center: $("memoCenter"), right: $("memoRight") };
// このPCだけで隠したメモ（ブラウザに保存。{ left: "隠したときのメモの文字", ... }）。
// メモの文字が書き換えられたら、隠したことは忘れてまた表示する（新しいお知らせを見落とさないため）
const MEMO_LOCAL_KEY = "chime.memoHiddenHere";
const MEMO_NAMES = { left: "左上", center: "画面中央", right: "右上" };
function loadMemoHidden() {
  try { const o = JSON.parse(localStorage.getItem(MEMO_LOCAL_KEY) || "{}"); return o && typeof o === "object" ? o : {}; }
  catch { return {}; }
}
let memoHidden = loadMemoHidden();
function saveMemoHidden() {
  try { localStorage.setItem(MEMO_LOCAL_KEY, JSON.stringify(memoHidden)); } catch { /* 保存できなくても、開いている間は効く */ }
}
const memoText = (slot) => (((memoInfo && memoInfo.memos) || {})[slot] || {}).text || "";
const shownByAdmin = (slot) => { const m = ((memoInfo && memoInfo.memos) || {})[slot]; return !!(m && m.visible !== false && (m.text || "").trim()); };
const hiddenHere = (slot) => typeof memoHidden[slot] === "string" && memoHidden[slot] === memoText(slot);
function memoForThisPc() {
  const memos = {};
  for (const [slot, m] of Object.entries((memoInfo && memoInfo.memos) || {})) memos[slot] = hiddenHere(slot) ? { ...m, visible: false } : m;
  return { ...(memoInfo || {}), memos };
}
const drawMemos = () => { showMemos(memoEls, memoForThisPc(), $("stage")); placeCenter(); };
drawMemos();
// 30秒ごとに取り直し、変わっていたら表示し直す（つながらないときは今の表示のまま）
function refreshMemo() {
  fetch(new URL("memo.json", location.href), { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((m) => {
      if (!m || typeof m !== "object") return;
      // サーバーのプログラムが更新されていたら、開いたままの表示画面を新しい版で読み込み直す
      if (pageVersion && m.app_v && m.app_v !== pageVersion) { reloadWhenReachable(); return; }
      // 講師用画面で今日の「チャイムなし（講義なし）」が切り替わったら、読み込み直して反映する
      if (typeof m.active_today === "boolean" && todayIso() === loadedIso && m.active_today !== active) { reloadWhenReachable(); return; }
      if (JSON.stringify(m) !== JSON.stringify(memoInfo)) { memoInfo = m; drawMemos(); }
    })
    .catch(() => {});
}
setInterval(refreshMemo, MEMO_POLL_MS);
// 最小化などから戻ったときはすぐ取り直す
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshMemo(); });

// ---------------- 時計とチャイムの監視 ----------------
function hhmmNow() { const d = new Date(); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; }
function tick() {
  const d = new Date();
  // 日付が変わったら最新の設定で読み込み直す（読み込み直せるまでは、時計だけ動かして前日の日程では切り替えない）
  const stale = todayIso(d) !== loadedIso;
  if (stale) reloadWhenReachable();
  const reiwa = d.getFullYear() - 2018;
  $("date").textContent = `${d.getFullYear()}（令和${reiwa}）年${d.getMonth() + 1}月${d.getDate()}日（${WD[d.getDay()]}）`;
  $("time").textContent = [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
  const hhmm = hhmmNow();
  const next = active ? schedule.find((e) => e.time > hhmm) : null;
  $("next").textContent = next ? `次のチャイム：${next.time}` : "次のチャイム：なし";
  if (hhmm !== lastMinute) {
    lastMinute = hhmm;
    const e = active && schedule.find((x) => x.time === hhmm);
    if (e && !stale && !played.has(hhmm) && d.getSeconds() < 50) { played.add(hhmm); fire(e); }
  }
}

// サーバーにつながるときだけ読み込み直す（つながらないまま読み込み直すとエラー画面のまま止まるため）。
// つながらないときは今の画面のまま、1分ごとに確かめ直す
let reloading = false;
function reloadWhenReachable() {
  if (reloading) return;
  reloading = true;
  fetch(location.href, { cache: "no-store" })
    .then((r) => { if (r.ok) location.reload(); else throw new Error(r.status); })
    .catch(() => setTimeout(() => { reloading = false; }, 60000));
}

function statusText() {
  const parts = [];
  if (!planRegistered) parts.push("日別計画表が未登録のため、毎日チャイムを鳴らします");
  else if (offDay) parts.push("本日はチャイムなし（講義のない日）");
  else if (today) parts.push(`本日：${today.content}${active ? "" : "（訓練時間外のためチャイムなし）"}`);
  else parts.push(active ? "本日：日別計画表にない日です" : "本日は訓練日ではありません（チャイムなし）");
  if (!schedule.length) parts.push("チャイム時刻が設定されていません");
  if (agentSound) parts.push("チャイム音：常駐プログラム" + (audioReady ? "　BGM：オン" : "　BGM：オフ（画面をクリックすると流れます）"));
  else parts.push(audioReady ? "音：オン" : "音：オフ（画面をクリックしてください）");
  $("status").textContent = parts.join("　／　");
}

// ---------------- 手動切替 ----------------
function openManual() {
  const list = $("manualList");
  list.replaceChildren();
  const add = (title, items) => {
    if (!items.length) return;
    const h = document.createElement("h3"); h.textContent = title; list.append(h);
    items.forEach(([label, run]) => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = label;
      b.addEventListener("click", () => { mode = "manual"; stopBgm(); run(); $("manual").close(); });
      list.append(b);
    });
  };
  add("手動切替の項目", (cfg.displays || []).map((e) => [`${e.label}　${e.text || ""}`, () => { showSlots(false); showNewsFor(""); showPicture(e.image); showCenter(e.text, e.color, e.size); }]));
  add("準備中画面", [["準備中画面", () => showStandby(false)]]);
  add("スケジュール", schedule.map((e) => [`${e.time}　${e.text || "（文字なし）"}`, () => showEntry(e)]));
  $("manual").showModal();
}

// ---------------- 操作 ----------------
function startAudio() {
  if (audioReady) return;
  audioReady = true;
  if (!audioCtx) {
    try { audioCtx = new (window.AudioContext || window.webkitAudioContext)(); } catch (_) { audioCtx = null; }
  }
  if (audioCtx) audioCtx.resume();
  $("startOverlay").hidden = true;
  statusText();
  returnToSchedule(); // 今の表示のBGMを流し始める
}
$("startOverlay").addEventListener("click", startAudio);
// 常駐プログラムがチャイム音を鳴らすときは、表示を隠さない（BGMは画面のどこかをクリックすると流れる）
if (agentSound) {
  $("startOverlay").hidden = true;
  document.addEventListener("click", startAudio, { once: true });
}
$("btnManual").addEventListener("click", openManual);

// ---------------- このPCだけのメモの表示／非表示 ----------------
function fillMemoDlg() {
  const list = $("memoDlgList");
  list.replaceChildren();
  for (const slot of ["left", "center", "right"]) {
    const row = document.createElement("label");
    const box = document.createElement("input");
    const name = document.createElement("span");
    const peek = document.createElement("span");
    box.type = "checkbox";
    name.className = "name"; name.textContent = MEMO_NAMES[slot];
    peek.className = "peek";
    row.className = "memoRow";
    if (!shownByAdmin(slot)) {
      // 管理画面で非表示・メモが空のときは、このPCからは表示できない
      row.classList.add("off"); box.disabled = true; box.checked = false;
      peek.textContent = (memoText(slot).trim() ? "管理画面で非表示になっています" : "メモがありません");
    } else {
      box.checked = !hiddenHere(slot);
      peek.textContent = memoText(slot).replace(/\s+/g, " ").trim();
      box.addEventListener("change", () => {
        if (box.checked) delete memoHidden[slot]; else memoHidden[slot] = memoText(slot);
        saveMemoHidden(); drawMemos();
      });
    }
    row.append(box, name, peek);
    list.append(row);
  }
}
$("btnMemo").addEventListener("click", () => { fillMemoDlg(); $("memoDlg").showModal(); });
$("btnMemoAll").addEventListener("click", () => { memoHidden = {}; saveMemoHidden(); drawMemos(); fillMemoDlg(); });
$("btnMemoClose").addEventListener("click", () => $("memoDlg").close());
$("btnBack").addEventListener("click", () => { $("manual").close(); returnToSchedule(); });
$("btnClose").addEventListener("click", () => $("manual").close());
$("btnFull").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => { $("btnFull").textContent = document.fullscreenElement ? "全画面を終了" : "全画面"; });

// マウスを動かさないとボタンとカーソルを隠す（投影中に目立たないように）
let idle = null;
function wake() { $("stage").classList.remove("hideUi"); clearTimeout(idle); idle = setTimeout(() => $("stage").classList.add("hideUi"), 4000); }
["mousemove", "keydown", "touchstart"].forEach((t) => document.addEventListener(t, wake, { passive: true }));

lastMinute = hhmmNow(); // 開いた分のチャイムは鳴らさない（表示だけ合わせる）
returnToSchedule();
statusText();
tick(); setInterval(tick, 500);
// 時計に時刻が入ってから・文字の形（Web フォント）が読み込まれてから、中央の文字の位置を決め直す
placeCenter();
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { placeCenter(); drawMemos(); });
wake();

// 起動用ファイル（start_chime.bat）から開いたときなど、クリックなしで音を鳴らせるブラウザでは自動で開始する
try {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  if (ctx.state === "running") { audioCtx = ctx; startAudio(); } else ctx.close();
} catch (_) { /* 音を鳴らせないブラウザ：クリックを待つ */ }

// ---------------- チャイムを鳴らさない日は、ウィンドウをすぐ閉じる ----------------
// 講義のない日（講師用画面の「日ごとの上書き」で「チャイムなし」にした日）や訓練日でない日は、
// ログイン時の自動起動で開いたウィンドウを、何も表示せずにすぐ閉じる（同じPCを使うほかの講師の邪魔にならないように）。
// ページは表示の準備ができるまで隠してある（body の booting）。閉じられなかったとき（ブラウザのタブで開いた場合など）だけ案内を出す
if (!active) {
  window.close();
  setTimeout(() => {
    $("offTitle").textContent = offDay ? "本日は講義のない日です（チャイムなし）" : "本日は訓練日ではありません（チャイムなし）";
    $("offOverlay").hidden = false;
    document.body.classList.remove("booting");
    $("btnOffStay").addEventListener("click", () => { $("offOverlay").hidden = true; }, { once: true });
  }, 500);
} else {
  document.body.classList.remove("booting");
}
