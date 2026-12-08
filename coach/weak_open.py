"""03 の弱点の型「母艦 弱点 v1」の次の面を開ける(夜の組。設計書「03 の作り直し」)。

- 面 n−1 のカードが育ったら(安定度・直近の答え・忘れの数)、ノートの Open n に印を書く。印が入ると Anki が
  面 n のカードを同じデッキに作る(型のテンプレが {{#Openn}} で囲んである)。1 晩に 1 ノート 1 面まで。
- 面 3 で続けて「良い」以上 → 札「母艦::今日の型の候補」(05 の今日の型へ上げる候補)。
- 段と上がる決まりの値は表 weak_rules.json(判定で直す時もコードは直さない)。

既定は下見。--apply で書く前の写しを取り、書いて確かめ、ふつうの同期で送る。--col で写しに回す(同期しない)。
全同期の印(scm)・usn には触らない。確かめで食い違い・同期の失敗は、書く前の写しへ戻す(board.py と同じ作り)。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import weak_type as wt  # noqa: E402

RULES_PATH = os.path.join(HERE, "weak_rules.json")


def load_rules(path: str = None) -> dict:
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# 決まり(カードの様子 → 開けるか)。様子は dict なので、試験は手で作った様子で確かめる
# ---------------------------------------------------------------------------
def card_state(col, cid: int) -> dict:
    card = col.get_card(cid)
    ms = getattr(card, "memory_state", None)
    stab = float(ms.stability) if ms and getattr(ms, "stability", 0) else float(card.ivl)  # FSRS が無ければ間隔
    eases = list(col.db.list("select ease from revlog where cid = ? and ease between 1 and 4 order by id", cid))
    return {"type": card.type, "queue": card.queue, "stability": stab, "lapses": card.lapses, "eases": eases}


def should_open(rule: dict, st: dict) -> bool:
    if st["queue"] == -1 or st["type"] == 0:  # 保留・まだ新規
        return False
    if st["stability"] < rule.get("min_stability_days", 0):
        return False
    if "last_ease_min" in rule and (not st["eases"] or st["eases"][-1] < rule["last_ease_min"]):
        return False
    if "max_lapses" in rule and st["lapses"] > rule["max_lapses"]:
        return False
    return True


def good_streak(st: dict, n: int) -> bool:
    """直近 n 回の答えが全部「良い」(3)以上。"""
    return len(st["eases"]) >= n and all(e >= 3 for e in st["eases"][-n:]) and st["queue"] != -1


def plan(col, rules: dict) -> tuple:
    """(開ける [(ノート id, 面 n)], 札を足す [ノート id])"""
    m = col.models.by_name(wt.MODEL_NAME)
    if not m:
        return [], []
    names = [f["name"] for f in m["flds"]]
    opens, tags = [], []
    tp = rules.get("today_pattern") or {}
    for nid, flds, ntags in col.db.all("select id, flds, tags from notes where mid = ?", m["id"]):
        v = dict(zip(names, flds.split("\x1f")))
        cards = dict(col.db.all("select ord, id from cards where nid = ?", nid))
        for n in sorted(int(k) for k in rules["open"]):
            rule = rules["open"][str(n)]
            if not v.get(f"F{n}Front") or v.get(f"Open{n}"):
                continue
            cid = cards.get(rule["from_face"] - 1)
            if cid is not None and should_open(rule, card_state(col, cid)):
                opens.append((nid, n))
            break  # 開けていない一番前の面だけを見る(1 晩に 1 面まで)
        if tp:
            cid = cards.get(tp["face"] - 1)
            if cid is not None and tp["tag"].lower() not in ntags.lower().split() \
                    and good_streak(card_state(col, cid), tp["streak_good"]):
                tags.append(nid)
    return opens, tags


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"))


def write(col, opens: list, tags: list, rules: dict) -> None:
    for nid, n in opens:
        note = col.get_note(nid)
        note[f"Open{n}"] = "1"
        col.update_note(note)
    for nid in tags:
        note = col.get_note(nid)
        note.add_tag(rules["today_pattern"]["tag"])
        col.update_note(note)


def check(col, before: tuple, opens: list, rules: dict) -> list:
    after = totals(col)
    p = []
    want = (before[0] + len(opens), before[1], before[2], before[3])
    if after != want:
        p.append(f"数(カード・ノート・記録・全同期の印)が {want} のはずが {after}")
    for nid, n in opens:
        # 家のデッキで比べる(フィルターデッキに入っている面は odid が家。見直し A)
        decks = col.db.all("select ord, case when odid then odid else did end from cards where nid = ?", nid)
        d = dict(decks)
        if n - 1 not in d:
            p.append(f"ノート {nid} の面 {n} のカードが無い")
        elif d[n - 1] != d.get(0):
            p.append(f"ノート {nid} の面 {n} のカードが面 1 と別のデッキ")
    o2, t2 = plan(col, rules)
    if set(o2) & set(opens) or t2:
        p.append("まだ書いていない物が残っている")
    return p


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col", help="写しのコレクション(同期しない)")
    args = ap.parse_args()
    rules = load_rules()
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
        opens, tags = plan(col, rules)
        for nid, n in opens:
            common.log(f"面を開ける: ノート {nid} の面 {n}")
        if tags:
            common.log(f"札「{rules['today_pattern']['tag']}」を足す: {len(tags)} ノート")
        if not opens and not tags:
            common.log("03 の面を開ける: 変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = totals(col)
        if auth:
            col, dst = common.backup(col, "before_weak_open")
        try:
            write(col, opens, tags, rules)
            problems = check(col, before, opens, rules)
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
        common.log(f"03 の面を開けました: {len(opens)} 面・札 {len(tags)}" + ("・AnkiWeb へ送りました" if auth else ""))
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
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
