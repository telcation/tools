"""
チャイム表示画面の「メモ」（左上・画面中央・右上の3か所）
------------------------------------------------
・講師用のチャイム設定で自由に書き換えられるメモ（例：「14時から避難訓練」「課題の提出は金曜まで」）
・3か所に同時に表示でき、それぞれ「表示する／しない」・文字の大きさ・色を設定できる
・チャイムの設定（chime.json）とは別の DATA_DIR/memo.json に保存する
  （メモだけをすぐ保存できるように。ほかの設定の「保存前の変更」に影響しない）
・表示画面は /tools/chime/memo.json を30秒ごとに取りに来るので、教室PCを操作しなくても反映される
・文字だけを扱う（HTML は使えない）。表示画面では textContent で表示する

memo.json の形
  {"memos": {"left": {...}, "center": {...}, "right": {...}}, "updated": "2026-12-09 15:40"}
  各メモ：{"text", "visible", "size", "color", "bg"}
"""
import json
import re
from datetime import datetime
from pathlib import Path

MAX_TEXT = 1000
SLOTS = {            # 保存名 → 画面での名前（表示する順）
    "left": "左上",
    "center": "画面中央",
    "right": "右上",
}
DEFAULT_ONE = {
    "text": "",
    "visible": True,
    "size": 32,          # 文字の大きさ（px）。収まらないときは表示画面で自動で小さくする
    "color": "#000000",
    "bg": "#fff59d",     # 付せんのような薄い黄色
}
DEFAULT_SIZE = {"left": 32, "center": 44, "right": 32}  # 中央は少し大きめ
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _default(slot):
    return {**DEFAULT_ONE, "size": DEFAULT_SIZE[slot]}


class Memo:
    def __init__(self, data_dir: Path):
        self.file = Path(data_dir) / "memo.json"

    def load(self):
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        memos = {s: _default(s) for s in SLOTS}
        if isinstance(data.get("memos"), dict):
            for s in SLOTS:
                m = data["memos"].get(s)
                if isinstance(m, dict):
                    memos[s].update({k: v for k, v in m.items() if k in DEFAULT_ONE})
        elif data.get("text"):
            # 以前の形式（1つのメモ・四隅のどこか）からの引き継ぎ：左側なら左上、それ以外は右上へ
            slot = "left" if str(data.get("position", "")).endswith("left") else "right"
            memos[slot].update({k: data[k] for k in ("text", "size", "color", "bg") if k in data})
            memos[slot]["visible"] = True
        return {"memos": memos, "updated": data.get("updated")}

    @staticmethod
    def clean_one(form, slot):
        """フォームの「<slot>_text」などを検査して1つ分を返す"""
        name = SLOTS[slot]
        g = lambda k, d=None: form.get(f"{slot}_{k}", d)
        text = str(g("text", "")).replace("\r\n", "\n").replace("\r", "\n")
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")
        if len(text) > MAX_TEXT:
            raise ValueError(f"{name}のメモが長すぎます（{MAX_TEXT}文字まで。今は{len(text)}文字）")
        try:
            size = int(g("size", DEFAULT_SIZE[slot]))
        except (TypeError, ValueError):
            raise ValueError(f"{name}のメモの文字の大きさは数字で入力してください")
        if not 12 <= size <= 160:
            raise ValueError(f"{name}のメモの文字の大きさは 12〜160 の範囲で入力してください")
        color, bg = g("color", DEFAULT_ONE["color"]), g("bg", DEFAULT_ONE["bg"])
        for c, what in ((color, "文字の色"), (bg, "背景の色")):
            if not COLOR_RE.match(str(c)):
                raise ValueError(f"{name}のメモの{what}が正しくありません")
        visible = str(g("visible", "")).lower() in ("1", "on", "true", "yes")
        return {"text": text, "visible": visible, "size": size, "color": color, "bg": bg}

    def clean(self, form):
        return {s: self.clean_one(form, s) for s in SLOTS}

    def save(self, form):
        data = {"memos": self.clean(form), "updated": datetime.now().strftime("%Y-%m-%d %H:%M")}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)
        return data
