"""
チャイム（/tools/chime/）… デスクトップ版 chimeApp.py の Web 版
------------------------------------------------
  /tools/chime/              教室のPCで全画面表示するチャイム画面（パスワードなし。個人情報は含まない）
  /tools/chime/media/<名前>  アップロードした素材（チャイム音・画像・BGM）
  /tools/chime/news.json     休憩中のニュース（表示画面が休憩のたびに取りに来る）
  /tools/chime/memo.json     表示画面の「メモ」（左上・画面中央・右上。表示画面が30秒ごとに取りに来る）
  /tools/chime/agent.json    今日から数日分のチャイム時刻（教室PCの常駐プログラム chime_agent.py が取りに来る）
  /tools/chime/agent/<名前>  常駐プログラムのダウンロード（chime_agent.zip＝Python 同梱・chime_agent.py・start_chime_agent.bat）
                             と講師PCの一式（lecture_pc.zip＝セットアップ・設定の消去・StopLecture・StartHotspot・常駐プログラム）
  /tools/chime/admin         チャイムの設定（講師用・パスワード付き）
"""
import json
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request, send_file,
                   send_from_directory, url_for)

import core
from .store import Store
from .excel_days import read_days as read_excel_days
from .memo import Memo, SLOTS as MEMO_SLOTS
from .news import News
from .today import Today
from .schedule import chimes_ahead, day_chimes
from .agent_zip import AgentZip

bp = Blueprint("chime", __name__, template_folder="templates",
               static_folder="static", static_url_path="/static")
STORE = Store(core.DATA_DIR)
TODAY = Today(core.DATA_DIR)
NEWS = News(core.DATA_DIR)
MEMO = Memo(core.DATA_DIR)
AGENT_DIR = Path(__file__).parent / "agent"
AGENT_FILES = {"chime_agent.py", "start_chime_agent.bat", "StartHotspot.ps1"}
AGENT_SEEN = Path(core.DATA_DIR) / "agent_seen.json"
AGENT_ZIP = AgentZip(core.DATA_DIR, AGENT_DIR)
AGENT_DAYS = 8          # 前日〜1週間先（サーバーと教室PCで日付がずれても困らないよう前日から）
NEWS_MAX_AGE = timedelta(minutes=10)  # 休憩のたびに新しくする（続けて開いたときは10分以内の内容を使う）
_seen_lock = threading.Lock()


def today_data():
    """「今日は何の日？」（表示しない設定のときは取りに行かない）"""
    if STORE.load()["style"].get("today_enabled", True) is False:
        return None
    return TODAY.get()


def news_data(cfg=None, max_age=None):
    """休憩中に表示するニュース（表示しない設定・取得元なしのときは取りに行かない）"""
    n = (cfg or STORE.load())["news"]
    if not n.get("enabled", True) or not n.get("feeds"):
        return None
    return NEWS.get(n["feeds"], n["words"], n["exclude"], max_age=max_age)


def load_agent_seen():
    try:
        return json.loads(AGENT_SEEN.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def mark_agent_seen(pc, version):
    """常駐プログラムが最後に取りに来た時刻を PC ごとに記録（講師用画面で動いているか確かめる）"""
    pc = re.sub(r"[^\w\-.]", "_", pc or "")[:40] or "不明"
    with _seen_lock:
        seen = load_agent_seen()
        seen[pc] = {"time": datetime.now().strftime("%Y-%m-%d %H:%M"), "version": str(version or "")[:20]}
        seen = dict(sorted(seen.items(), key=lambda kv: kv[1]["time"], reverse=True)[:20])
        AGENT_SEEN.parent.mkdir(parents=True, exist_ok=True)
        tmp = AGENT_SEEN.with_suffix(".tmp")
        tmp.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(AGENT_SEEN)


def agent_seen_list():
    """講師用画面の表示用：[{pc, time, version, ok}]（ok＝15分以内に取りに来ている）"""
    now = datetime.now()
    out = []
    for pc, v in load_agent_seen().items():
        try:
            ok = now - datetime.strptime(v["time"], "%Y-%m-%d %H:%M") <= timedelta(minutes=15)
        except (KeyError, ValueError):
            ok = False
        out.append({"pc": pc, "time": v.get("time", ""), "version": v.get("version", ""), "ok": ok})
    return out


@bp.route("/")
def index():
    return render_template("chime/chime.html", plan_json=core.plan_json_for_page(),
                           chime_json=core.to_page_json(STORE.load()), today_json=core.to_page_json(today_data()),
                           news_json=core.to_page_json(news_data()),
                           memo_json=core.to_page_json(memo_for_display()))


def memo_for_display():
    """表示画面に渡すメモ。プログラムの版（app_v）も付け、更新後に開いたままの表示画面を読み込み直させる"""
    # active_today：今日チャイムを鳴らす日か。講師用画面で「チャイムなし」を切り替えたら、開いている表示画面を読み込み直させる
    active = day_chimes(STORE.load(), core.load_plan(), date.today().isoformat())["active"]
    return dict(MEMO.load(), app_v=current_app.jinja_env.globals.get("v", ""), active_today=active)


@bp.route("/memo.json")
def memo_json():
    """表示画面の「メモ」（表示画面が30秒ごとに取りに来る。講師用画面で保存するとすぐ変わる）"""
    return jsonify(memo_for_display()), 200, {"Cache-Control": "no-store"}


@bp.route("/news.json")
def news_json():
    """休憩中のニュース（表示画面が休憩の時刻になるたびに取りに来る。10分より古ければ取り直す）"""
    data = news_data(max_age=NEWS_MAX_AGE) or {"items": [], "fetched": ""}
    return jsonify({"items": data.get("items", []), "fetched": data.get("fetched", "")}), 200, {"Cache-Control": "no-store"}


@bp.route("/agent.json")
def agent_json():
    """教室PCの常駐プログラム用：チャイム音と、前日から1週間先までのチャイム時刻"""
    cfg = STORE.load()
    plan = core.load_plan()
    snd = None
    if cfg.get("chime_sound"):
        p = STORE.media_dir / cfg["chime_sound"]
        if p.is_file():
            st = p.stat()
            snd = {"name": p.name, "url": url_for("chime.media", name=p.name, _external=True),
                   "size": st.st_size, "mtime": int(st.st_mtime)}
    try:
        mark_agent_seen(request.args.get("pc", ""), request.args.get("v", ""))
    except OSError:
        pass  # 記録に失敗しても時刻は返す
    data = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "config_updated": cfg.get("updated"),
        "plan_updated": (plan or {}).get("updated"),
        "chime_sound": snd,
        "days": chimes_ahead(cfg, plan, date.today() - timedelta(days=1), AGENT_DAYS),
    }
    return jsonify(data), 200, {"Cache-Control": "no-store"}


@bp.route("/active.json")
def active_json():
    """今日チャイムを鳴らす日（＝講義のある日）か。講師用PCのログイン時のスクリプト（StartHotspot.ps1）が、
    講義のない日にホットスポットと iProjection を起動しないために問い合わせる"""
    iso = date.today().isoformat()
    d = day_chimes(STORE.load(), core.load_plan(), iso)
    return jsonify({"date": iso, "active": d["active"], "off": d["off"], "content": d["content"]}), 200, {"Cache-Control": "no-store"}


@bp.route("/agent/<name>")
def agent_download(name):
    """常駐プログラム・講師PCの一式のダウンロード（教室PCでこの画面から保存できるように）"""
    if name in ("chime_agent.zip", "lecture_pc.zip"):
        try:
            path = AGENT_ZIP.build(name[:-4])
        except Exception as e:
            return Response("Python 同梱の zip を用意できませんでした"
                            f"（{type(e).__name__}: {e}）。\n"
                            "サーバーから www.python.org に接続できるか確認してください。"
                            "急ぐ場合は、チャイムの設定画面の「個別のファイル」から chime_agent.py と "
                            "start_chime_agent.bat を保存し、教室のPCに Python をインストールして使ってください。",
                            503, mimetype="text/plain")
        return send_file(path, as_attachment=True, download_name=name, max_age=0)
    if name not in AGENT_FILES:
        abort(404)
    return send_from_directory(AGENT_DIR, name, as_attachment=True, max_age=0)


@bp.route("/manifest.webmanifest")
def manifest():
    """アプリとしてインストールするための情報（名前・アイコン・開く画面）。/tools/ の下でも手元でも正しいURLになるよう url_for で作る"""
    start = url_for("chime.index")
    data = {
        "id": start,
        "name": "チャイム",
        "short_name": "チャイム",
        "description": "教室のPCで表示する時計とチャイム（授業用ツール）",
        "lang": "ja",
        "start_url": start,
        "scope": start,
        "display": "standalone",  # アドレスバー・タブのない専用ウィンドウ（タスクバーは残る）
        "background_color": "#000000",
        "theme_color": "#1c3f94",
        "icons": [
            {"src": url_for("static", filename="icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": url_for("static", filename="icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
        ],
    }
    return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json",
                    headers={"Cache-Control": "no-cache"})


@bp.route("/media/<path:name>")
def media(name):
    return send_from_directory(STORE.media_dir, Store.safe_name(name), max_age=3600)


def render_admin(message="", status=200, memo_draft=None):
    AGENT_ZIP.prewarm()  # 常駐プログラムの zip を裏で用意しておく
    media = STORE.list_media()
    today = today_data()
    news = news_data()
    return render_template("chime/admin.html", message=message,
                           plan_json=core.plan_json_for_page(),
                           chime_json=core.to_page_json(STORE.load()),
                           media_json=core.to_page_json(media),
                           media=media, usage=STORE.usage(),
                           today=today, today_json=core.to_page_json(today),
                           news=news, news_json=core.to_page_json(news),
                           agents=agent_seen_list(),
                           memo=memo_draft or MEMO.load(), memo_json=core.to_page_json(MEMO.load()),
                           memo_slots=MEMO_SLOTS,
                           cfg_news=STORE.load()["news"]), status


def back(msg):
    # 再読み込みで二重送信しないよう、保存後は GET に切り替える
    return redirect(url_for("chime.admin", msg=msg), code=303)


@bp.route("/admin", methods=["GET"])
def admin():
    core.require_admin()
    return render_admin(request.args.get("msg", ""))


@bp.route("/admin", methods=["POST"])
def admin_save():
    core.require_admin_post()
    try:
        data = STORE.save(json.loads(request.form.get("chime", "")))
    except (ValueError, TypeError, AttributeError) as e:
        return render_admin(f"保存できませんでした：{e}", 400)
    return back(f"{data['updated']} に保存しました")


@bp.route("/admin/memo", methods=["POST"])
def admin_memo_save():
    """3つのメモ（左上・画面中央・右上）をまとめて保存する（ほかの設定とは別。表示画面には30秒以内に反映）"""
    core.require_admin_post()
    form = request.form.to_dict()
    try:
        m = MEMO.save(form)
    except ValueError as e:
        # 入力した内容を消さずに表示し直す（保存はしていない）
        draft = {"memos": {}, "updated": MEMO.load().get("updated")}
        for slot in MEMO_SLOTS:
            g = lambda k, d="": form.get(f"{slot}_{k}", d)
            draft["memos"][slot] = {"text": g("text"), "visible": bool(g("visible")), "size": g("size", "32"),
                                    "color": g("color", "#000000"), "bg": g("bg", "#fff59d")}
        return render_admin(f"メモを保存できませんでした：{e}", 400, memo_draft=draft)
    shown = [MEMO_SLOTS[k] for k, v in m["memos"].items() if v["visible"] and v["text"]]
    what = "表示中：" + "・".join(shown) if shown else "表示するメモはありません"
    return back(f"{m['updated']} にメモを保存しました（{what}。表示画面には30秒以内に反映されます）")


@bp.route("/admin/upload", methods=["POST"])
def admin_upload():
    core.require_admin_post()
    names, errors = [], []
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        try:
            names.append(STORE.add_media(f))
        except ValueError as e:
            errors.append(str(e))
    msg = "　".join(([("アップロードしました：" + "、".join(names))] if names else []) + errors)
    return back(msg or "ファイルが選ばれていません")


@bp.route("/admin/excel_days", methods=["POST"])
def admin_excel_days():
    """日程Excel（日程予定.xlsx）の「月日」「テキスト」「ツール」を読んで返す。保存はしない
    （管理画面の「日ごとの上書き」の欄に入れ、講師が確かめてから「保存する」で保存する）"""
    core.require_admin_post()
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "ファイルが選ばれていません"}), 400
    try:
        days = read_excel_days(f)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"days": days})


@bp.route("/admin/today", methods=["POST"])
def admin_today_refresh():
    """「今日は何の日？」を Wikipedia から取り直す"""
    core.require_admin_post()
    d = TODAY.refresh(date.today())
    if d.get("error"):
        return back(f"「今日は何の日？」を取得できませんでした（{d['error']}）")
    return back(f"「今日は何の日？」を取得しました（記念日 {len(d['anniversaries'])} 件・IT関連 {len(d['it_events'])} 件）")


@bp.route("/admin/news", methods=["POST"])
def admin_news_refresh():
    """ニュースを取り直す（保存済みの設定の取得元・語句で）"""
    core.require_admin_post()
    n = STORE.load()["news"]
    d = NEWS.refresh(n["feeds"], n["words"], n["exclude"])
    msg = f"ニュースを取得しました（{len(d.get('items', []))} 件）"
    if d.get("errors"):
        msg += "。取得できなかった取得元：" + "／".join(d["errors"])
    return back(msg)


@bp.route("/admin/delete", methods=["POST"])
def admin_delete():
    core.require_admin_post()
    name = request.form.get("name", "")
    try:
        STORE.delete_media(name)
        msg = f"削除しました：{name}"
    except ValueError as e:
        msg = str(e)
    return back(msg)
