"""習熟用のデッキを「02 昼・声に出す::習熟用」へ移す 1 回きりの台本(設計書の「03 の作り直し」の決め:
今ある習熟用は音読のまま 02 へ移す・作り直さない)。

元のデッキ:今の名前(deck_names.DECK_NAMES["shuujuku"] = 03 の下)か、前の名前(OLD_DECK_NAMES。
「A.旧デッキ::」の下へ動かしていても見つかる)。行き先の行は common.row_deck(col, "02") で番号から探す。
- 行き先がまだ無い:名前替え(デッキの id はそのまま = フィルターデッキに入っているカードの家も一緒に移る)。
- 行き先がもうある(Web から新しい名前で取り込まれた等):カードを行き先へ移し(フィルターデッキに入っている
  カードは家のデッキ = odid を書き換える)、空になった元のデッキを消す。元に子のデッキがあれば止まる。
変わるのはデッキ(と移したカードの置き場)だけ。ノート・学習の記録・全同期の印には触らない。

朝の組で board の前に回す。済んだら %LOCALAPPDATA%\\AnkiCoach\\move_shuujuku.done を置き、次からは
コレクションも開かずに終わる。デッキの中身を書き換えるので、iPhone がその日まだ学んでいない時(朝いちばん)に送る。

既定は下見。--apply で、写しを取ってから書き、確かめ、同期する。確かめ・同期で止まったら写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない・済みの印を見ない/書かない)。
iPhone がその日もう学んでいたら(00 の外の答えがある)、デッキを動かさず次の朝へ回す(済みの印も置かない)。
--ignore-studied は試し用(--col の時だけ)。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import deck_names  # noqa: E402

ROW_HEAD = "02"
LEAF = "習熟用"
SOURCES = ["03 すきま・自分の弱点::習熟用", deck_names.DECK_NAMES["shuujuku"],
           deck_names.OLD_DECK_NAMES["shuujuku"]]
DONE_FLAG = os.path.join(common.DATA_DIR, "move_shuujuku.done")


def target_name(col) -> str:
    return common.row_deck(col, ROW_HEAD)[1] + "::" + LEAF


def plan(col):
    """(元の id, 元の名前, 行き先の名前, 行き先の id か None)。移す物が無ければ None。"""
    target = target_name(col)
    names = {d.name: d.id for d in col.decks.all_names_and_ids()}
    found = sorted({n for n in names for s in set(SOURCES)
                    if n != target and (n == s or n.endswith("::" + s))})
    if not found:
        return None
    if len(found) != 1:
        raise common.CoachStop(f"習熟用の元のデッキが {len(found)} 個: {found}(手で確かめる)")
    src = found[0]
    sid = names[src]
    if col.decks.get(sid).get("dyn"):
        raise common.CoachStop(f"元のデッキがフィルターデッキ: {src}")
    tid = names.get(target)
    if tid is not None:
        if col.decks.get(tid).get("dyn"):
            raise common.CoachStop(f"行き先がフィルターデッキ: {target}")
        if col.decks.children(sid):
            raise common.CoachStop(f"行き先があり、元に子のデッキもある: {src}(手で確かめる)")
    return sid, src, target, tid


def subtree_cards(col, did) -> int:
    dids = [did] + [c[1] for c in col.decks.children(did)]
    q = ",".join(str(x) for x in dids)
    return col.db.scalar(f"select count() from cards where did in ({q}) or odid in ({q})")


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            len(col.decks.all_names_and_ids()), col.db.scalar("select scm from col"))


OWN_PRESET = "母艦 02 習熟用"


def own_preset(col, did) -> None:
    """移した習熟用に専用のプリセットを付ける(今のプリセットの写し = 上限・望む正答率はそのまま)。
    03 のプリセット(母艦 03 弱点)を 02 の行と分け合うと、S7 の「03 の新規」のつまみが毎朝書けなくなるため
    (deck_knobs.shared_decks。2026-12-08 の完了の点検の止める物 B)。もう付いていれば何もしない"""
    d = col.decks.get(did)
    confs = {c["name"]: c for c in col.decks.all_config()}
    if col.decks.get_config(d["conf"])["name"] == OWN_PRESET:
        return
    if OWN_PRESET in confs:
        conf_id = confs[OWN_PRESET]["id"]
    else:
        conf_id = col.decks.add_config_returning_id(OWN_PRESET, clone_from=col.decks.get_config(d["conf"]))
    d["conf"] = conf_id
    col.decks.save(d)


def write(col, p) -> None:
    sid, _src, target, tid = p
    if tid is None:
        col.decks.rename(sid, target)
        own_preset(col, sid)
        return
    home = col.db.list("select id from cards where did = ? and odid = 0", sid)
    if home:
        col.set_deck(home, tid)
    moved = []
    for cid in col.db.list("select id from cards where odid = ?", sid):
        card = col.get_card(cid)
        card.odid = tid  # フィルターデッキに入っているカードは、家のデッキだけを替える
        moved.append(card)
    if moved:
        col.update_cards(moved)
    left = col.db.scalar("select count() from cards where did = ? or odid = ?", sid, sid)
    if left:
        raise common.CoachStop(f"元のデッキにカードが {left} 枚残ったので消さない")
    # 行き先が取り込みで後からできた時は既定のプリセットになっている = 元のデッキのプリセット(上限・望む正答率)を引き継ぐ
    src, dst = col.decks.get(sid), col.decks.get(tid)
    if not dst.get("dyn") and dst.get("conf") != src.get("conf"):
        dst["conf"] = src["conf"]
        col.decks.save(dst)
    col.decks.remove([sid])
    own_preset(col, tid)


def describe(col, p) -> list:
    sid, src, target, tid = p
    lines = [f"移す: {src} → {target}(カード {subtree_cards(col, sid)} 枚・"
             f"そのうちフィルターデッキに入っている {col.db.scalar('select count() from cards where odid = ?', sid)} 枚)"]
    if tid is None:
        lines.append("やり方: 名前替え(デッキの id はそのまま)")
    else:
        lines.append(f"やり方: 行き先 {target} がもうある(カード {subtree_cards(col, tid)} 枚)ので、"
                     "カードを移して空の元のデッキを消す")
    lines.append(f"プリセット: 専用の「{OWN_PRESET}」(今のプリセットの写し = 上限・望む正答率は同じ)")
    return lines


def restore_to(dst):
    import tidy_cards
    tidy_cards.restore(dst)
    return common.open_col()


def mark_done() -> None:
    os.makedirs(common.DATA_DIR, exist_ok=True)
    with open(DONE_FLAG, "w", encoding="utf-8") as f:
        f.write("done\n")


def main(argv=None) -> None:
    if sys.stdout is not None:  # pythonw(朝のタスク)では stdout が無い(2026-12-08 の完了の点検の止める物 A)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--ignore-studied", action="store_true", help="試し用:今日の答えがあっても動かす(--col の時だけ)")
    args = ap.parse_args(argv)
    if args.ignore_studied and not args.col:
        common.fail("--ignore-studied は写し(--col)の時だけ")
    if not args.col and os.path.exists(DONE_FLAG):
        common.log("習熟用の移し: 済み(何もしません)")
        return
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        try:
            auth = common.load_auth()
        except common.CoachStop as e:
            common.fail(str(e))
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        p = plan(col)
        if p is None:
            common.log(f"習熟用の移し: 移す物はありません({target_name(col)} は "
                       f"{'ある' if col.decks.id_for_name(target_name(col)) else '無い'})")
            if auth and args.apply:
                mark_done()
            return
        for line in describe(col, p):
            common.log(line)
        if not args.ignore_studied:
            import board
            import deck_knobs
            studied = deck_knobs.studied_today(col, board.anki_today(col))
            if studied:  # 学んだ後はデッキを動かさない(iPhone がもう学んだ日に置き場を変えない)
                common.log(f"習熟用の移し: 今日はもう学んだ(答え {studied} 件)ので、動かしません(次の朝に)")
                return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        sid, _src, target, tid = p
        want_cards = subtree_cards(col, sid) + (subtree_cards(col, tid) if tid else 0)
        total = totals(col)
        if auth:
            col, dst = common.backup(col, "before_move_shuujuku")
            common.log(f"写しを取りました: {dst}")
        try:
            write(col, p)
            problems = []
            new_tid = col.decks.id_for_name(target)
            if not new_tid:
                problems.append(f"{target} が無い")
            elif subtree_cards(col, new_tid) != want_cards:
                problems.append(f"{target} のカードが {want_cards} 枚のはずが {subtree_cards(col, new_tid)} 枚")
            after = totals(col)
            want = total[:3] + (total[3] - (1 if tid else 0), total[4])
            if after != want:
                problems.append(f"全体の数(カード・ノート・記録・デッキ・全同期の印)が {want} のはずが {after}")
            if plan(col) is not None:
                problems.append("まだ移していない物が残っている")
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                col = restore_to(dst)
            raise
        common.log(f"確かめ OK: {target} に {want_cards} 枚・カード・ノート・記録の数と全同期の印は前と同じ {after[:4]}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                col = restore_to(dst)
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            # 専用のプリセット(own_preset)も送る物に入る = deck_config も数える(2026-12-09 の総点検)
            pending = col.db.scalar("select (select count() from decks where usn = -1)"
                                    " + (select count() from cards where usn = -1)"
                                    " + (select count() from deck_config where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないデッキ・カードが {pending} 個残った(1 回目の同期は済み)")
            if plan(col) is not None:
                raise common.CoachStop("同期の後に、移したはずの物が戻っている(巻き戻り。手で確かめる)")
            mark_done()
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("習熟用の移し: 止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
