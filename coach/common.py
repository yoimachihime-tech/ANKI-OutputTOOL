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
MAX_BACKUPS = 14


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
    files = sorted(p for p in os.listdir(BACKUP_DIR) if p.endswith(".anki2"))
    for old in files[:-MAX_BACKUPS]:
        os.remove(os.path.join(BACKUP_DIR, old))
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


def fail(msg: str) -> None:
    log("止まりました: " + msg)
    sys.exit(2)
