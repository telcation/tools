"""
チャイムの常駐プログラム（教室のPC用・Windows）
------------------------------------------------
チャイム音だけを、ブラウザを使わずに鳴らします。表示の切り替えとBGMは、これまでどおりチャイムのアプリ（Edge）です。
ブラウザは、ウィンドウが隠れたり最小化されたりすると省電力のためにタイマーを遅らせ、自動再生も制限するため、
チャイムが鳴らないことがありました。このプログラムはその影響を受けません。

  ・5分ごとにサーバー（/tools/chime/agent.json）から、チャイム音と1週間先までのチャイム時刻を取得して手元に控える
    （サーバーにつながらないときは、控えの時刻と音で鳴らす）
  ・時刻の判定は1秒ごと。スリープなどで止まっていても、遅れが3分以内なら鳴らす（それより遅れたら鳴らさずに記録だけ）
  ・チャイム音は Windows の機能（MCI）で鳴らす。鳴らせないときは標準の電子音（キンコンカンコン）で鳴らす
  ・訓練のある時間帯（最初のチャイムの15分前〜最後のチャイムの5分後）は、PC と画面がスリープしないようにする
  ・鳴らした記録・失敗の記録は、このファイルと同じフォルダの chime_agent.log に残す

使い方（Python 3.8 以降。追加のライブラリは不要）
  start_chime_agent.bat           画面を出さずに常駐（ログイン時に自動起動するときは、shell:startup にショートカットを置く）
  start_chime_agent.bat test      今すぐ1回チャイム音を鳴らす（音量・スピーカーの確認）
  start_chime_agent.bat list      今日のチャイム時刻を表示する
  py chime_agent.py --url URL     取得先を変えるとき（手元の PyCharm で動かしているサーバーで試すときなど）
"""
import argparse
import ctypes
import json
import logging
import logging.handlers
import math
import os
import socket
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request
import wave
from datetime import date, datetime, timedelta
from pathlib import Path

VERSION = "2026.11.26"
DEFAULT_URL = "https://telcation.f5.si/tools/chime/agent.json"
FETCH_EVERY = timedelta(minutes=5)    # 設定を取りに行く間隔
GRACE = timedelta(minutes=3)          # これより遅れたら鳴らさない（スリープ明けに古いチャイムが鳴らないように）
AWAKE_BEFORE = timedelta(minutes=15)  # 最初のチャイムの何分前からスリープさせないか
AWAKE_AFTER = timedelta(minutes=5)    # 最後のチャイムの何分後までスリープさせないか
LOCK_PORT = 50123                     # 二重起動の防止に使う（このPCの中だけで使う番号）

BASE = Path(__file__).resolve().parent
CACHE = BASE / "chime_agent_data"
CACHE_JSON = CACHE / "agent.json"
SOUND_META = CACHE / "sound.json"
SYNTH_WAV = CACHE / "standard_chime.wav"
LOG_FILE = BASE / "chime_agent.log"
IS_WINDOWS = sys.platform == "win32"

log = logging.getLogger("chime_agent")


def setup_log(console):
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if console and sys.stdout:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)


# ---------------- 保存（書きかけのファイルが残らないよう、別名で書いてから置き換える） ----------------
def write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def read_json(path: Path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return fallback


# ---------------- サーバーから取得 ----------------
class Source:
    def __init__(self, url):
        self.url = url
        self.lock = threading.Lock()
        self.data = read_json(CACHE_JSON)       # 前回の控え（起動直後にサーバーにつながらなくても鳴らせる）
        self.sound_path = self._cached_sound()
        self.failing = False

    def _cached_sound(self):
        meta = read_json(SOUND_META) or {}
        p = CACHE / meta["file"] if meta.get("file") else None
        return p if p and p.is_file() else None

    def fetch(self):
        q = urllib.parse.urlencode({"pc": os.environ.get("COMPUTERNAME") or socket.gethostname(), "v": VERSION})
        req = urllib.request.Request(f"{self.url}?{q}", headers={"User-Agent": f"chime_agent/{VERSION}"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read()
            data = json.loads(body.decode("utf-8"))
            if not isinstance(data.get("days"), list):
                raise ValueError("形式が正しくありません")
            self._update_sound(data.get("chime_sound"))
        except Exception as e:  # つながらないときは前回の控えのまま
            if not self.failing:
                log.warning("サーバーから取得できませんでした（前回の控えで鳴らします）：%s: %s", type(e).__name__, e)
            self.failing = True
            return False
        with self.lock:
            old = self.data
            self.data = data
        write_atomic(CACHE_JSON, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        if self.failing or old is None or _sig(old) != _sig(data):
            today = day_of(data, date.today())
            n = len(today["chimes"]) if today else 0
            log.info("取得しました（設定 %s・日別計画表 %s・今日のチャイム %d 回）",
                     data.get("config_updated") or "－", data.get("plan_updated") or "－", n)
        self.failing = False
        return True

    def _update_sound(self, snd):
        """チャイム音の素材が変わったときだけダウンロードする（空＝標準の電子音）"""
        meta = read_json(SOUND_META) or {}
        if not snd:
            if meta.get("name"):
                log.info("チャイム音：標準の電子音にしました")
            write_atomic(SOUND_META, b"{}")
            self.sound_path = None
            return
        key = {"name": snd["name"], "size": snd.get("size"), "mtime": snd.get("mtime")}
        if all(meta.get(k) == v for k, v in key.items()) and self._cached_sound():
            return
        ext = Path(snd["name"]).suffix.lower() or ".wav"
        fname = f"chime{ext}"
        req = urllib.request.Request(snd["url"], headers={"User-Agent": f"chime_agent/{VERSION}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
        if snd.get("size") and len(body) != snd["size"]:
            raise ValueError("チャイム音を最後までダウンロードできませんでした")
        self._close_mci()  # 再生中・開いたままのファイルを置き換えないように
        write_atomic(CACHE / fname, body)
        write_atomic(SOUND_META, json.dumps({**key, "file": fname}, ensure_ascii=False).encode("utf-8"))
        self.sound_path = CACHE / fname
        log.info("チャイム音をダウンロードしました：%s（%d バイト）", snd["name"], len(body))

    @staticmethod
    def _close_mci():
        if IS_WINDOWS:
            ctypes.windll.winmm.mciSendStringW("close all", None, 0, None)

    def snapshot(self):
        with self.lock:
            return self.data, self.sound_path


def _sig(d):
    return json.dumps([d.get("config_updated"), d.get("plan_updated"), d.get("chime_sound"), d.get("days")],
                      ensure_ascii=False, sort_keys=True)


def day_of(data, d: date):
    for day in (data or {}).get("days", []):
        if day.get("iso") == d.isoformat():
            return day
    return None


def chime_times(data, d: date):
    """その日のチャイム [(datetime, 表示文字)]"""
    day = day_of(data, d)
    if not day:
        return []
    out = []
    for c in day.get("chimes", []):
        try:
            h, m = map(int, c["time"].split(":"))
            out.append((datetime(d.year, d.month, d.day, h, m), c.get("text", "")))
        except (KeyError, ValueError):
            continue
    return sorted(out)


# ---------------- 音 ----------------
def make_standard_chime(path: Path):
    """標準の電子音（表示画面の synthChime と同じキンコンカンコン）を WAV で作る"""
    rate, step, ring = 22050, 0.62, 1.6
    notes = [659.3, 523.3, 587.3, 392.0, 392.0, 587.3, 659.3, 523.3]
    total = int(rate * (len(notes) * step + ring))
    buf = [0.0] * total
    for i, f in enumerate(notes):
        start = int(rate * i * step)
        for n in range(int(rate * ring)):
            if start + n >= total:
                break
            t = n / rate
            env = min(1.0, t / 0.02) * math.exp(-t * 4.0)
            buf[start + n] += 0.45 * env * math.sin(2 * math.pi * f * t)
    peak = max(1.0, max(abs(x) for x in buf))
    frames = b"".join(struct.pack("<h", int(32000 * x / peak)) for x in buf)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def play_mci(path: Path):
    """mp3 / wav / m4a などを Windows の MCI で最後まで鳴らす（鳴らせたら True）"""
    mci = ctypes.windll.winmm.mciSendStringW
    alias = f"chime{threading.get_ident()}"
    err = mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
    if err:
        return False
    try:
        return mci(f"play {alias} wait", None, 0, None) == 0
    finally:
        mci(f"close {alias}", None, 0, None)


def play_wav(path: Path):
    import winsound
    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    return True


_play_lock = threading.Lock()


def play_chime(sound_path):
    """チャイム音を鳴らす。素材を鳴らせないときは標準の電子音。どれも鳴らせないときは記録して False"""
    with _play_lock:
        if not IS_WINDOWS:
            log.info("（Windows 以外のため音は鳴らしません：%s）", sound_path or "標準の電子音")
            return True
        if sound_path:
            try:
                if play_mci(sound_path):
                    return True
                if sound_path.suffix.lower() == ".wav" and play_wav(sound_path):
                    return True
                log.warning("チャイム音「%s」を鳴らせませんでした。標準の電子音で鳴らします", sound_path.name)
            except Exception as e:
                log.warning("チャイム音を鳴らせませんでした（%s）。標準の電子音で鳴らします", e)
        try:
            if not SYNTH_WAV.is_file():
                make_standard_chime(SYNTH_WAV)
            return play_wav(SYNTH_WAV)
        except Exception as e:
            log.error("標準の電子音も鳴らせませんでした：%s（スピーカー・音量・出力先を確認してください）", e)
            return False


# ---------------- スリープさせない ----------------
ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
_awake = None


def keep_awake(on):
    global _awake
    if not IS_WINDOWS or on == _awake:
        return
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flags)
    _awake = on
    log.info("訓練の時間帯のため、PC と画面をスリープさせません" if on else "スリープの抑止を終了しました")


# ---------------- 本体 ----------------
def single_instance():
    """同じPCで2つ動いて二重に鳴らないようにする（動いていれば None）"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def ring(sound, hhmm, text, late):
    ok = play_chime(sound)
    log.info("%s %s：%s%s", hhmm, text, "鳴らしました" if ok else "鳴らせませんでした",
             f"（{int(late.total_seconds())} 秒遅れ）" if late > timedelta(seconds=5) else "")


def run(src: Source):
    fired = set()            # 鳴らした（または遅れすぎて見送った）チャイム
    last_fetch = datetime.min
    last = datetime.now()    # 起動した時刻より前のチャイムは鳴らさない
    fetching = threading.Event()

    def fetch_bg():
        try:
            src.fetch()
        finally:
            fetching.clear()

    log.info("起動しました（%s・取得先 %s）", VERSION, src.url)
    while True:
        try:
            now = datetime.now()
            if now - last > timedelta(seconds=10):
                log.info("%d 秒止まっていました（スリープなど）", (now - last).total_seconds())
            if now - last_fetch >= FETCH_EVERY or now.date() != last.date():
                if not fetching.is_set():
                    fetching.set()
                    last_fetch = now
                    threading.Thread(target=fetch_bg, daemon=True).start()

            data, sound = src.snapshot()
            times = chime_times(data, now.date())
            if data and not day_of(data, now.date()):
                if (now.date().isoformat(), "nodata") not in fired:
                    fired.add((now.date().isoformat(), "nodata"))
                    log.warning("手元の控えに今日の日程がありません（1週間以上サーバーにつながっていません）")

            for at, text in times:
                key = (at.date().isoformat(), at.strftime("%H:%M"))
                if key in fired or not (last < at <= now):
                    continue
                fired.add(key)
                late = now - at
                if late > GRACE:
                    log.warning("%s %s：%d 分遅れたため鳴らしませんでした", key[1], text, late.total_seconds() // 60)
                    continue
                # 鳴らしている間も時刻の判定を続けられるよう、別のスレッドで鳴らす
                threading.Thread(target=ring, args=(sound, key[1], text, late), daemon=True).start()

            keep_awake(bool(times) and times[0][0] - AWAKE_BEFORE <= now <= times[-1][0] + AWAKE_AFTER)
            # 前日以前の記録は消す
            fired = {k for k in fired if k[0] >= (now.date() - timedelta(days=1)).isoformat()}
            last = now
        except Exception:  # 想定外の失敗でも止まらずに続ける
            log.exception("想定外のエラー（続けて動きます）")
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description="チャイムの常駐プログラム")
    ap.add_argument("--url", default=os.environ.get("CHIME_AGENT_URL", DEFAULT_URL), help="agent.json の URL")
    ap.add_argument("--test", action="store_true", help="今すぐ1回チャイム音を鳴らす")
    ap.add_argument("--list", action="store_true", help="今日のチャイム時刻を表示する")
    args = ap.parse_args()
    setup_log(console=args.test or args.list)
    src = Source(args.url)

    if args.test or args.list:
        src.fetch()
        data, sound = src.snapshot()
        if args.list:
            day = day_of(data, date.today())
            print(f"{date.today()}：{(day or {}).get('content') or '（日別計画表にない日）'}")
            if not day or not day.get("active"):
                print("今日はチャイムを鳴らさない日です")
            for at, text in chime_times(data, date.today()):
                print(f"  {at:%H:%M}  {text}")
        if args.test:
            log.info("テスト：チャイム音を鳴らします（%s）", sound.name if sound else "標準の電子音")
            log.info("テスト：%s", "鳴らしました" if play_chime(sound) else "鳴らせませんでした")
        return

    lock = single_instance()
    if lock is None:
        log.info("すでに起動しているため終了します")
        return
    try:
        run(src)
    finally:
        keep_awake(False)


if __name__ == "__main__":
    main()
