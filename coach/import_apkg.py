"""コーチの写しに .apkg を取り込み、AnkiWeb へ同期する(音声も同期する)。

iPhone では同期するだけで、カードと音声が届く。
- 取り込みは、学習の予定を持ち込まない(with_scheduling=False)。プリセットも持ち込まない。
- 全同期の印(scm)が進んだら、送らずに止める(新しいノートタイプの追加では進まないことを確かめ済み)。
- 最初の音声の同期では、AnkiWeb の音声を全部取り寄せる(2026-12-08 の見込みは約 1.8 GB)。

既定は下見(写しのコピーに取り込んで、増える枚数とデッキを出すだけ)。--apply で、本物の写しに取り込んで同期する。
"""
import argparse
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


# 取り込むと、取り込み画面の既定として同期される設定が書き換わる(2026-12-08 に写しで確かめた 5 つ)。
# PC と iPhone の取り込み画面の既定を変えないよう、取り込みの後に元の値へ戻す。
IMPORT_DEFAULT_KEYS = ("mergeNotetypes", "updateNotes", "updateNotetypes", "withDeckConfigs", "withScheduling")
_MISSING = object()


def do_import(col, apkg: str) -> dict:
    from anki.collection import ImportAnkiPackageOptions, ImportAnkiPackageRequest

    saved = {k: col.get_config(k, _MISSING) for k in IMPORT_DEFAULT_KEYS}
    try:
        return _do_import(col, apkg, ImportAnkiPackageOptions, ImportAnkiPackageRequest)
    finally:
        for k, v in saved.items():
            if v is _MISSING:
                col.remove_config(k)
            elif col.get_config(k, _MISSING) != v:
                col.set_config(k, v)


def _do_import(col, apkg, ImportAnkiPackageOptions, ImportAnkiPackageRequest) -> dict:
    scm0 = col.db.scalar("select scm from col")
    n0 = col.card_count()
    per0 = dict(col.db.all("select did, count() from cards group by did"))
    req = ImportAnkiPackageRequest(
        package_path=apkg,
        options=ImportAnkiPackageOptions(with_scheduling=False, with_deck_configs=False))
    col.import_anki_package(req)
    by_deck = {}
    for did, n in col.db.all("select did, count() from cards group by did"):
        if n != per0.get(did, 0):
            by_deck[col.decks.name(did)] = n - per0.get(did, 0)
    return {"増えたカード": col.card_count() - n0, "デッキごと": by_deck,
            "全同期の印が進んだ": col.db.scalar("select scm from col") != scm0}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("apkg")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    apkg = os.path.abspath(args.apkg)
    auth = common.load_auth()
    col = common.open_col()
    try:
        col, _ = common.sync(col, auth)
        if not args.apply:
            col.close(downgrade=False)
            with tempfile.TemporaryDirectory() as td:
                tmp = os.path.join(td, "c.anki2")
                shutil.copy2(common.COL_PATH, tmp)
                from anki.collection import Collection
                c2 = Collection(tmp)
                try:
                    common.log(f"下見(コピーに取り込み): {do_import(c2, apkg)}")
                finally:
                    c2.close(downgrade=False)
            col = common.open_col()
            common.log("下見だけです(--apply で取り込んで同期します)")
            return
        # 先に AnkiWeb の音声を取り寄せ終えてから取り込む(取り込みが同じ名前の音声を見分けられるように。
        # また、取り寄せが長引いて止まっても、音声の無いカードだけが先に届くことがないように)
        common.sync_media(col, auth)
        col, dst = common.backup(col, "before_import")
        common.log(f"写しを取りました: {dst}")
        res = do_import(col, apkg)
        common.log(f"取り込み: {res}")
        if res["全同期の印が進んだ"]:
            raise common.CoachStop("全同期の印が進んだので送りません。写しから戻してください: " + dst)
        if res["増えたカード"] == 0:
            common.log("増えたカードはありません(もう取り込み済みの見込み)")
        col, _ = common.sync(col, auth)
        common.sync_media(col, auth)
        common.log("AnkiWeb へ送りました。iPhone で同期すると届きます。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
