"""PC のコーチの共通部分: 置き場所・同期キー・安全な同期。

設計は coach/DESIGN.md。学習データと同期キーは %LOCALAPPDATA%\\AnkiCoach に置き、
Google ドライブ(このリポジトリ)には置かない。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import sys

DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AnkiCoach")
COL_PATH = os.path.join(DATA_DIR, "collection.anki2")
AUTH_PATH = os.path.join(DATA_DIR, "auth.json")
BACKUP_DIR = os.path.join(DATA_DIR, "backup")
LOG_PATH = os.path.join(DATA_DIR, "coach.log")
KEEP_DAYS = 7  # 写しは作ってから 7 日を過ぎたら消す(日数で決める = 段が増えて 1 日の本数が増えても、戻れる日数が縮まない。12/9 の一覧 8)
MAX_BACKUPS = 120  # それでも多すぎる時の上限(1 本 約 24 MB → 約 2.9 GB)。越えた分は古い物から消す
MIN_BACKUPS = 49  # 日数を過ぎても、新しい方からこの本数は残す(PC が長く止まった後の最初の回で、前の写しが全部消えないように)


class CoachStop(Exception):
    """安全のために止まる(何も書かずに終わる)ときの例外。"""


def log(msg: str) -> None:
    line = f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_auth():
    from anki.sync_pb2 import SyncAuth

    if not os.path.exists(AUTH_PATH):
        raise CoachStop("同期キーがありません。先に login.bat を動かしてください。")
    with open(AUTH_PATH, encoding="utf-8") as f:
        d = json.load(f)
    auth = SyncAuth(hkey=d["hkey"])
    if d.get("endpoint"):
        auth.endpoint = d["endpoint"]
    return auth


def save_auth(auth) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    data = json.dumps({"hkey": auth.hkey, "endpoint": auth.endpoint or ""}).encode("utf-8")
    tmp = AUTH_PATH + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, AUTH_PATH)


def open_col():
    from anki.collection import Collection

    os.makedirs(DATA_DIR, exist_ok=True)
    return Collection(COL_PATH)


def is_empty(col) -> bool:
    return col.db.scalar("select count() from cards") == 0 and col.db.scalar("select count() from notes") == 0


def backup(col, label: str):
    """書く前の写し。一度閉じて(WAL を書き戻して)ファイルを写し、開き直した col と写しの場所を返す。"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dst = os.path.join(BACKUP_DIR, f"collection_{label}_{_dt.datetime.now():%Y%m%d_%H%M%S}.anki2")
    col.close(downgrade=False)
    shutil.copy2(COL_PATH, dst)
    # copy2 は元の時刻を写す = 長く書いていないコレクションの写しは「昔に作った」に見え、次の間引きで真っ先に
    # 消される。時刻を今にする(見直しの一覧 8)
    os.utime(dst, None)
    # 間引きは作った時刻の順で古い物から(2026-12-08 の見直し:名前順だと label ごとにまとまり、
    # 名前が前に来る写し(before_capture など)が作った直後に消され、戻せなくなる穴があった)。
    # 今作った写しは決して消さない。
    paths = [os.path.join(BACKUP_DIR, p) for p in os.listdir(BACKUP_DIR) if p.endswith(".anki2")]
    paths = sorted((p for p in paths if os.path.abspath(p) != os.path.abspath(dst)), key=os.path.getmtime)
    limit = _dt.datetime.now().timestamp() - KEEP_DAYS * 86400
    keep_new = set(paths[-(MIN_BACKUPS - 1):]) if MIN_BACKUPS > 1 else set()
    old_by_day = [p for p in paths if os.path.getmtime(p) < limit and p not in keep_new]
    rest = [p for p in paths if p not in old_by_day]
    for old in old_by_day + rest[: max(0, len(rest) - (MAX_BACKUPS - 1))]:
        os.remove(old)
    if not os.path.exists(dst):
        raise CoachStop(f"写しが見つからない: {dst}")
    return open_col(), dst


def sync(col, auth, *, allow_initial_download: bool = False):
    """ふつうの同期。全同期が要るときは止まる(最初の空の写しの取り寄せだけは許す)。

    返り値は (col, 答えの名前)。全同期の取り寄せをしたときは col を開き直して返す。
    """
    from anki.sync_pb2 import SyncCollectionResponse as R

    empty = is_empty(col)
    out = col.sync_collection(auth, False)
    if out.new_endpoint:
        auth.endpoint = out.new_endpoint
        save_auth(auth)
    req = out.required
    name = R.ChangesRequired.Name(req)
    if req in (R.NO_CHANGES, R.NORMAL_SYNC):
        log(f"同期: {name}")
        return col, name
    if allow_initial_download and empty and req in (R.FULL_DOWNLOAD, R.FULL_SYNC):
        log(f"同期: {name} → 空の写しなので AnkiWeb から丸ごと取り寄せます(AnkiWeb は書き換えません)")
        col.close_for_full_sync()
        col.full_upload_or_download(auth=auth, server_usn=None, upload=False)
        col.reopen(after_full_sync=True)
        return col, "FULL_DOWNLOAD(最初の取り寄せ)"
    raise CoachStop(f"全同期を求められました({name})。何もせずに止まります。手で確かめてください。")


def unsent(col, tables=("notes", "cards", "decks")) -> int:
    """送っていない行(usn = -1)の数。送った後に 0 であることを確かめる(夜の台本の共通の確かめ。2026-12-09 の総点検)"""
    return sum(col.db.scalar(f"select count() from {t} where usn = -1") or 0 for t in tables)


def sync_media(col, auth, timeout_min: int = 90) -> None:
    """音声などの同期。裏で動くので、終わるまで待つ。最初の 1 回は AnkiWeb の音声を全部取り寄せる。"""
    import sqlite3
    import time

    # 守り: 音声の台帳(.media.db2)に載っている数より、フォルダの中のファイルが少なければ止める。
    # rslib は「台帳にあってフォルダに無い」ファイルを「消した」として AnkiWeb へ送るため、フォルダだけが
    # 空になった日に同期すると、AnkiWeb と iPhone の音声が消える。フォルダと .db2 は対で扱う。
    media_dir = COL_PATH[: -len(".anki2")] + ".media"
    media_db = COL_PATH[: -len(".anki2")] + ".media.db2"
    if os.path.exists(media_db):
        con = sqlite3.connect(f"file:{media_db}?mode=ro", uri=True)
        try:
            listed = con.execute("select count() from media where csum is not null").fetchone()[0]
        finally:
            con.close()
        have = len(os.listdir(media_dir)) if os.path.isdir(media_dir) else 0
        if have < listed:
            raise CoachStop(f"音声のフォルダが {have} 個で、台帳の {listed} 個より少ないので止めます"
                            "(このまま同期すると AnkiWeb の音声を消してしまう)")
    col.sync_media(auth)
    start = time.time()
    last = ""
    while True:
        st = col.media_sync_status()
        prog = getattr(st, "progress", None)
        text = f"{getattr(prog, 'checked', '')} {getattr(prog, 'added', '')} {getattr(prog, 'removed', '')}".strip()
        if text and text != last and int(time.time() - start) % 30 < 2:
            log(f"音声の同期: {text}")
            last = text
        if not getattr(st, "active", False):
            break
        if time.time() - start > timeout_min * 60:
            col.abort_media_sync()
            raise CoachStop(f"音声の同期が {timeout_min} 分で終わらなかったので止めました(次の回で続きから)")
        time.sleep(1)
    log(f"音声の同期: 終わり({int(time.time() - start)} 秒)")


def fail(msg: str) -> None:
    log("止まりました: " + msg)
    sys.exit(2)


def row_deck(col, head: str):
    """一番上の段のデッキのうち、名前が「head 」で始まる物の (id, 名前)。
    00 の名前は毎朝の看板で変わるので、名前でなく行の番号で探す(1 つでなければ止まる)"""
    hits = [(d.id, d.name) for d in col.decks.all_names_and_ids()
            if "::" not in d.name and d.name.startswith(head + " ")]
    if len(hits) != 1:
        raise CoachStop(f"行 {head} のデッキが 1 つでない: {[n for _i, n in hits]}")
    return hits[0]
