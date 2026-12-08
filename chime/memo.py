"""
チャイム表示画面の「メモ」
------------------------------------------------
・講師用のチャイム設定で自由に書き換えられるメモ（例：「14時から避難訓練」「課題の提出は金曜まで」）
・チャイムの設定（chime.json）とは別の DATA_DIR/memo.json に保存する
  （メモだけをすぐ保存できるように。ほかの設定の「保存前の変更」に影響しない）
・表示画面は /tools/chime/memo.json を30秒ごとに取りに来るので、教室PCを操作しなくても反映される
・文字だけを扱う（HTML は使えない）。表示画面では textContent で表示する
"""
import json
import re
from datetime import datetime
from pathlib import Path

MAX_TEXT = 1000
POSITIONS = {
    "top-right": "右上",
    "top-left": "左上",
    "bottom-right": "右下",
    "bottom-left": "左下",
}
DEFAULT_MEMO = {
    "text": "",
    "size": 32,                 # 文字の大きさ（px）。収まらないときは表示画面で自動で小さくする
    "position": "top-right",    # 時計（上の中央）や「今日は何の日？」「ニュース」（下半分）と重なりにくい場所
    "color": "#000000",
    "bg": "#fff59d",            # 付せんのような薄い黄色
    "updated": None,
}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class Memo:
    def __init__(self, data_dir: Path):
        self.file = Path(data_dir) / "memo.json"

    def load(self):
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        return {**DEFAULT_MEMO, **{k: v for k, v in data.items() if k in DEFAULT_MEMO}}

    @staticmethod
    def clean(form):
        text = str(form.get("text", "")).replace("\r\n", "\n").replace("\r", "\n")
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")
        if len(text) > MAX_TEXT:
            raise ValueError(f"メモが長すぎます（{MAX_TEXT}文字まで。今は{len(text)}文字）")
        try:
            size = int(form.get("size", DEFAULT_MEMO["size"]))
        except (TypeError, ValueError):
            raise ValueError("メモの文字の大きさは数字で入力してください")
        if not 12 <= size <= 120:
            raise ValueError("メモの文字の大きさは 12〜120 の範囲で入力してください")
        pos = form.get("position", DEFAULT_MEMO["position"])
        if pos not in POSITIONS:
            pos = DEFAULT_MEMO["position"]
        color = form.get("color", DEFAULT_MEMO["color"])
        bg = form.get("bg", DEFAULT_MEMO["bg"])
        for c, what in ((color, "文字の色"), (bg, "背景の色")):
            if not COLOR_RE.match(str(c)):
                raise ValueError(f"メモの{what}が正しくありません")
        return {"text": text, "size": size, "position": pos, "color": color, "bg": bg}

    def save(self, form):
        data = self.clean(form)
        data["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)
        return data
