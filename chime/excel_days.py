"""
日程Excel（デスクトップ版の「日程予定.xlsx」）から、日ごとの「テキスト」「ツール」を取り出す
-------------------------------------------------------------------------------------------
・「日程」シート（なければ最初のシート）で、「月日」と書かれた行を見出しとして探し、
  「月日」「種別」「テキスト」「ツール」の列だけを読む（ほかの列・講師名などは読まない）
・「種別」の列があれば、種別が空の日を「講義のない日（チャイムなし）」とする（off: True）
・ファイルはサーバーに保存しない（読み取った結果を管理画面に返すだけ）
・追加のライブラリを入れなくて済むよう、xlsx（zip ＋ XML）を Python の標準機能だけで読む
"""
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

MAX_FILE = 5 * 1024 * 1024          # アップロードは 5MB まで
MAX_UNZIPPED = 50 * 1024 * 1024     # 展開後の合計も制限（極端に膨らむファイル対策）
MAX_TEXT = 80                       # 日ごとの上書きの文字数の上限（store.py と同じ）

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
EXCEL_EPOCH = date(1899, 12, 30)    # Excel の日付シリアル値の起点


def _col_index(ref):
    """'B12' → 1（A=0）"""
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _text_of(el):
    """<si> や <is> の中の文字（ふりがな <rPh> は除く）"""
    parts = [el.find("m:t", NS)] + [r.find("m:t", NS) for r in el.findall("m:r", NS)]
    return "".join(t.text or "" for t in parts if t is not None)


def _read_rows(z):
    names = set(z.namelist())
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    sheets = wb.findall("m:sheets/m:sheet", NS)
    if not sheets:
        raise ValueError("シートが見つかりません")
    sheet = next((s for s in sheets if s.get("name") == "日程"), sheets[0])
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = next((r.get("Target") for r in rels.iter(PKG_REL) if r.get("Id") == sheet.get(REL_NS)), None)
    if not target:
        raise ValueError("シートの中身が見つかりません")
    path = target.lstrip("/") if target.startswith("/") else "xl/" + target
    if path not in names:
        raise ValueError("シートの中身が見つかりません")

    shared = []
    if "xl/sharedStrings.xml" in names:
        shared = [_text_of(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)]

    rows = []
    for row in ET.fromstring(z.read(path)).iter(f"{{{NS['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            ref, t = c.get("r", ""), c.get("t", "n")
            v = c.find("m:v", NS)
            if t == "s" and v is not None:
                val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
            elif t == "inlineStr":
                is_ = c.find("m:is", NS)
                val = _text_of(is_) if is_ is not None else ""
            elif v is not None and v.text is not None:
                val = v.text if t in ("str", "e", "b") else _num(v.text)
            else:
                continue
            if ref:
                cells[_col_index(ref)] = val
        rows.append(cells)
    return rows


def _num(s):
    try:
        return float(s)
    except ValueError:
        return s


def _to_date(v, year_hint):
    """セルの値を日付に。Excel の日付（シリアル値）・「2026/12/14」・「12/14」に対応"""
    if isinstance(v, float):
        if 20000 < v < 80000:  # 1954〜2119年の範囲だけを日付とみなす
            return EXCEL_EPOCH + timedelta(days=int(v))
        return None
    s = str(v).strip()
    m = re.match(r"^(\d{4})[/\-.年](\d{1,2})[/\-.月](\d{1,2})日?$", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"^(\d{1,2})[/月](\d{1,2})日?$", s)
    if m and year_hint:
        return date(year_hint, int(m[1]), int(m[2]))
    return None


def _clean(v):
    if v is None or isinstance(v, float) and v != v:
        return ""
    if isinstance(v, float):
        v = int(v) if v.is_integer() else v
    return re.sub(r"\s+", " ", str(v)).strip()[:MAX_TEXT]


def read_days(file_storage):
    """アップロードされた xlsx から {"2026-12-14": {"text": ..., "tool": ...}, ...} を返す"""
    data = file_storage.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("ファイルが大きすぎます（5MBまで）")
    if not data[:2] == b"PK":
        raise ValueError("Excel ファイル（.xlsx）を選んでください（古い .xls は、Excel で .xlsx として保存し直してください）")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise ValueError("ファイルの中身が大きすぎます")
            rows = _read_rows(z)
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        raise ValueError("Excel ファイル（.xlsx）として読めませんでした")

    head_i = next((i for i, r in enumerate(rows) if any(str(v).strip() == "月日" for v in r.values())), None)
    if head_i is None:
        raise ValueError("「月日」と書かれた見出しの行が見つかりません")
    head = {str(v).strip(): c for c, v in rows[head_i].items()}
    missing = [k for k in ("月日", "テキスト", "ツール") if k not in head]
    if missing:
        raise ValueError("見出しに「" + "」「".join(missing) + "」の列がありません")

    kind_col = head.get("種別")
    out, year_hint = {}, None
    for r in rows[head_i + 1:]:
        d = _to_date(r.get(head["月日"]), year_hint)
        if not d:
            continue
        year_hint = d.year
        text, tool = _clean(r.get(head["テキスト"])), _clean(r.get(head["ツール"]))
        row = {"text": text, "tool": tool}
        if kind_col is not None:
            row["off"] = not _clean(r.get(kind_col))  # 種別が空 → 講義のない日
        elif not (text or tool):
            continue
        out.setdefault(d.isoformat(), row)  # 同じ日が2回あれば最初の行
    if not any(v["text"] or v["tool"] for v in out.values()):
        raise ValueError("「テキスト」「ツール」が書かれた日がありません")
    return out
