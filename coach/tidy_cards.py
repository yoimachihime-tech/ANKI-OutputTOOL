"""カードの片付け(2026-12-08 のユーザーの決め)。コーチの写しで行い、AnkiWeb へ送る。

1. --retire-retell   : 「母艦 言い直す v1」のノートを消す(02 をシャドーイング「母艦 声 v2」に替えたため)。型は消さない(型を消すと全同期)。
2. --delete-suspended: 保留中で、学習の記録(revlog)があるカードを消す(コレクション全部・1 回きりの片付け)。
                       同じノートにほかのカードがあれば、そのノートは残す。学習の記録の行は消さない。
3. --suspend-old     : 「A.旧デッキ」の下で、復習の間隔が 365 日以上のカードを保留にする。03 など、ほかの行は触らない。

順は 1 → 2 → 3(2 は 3 より先。3 で保留にした物を 2 が消さないように)。
2 は 1 回きりの片付け。3 の後にもう一度 2 を動かすと、3 で保留にしたカードまで消えるので、2 と 3 を同じ回に
指定したときだけ 2 を先に動かす。2 だけを後の日に動かすときは、--allow-delete-after-suspend が要る(取り違え防止)。

既定は下見(枚数と例を出すだけ)。--apply で、同期 → 写し → 書く → 確かめ → 同期 の順に行う。
--col <path> は試し用(同期しない・写しも取らない)。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

OLD_ROW = "A.旧デッキ"
RETELL_NOTETYPE = "母艦 言い直す v1"
OLD_IVL_DAYS = 365
DONE_FLAG = os.path.join(common.DATA_DIR, "tidy_suspend_old.done")
DELETE_FLAG = os.path.join(common.DATA_DIR, "tidy_delete_suspended.done")


def restore(dst: str) -> None:
    """写しへ戻す。写しは最初の同期の後に取った物で、その後は何も送っていないので、戻しても AnkiWeb と食い違わない。"""
    import shutil

    # 先に一時のファイルへ写してから置き換える(2026-12-08 取り込みの見直し 25:写す途中で止められると、
    # 本物が半分だけ書かれた壊れたファイルになる。os.replace は置き換えが一度に起きる)
    tmp = common.COL_PATH + ".restoring"
    shutil.copy2(dst, tmp)
    for ext in ("-wal", "-shm"):
        if os.path.exists(common.COL_PATH + ext):
            os.remove(common.COL_PATH + ext)
    os.replace(tmp, common.COL_PATH)
    common.log(f"写しを戻しました: {dst}")


def old_row_dids(col) -> list:
    return [d.id for d in col.decks.all_names_and_ids() if d.name == OLD_ROW or d.name.startswith(OLD_ROW + "::")]


def plan(col, args) -> dict:
    p = {"retell_nids": [], "delete_cids": [], "suspend_cids": []}
    if args.retire_retell:
        m = col.models.by_name(RETELL_NOTETYPE)
        if m:
            p["retell_nids"] = list(col.db.list("select id from notes where mid = ?", m["id"]))
    if args.delete_suspended:
        p["delete_cids"] = list(col.db.list(
            "select c.id from cards c where c.queue = -1 and exists (select 1 from revlog r where r.cid = c.id)"))
    if args.suspend_old:
        dids = old_row_dids(col)
        if not dids:
            raise common.CoachStop(f"デッキ {OLD_ROW} が見つからない")
        q = ",".join(map(str, dids))
        p["suspend_cids"] = list(col.db.list(
            f"select id from cards where (did in ({q}) or odid in ({q})) and type = 2 and queue in (2, 3) and ivl >= ?",
            OLD_IVL_DAYS))
    return p


def show(col, p) -> None:
    common.log(f"言い直す v1 のノート: {len(p['retell_nids'])} 個")
    by = {}
    for cid in p["delete_cids"]:
        did = col.db.scalar("select case when odid then odid else did end from cards where id = ?", cid)
        top = col.decks.name(did).split("::")
        key = "::".join(top[:2]) if top[0] == OLD_ROW else top[0]
        by[key] = by.get(key, 0) + 1
    common.log(f"消す保留のカード(記録あり): {len(p['delete_cids'])} 枚 {dict(sorted(by.items()))}")
    if p["delete_cids"]:
        q = ",".join(map(str, p["delete_cids"]))
        whole = col.db.scalar(f"select count(distinct nid) from cards where id in ({q})")
        keep = col.db.scalar(f"select count(distinct nid) from cards where nid in (select nid from cards where id in ({q})) and id not in ({q})")
        common.log(f"  そのノート {whole} 個のうち、ほかのカードがあって残るノート {keep} 個")
        for cid in p["delete_cids"][:5]:
            c = col.get_card(cid)
            common.log(f"  例: {col.decks.name(c.odid or c.did)} | {c.note().fields[0][:40]!r} | 間隔 {c.ivl} 日")
    common.log(f"保留にする {OLD_ROW} の間隔 {OLD_IVL_DAYS} 日以上のカード: {len(p['suspend_cids'])} 枚")


def snapshot(col) -> dict:
    return {"cards": col.card_count(), "notes": col.note_count(),
            "revlog": col.db.scalar("select count() from revlog"),
            "suspended": col.db.scalar("select count() from cards where queue = -1"),
            "scm": col.db.scalar("select scm from col")}


def apply(col, p) -> None:
    if p["retell_nids"]:
        col.remove_notes(p["retell_nids"])
    if p["delete_cids"]:
        col.remove_cards_and_orphaned_notes(p["delete_cids"])
    if p["suspend_cids"]:
        col.sched.suspend_cards(p["suspend_cids"])


def verify(col, p, before) -> list:
    after = snapshot(col)
    problems = []
    retell_cards = col.db.scalar("select count() from cards where nid in (%s)" % (",".join(map(str, p["retell_nids"])) or "0"))
    n_retell_cards = before["retell_cards"]
    exp_cards = before["cards"] - n_retell_cards - len(p["delete_cids"])
    if after["cards"] != exp_cards:
        problems.append(f"カードの数 {before['cards']} → {after['cards']}(見込み {exp_cards})")
    if retell_cards:
        problems.append(f"言い直す v1 のカードが {retell_cards} 枚残った")
    if after["revlog"] != before["revlog"]:
        problems.append(f"学習の記録の行が {before['revlog']} → {after['revlog']}")
    if after["scm"] != before["scm"]:
        problems.append("全同期の印が進んだ")
    left = col.db.scalar("select count() from cards where id in (%s)" % (",".join(map(str, p["delete_cids"])) or "0"))
    if left:
        problems.append(f"消すはずのカードが {left} 枚残った")
    if p["suspend_cids"]:
        q = ",".join(map(str, p["suspend_cids"]))
        not_sus = col.db.scalar(f"select count() from cards where id in ({q}) and queue <> -1")
        if not_sus:
            problems.append(f"保留にならなかったカード {not_sus} 枚")
    exp_sus = before["suspended"] - len(p["delete_cids"]) + len(p["suspend_cids"])
    if after["suspended"] != exp_sus:
        problems.append(f"保留の数 {before['suspended']} → {after['suspended']}(見込み {exp_sus})")
    common.log(f"確かめ: 前 {before} → 後 {after}")
    return problems


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--retire-retell", action="store_true")
    ap.add_argument("--delete-suspended", action="store_true")
    ap.add_argument("--suspend-old", action="store_true")
    ap.add_argument("--allow-delete-after-suspend", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    args = ap.parse_args()
    if not (args.retire_retell or args.delete_suspended or args.suspend_old):
        ap.error("何をするかを 1 つ以上指定してください")
    # 削除は 1 回きり。前に保留や削除を済ませていれば、もう一度動かすと、そのとき保留にしたカード
    # (や後でリーチなどで保留になったカード)まで消えるので、明示の印が無い限り止める(--col の試しは除く)。
    if (args.delete_suspended and not args.col and not args.allow_delete_after_suspend
            and (os.path.exists(DONE_FLAG) or os.path.exists(DELETE_FLAG))):
        common.fail("前に片付けを済ませています。もう一度 --delete-suspended を動かすと、そのとき保留にしたカードまで消えます。"
                    "本当に消すときだけ --allow-delete-after-suspend を付けてください")
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    try:
        if auth:
            col, _ = common.sync(col, auth)
        p = plan(col, args)
        show(col, p)
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        if not any(p.values()):
            common.log("する事はありません")
            return
        dst = None
        if auth:
            col, dst = common.backup(col, "before_tidy_cards")
            common.log(f"写しを取りました: {dst}")
            p = plan(col, args)  # 開き直した col で数え直す(写しの間に変わっていないことを確かめる)
        try:
            before = snapshot(col)
            before["retell_cards"] = col.db.scalar(
                "select count() from cards where nid in (%s)" % (",".join(map(str, p["retell_nids"])) or "0"))
            apply(col, p)
            problems = verify(col, p, before)
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException as e:
            # 書いた後・送る前に止まったら、写しへ戻す(戻さないと、次にどの台本を動かしても最初の同期で送られる)
            if dst:
                col.close(downgrade=False)
                restore(dst)
                col = common.open_col()
            if not isinstance(e, common.CoachStop):
                common.log(f"止まりました(想定外の例外): {e!r}")
            raise
        common.log("確かめ OK")
        if not args.col:
            # 印は送る前に書く(送る途中で止まっても、もう一度動かして 2 回目の削除が起きないように)
            for flag, on in ((DONE_FLAG, args.suspend_old), (DELETE_FLAG, args.delete_suspended)):
                if on:
                    with open(flag, "w", encoding="utf-8") as f:
                        f.write("done\n")
        if auth:
            col, _ = common.sync(col, auth)
            pending = col.db.scalar("select count() from cards where usn = -1") + col.db.scalar("select count() from notes where usn = -1")
            if pending:
                raise common.CoachStop(f"送っていない行が {pending} 残った")
            common.log("AnkiWeb へ送りました。iPhone で同期すると届きます。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
