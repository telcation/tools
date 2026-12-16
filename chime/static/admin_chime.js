/*
 * 講師用：チャイムの設定画面
 * 画面で編集した内容を JSON にまとめ、「設定を保存する」でフォーム送信する（それ以外の通信はしない）
 */
import { subjectKey, isTrainingDay, defaultSchedule, todayIso, readJson, infoFor,
  applyStage, showPicture, showCenter, showSlots, showToday, showNews, isNewsTime, showMemos, MEMO_SLOTS, layoutCenter } from "./chime_common.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const WD = ["日", "月", "火", "水", "木", "金", "土"];

const plan = readJson("planData", { days: [], timetable: [] });
const cfg = readJson("chimeData", {});
const media = readJson("mediaData", []);
const todayData = readJson("todayData", null);  // 今日の「今日は何の日？」（テスト実行で使う）
const newsData = readJson("newsData", null);    // 取得済みのニュース（テスト実行で使う）
const style = cfg.style || {};
const days = (plan.days || []).filter(isTrainingDay);

let schedule = (cfg.schedule && cfg.schedule.length) ? cfg.schedule.map((e) => ({ ...e })) : defaultSchedule(plan.timetable);
let displays = (cfg.displays || []).map((e) => ({ ...e }));
const subjects = { ...(cfg.subjects || {}) };
const dayOver = { ...(cfg.days || {}) };
let dirty = false;

function setDirty() { dirty = true; $("dirtyMsg").textContent = "未保存の変更があります"; }
const hex = (v, d) => (/^#[0-9a-fA-F]{6}$/.test(v || "") ? v : d);
function label(iso) { const [y, m, d] = iso.split("-").map(Number); return `${m}/${d}（${WD[new Date(y, m - 1, d).getDay()]}）`; }

function mediaOptions(kind, none, value) {
  const items = media.filter((m) => m.kind === kind);
  let html = `<option value="">${esc(none)}</option>`;
  items.forEach((m) => { html += `<option value="${esc(m.name)}"${m.name === value ? " selected" : ""}>${esc(m.name)}</option>`; });
  if (value && !items.some((m) => m.name === value)) html += `<option value="${esc(value)}" selected>${esc(value)}（見つかりません）</option>`;
  return html;
}

// ---------- 2. 基本設定 ----------
function initBasic() {
  document.querySelectorAll("select[data-media]").forEach((s) => {
    const v = { chimeSound: cfg.chime_sound, standbyImage: cfg.standby_image, standbyBgm: cfg.standby_bgm }[s.id] || "";
    s.innerHTML = mediaOptions(s.dataset.media, s.dataset.none, v);
  });
  $("bgcolor").value = hex(style.bgcolor, "#000000");
  $("clockColor").value = hex(style.clock_color, "#000000");
  $("imgFit").value = ["width", "cover", "contain"].includes(style.img_fit) ? style.img_fit : "width";
  $("trainingOnly").checked = cfg.training_days_only !== false;
  $("agentSound").checked = cfg.agent_sound === true;
  $("font").value = style.font || "";
  $("imgW").value = style.img_width ?? "";
  $("imgH").value = style.img_height ?? "";
  $("imgRatio").checked = style.img_keep_ratio !== false;
  $("textSize").value = style.text_size ?? 60; $("toolSize").value = style.tool_size ?? 60;
  $("textColor").value = hex(style.text_color, "#ffffff"); $("toolColor").value = hex(style.tool_color, "#ffffff");
  $("textBg").value = hex(style.text_bg, "#2c3e50"); $("toolBg").value = hex(style.tool_bg, "#c0392b");
  $("textY").value = style.text_y ?? 300; $("toolY").value = style.tool_y ?? 300;
  $("todayOn").checked = style.today_enabled !== false;
  $("todaySize").value = style.today_size ?? 34; $("todayTop").value = style.today_top ?? 55;
  const nw = cfg.news || {};
  $("newsOn").checked = nw.enabled !== false;
  $("newsMax").value = nw.max ?? 5; $("newsSize").value = nw.size ?? 34; $("newsTop").value = nw.top ?? 55;
  $("newsTriggers").value = (nw.triggers || ["休憩"]).join("\n");
  $("newsWords").value = (nw.words || []).join("\n");
  $("newsFeeds").value = (nw.feeds || []).join("\n");
  $("newsExclude").value = (nw.exclude || []).join("\n");
  $("planNote").textContent = plan.days && plan.days.length
    ? `登録済みの日別計画表：${plan.days[0].iso}〜${plan.days[plan.days.length - 1].iso}（訓練日 ${days.length} 日）`
    : "日別計画表がまだ登録されていません。登録されるまでは毎日チャイムが鳴ります。";
}

// ---------- 3. チャイム時刻 ----------
function renderSched() {
  const hasTt = (plan.timetable || []).length > 0;
  $("ttNote").textContent = hasTt ? "時間割表：" + plan.timetable.map((t) => `${t.label} ${t.start}〜${t.end}`).join("、") : "";
  $("ttMissing").hidden = hasTt || schedule.length > 0;
  $("schedTable").innerHTML = `<thead><tr><th>時刻</th><th>音</th><th>表示文字</th><th>文字色</th><th>大きさ</th><th>画像</th><th>BGM</th><th></th></tr></thead><tbody>` +
    schedule.map((e, i) => `<tr>
      <td><input type="time" data-i="${i}" data-k="time" value="${esc(e.time)}" required></td>
      <td><input type="checkbox" data-i="${i}" data-k="chime" ${e.chime !== false ? "checked" : ""} aria-label="チャイムを鳴らす"></td>
      <td><input type="text" data-i="${i}" data-k="text" value="${esc(e.text)}" maxlength="60"></td>
      <td><input type="color" data-i="${i}" data-k="color" value="${hex(e.color, "#ffffff")}"></td>
      <td><input type="number" data-i="${i}" data-k="size" value="${e.size ?? 120}" min="8" max="300" class="num"></td>
      <td><select data-i="${i}" data-k="image">${mediaOptions("image", "（なし）", e.image)}</select></td>
      <td><select data-i="${i}" data-k="bgm">${mediaOptions("audio", "（なし）", e.bgm)}</select></td>
      <td><button type="button" class="danger" data-del="${i}">削除</button></td></tr>`).join("") + "</tbody>";
}
$("schedTable").addEventListener("input", (ev) => {
  const t = ev.target, i = t.dataset.i, k = t.dataset.k; if (i === undefined) return;
  schedule[i][k] = t.type === "checkbox" ? t.checked : (t.type === "number" ? Number(t.value) : t.value);
  setDirty();
});
$("schedTable").addEventListener("click", (ev) => {
  const d = ev.target.dataset.del; if (d === undefined) return;
  schedule.splice(Number(d), 1); renderSched(); setDirty();
});
$("addRow").addEventListener("click", () => {
  schedule.push({ time: "", chime: true, text: "", color: "#ffffff", size: 120, image: "", bgm: "" });
  renderSched(); setDirty();
});
$("fromTimetable").addEventListener("click", () => {
  if (!(plan.timetable || []).length) { alert("時間割表が登録されていません。"); return; }
  if (schedule.length && !confirm("今のチャイム時刻を消して、時間割表から作り直します。よろしいですか？")) return;
  schedule = defaultSchedule(plan.timetable); renderSched(); setDirty();
});

// ---------- 4. 科目ごと ----------
function subjectList() {
  const map = new Map();
  days.forEach((d) => {
    const k = subjectKey(d.content);
    if (!map.has(k)) map.set(k, { key: k, first: d.iso, last: d.iso, n: 0 });
    const s = map.get(k); s.last = d.iso; s.n++;
  });
  Object.keys(subjects).forEach((k) => { if (!map.has(k)) map.set(k, { key: k, first: "", last: "", n: 0 }); });
  return [...map.values()];
}
function renderSubj() {
  const list = subjectList();
  $("subjTable").innerHTML = `<thead><tr><th>科目</th><th>日数・期間</th><th>テキスト</th><th>ツール</th></tr></thead><tbody>` +
    (list.length ? list.map((s) => {
      const v = subjects[s.key] || {};
      return `<tr${s.n ? "" : ' class="offday"'}><td class="left">${esc(s.key)}${s.n ? "" : "（現在の日程にはありません）"}</td>
        <td>${s.n ? `${s.n}日（${label(s.first)}〜${label(s.last)}）` : "—"}</td>
        <td><input type="text" data-s="${esc(s.key)}" data-k="text" value="${esc(v.text)}" maxlength="80"></td>
        <td><input type="text" data-s="${esc(s.key)}" data-k="tool" value="${esc(v.tool)}" maxlength="80"></td></tr>`;
    }).join("") : `<tr><td colspan="4">日別計画表を登録すると科目が表示されます。</td></tr>`) + "</tbody>";
}
$("subjTable").addEventListener("input", (ev) => {
  const t = ev.target, k = t.dataset.s; if (k === undefined) return;
  subjects[k] = { ...(subjects[k] || {}), [t.dataset.k]: t.value };
  setDirty(); renderDays();
});

// ---------- 5. 日ごと ----------
function renderDays() {
  const ti = todayIso(), past = $("showPast").checked;
  const list = days.filter((d) => past || d.iso >= ti);
  $("dayTable").innerHTML = `<thead><tr><th>日付</th><th>訓練内容</th><th>テキスト</th><th>ツール</th><th title="この日はチャイムを鳴らさず、教室のPCのチャイムの画面も自動で閉じます">チャイムなし<br>（講義なし）</th></tr></thead><tbody>` +
    (list.length ? list.map((d) => {
      const o = dayOver[d.iso] || {}, s = subjects[subjectKey(d.content)] || {};
      return `<tr class="${[d.iso === ti ? "changed" : "", o.off ? "offDay" : ""].join(" ").trim()}"><td>${label(d.iso)}${d.iso === ti ? "（今日）" : ""}</td>
        <td class="left">${esc(d.content)}</td>
        <td><input type="text" data-d="${d.iso}" data-k="text" value="${esc(o.text)}" placeholder="${esc(s.text || "")}" maxlength="80"></td>
        <td><input type="text" data-d="${d.iso}" data-k="tool" value="${esc(o.tool)}" placeholder="${esc(s.tool || "")}" maxlength="80"></td>
        <td><input type="checkbox" data-d="${d.iso}" data-k="off" aria-label="${label(d.iso)} はチャイムなし"${o.off ? " checked" : ""}></td></tr>`;
    }).join("") : `<tr><td colspan="5">表示する日がありません。</td></tr>`) + "</tbody>";
}
$("dayTable").addEventListener("input", (ev) => {
  const t = ev.target, iso = t.dataset.d; if (iso === undefined) return;
  dayOver[iso] = { ...(dayOver[iso] || {}), [t.dataset.k]: t.type === "checkbox" ? t.checked : t.value };
  if (t.type === "checkbox") t.closest("tr").classList.toggle("offDay", t.checked);
  setDirty();
});
$("showPast").addEventListener("change", renderDays);

// 日程Excel（デスクトップ版の日程予定.xlsx）の「テキスト」「ツール」を、日ごとの上書きに入れる（保存は「保存する」で）
$("excelBtn").addEventListener("click", () => $("excelIn").click());
$("excelIn").addEventListener("change", async () => {
  const file = $("excelIn").files[0];
  $("excelIn").value = "";
  if (!file) return;
  const msg = $("excelMsg");
  msg.textContent = "読み込み中…";
  try {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch($("excelBtn").dataset.url || "admin/excel_days", { method: "POST", body: fd, credentials: "same-origin" });
    const r = await res.json().catch(() => ({ error: `読み込めませんでした（${res.status}）` }));
    if (!res.ok || r.error) throw new Error(r.error || `読み込めませんでした（${res.status}）`);
    const got = Object.entries(r.days || {});
    const ti = todayIso();
    const planIso = new Set(days.map((d) => d.iso));
    const inPlan = got.filter(([iso]) => planIso.has(iso));
    const hasKind = got.some(([, v]) => typeof v.off === "boolean");  // 「種別」の列があるか
    const changed = inPlan.filter(([iso, v]) => {
      const o = dayOver[iso] || {};
      return (o.text || "") !== v.text || (o.tool || "") !== v.tool || (hasKind && !!o.off !== v.off);
    });
    const offs = inPlan.filter(([, v]) => v.off === true);
    if (!inPlan.length) {
      msg.textContent = `「${file.name}」：${got.length}日分を読みましたが、登録済みの日別計画表の日付と重なる日がありません。`;
      return;
    }
    const today = got.find(([iso]) => iso === ti);
    if (!confirm(`「${file.name}」から ${inPlan.length}日分（${label(inPlan[0][0])}〜${label(inPlan[inPlan.length - 1][0])}）の「テキスト」「ツール」を日ごとの上書きに入れます。` +
      `\n（今の内容と違う日：${changed.length}日。すでに入力がある日は置き換えます）` +
      (hasKind ? `\n\n「種別」が空の日 ${offs.length}日を「チャイムなし（講義なし）」にします` +
        (offs.length ? `：${offs.slice(0, 6).map(([iso]) => label(iso)).join("、")}${offs.length > 6 ? " ほか" : ""}` : "") : "") +
      (today ? `\n\n今日：テキスト「${today[1].text}」　ツール「${today[1].tool}」` : ""))) { msg.textContent = ""; return; }
    for (const [iso, v] of inPlan) {
      dayOver[iso] = { ...(dayOver[iso] || {}), text: v.text, tool: v.tool };
      if (typeof v.off === "boolean") dayOver[iso].off = v.off;
    }
    setDirty(); renderDays();
    const skipped = got.length - inPlan.length;
    msg.textContent = `${inPlan.length}日分を入れました（変わった日：${changed.length}日` +
      (skipped ? `、日別計画表にない日 ${skipped}日は入れていません` : "") + "）。確かめてから「保存する」を押してください。";
  } catch (e) {
    msg.textContent = String(e.message || e);
  }
});

// ---------- 6. 手動切替 ----------
function renderDisp() {
  $("dispTable").innerHTML = `<thead><tr><th>名前</th><th>表示文字</th><th>文字色</th><th>大きさ</th><th>画像</th><th></th></tr></thead><tbody>` +
    (displays.length ? displays.map((e, i) => `<tr>
      <td><input type="text" data-i="${i}" data-k="label" value="${esc(e.label)}" maxlength="40" required></td>
      <td><input type="text" data-i="${i}" data-k="text" value="${esc(e.text)}" maxlength="60"></td>
      <td><input type="color" data-i="${i}" data-k="color" value="${hex(e.color, "#ffffff")}"></td>
      <td><input type="number" data-i="${i}" data-k="size" value="${e.size ?? 120}" min="8" max="300" class="num"></td>
      <td><select data-i="${i}" data-k="image">${mediaOptions("image", "（なし）", e.image)}</select></td>
      <td><button type="button" class="danger" data-del="${i}">削除</button></td></tr>`).join("")
      : `<tr><td colspan="6">項目はありません。</td></tr>`) + "</tbody>";
}
$("dispTable").addEventListener("input", (ev) => {
  const t = ev.target, i = t.dataset.i, k = t.dataset.k; if (i === undefined) return;
  displays[i][k] = t.type === "number" ? Number(t.value) : t.value; setDirty();
});
$("dispTable").addEventListener("click", (ev) => {
  const d = ev.target.dataset.del; if (d === undefined) return;
  displays.splice(Number(d), 1); renderDisp(); setDirty();
});
$("addDisp").addEventListener("click", () => {
  displays.push({ label: "", text: "", color: "#ffffff", size: 120, image: "" }); renderDisp(); setDirty();
});

// ---------- 保存 ----------
document.querySelectorAll("#saveForm section:nth-of-type(1) input, #saveForm section:nth-of-type(1) select")
  .forEach((el) => el.addEventListener("input", setDirty));

// 画面の入力内容（保存前も含む）を、保存する形にまとめる
function collect() {
  const num = (id) => ($(id).value === "" ? null : Number($(id).value));
  const lines = (id) => $(id).value.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
  return {
    chime_sound: $("chimeSound").value, standby_image: $("standbyImage").value, standby_bgm: $("standbyBgm").value,
    training_days_only: $("trainingOnly").checked,
    agent_sound: $("agentSound").checked,
    style: {
      bgcolor: $("bgcolor").value, clock_color: $("clockColor").value, img_fit: $("imgFit").value,
      font: $("font").value.trim(),
      img_keep_ratio: $("imgRatio").checked, img_width: num("imgW"), img_height: num("imgH"),
      text_size: num("textSize"), tool_size: num("toolSize"),
      text_color: $("textColor").value, tool_color: $("toolColor").value,
      text_bg: $("textBg").value, tool_bg: $("toolBg").value,
      text_y: num("textY"), tool_y: num("toolY"),
      today_enabled: $("todayOn").checked, today_size: num("todaySize"), today_top: num("todayTop"),
    },
    news: {
      enabled: $("newsOn").checked, max: num("newsMax"), size: num("newsSize"), top: num("newsTop"),
      triggers: lines("newsTriggers"), words: lines("newsWords"), feeds: lines("newsFeeds"), exclude: lines("newsExclude"),
    },
    schedule, subjects, days: dayOver, displays,
  };
}

$("saveForm").addEventListener("submit", () => {
  $("chimeField").value = JSON.stringify(collect());
  dirty = false;
  $("saveBtn").disabled = true; $("saveBtn").textContent = "保存しています…";
});

// ---------- テスト実行：準備中画面 → 各時刻 を、クリックするたびに次へ（音は鳴らさない・保存前の内容で確認できる） ----------
//   次へ：画面をクリック ／ → ／ Space ／ Enter　　前へ：← ／ Backspace　　やめる：「停止」／ Esc
let testStep = null;  // 表示中の番号を進める関数（テスト中だけ入る）
function stopTest() {
  testStep = null;
  $("testStage").hidden = true;
  document.removeEventListener("keydown", testKey);
  $("testRun").focus();
}
function testKey(e) {
  if (!testStep) return;
  if (e.key === "Escape") { e.preventDefault(); stopTest(); }
  else if (["ArrowRight", " ", "Enter", "PageDown"].includes(e.key)) { e.preventDefault(); testStep(1); }
  else if (["ArrowLeft", "Backspace", "PageUp"].includes(e.key)) { e.preventDefault(); testStep(-1); }
}
function runTest() {
  const data = collect(), st = data.style;
  const rows = schedule.filter((e) => /^\d{2}:\d{2}$/.test(e.time || "")).slice().sort((a, b) => a.time.localeCompare(b.time));
  // 準備中画面に出す例：今日が訓練日なら今日、そうでなければ次の訓練日（なければ最初の訓練日）
  const ti = todayIso();
  const sample = days.find((d) => d.iso === ti) || days.find((d) => d.iso > ti) || days[0] || null;
  const info = infoFor(data, sample);
  const steps = [{ kind: "standby", label: "準備中画面（最初の時刻より前）" + (sample ? `　例：${label(sample.iso)} ${subjectKey(sample.content)}` : "") }]
    .concat(rows.map((e) => ({ kind: "entry", e, label: `${e.time}　${e.text || "（文字なし）"}${e.chime !== false ? "" : "（音なし）"}${isNewsTime(e.text, data.news) ? "（ニュース表示）" : ""}` })));
  applyStage({ stage: $("testStage"), clock: $("tsClock"), next: $("tsNext") }, st);
  // メモは保存前の入力内容で表示
  showMemos({ left: $("tsMemoLeft"), center: $("tsMemoCenter"), right: $("tsMemoRight") }, memoFromForm(), $("testStage"));
  const d = new Date();
  $("tsDate").textContent = `${d.getFullYear()}（令和${d.getFullYear() - 2018}）年${d.getMonth() + 1}月${d.getDate()}日（${WD[d.getDay()]}）`;
  // 準備中画面は、最初の時刻の5分前として表示する
  const before = (t) => { const [h, m] = t.split(":").map(Number), x = Math.max(0, h * 60 + m - 5); return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`; };
  let i = 0;
  const show = () => {
    const s = steps[i];
    const next = s.kind === "entry" ? rows.find((r) => r.time > s.e.time) : rows[0];
    $("tsTime").textContent = s.kind === "entry" ? `${s.e.time}:00` : (rows[0] ? `${before(rows[0].time)}:00` : "");
    $("tsNext").textContent = next ? `次のチャイム：${next.time}` : "次のチャイム：なし";
    if (s.kind === "standby") {
      showPicture($("tsPicture"), data.standby_image, st);
      showCenter($("tsCenter"), "");
      showSlots($("tsTop"), $("tsBtm"), info, st, true);
      showToday($("tsToday"), todayData, st, true);
      showNews($("tsNews"), newsData, data.news, false);
    } else {
      showSlots($("tsTop"), $("tsBtm"), info, st, false);
      showToday($("tsToday"), todayData, st, false);
      showNews($("tsNews"), newsData, data.news, isNewsTime(s.e.text, data.news));
      showPicture($("tsPicture"), s.e.image, st);
      showCenter($("tsCenter"), s.e.text, s.e.color, s.e.size);
    }
    const last = i === steps.length - 1;
    $("tsLabel").textContent = `テスト実行 ${i + 1} / ${steps.length}　${s.label}`;
    layoutCenter($("testStage"), $("tsCenter"), $("tsClock"), $("tsMemoCenter"));
    $("tsHint").textContent = last ? "最後です。クリックで終了" : "クリックで次へ（← で前へ）";
    $("tsPrev").disabled = i === 0;
  };
  testStep = (dir) => {
    const n = i + dir;
    if (n >= steps.length) { stopTest(); return; }  // 最後の画面でもう一度進めると終了
    if (n < 0) return;
    i = n; show();
  };
  $("testStage").hidden = false;
  document.addEventListener("keydown", testKey);
  show();
  $("testStage").focus();
}
$("testRun").addEventListener("click", runTest);
// 画面のどこをクリックしても次へ（下の帯のボタンは除く）
$("testStage").addEventListener("click", (e) => {
  if (!testStep || e.target.closest(".tsBar button")) return;
  testStep(1);
});
$("tsPrev").addEventListener("click", () => testStep && testStep(-1));
$("tsNextBtn").addEventListener("click", () => testStep && testStep(1));
$("tsStop").addEventListener("click", stopTest);

window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
document.querySelectorAll("form.delForm").forEach((f) => f.addEventListener("submit", (e) => {
  if (!confirm(`「${f.elements.name.value}」を削除します。よろしいですか？`)) e.preventDefault();
  else dirty = false;
}));
// ---------- メモ（左上・画面中央・右上） ----------
function memoFromForm() {
  const memos = {};
  MEMO_SLOTS.forEach((slot) => {
    memos[slot] = { text: $(`${slot}Text`).value, visible: $(`${slot}Visible`).checked,
                    size: Number($(`${slot}Size`).value) || 32, color: $(`${slot}Color`).value, bg: $(`${slot}Bg`).value };
  });
  return { memos };
}
const memoCount = (slot) => { $(`${slot}Count`).textContent = $(`${slot}Text`).value.length; };
MEMO_SLOTS.forEach((slot) => { $(`${slot}Text`).addEventListener("input", () => memoCount(slot)); memoCount(slot); });
// 保存していないメモがあるまま移動しようとしたら確かめる
let memoDirty = false;
$("memoForm").addEventListener("input", () => { memoDirty = true; });
window.addEventListener("beforeunload", (e) => { if (memoDirty) { e.preventDefault(); e.returnValue = ""; } });

// 「内容を消す」：その欄を空にする（「メモを保存する」で表示画面からも消える）
document.querySelectorAll("#memoForm .clearBtn").forEach((b) => b.addEventListener("click", () => {
  const slot = b.dataset.slot, ta = $(`${slot}Text`);
  if (ta.value && !confirm("この欄のメモを消します（「メモを保存する」を押すまで表示画面は変わりません）。よろしいですか？")) return;
  ta.value = ""; memoCount(slot); memoDirty = true;
  $("memoFileMsg").textContent = "内容を消しました。「メモを保存する」を押すと表示画面に反映されます。";
}));

// 「テキストファイルから読み込む」：このPCのファイルの内容をメモの欄にコピーする（ブラウザの中で読むだけ。送信は保存のときだけ）
const MEMO_MAX = 1000, FILE_MAX = 256 * 1024;
function decodeText(buf) {
  // UTF-8（BOM 付きを含む）として読み、だめなら Shift_JIS として読む
  try { return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^\uFEFF/, ""); }
  catch (_) { return new TextDecoder("shift_jis").decode(buf); }
}
async function loadMemoFile(slot, file) {
  if (!file) return;
  const name = { left: "左上", center: "画面中央", right: "右上" }[slot];
  if (file.size > FILE_MAX) { $("memoFileMsg").textContent = `「${file.name}」は大きすぎます（256KBまで）。`; return; }
  let text = decodeText(await file.arrayBuffer()).replace(/\r\n?/g, "\n").replace(/\s+$/, "");
  const ta = $(`${slot}Text`);
  if (ta.value && !confirm(`${name}のメモを「${file.name}」の内容に置き換えます。よろしいですか？`)) return;
  let note = "";
  if (text.length > MEMO_MAX) { text = text.slice(0, MEMO_MAX); note = `（1000文字を超えた分は切り捨てました）`; }
  ta.value = text; memoCount(slot); memoDirty = true;
  $(`${slot}Visible`).checked = true;
  $("memoFileMsg").textContent = `${name}に「${file.name}」を読み込みました${note}。「メモを保存する」を押すと表示画面に反映されます。`;
}
document.querySelectorAll("#memoForm .fileBtn").forEach((b) => b.addEventListener("click", async () => {
  const slot = b.dataset.slot;
  // 対応ブラウザ（Chrome / Edge）では「ドキュメント」フォルダを最初に開く
  if ("showOpenFilePicker" in window) {
    try {
      const [h] = await window.showOpenFilePicker({ startIn: "documents", multiple: false,
        types: [{ description: "テキストファイル", accept: { "text/plain": [".txt", ".text", ".md", ".csv"] } }] });
      await loadMemoFile(slot, await h.getFile());
    } catch (e) { if (e.name !== "AbortError") document.querySelector(`.fileIn[data-slot="${slot}"]`).click(); }
  } else document.querySelector(`.fileIn[data-slot="${slot}"]`).click();
}));
document.querySelectorAll("#memoForm .fileIn").forEach((inp) => inp.addEventListener("change", async () => {
  await loadMemoFile(inp.dataset.slot, inp.files[0]); inp.value = "";
}));

$("memoForm").addEventListener("submit", (e) => {
  // メモだけを保存する。ほかの設定に保存前の変更があるときは確かめる（ページが読み込み直されて消えるため）
  if (dirty && !confirm("保存していないほかの設定の変更は消えます。メモを保存しますか？")) e.preventDefault();
  else { dirty = false; memoDirty = false; }
});

$("newsForm")?.addEventListener("submit", (e) => {
  if (dirty && !confirm("保存していない設定の変更は消えます。取り直しますか？")) e.preventDefault();
  else dirty = false;
});
$("todayForm")?.addEventListener("submit", (e) => {
  if (dirty && !confirm("保存していない設定の変更は消えます。取り直しますか？")) e.preventDefault();
  else dirty = false;
});
$("uploadForm").addEventListener("submit", (e) => {
  if (dirty && !confirm("保存していない設定の変更は消えます。アップロードしますか？")) e.preventDefault();
  else dirty = false;
});

initBasic(); renderSched(); renderSubj(); renderDays(); renderDisp();

// ---------- 教室のPCにインストール（アプリとして使う） ----------
let installEvent = null;
const standalone = () => window.matchMedia("(display-mode: standalone)").matches;
function installStatus(msg) { $("installState").textContent = msg; }
if (standalone()) {
  installStatus("このウィンドウは、インストールしたアプリとして開いています。");
} else {
  installStatus("このブラウザではまだインストールしていないか、インストールできるか確認中です。");
}
// インストールできるブラウザ（Edge / Chrome）では、この合図が来たらボタンを出す
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  installEvent = e;
  $("installBtn").hidden = false;
  installStatus("このPCにインストールできます。「アプリとしてインストール」を押してください。");
});
$("installBtn").addEventListener("click", async () => {
  if (!installEvent) return;
  installEvent.prompt();
  const { outcome } = await installEvent.userChoice;
  installEvent = null;
  $("installBtn").hidden = true;
  installStatus(outcome === "accepted" ? "インストールしました。下の「インストールのあとに」を設定してください。"
                                       : "インストールを取りやめました。もう一度行うときは、このページを読み込み直してください。");
});
window.addEventListener("appinstalled", () => {
  $("installBtn").hidden = true;
  installStatus("インストールしました。下の「インストールのあとに」を設定してください。");
});
// しばらく合図が来ない：インストール済みか、インストールできないブラウザ
setTimeout(() => {
  if (!installEvent && !standalone()) {
    installStatus("このPCにはインストール済みか、このブラウザではボタンからインストールできません。インストール済みなら、スタートメニューやタスクバーの「チャイム」から開けます。");
  }
}, 4000);
// アドレスのコピー（edge:// のアドレスはページから直接開けないため、コピーして貼り付けてもらう）
document.querySelectorAll(".copyBtn").forEach((b) => b.addEventListener("click", async () => {
  const text = $(b.dataset.copy).textContent.trim();
  try { await navigator.clipboard.writeText(text); b.textContent = "コピーしました"; }
  catch (_) { window.getSelection().selectAllChildren($(b.dataset.copy)); b.textContent = "選択しました（Ctrl+C）"; }
  setTimeout(() => { b.textContent = "コピー"; }, 2000);
}));
