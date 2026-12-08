"""03 の弱点の型「母艦 弱点 v1」の次の面を開ける(夜の組。設計書「03 の作り直し」)。

- 面 n−1 のカードが育ったら(安定度・直近の答え・忘れの数)、ノートの Open n に印を書く。印が入ると Anki が
  面 n のカードを同じデッキに作る(型のテンプレが {{#Openn}} で囲んである)。1 晩に 1 ノート 1 面まで。
- 形が「場面で言う」の面で、復習の答えが続けて「良い」以上 → 札「母艦::今日の型の候補」(05 の今日の型へ上げる候補。見直し G)。
- 開けて生えたカードは家のデッキの新規の先頭に出す(ユーザーの決め E)。送った後に送っていない行 0 を見る(見直し O)。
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
    # 今日の型の候補の「続けて良い」は復習の答え(type = 1)だけで数える(学び直し・フィルターの答えは入れない。見直し G)
    review = list(col.db.list("select ease from revlog where cid = ? and type = 1 and ease between 1 and 4 order by id", cid))
    return {"type": card.type, "queue": card.queue, "stability": stab, "lapses": card.lapses, "eases": eases,
            "review_eases": review}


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
    """直近 n 回の復習の答えが全部「良い」(3)以上(review_eases が無い様子は eases)。"""
    es = st.get("review_eases", st["eases"])
    return len(es) >= n and all(e >= 3 for e in es[-n:]) and st["queue"] != -1


def say_face(values: dict, form: str) -> int:
    """形が form の、開いている面の番号(面 1 か Open の印がある面)。無ければ 0(見直し G = 面の番号で決めない)。"""
    for n in range(1, wt.N_FACES + 1):
        if wt.face_form(values, n) == form and (n == 1 or values.get(f"Open{n}")):
            return n
    return 0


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
            n_tp = say_face(v, tp["form"])
            cid = cards.get(n_tp - 1) if n_tp else None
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


def fresh_faces(col, opens: list) -> list:
    """開ける面のうち、まだカードが無い物(印を消して書き直した面はカードが残っている = 増えない。見直し B)。"""
    return [(nid, n) for nid, n in opens if not col.db.scalar("select 1 from cards where nid = ? and ord = ?", nid, n - 1)]


def place_first(col, cids: list) -> int:
    """新しいカードを、家のデッキの今の新規の先頭に出す(ユーザーの決め E)。並びは cids の順。
    家のデッキごとに、ほかの新規カードの最小の due より小さい値を入れる(ほかのカードは動かさない = shift しない)。
    最小が 0 に近いと due は負になる(Anki の新規の並びは due の小さい順なので先頭に出る)。動かした枚数を返す。"""
    if not cids:
        return 0
    q = ",".join(map(str, cids))
    home = dict(col.db.all(f"select id, case when odid then odid else did end from cards where id in ({q}) and type = 0"))
    moved = 0
    for did in dict.fromkeys(home[c] for c in cids if c in home):
        mine = [c for c in cids if home.get(c) == did]
        # 家のデッキでの並びの値で比べる(フィルターデッキに入っている新規は odue が家での位置。見直しの一覧 6)
        low = col.db.scalar(f"select min(case when odid then odue else due end) from cards where type = 0 "
                            f"and (case when odid then odid else did end) = ? and id not in ({q})", did)
        if low is None:
            continue  # ほかに新規が無い = もう先頭
        for i, cid in enumerate(mine):
            card = col.get_card(cid)
            due = low - len(mine) + i
            if card.odid:
                card.odue = due
            else:
                card.due = due
            col.update_card(card)
            moved += 1
    return moved


def unsent(col) -> int:
    """送っていない行(usn = -1)の数。送った後に 0 であること(見直し O)。"""
    return col.db.scalar("select count() from cards where usn = -1") + col.db.scalar("select count() from notes where usn = -1")


def check(col, before: tuple, opens: list, rules: dict, fresh: list = None) -> list:
    after = totals(col)
    p = []
    fresh = opens if fresh is None else fresh
    want = (before[0] + len(fresh), before[1], before[2], before[3])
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
        fresh = fresh_faces(col, opens)
        if auth:
            col, dst = common.backup(col, "before_weak_open")
        try:
            before_ids = set(col.db.list("select id from cards"))
            write(col, opens, tags, rules)
            order = {nid_n: i for i, nid_n in enumerate(opens)}
            new = sorted(col.db.all("select id, nid, ord from cards where id not in (%s)" % (",".join(map(str, before_ids)) or "0")),
                         key=lambda r: order.get((r[1], r[2] + 1), len(order)))
            place_first(col, [r[0] for r in new])
            problems = check(col, before, opens, rules, fresh)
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
            left = unsent(col)
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った")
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
