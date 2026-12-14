"""
Java・Python 関連のニュース（休憩中の画面に表示）
------------------------------------------------
・設定した RSS / Atom フィードをサーバーが取得し、タイトルに Java・Python 関連の語句を含む記事だけを選びます
・DATA_DIR/news.json に保存し、3時間たったら取り直します。取得に失敗したときは前回の内容を使います
・チャイム表示画面には、開いたときの内容をページに埋め込んで配ります。そのうえで、休憩の時刻になるたびに
  表示画面が /tools/chime/news.json を取りに来ます（このときは10分より古ければ取り直す）
"""
import hashlib
import json
import re
import threading
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

USER_AGENT = "tools-chime/1.0 (https://github.com/telcation/tools)"
REFRESH_HOURS = 3
KEEP = 20  # 保存しておく件数（表示はこのうち設定の件数）

DEFAULT_FEEDS = [
    # Google ニュース（日本語）の検索結果
    "https://news.google.com/rss/search?q=(Java+OR+Python)+(%E3%83%97%E3%83%AD%E3%82%B0%E3%83%A9%E3%83%9F%E3%83%B3%E3%82%B0+OR+%E9%96%8B%E7%99%BA+OR+%E3%82%A8%E3%83%B3%E3%82%B8%E3%83%8B%E3%82%A2)&hl=ja&gl=JP&ceid=JP:ja",
    "https://www.publickey1.jp/atom.xml",              # Publickey
    "https://rss.itmedia.co.jp/rss/2.0/ait.xml",       # ＠IT
]
DEFAULT_WORDS = ["Java", "Python", "JDK", "OpenJDK", "Jakarta EE", "Spring Boot", "Spring Framework",
                 "Django", "Flask", "FastAPI", "PyCharm", "IntelliJ", "pip", "NumPy", "pandas", "Jupyter"]
# これを含む記事は選ばない（「ジャワ島（Java）のコーヒー」などの誤り防止）
DEFAULT_EXCLUDE = ["ジャワ", "コーヒー", "珈琲", "ニシキヘビ", "パイソン（ヘビ）"]

ATOM = "{http://www.w3.org/2005/Atom}"


def _words_re(words):
    parts = []
    for w in words:
        w = w.strip()
        if not w:
            continue
        # 英字の語は前後が英字でないときだけ一致（「JavaScript」を Java と数えない）
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9 .+#-]*", w):
            parts.append(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])")
        else:
            parts.append(re.escape(w))
    return re.compile("|".join(parts), re.I) if parts else None


def _date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)  # RSS（例：Tue, 17 Nov 2026 01:23:45 GMT）
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # Atom（例：2026-11-17T01:23:45Z）
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def _clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


def parse_feed(xml_bytes, feed_url=""):
    """RSS 2.0 / Atom を読み、[{title, source, date(ISO), link}] を返す"""
    root = ET.fromstring(xml_bytes)
    items = []
    if root.tag.endswith("rss") or root.find("channel") is not None:
        ch = root.find("channel")
        site = _clean(ch.findtext("title")) if ch is not None else ""
        for it in (ch.findall("item") if ch is not None else []):
            title = _clean(it.findtext("title"))
            src = _clean(it.findtext("source")) or site
            # Google ニュースのタイトルは「見出し - 媒体名」の形
            m = re.match(r"^(.*)\s+-\s+([^-]{1,40})$", title)
            if m and "news.google." in feed_url:
                title, src = m.group(1).strip(), m.group(2).strip()
            items.append({"title": title, "source": src, "date": _date(it.findtext("pubDate")),
                          "link": (it.findtext("link") or "").strip()})
    elif root.tag == ATOM + "feed":
        site = _clean(root.findtext(ATOM + "title"))
        for e in root.findall(ATOM + "entry"):
            link = e.find(ATOM + "link")
            items.append({"title": _clean(e.findtext(ATOM + "title")), "source": site,
                          "date": _date(e.findtext(ATOM + "updated") or e.findtext(ATOM + "published")),
                          "link": link.get("href", "") if link is not None else ""})
    return [i for i in items if i["title"]]


# ---------------- 同じニュースの重複を除く ----------------
# 同じ発表を複数の媒体が書くと、見出しが少しずつ違う記事が並ぶ（「Java 25 正式リリース」
# 「JDK 25がリリース、LTS版…」「Oracle、Java 25を正式リリース」など）。次の考え方で「同じニュース」とみなし、
# いちばん新しい1件だけを残す
#  ・見出しの文字の並び（2文字ずつ）がよく重なる（媒体名・【速報】などは除いて比べる）
#  ・または、話題の語（Java・Python など）とバージョンなどの数字が共通で、文字の並びもある程度重なる
#  ・または、「レガシー」「ピュア」のような特徴のある語（カタカナ・漢字・英数字が3文字以上続く部分）を
#    2語以上共有し、文字の並びも少し重なる（同じ発表を各社が別の言い回しで書いた記事）。
#    社名など1語だけの共通（「マイクロソフト、…」どうし）では同じとみなさない
#  ただし、話題の語が違う（PyCharm と IntelliJ、Java と Python）、数字が食い違う（3.13 と 3.14）、
#  片方だけベータ版・プレビューなどの記事は、似ていても別のニュースとして残す
SIMILAR_JACCARD = 0.40   # 2つの見出し全体で、共通の2文字の並びが占める割合
SIMILAR_CONTAIN = 0.60   # 短いほうの見出しの並びが、長いほうにどれだけ含まれるか
SIMILAR_WITH_KEYS = 0.20  # 話題の語と数字が共通のときは、これだけ重なれば同じ
SIMILAR_WITH_TERMS = 0.12  # 特徴のある語を共有するときは、これだけ重なれば同じ
SHARED_TERMS = 2          # 共有していればよい「特徴のある語」の数
# どの記事にもよく出るので「特徴のある語」とみなさない語
COMMON_TERMS = ["リリース", "システム", "エンジニア", "プログラミング", "プログラム", "アプリ", "ツール", "サービス",
                "データ", "ソフトウェア", "クラウド", "セキュリティ", "バージョン", "ライブラリ", "フレームワーク",
                "ソリューション", "プラットフォーム", "アップデート", "サポート", "ユーザー", "コード", "生成ai", "ai", "it"]
_CONTENT = re.compile(r"[a-z0-9\u30a1-\u30fa\u30fc\u4e00-\u9fff々]{3}")  # 「・」は含めない
# 同じ話題として扱う語のまとまり（例：「JDK 25」と「Java 25」は同じ話題）
TOPIC_FAMILY = {"jdk": "java", "openjdk": "java", "jakarta ee": "java"}
STAGE_WORDS = ["ベータ", "beta", "プレビュー", "preview", "アルファ", "alpha", "リリース候補", "rc", "早期アクセス", "ea版"]
MEDIA_TAIL = re.compile(r"\s*(?:[|｜:：\-－—–─━]+\s*[^|｜:：\-－—–─━]{1,25}|[（(【\[][^）)】\]]{1,25}[）)】\]])\s*$")


def _norm_title(title):
    t = unicodedata.normalize("NFKC", title).lower()
    for _ in range(2):  # 「… | ITmedia」「…（Publickey）」など、末尾の媒体名を外す
        cut = MEDIA_TAIL.sub("", t)
        if len(cut) >= 10:
            t = cut
    return re.sub(r"^[【\[][^】\]]{1,15}[】\]]\s*", "", t)  # 先頭の【速報】【PR】など


def _features(title, rx):
    t = _norm_title(title)
    topics = {TOPIC_FAMILY.get(m.group(0).lower(), m.group(0).lower()) for m in rx.finditer(t)} if rx else set()
    # 話題の語（Python など）は別に比べるので、文字の並びからは外す（どの見出しにも入っていて、似ていると誤るため）
    flat = re.sub(r"[\W_]+", "", rx.sub(" ", t) if rx else t)
    stage = {w for w in STAGE_WORDS if (re.search(rf"(?<![a-z]){w}(?![a-z])", t) if w.isascii() else w in t)}
    plain = flat
    for w in COMMON_TERMS:
        plain = plain.replace(w, " ")  # 空白は _CONTENT に当たらないので、その語をまたぐ3文字もできない
    terms = {plain[i:i + 3] for i in range(len(plain) - 2)
             if _CONTENT.fullmatch(plain[i:i + 3]) and not plain[i:i + 3].isdigit()}  # 数字だけは別に比べる
    return {"grams": {flat[i:i + 2] for i in range(len(flat) - 1)} or {flat}, "terms": terms, "plain": plain,
            "topics": topics, "nums": set(re.findall(r"\d+(?:\.\d+)*", t)), "stage": bool(stage)}


def same_news(a, b):
    """_features の結果どうしを比べ、同じニュースなら True"""
    if a["topics"] and b["topics"] and not a["topics"] & b["topics"]:
        return False  # 話題が違う
    if a["nums"] and b["nums"] and not a["nums"] & b["nums"]:
        return False  # バージョンなどの数字が食い違う
    if a["stage"] != b["stage"]:
        return False  # 片方だけベータ版・プレビューなど
    ga, gb = a["grams"], b["grams"]
    common = len(ga & gb)
    jac = common / len(ga | gb)
    short = min(len(ga), len(gb))
    if jac >= SIMILAR_JACCARD or (short >= 8 and common / short >= SIMILAR_CONTAIN):
        return True
    if a["topics"] & b["topics"] and a["nums"] & b["nums"] and jac >= SIMILAR_WITH_KEYS:
        return True
    return jac >= SIMILAR_WITH_TERMS and _shared_terms(a, b) >= SHARED_TERMS


def _shared_terms(a, b):
    """共有する「特徴のある語」の数（続けて並ぶ共通の3文字は、まとめて1語と数える）"""
    shared = a["terms"] & b["terms"]
    count, prev = 0, False
    for i in range(len(a["plain"]) - 2):
        hit = a["plain"][i:i + 3] in shared
        if hit and not prev:
            count += 1
        prev = hit
    return count


def dedupe(items, words=()):
    """新しい順に並んだ items から、同じニュースの2件目以降を除く"""
    rx = _words_re(words)
    kept, out = [], []
    for i in items:
        f = _features(i["title"], rx)
        if any(same_news(f, k) for k in kept):
            continue
        kept.append(f)
        out.append(i)
    return out


def select(items, words, exclude=(), limit=KEEP):
    rx = _words_re(words)
    ng = [w.strip() for w in exclude if w.strip()]
    out = [i for i in items if not (rx and not rx.search(i["title"])) and not any(w in i["title"] for w in ng)]
    out.sort(key=lambda i: i["date"] or datetime(1970, 1, 1, tzinfo=timezone.utc), reverse=True)
    out = dedupe(out, words)
    return [{"title": i["title"][:140], "source": i["source"][:40],
             "date": i["date"].astimezone().strftime("%Y-%m-%d") if i["date"] else "",
             "link": i["link"]} for i in out[:limit]]


def fetch(feeds, words, exclude=(), timeout=6):
    items, errors = [], []
    for url in feeds:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                items += parse_feed(r.read(), url)
        except Exception as e:  # 1つのフィードが失敗しても、ほかは使う
            errors.append(f"{url[:60]}：{type(e).__name__}")
    return select(items, words, exclude), errors


class News:
    def __init__(self, data_dir: Path):
        self.file = Path(data_dir) / "news.json"
        self._lock = threading.Lock()
        self._failed_at = None

    @staticmethod
    def _key(feeds, words, exclude):
        # 先頭の "dedupe1" は選び方の版。選び方を変えたら番号を上げると、保存済みのニュースを取り直す
        return hashlib.sha1(json.dumps(["dedupe1", feeds, words, exclude], ensure_ascii=False).encode()).hexdigest()[:12]

    def cached(self):
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def refresh(self, feeds, words, exclude=()):
        with self._lock:
            old = self.cached()
            items, errors = fetch(feeds, words, exclude)
            if not items and errors and len(errors) == len(feeds):
                self._failed_at = datetime.now()  # すべて失敗：前回の内容を使い、1時間は取り直さない
                data = dict(old or {"items": [], "fetched": ""})
                data["errors"] = errors
                return data
            self._failed_at = None
            data = {"items": items, "fetched": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "errors": errors, "key": self._key(feeds, words, list(exclude))}
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.file)
            return data

    def get(self, feeds, words, exclude=(), max_age=None):
        """表示用：保存済みが新しければそれを使い、古いか設定が変わっていれば取り直す（max_age：古いとみなす時間）"""
        max_age = max_age or timedelta(hours=REFRESH_HOURS)
        data = self.cached()
        stale = True
        if data and data.get("fetched") and data.get("key") == self._key(feeds, words, list(exclude)):
            try:
                stale = datetime.now() - datetime.strptime(data["fetched"], "%Y-%m-%d %H:%M") > max_age
            except ValueError:
                stale = True
        recently_failed = self._failed_at and datetime.now() - self._failed_at < timedelta(hours=1)
        if stale and not recently_failed:
            data = self.refresh(feeds, words, exclude)
        if data is None:
            data = {"items": [], "fetched": "", "errors": ["ニュースを取得できませんでした（1時間後にもう一度取得します）"]}
        else:
            data = dict(data, items=dedupe(data.get("items") or [], words))  # 以前に保存した内容にも重複除去を効かせる
        return data
