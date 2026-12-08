"""S4 の名前替え: 自作の 4 デッキを、deck_names.py の新しい名前へ移す(学習の記録はそのまま)。

古い名前(deck_names.OLD_DECK_NAMES)で終わるデッキを探す。ユーザーが「A.旧デッキ::」の下へ
動かしていても見つかる。見つかったデッキを、新しい名前(deck_names.DECK_NAMES)に名前替えする。
新しい名前のデッキがもうあるときは、取り違えを避けるため止まる。
デッキの名前替えは、ふつうの同期で送れる(全同期にならない)。カード・ノート・履歴には触らない。

既定は下見。--apply で、写しを取ってから書き、同期する。--col <path> は試し用(同期しない)。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import deck_names  # noqa: E402


def plan(col) -> list:
    names = {d.name: d.id for d in col.decks.all_names_and_ids()}
    moves = []
    for key, new in deck_names.DECK_NAMES.items():
        old = deck_names.OLD_DECK_NAMES[key]
        if new in names:
            if not any(n == old or n.endswith("::" + old) for n in names):
                continue  # もう移してある
            raise common.CoachStop(f"新しい名前のデッキ {new} があるのに、古い名前のデッキも残っている(手で確かめる)")
        found = [n for n in names if n == old or n.endswith("::" + old)]
        if len(found) != 1:
            raise common.CoachStop(f"{old} で終わるデッキが {len(found)} 個: {found}")
        moves.append((names[found[0]], found[0], new))
    return moves


def counts(col, did) -> tuple:
    dids = [did] + [c[1] for c in col.decks.children(did)]
    q = ",".join(str(x) for x in dids)
    return (col.db.scalar(f"select count() from cards where did in ({q}) or odid in ({q})"),
            col.db.scalar(f"select count() from revlog where cid in (select id from cards where did in ({q}) or odid in ({q}))"))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    args = ap.parse_args()
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    try:
        if auth:
            col, _ = common.sync(col, auth)
        moves = plan(col)
        before = {did: counts(col, did) for did, _, _ in moves}
        total = (col.card_count(), col.db.scalar("select count() from revlog"), len(col.decks.all_names_and_ids()))
        for did, old, new in moves:
            common.log(f"名前替え: {old} → {new}(カード {before[did][0]} 枚・記録 {before[did][1]} 件)")
        if not moves:
            common.log("名前替えする物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        if auth:
            col, dst = common.backup(col, "before_rename_decks")
            common.log(f"写しを取りました: {dst}")
        for did, _old, new in moves:
            col.decks.rename(did, new)
        problems = []
        for did, old, new in moves:
            if col.decks.name(did) != new:
                problems.append(f"{old} の名前が {col.decks.name(did)}")
            if counts(col, did) != before[did]:
                problems.append(f"{new} の数が {before[did]} → {counts(col, did)}")
        after = (col.card_count(), col.db.scalar("select count() from revlog"), len(col.decks.all_names_and_ids()))
        if after != total:
            problems.append(f"全体の数が {total} → {after}")
        if plan(col):
            problems.append("まだ移していない物が残っている")
        if problems:
            raise common.CoachStop("確かめで食い違い: " + " / ".join(problems))
        common.log(f"確かめ OK: カード・記録・デッキの数は前と同じ {after}")
        if auth:
            col, _ = common.sync(col, auth)
            pending = col.db.scalar("select count() from decks where usn = -1")
            if pending:
                raise common.CoachStop(f"送っていないデッキが {pending} 個残った")
            common.log("AnkiWeb へ送りました")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
