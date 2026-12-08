"""旧デッキの帳を、時間割の行(02・04・99)の下へ名前替えで移す(2026-12-08 のユーザーの決め:6 ア)。

どの帳をどの行へ移すかは、下の表 MOVE_RULES だけで決める(名前の頭が合う物から順に見て、
どれにも合わなければ DEFAULT_ROW)。次に帳が増えても、表に 1 行足すだけでコードは直さない。
計画書(アーティファクト「英語学習の母艦」第 8 版の「帳ごとの行き先」)の決め:
既製の帳は 04 帳、声に出す帳(ATSU 120 選・発音記号)は 02、手を付けない物(ATSU 総集編)は 99。

行ごとのプリセットも表 ROW_PRESETS で当てる(03 の兄弟を同じ日に出さない = 決め 3 ア)。
「このデッキ」の新規の上限(ROW_NEW_LIMITS)は 2026-12-08 夜から空 = ここでは置かない。1 日の新規の数の持ち主は
表 deck_limits.json(deck_limits.py が朝に書く。04 も新規 10 を出す決めになり、04 のデッキごとの上限は deck_set で外す)。
NEW_LIMIT_EXCEPTIONS も ROW_NEW_LIMITS が空なので効かない。パス単などデッキ 1 つだけの例外は、
deck_limits.json に行を足す(今の表は行の番号でデッキを選ぶので、要る時にデッキの名前で選ぶ形を足す)。
取り込みが使うデッキ(ENSURE_DECKS)は先に作り、行のプリセットを当てておく(取り込みは同じ名前のデッキを使う)。

変わるのはデッキの名前と、上限と、プリセットの当て先だけ。カード・ノート・学習の記録には触らない。
デッキの中身を書き換えるので、iPhone がその日まだ学んでいない時(朝いちばん・夜)に送る
(設計書「巻き戻りの元と守り」)。送った後は「iPhone で同期してから学ぶ」。

既定は下見。--apply で、写しを取ってから書き、確かめ、同期する。確かめで止まったら写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない)。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

OLD_PARENT = "A.旧デッキ"
DEFAULT_ROW = "04 帳"
# (帳の名前の頭, 行き先の行)。上から順に見る。
MOVE_RULES = [
    ("ATSUの表現・構文", "02 昼・声に出す"),
    ("International Phonetic Alphabet", "02 昼・声に出す"),
    ("ATSU 日常英会話", "99 倉庫(出さない)"),
]
# 移さない帳(空になった古い親など。名前替えでなく、そのまま残す)
KEEP = {"02.単語・MindTips"}
# 2026-12-08 夜: ユーザーの決めで 04 も新規を出す(1 日 10)ことになり、04 の「新規 0」は外した。
# 新規の上限の持ち主は今は deck_limits.py と表 deck_limits.json(この台本をもう一度回しても 0 に戻さない)
ROW_NEW_LIMITS = {}
NEW_LIMIT_EXCEPTIONS = []  # (行の下のデッキの名前の頭, 新規の上限)。例: ("04 帳::01-2.でる順パス単", 5)
ENSURE_DECKS = ["03 すきま・自分の弱点::00 あなたが追加"]  # capture.CAPTURE_DECK
# 行ごとのプリセット(行のデッキと、その下の全部に当てる)。無ければ行の今のプリセットを写して作り、
# 欄だけを変える(新規の数・保持率などは写した元のまま)。2026-12-08 の決め 3 ア:
# 03 の同じノートの 2 枚目・3 枚目は翌日以降に回す(新規・復習・日をまたぐ学習中の 3 つ)。
ROW_PRESETS = {
    "03 すきま・自分の弱点": ("母艦 03 弱点", {("new", "bury"): True, ("rev", "bury"): True,
                                            ("buryInterdayLearning",): True}),
}


def get_path(conf, path):
    for k in path:
        conf = conf.get(k) if isinstance(conf, dict) else None
    return conf


def set_path(conf, path, value):
    for k in path[:-1]:
        conf = conf.setdefault(k, {})
    conf[path[-1]] = value


def row_for(child: str) -> str:
    for head, row in MOVE_RULES:
        if child.startswith(head):
            return row
    return DEFAULT_ROW


def plan(col):
    """変える物を、移した後の名前で決める(下見でも同じ数が出るように、移しを書く前に先回りして数える)。"""
    names = {d.name: d.id for d in col.decks.all_names_and_ids()}
    moves = []
    for name, did in sorted(names.items()):
        parts = name.split("::")
        if len(parts) != 2 or parts[0] != OLD_PARENT or parts[1] in KEEP:
            continue
        new = f"{row_for(parts[1])}::{parts[1]}"
        if new in names:
            raise common.CoachStop(f"行き先に同じ名前のデッキがもうある: {new}(手で確かめる)")
        moves.append((did, name, new))
    future = {did: name for name, did in names.items()}
    for did, old, new in moves:
        for d in [did] + [c[1] for c in col.decks.children(did)]:
            future[d] = new + future[d][len(old):]
    ensure = [n for n in ENSURE_DECKS if n not in names]

    def under(row):
        if row not in future.values():
            raise common.CoachStop(f"行のデッキが無い: {row}")
        return [d for d, n in sorted(future.items(), key=lambda x: x[1])
                if (n == row or n.startswith(row + "::")) and not col.decks.get(d).get("dyn")]

    limits = []
    for row, limit in ROW_NEW_LIMITS.items():
        for d in under(row):
            want = next((v for head, v in NEW_LIMIT_EXCEPTIONS if future[d].startswith(head)), limit)
            cur = col.decks.get(d).get("newLimit")
            if cur != want:
                limits.append((d, future[d], cur, want))
    presets = []
    confs = {c["name"]: c for c in col.decks.all_config()}
    for row, (preset, fields) in ROW_PRESETS.items():
        conf = confs.get(preset)
        diff = [(path, None if conf is None else get_path(conf, path), v) for path, v in fields.items()
                if conf is None or get_path(conf, path) != v]
        assign = [d for d in under(row) if conf is None or col.decks.get(d).get("conf") != conf["id"]]
        made = [n for n in ensure if n.startswith(row + "::")]
        if diff or assign or made:
            presets.append((row, preset, diff, assign, made))
    return moves, ensure, limits, presets


def counts(col, did) -> tuple:
    dids = [did] + [c[1] for c in col.decks.children(did)]
    q = ",".join(str(x) for x in dids)
    return (col.db.scalar(f"select count() from cards where did in ({q}) or odid in ({q})"),
            col.db.scalar(f"select count() from revlog where cid in (select id from cards where did in ({q}) or odid in ({q}))"))


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            len(col.decks.all_names_and_ids()), col.db.scalar("select scm from col"))


def write(col, moves, ensure):
    for did, _old, new in moves:
        col.decks.rename(did, new)
    for name in ensure:
        col.decks.id(name, create=True)
    _m, _e, limits, presets = plan(col)  # 移した後の id で決め直す
    for did, _name, _old, limit in limits:
        deck = col.decks.get(did)
        deck["newLimit"] = limit
        col.decks.save(deck)
    for row, preset, _diff, assign, _made in presets:
        conf = {c["name"]: c for c in col.decks.all_config()}.get(preset)
        if conf is None:
            row_did = col.decks.id_for_name(row)
            conf = col.decks.get_config(col.decks.add_config_returning_id(
                preset, clone_from=col.decks.config_dict_for_deck_id(row_did)))
        for path, value in ROW_PRESETS[row][1].items():
            set_path(conf, path, value)
        col.decks.update_config(conf)
        for d in assign:
            deck = col.decks.get(d)
            deck["conf"] = conf["id"]
            col.decks.save(deck)


def restore_to(dst):
    import tidy_cards
    tidy_cards.restore(dst)
    return common.open_col()


def main() -> None:
    if sys.stdout:  # pythonw では None(2026-12-09 の総点検)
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
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        moves, ensure, limits, presets = plan(col)
        before = {did: counts(col, did) for did, _, _ in moves}
        total = totals(col)
        for did, old, new in moves:
            common.log(f"移す: {old} → {new}(カード {before[did][0]} 枚・記録 {before[did][1]} 件)")
        for name in ensure:
            common.log(f"作る: {name}(取り込みが使うデッキ。行のプリセットを先に当てる)")
        by_value = {}
        for _did, name, old, limit in limits:
            by_value.setdefault((old, limit), []).append(name)
        for (old, limit), ns in sorted(by_value.items(), key=str):
            common.log(f"上限: 新規(このデッキ)を {old} → {limit}: {len(ns)} 個(例 {ns[0]})")
        for row, preset, diff, assign, made in presets:
            for path, old, new in diff:
                common.log(f"プリセット: 「{preset}」の {'.'.join(path)} を {old} → {new}"
                           + ("(行の今のプリセットを写して作る)" if old is None else ""))
            common.log(f"プリセット: 「{preset}」を当てる {len(assign) + len(made)} 個(行 {row} を含む): "
                       + " / ".join([col.decks.name(d) for d in assign] + made))
        common.log(f"合わせて 移す {len(moves)} 帳・作る {len(ensure)} 個・上限 {len(limits)} 個・プリセット {len(presets)} 行")
        if not moves and not ensure and not limits and not presets:
            common.log("変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        if auth:
            col, dst = common.backup(col, "before_move_decks")
            common.log(f"写しを取りました: {dst}")
        try:
            write(col, moves, ensure)
            problems = []
            for did, old, new in moves:
                if col.decks.name(did) != new:
                    problems.append(f"{old} の名前が {col.decks.name(did)}")
                if counts(col, did) != before[did]:
                    problems.append(f"{new} の数が {before[did]} → {counts(col, did)}")
            after = totals(col)
            want = total[:3] + (total[3] + len(ensure), total[4])
            if after != want:
                problems.append(f"全体の数(カード・ノート・記録・デッキ・全同期の印)が {want} のはずが {after}")
            if plan(col) != ([], [], [], []):
                problems.append("まだ変えていない物が残っている")
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                col = restore_to(dst)
            raise
        common.log(f"確かめ OK: カード・ノート・記録の数と全同期の印は前と同じ・デッキは {len(ensure)} 増 {after[:4]}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                # 送れなかった変更を写しに残すと、次の台本の同期が時刻を選ばずに送る(見直し)。写しへ戻す
                col.close(downgrade=False)
                col = restore_to(dst)
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            pending = col.db.scalar("select (select count() from decks where usn = -1)"
                                    " + (select count() from deck_config where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないデッキ・プリセットが {pending} 個残った(1 回目の同期は済み)")
            if plan(col) != ([], [], [], []):
                raise common.CoachStop("同期の後に、変えたはずの物が戻っている(巻き戻り。手で確かめる)")
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
