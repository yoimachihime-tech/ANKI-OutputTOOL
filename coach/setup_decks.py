"""S0 準備: 母艦の親のデッキ 7 つを作り、Easy Days の土日を「最小」にする。

既定は下見(何も書かない)。--apply で、写しを取ってから書き、ふつうの同期で AnkiWeb へ送る。
今あるデッキ・ノート・カード・履歴には触らない(並べ替えはユーザーが手で行う)。
設計と完了の条件は coach/DESIGN.md の「S0 準備」。

--col <path> を渡すと、そのコレクションに対して動く(試し用。同期はしない)。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

PARENT_DECKS = [
    "00 予定",
    "01 朝・物語(聞く・読む)",
    "02 昼・声に出す",
    "03 すきま・自分の弱点",
    "04 帳",
    "05 夜・出口",
    "99 倉庫(出さない)",
]
# Easy Days の並びは月曜が 0(Anki の load_balancer.rs の interval_to_weekday)。1.0=ふつう 0.5=少なめ 0.0=最小
REST_WEEKDAYS = (5, 6)  # 土・日
MINIMUM = 0.0
# 行ごとの専用プリセット: デッキ名 → (プリセット名, 新規の 1 日の上限)。Default を元に写して作る。
# 01・02 の新規の上限は None = ここでは書かない(持ち主は表 deck_limits.json のつまみ「01 の新規」「02 の新規」
# = deck_limits.py が毎朝書く。2026-12-08 夜の見直しの 5 とユーザーの決め:ここに 2・1 を持つと、回し直した時に
# 表の値を戻してしまう)。プリセットを作って付けるだけ。
ROW_PRESETS = {
    "01 朝・物語(聞く・読む)": ("母艦 01 物語", None),
    "02 昼・声に出す": ("母艦 02 声", None),
}


def counts(col) -> dict:
    q = col.db.scalar
    return {
        "デッキ": len(col.decks.all_names_and_ids()),
        "ノート": q("select count() from notes"),
        "カード": q("select count() from cards"),
        "履歴": q("select count() from revlog"),
    }


def plan(col):
    names = {d.name for d in col.decks.all_names_and_ids()}
    # 行の番号(先頭 2 文字)で「もうある」を見る = 00 は看板で名前が毎朝変わる(見直しの一覧 4:名前で見ると 00 が 2 つ目として作られる)
    heads = {n.split("::")[0][:3] for n in names if "::" not in n}
    new_decks = [n for n in PARENT_DECKS if n not in names and n[:3] not in heads]
    used = set()
    for d in col.decks.all_names_and_ids():
        deck = col.decks.get(d.id)
        if deck and not deck.get("dyn"):
            used.add(deck.get("conf", 1))
    conf_changes = []
    for conf in col.decks.all_config():
        if conf["id"] not in used:
            continue
        before = list(conf.get("easyDaysPercentages") or [1.0] * 7)
        if len(before) != 7:
            before = [1.0] * 7
        after = list(before)
        for wd in REST_WEEKDAYS:
            after[wd] = MINIMUM
        if after != before:
            conf_changes.append((conf, before, after))
    return new_decks, conf_changes


def plan_presets(col) -> list:
    """付けるべきプリセットの一覧 [(デッキ名, プリセット名, 新規の上限)]。もう付いている物は除く。"""
    out = []
    for deck_name, (preset, per_day) in ROW_PRESETS.items():
        did = col.decks.id_for_name(deck_name)
        conf = col.decks.config_dict_for_deck_id(did) if did else None
        if conf and conf["name"] == preset and (per_day is None or conf["new"]["perDay"] == per_day):
            continue
        out.append((deck_name, preset, per_day))
    return out


def apply_presets(col, items) -> None:
    by_name = {c["name"]: c for c in col.decks.all_config()}
    for deck_name, preset, per_day in items:
        conf = by_name.get(preset)
        if conf is None:
            conf = col.decks.add_config_returning_id(preset, clone_from=col.decks.get_config(1))
            conf = col.decks.get_config(conf)
        if per_day is not None:  # None = 上限の持ち主は deck_limits の表(作った時は Default の値のまま、次の朝に表の値へ)
            conf["new"]["perDay"] = per_day
        e = list(conf.get("easyDaysPercentages") or [1.0] * 7)
        if len(e) != 7:
            e = [1.0] * 7
        for wd in REST_WEEKDAYS:
            e[wd] = MINIMUM
        conf["easyDaysPercentages"] = e
        col.decks.update_config(conf)
        by_name[preset] = conf
        did = col.decks.id(deck_name, create=True)
        deck = col.decks.get(did)
        deck["conf"] = conf["id"]
        col.decks.save(deck)


def show(new_decks, conf_changes, before_counts) -> None:
    common.log(f"今の数: {before_counts}")
    common.log(f"作るデッキ {len(new_decks)} 個: {new_decks}")
    for conf, b, a in conf_changes:
        common.log(f"Easy Days を変えるプリセット「{conf['name']}」: {b} → {a}")
    if not conf_changes:
        common.log("Easy Days: 変える物はありません(もう土日が最小)")
    common.log("変えない物: 今あるデッキ・ノート・カード・履歴(0 件を変更)")


def apply(col, new_decks, conf_changes) -> None:
    for name in new_decks:
        col.decks.id(name, create=True)
    for conf, _b, after in conf_changes:
        conf["easyDaysPercentages"] = after
        col.decks.update_config(conf)


def verify(col, before_counts, created: int) -> None:
    after = counts(col)
    names = {d.name for d in col.decks.all_names_and_ids()}
    problems = []
    # plan と同じく行の番号で見る(00 は看板で名前が毎朝変わる = 名前で見ると 00 が無い扱いになる。2026-12-09 の総点検)
    heads = {n.split("::")[0][:3] for n in names if "::" not in n}
    missing = [n for n in PARENT_DECKS if n not in names and n[:3] not in heads]
    if missing:
        problems.append(f"見つからないデッキ: {missing}")
    if after["デッキ"] != before_counts["デッキ"] + created:
        problems.append(f"デッキ数 {before_counts['デッキ']} + {created} != {after['デッキ']}")
    for k in ("ノート", "カード", "履歴"):
        if after[k] != before_counts[k]:
            problems.append(f"{k} が {before_counts[k]} → {after[k]} に変わった")
    for conf in col.decks.all_config():
        e = conf.get("easyDaysPercentages") or []
        if len(e) == 7 and any(e[wd] != MINIMUM for wd in REST_WEEKDAYS):
            # 使われていないプリセットは変えないので、使われている物だけ見る
            if col.decks.decks_using_config(conf):
                problems.append(f"プリセット「{conf['name']}」の土日が最小でない: {e}")
    if problems:
        raise common.CoachStop("確かめで食い違い: " + " / ".join(problems))
    common.log(f"確かめ OK: {after}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="実際に書いて同期する")
    ap.add_argument("--col", help="試し用のコレクション(同期しない)")
    args = ap.parse_args()

    if args.col:
        from anki.collection import Collection
        col = Collection(args.col)
        auth = None
    else:
        auth = common.load_auth()
        col = common.open_col()
    try:
        if auth:
            col, _ = common.sync(col, auth)
        before = counts(col)
        new_decks, conf_changes = plan(col)
        presets = plan_presets(col)
        show(new_decks, conf_changes, before)
        for deck_name, preset, per_day in presets:
            common.log(f"プリセットを付ける: {deck_name} ← 「{preset}」(新規 1 日 {'表 deck_limits.json の値' if per_day is None else str(per_day) + ' 枚'}・土日は最小)")
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        if not new_decks and not conf_changes and not presets:
            common.log("変える物がありません")
            return
        if auth:
            col, dst = common.backup(col, "before_setup_decks")
            common.log(f"写しを取りました: {dst}")
        apply(col, new_decks, conf_changes)
        apply_presets(col, presets)
        verify(col, before, len(new_decks))
        left = plan_presets(col)
        if left:
            raise common.CoachStop(f"プリセットが付いていない: {left}")
        if auth:
            col, how = common.sync(col, auth)
            col, how2 = common.sync(col, auth)
            if how2 != "NO_CHANGES":
                raise common.CoachStop(f"2 回目の同期が {how2}(行き違いの恐れ)")
            common.log("AnkiWeb へ送りました。iPhone で同期すると親のデッキが見えます。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
