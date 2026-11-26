"""
教室PC用の常駐プログラムを、Python ごと zip にまとめて配る（/tools/chime/agent/chime_agent.zip）
------------------------------------------------
教室PCに Python をインストールしなくても動くよう、Python 公式の「埋め込み用（embeddable）」パッケージを同梱します。

  chime_agent/
  ├─ start_chime_agent.bat   同梱の python\\pythonw.exe で起動（python フォルダがなければ、インストール済みの Python）
  ├─ chime_agent.py
  ├─ 使い方.txt
  └─ python/                 埋め込み用の Python（展開しただけで使える。署名つきの公式ファイル）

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
"""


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
    def _files(self):
        return [("chime_agent.py", (self.agent_dir / "chime_agent.py").read_bytes()),
                ("start_chime_agent.bat", (self.agent_dir / "start_chime_agent.bat").read_bytes()),
                ("使い方.txt", ("﻿" + HOWTO).replace("\n", "\r\n").encode("utf-8"))]

    def build(self):
        """zip のパスを返す（常駐プログラムが変わっていなければ、前に作ったものを使う）"""
        with self._lock:
            files = self._files()
            key = hashlib.sha1(b"".join(b for _, b in files) + PY_VERSION.encode()).hexdigest()[:12]
            out = self.out_dir / f"chime_agent-{key}.zip"
            if out.is_file():
                return out
            embed = self.ensure_python()
            self.out_dir.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".building")
            now = datetime.now().timetuple()[:6]
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z, zipfile.ZipFile(embed) as src:
                for name, data in files:
                    z.writestr(zipfile.ZipInfo(f"{TOP}/{name}", now), data, zipfile.ZIP_DEFLATED)
                for info in src.infolist():
                    if info.is_dir():
                        continue
                    # 中の python3XX.zip はすでに圧縮されているので、そのまま入れる
                    kind = zipfile.ZIP_STORED if info.filename.endswith(".zip") else zipfile.ZIP_DEFLATED
                    z.writestr(zipfile.ZipInfo(f"{TOP}/python/{info.filename}", info.date_time), src.read(info), kind)
            tmp.replace(out)
            for old in self.out_dir.glob("chime_agent-*.zip"):  # 古い版は消す
                if old != out:
                    old.unlink(missing_ok=True)
            return out

    def prewarm(self):
        """講師用画面を開いたときに、裏で用意しておく（ダウンロードを押したときに待たないように）"""
        if self._failed_at and (datetime.now() - self._failed_at).total_seconds() < 600:
            return

        def run():
            try:
                self.build()
                self._failed_at = None
            except Exception:
                self._failed_at = datetime.now()  # ダウンロードを押したときに改めて試し、そのときに理由を表示する
        threading.Thread(target=run, daemon=True).start()
