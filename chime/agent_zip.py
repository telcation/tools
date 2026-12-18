"""
教室PC用の常駐プログラムを、Python ごと zip にまとめて配る
------------------------------------------------
教室PCに Python をインストールしなくても動くよう、Python 公式の「埋め込み用（embeddable）」パッケージを同梱します。

/tools/chime/agent/chime_agent.zip … 常駐プログラムだけ（手作業で入れるとき）
  chime_agent/
  ├─ start_chime_agent.bat   同梱の python\\pythonw.exe で起動（python フォルダがなければ、インストール済みの Python）
  ├─ chime_agent.py
  ├─ 使い方.txt
  └─ python/                 埋め込み用の Python（展開しただけで使える。署名つきの公式ファイル）

/tools/chime/agent/lecture_pc.zip … 講師PCの一式（SetupLecturePC.bat で C:\\LecturePC に入れる）
  lecture_pc/
  ├─ SetupLecturePC.bat / .ps1    セットアップ（訓練の開始時・PCの交換時）
  ├─ RemoveLecturePC.bat / .ps1   設定の消去（訓練の終了時・PCの交換時。セットアップ前の状態に戻す）
  ├─ StopLecture.bat / .ps1       今日だけ止める（授業の途中でほかの講師に渡すとき）
  ├─ StartHotspot.ps1             ログイン時：講義のある日だけホットスポットと iProjection を起動
  ├─ 使い方.txt
  └─ chime_agent/                 上の常駐プログラム（python/ を含む）

・.bat は改行を CRLF に、.ps1 は CRLF＋BOM 付きの UTF-8 にそろえて入れる
  （Windows PowerShell 5.1 は BOM のない UTF-8 の日本語を読み違え、cmd は LF だけの .bat で goto を誤ることがあるため）

・埋め込み用の Python は、初めて必要になったときにサーバーが python.org から取得し、
  SHA-256 を照合してから DATA_DIR/python-embed/ に保存します（次からはそれを使う）
・作った zip は DATA_DIR/agent-zip/ に置き、chime_agent.py などが変わったときだけ作り直します
・Python の版を上げるときは、PY_VERSION と PY_SHA256（python.org のダウンロードページの
  「Windows embeddable package (64-bit)」の SHA-256）を書き換えます
"""
import hashlib
import threading
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

PY_VERSION = "3.14.10"
PY_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
PY_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"
TOP = "chime_agent"
LECTURE_TOP = "lecture_pc"
LECTURE_SCRIPTS = ["SetupLecturePC.bat", "SetupLecturePC.ps1", "RemoveLecturePC.bat", "RemoveLecturePC.ps1",
                   "StopLecture.bat", "StopLecture.ps1", "StartHotspot.ps1"]
KINDS = ("chime_agent", "lecture_pc")

HOWTO = """チャイムの常駐プログラム（教室のPC用）
====================================

チャイム音だけを、ブラウザを使わずに鳴らすプログラムです。
表示の切り替えとBGMは、これまでどおりチャイムのアプリ（Edge）が行います。
Python は python フォルダに入っているので、インストールは不要です。

■ はじめに（PCごとに1回）
1. ダウンロードした chime_agent.zip を右クリック →「プロパティ」→ 下の「許可する」にチェック →「OK」
   （これをしないと、起動のたびに警告が出ることがあります）
2. zip を右クリック →「すべて展開」で、ドキュメントなど消えない場所に展開する
3. 展開した chime_agent フォルダの start_chime_agent.bat をダブルクリック（画面には何も出ません）
4. チャイムの設定（/tools/chime/admin）を開き、「1. 教室のPCにインストール」の表に
   このPCの名前が「動いています」と出れば成功
5. ログイン時に自動で起動する：Win + R →「shell:startup」で開くフォルダに、
   start_chime_agent.bat のショートカットを置く
6. チャイムの設定の「基本設定」で「チャイム音は常駐プログラムで鳴らす」にチェックして保存

■ 確認
・音の確認：このフォルダで start_chime_agent.bat test を実行（その場で1回鳴らす）
  （エクスプローラーのアドレス欄に cmd と入力すると、このフォルダでコマンドプロンプトが開きます）
・今日の時刻：start_chime_agent.bat list
・記録：このフォルダの chime_agent.log（鳴らした・鳴らせなかった・遅れた、など）

■ 新しい版にするとき
新しい zip を同じ場所に展開して上書きします（chime_agent_data フォルダと記録は残ります）。
上書きの前に、タスクマネージャーで pythonw.exe（または「Python」）を終了してください。

※ 講師PCには、チャイムの画面・ホットスポットなどもまとめて設定する「講師PCの一式」（lecture_pc.zip）を使うと簡単です。
"""

LECTURE_HOWTO = """講師PCの一式（教室の講師用PC）
====================================

ログインしたときに、次のものを自動で起動するように設定します。
  ・チャイムの画面（Edge のアプリモード。クリックしなくても音が出ます）
  ・チャイム音の常駐プログラム（Python は同梱。インストール不要）
  ・講義のある日だけ、モバイルホットスポットと Epson iProjection
    （講義のない日＝チャイムの設定で「チャイムなし（講義なし）」の日・訓練日でない日は、
      ホットスポットと iProjection は起動せず、チャイムの画面もすぐ閉じます）

■ はじめに（PCごとに1回。手作業）
・Windows の設定 →「ネットワークとインターネット」→「モバイル ホットスポット」の
  「プロパティ」で、ネットワーク名とパスワードを設定しておきます

■ セットアップ（訓練の開始時・講師PCを交換したとき）
1. lecture_pc.zip を右クリック →「プロパティ」→ 下の「許可する」にチェック →「OK」
2. zip を右クリック →「すべて展開」（展開先はどこでもかまいません）
3. 展開した lecture_pc フォルダの SetupLecturePC.bat をダブルクリック →「はい」（管理者として実行）
   → 表示を確かめて Y を入力して Enter
4. チャイムの設定（/tools/chime/admin）の「教室のPCにインストール」の表に、
   このPCの名前が「動いています」と出れば成功
5. チャイムの設定の「基本設定」で「チャイム音は常駐プログラムで鳴らす」にチェックして保存（済んでいれば不要）
・C:\\LecturePC にコピーするので、展開したフォルダは終わったら削除してかまいません
・新しい版にするときも、新しい zip で同じようにセットアップします（記録した元の状態は引き継ぎます）
・以前に手作業で入れた設定（タスク「StartHotspot」、スタートアップのチャイムのショートカット）は片付けます。
  Edge のアプリとして入れたチャイムがあれば、edge://apps でアンインストールしてください

■ 授業の途中でほかの講師に渡すとき（今日だけ止める）
デスクトップの「講義を止める（引き継ぎ用）」をダブルクリック。設定は変えないので、次にログインしたときはいつもどおり起動します。

■ 設定の消去（訓練の終了時・交換して講師PCを手放すとき）
デスクトップの「講師PCの設定を消去」をダブルクリック。
セットアップ前の状態に戻し、C:\\LecturePC を削除します。
消去したあとは iProjection を使わないため、iProjection の自動起動はなくします（スタートアップに戻さず、残っているものも削除）。
次にセットアップするときは、スタートメニューの iProjection のショートカットを写して使います。

■ 記録
・C:\\LecturePC\\setup.log（セットアップ）
・C:\\LecturePC\\StartHotspot.log（ログイン時の判定）
・C:\\LecturePC\\chime_agent\\chime_agent.log（チャイム音）
・ログイン時のタスクは、タスク スケジューラの「LecturePC」フォルダにあります
"""


def _text(name: str, data: bytes) -> bytes:
    """.bat は CRLF、.ps1・.txt は CRLF＋BOM 付き UTF-8 にそろえる（ほかはそのまま）"""
    ext = name.rsplit(".", 1)[-1].lower()
    if ext not in ("bat", "ps1", "txt"):
        return data
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\n", "\r\n")
    return (("\ufeff" if ext != "bat" else "") + text).encode("utf-8")


class AgentZip:
    def __init__(self, data_dir: Path, agent_dir: Path):
        self.embed = Path(data_dir) / "python-embed" / f"python-{PY_VERSION}-embed-amd64.zip"
        self.out_dir = Path(data_dir) / "agent-zip"
        self.agent_dir = Path(agent_dir)
        self._lock = threading.Lock()
        self._failed_at = None  # 裏での用意に失敗した時刻（10分は裏では試し直さない）

    # ---------------- 埋め込み用の Python ----------------
    @staticmethod
    def _sha256(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def ensure_python(self):
        if self.embed.is_file():
            return self.embed
        self.embed.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.embed.with_suffix(".downloading")
        req = urllib.request.Request(PY_URL, headers={"User-Agent": "tools-chime/1.0 (https://github.com/telcation/tools)"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        if self._sha256(tmp) != PY_SHA256:
            tmp.unlink()
            raise ValueError("ダウンロードした Python の SHA-256 が一致しません")
        tmp.replace(self.embed)
        return self.embed

    # ---------------- zip を作る ----------------
    def _files(self, kind):
        """[(zip の中の名前, 中身)] と、Python を入れるフォルダ（zip の中）"""
        agent = [("chime_agent.py", (self.agent_dir / "chime_agent.py").read_bytes()),
                 ("start_chime_agent.bat", (self.agent_dir / "start_chime_agent.bat").read_bytes())]
        if kind == "chime_agent":
            files = [(f"{TOP}/{n}", b) for n, b in agent] + [(f"{TOP}/使い方.txt", HOWTO.encode("utf-8"))]
            py_dir = f"{TOP}/python/"
        else:
            files = ([(f"{LECTURE_TOP}/{n}", (self.agent_dir / n).read_bytes()) for n in LECTURE_SCRIPTS]
                     + [(f"{LECTURE_TOP}/使い方.txt", LECTURE_HOWTO.encode("utf-8"))]
                     + [(f"{LECTURE_TOP}/{TOP}/{n}", b) for n, b in agent])
            py_dir = f"{LECTURE_TOP}/{TOP}/python/"
        return [(n, _text(n, b)) for n, b in files], py_dir

    def build(self, kind="chime_agent"):
        """zip のパスを返す（中身が変わっていなければ、前に作ったものを使う）
        kind：chime_agent（常駐プログラムだけ）／lecture_pc（講師PCの一式）"""
        if kind not in KINDS:
            raise ValueError(kind)
        with self._lock:
            files, py_dir = self._files(kind)
            key = hashlib.sha1(b"".join(n.encode() + b for n, b in files) + PY_VERSION.encode()).hexdigest()[:12]
            out = self.out_dir / f"{kind}-{key}.zip"
            if out.is_file():
                return out
            embed = self.ensure_python()
            self.out_dir.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".building")
            now = datetime.now().timetuple()[:6]
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z, zipfile.ZipFile(embed) as src:
                for name, data in files:
                    z.writestr(zipfile.ZipInfo(name, now), data, zipfile.ZIP_DEFLATED)
                for info in src.infolist():
                    if info.is_dir():
                        continue
                    # 中の python3XX.zip はすでに圧縮されているので、そのまま入れる
                    comp = zipfile.ZIP_STORED if info.filename.endswith(".zip") else zipfile.ZIP_DEFLATED
                    z.writestr(zipfile.ZipInfo(f"{py_dir}{info.filename}", info.date_time), src.read(info), comp)
            tmp.replace(out)
            for old in self.out_dir.glob(f"{kind}-*.zip"):  # 古い版は消す
                if old != out:
                    old.unlink(missing_ok=True)
            return out

    def prewarm(self):
        """講師用画面を開いたときに、裏で用意しておく（ダウンロードを押したときに待たないように）"""
        if self._failed_at and (datetime.now() - self._failed_at).total_seconds() < 600:
            return

        def run():
            try:
                for kind in KINDS:
                    self.build(kind)
                self._failed_at = None
            except Exception:
                self._failed_at = datetime.now()  # ダウンロードを押したときに改めて試し、そのときに理由を表示する
        threading.Thread(target=run, daemon=True).start()
