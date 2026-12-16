"""
その日にチャイムを鳴らす時刻の計算（教室PCの常駐プログラム chime_agent.py に渡す）
------------------------------------------------
表示画面（static/chime.js・chime_common.js）と同じ決まりで計算します。
  ・チャイム時刻の設定が空なら、時間割表から作る（defaultSchedule と同じ）
  ・日別計画表が登録されていれば、訓練日だけ鳴らす（isTrainingDay と同じ）
  ・「日ごとの上書き」で「チャイムなし（講義なし）」にした日は鳴らさない（isOffDay と同じ）
片方の決まりを変えたときは、もう片方も合わせて変えてください。
"""
import re
from datetime import date, timedelta


def to_min(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def is_training_day(day):
    """時間のある日、または「入校式(2H)」のように時間が書かれている日"""
    return bool(day) and (day.get("hours", 0) > 0 or bool(re.search(r"\dH", day.get("content", ""))))


def is_off_day(cfg, iso):
    """「日ごとの上書き」で「チャイムなし（講義なし）」にした日か"""
    return (((cfg or {}).get("days") or {}).get(iso) or {}).get("off") is True


def default_schedule(timetable):
    """時間割表からチャイム時刻表の初期値を作る（chime_common.js の defaultSchedule と同じ）"""
    rows = sorted(timetable or [], key=lambda r: r["start"])
    out = {}

    def add(t, text):
        out.setdefault(t, {"time": t, "chime": True, "text": text})

    for i, r in enumerate(rows):
        add(r["start"], r["label"])
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if nxt is None:
            add(r["end"], "本日の訓練は終了しました")
        elif nxt["start"] != r["end"]:
            add(r["end"], "昼休み" if to_min(nxt["start"]) - to_min(r["end"]) >= 30 else "休憩")
    return [out[k] for k in sorted(out)]


def day_chimes(cfg, plan, iso):
    """その日の {iso, active, content, chimes:[{time, text}]}（chimes はチャイム音を鳴らす時刻だけ）"""
    days = (plan or {}).get("days") or []
    registered = len(days) > 0
    today = next((d for d in days if d.get("iso") == iso), None)
    off = is_off_day(cfg, iso)
    active = not off and ((not registered) or cfg.get("training_days_only") is False or is_training_day(today))
    schedule = cfg.get("schedule") or default_schedule((plan or {}).get("timetable"))
    chimes = [{"time": e["time"], "text": e.get("text", "")}
              for e in sorted(schedule, key=lambda e: e["time"]) if e.get("chime", True) is not False]
    return {"iso": iso, "active": active, "off": off, "content": (today or {}).get("content", ""),
            "chimes": chimes if active else []}


def chimes_ahead(cfg, plan, start: date, n_days: int):
    """今日から n_days 日分（サーバーに接続できない日が続いても、教室PCが手元の控えで鳴らせるように）"""
    return [day_chimes(cfg, plan, (start + timedelta(days=i)).isoformat()) for i in range(n_days)]
