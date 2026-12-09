"""答えがぶれる問いに、答えを 1 つに決める条件を足す(2026-12-09 のユーザーの選び「問いを直す」)。

中身(カードの文)は私的な物なので、リポジトリに置かない = %LOCALAPPDATA%/AnkiCoach/question_fix.json の表を読む:
  {"型": ノートタイプ名, "欄": 足す欄, "行": [{"nid", "answer_has"(Answer 欄にある文字 = 取り違えの守り), "add"}]}
- 足すのは欄の末尾に「<br><br>」+ add(HTML の印は逃がす)。もう入っている行は飛ばす(何度回しても同じ)。
- ノートが無い・型が違う・Answer に answer_has が無い行は書かずに記録に出す。
- 変わるのは表の行の欄だけ(カード・スケジュール・記録・全同期の印は変わらない)。
- 書くのはノートの行の欄だけを直に(col.update_note は使わない)。update_note は面の条件を見直し、前に消したカードを
  作り直す(12/9 本物の写しで 2 枚できた = 面 1 を消してあったノート)。直に書くので、並べ替えの欄・先頭の欄
  (csum の元)は書かない(当たれば止まる)。

既定は下見。--apply で、同期 → 写し → 書く → 確かめ → 同期 → 送っていない行 0。--col <path> は試し(同期・写しなし・記録はそのフォルダ)。
"""
import argparse
import html
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

TABLE = os.path.join(common.DATA_DIR, "question_fix.json")
SEP = "<br><br>"
FIELD_SEP = "\x1f"  # Anki のノートの欄の区切り


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        t = json.load(f)
    if not isinstance(t.get("行"), list) or not t.get("型") or not t.get("欄"):
        raise common.CoachStop(f"表の形が違う: {path}")
    return t


def plan(col, t: dict) -> dict:
    """{"write": [(nid, new_value)], "done": [nid], "bad": [(nid, 理由)]}"""
    out = {"write": [], "done": [], "bad": []}
    m = col.models.by_name(t["型"])
    if not m:
        out["bad"].append((None, f"型が無い: {t['型']}"))
        return out
    names = [f["name"] for f in m["flds"]]
    if t["欄"] not in names or "Answer" not in names:
        out["bad"].append((None, f"欄が無い: {t['欄']}"))
        return out
    idx = names.index(t["欄"])
    if idx == 0 or idx == m["sortf"]:
        out["bad"].append((None, f"先頭か並べ替えの欄は直に書かない: {t['欄']}"))
        return out
    for r in t["行"]:
        nid = int(r["nid"])
        if not col.db.scalar("select count() from notes where id = ?", nid):
            out["bad"].append((nid, "ノートが無い"))
            continue
        n = col.get_note(nid)
        if n.mid != m["id"]:
            out["bad"].append((nid, "型が違う"))
            continue
        if r["answer_has"] not in n["Answer"]:
            out["bad"].append((nid, "Answer に目印の文字が無い(取り違えの守り)"))
            continue
        add = SEP + html.escape(r["add"], quote=False)
        if n[t["欄"]].endswith(add):
            out["done"].append(nid)
            continue
        out["write"].append((nid, n[t["欄"]] + add))
    return out


def write(col, t: dict, items: list) -> None:
    """欄だけを直に書く(カードを作らない)。mod を今に・usn を -1(送る印)に。"""
    m = col.models.by_name(t["型"])
    idx = [f["name"] for f in m["flds"]].index(t["欄"])
    now = int(time.time())
    for nid, value in items:
        fields = list(col.get_note(nid).fields)
        fields[idx] = value
        col.db.execute("update notes set flds = ?, mod = ?, usn = -1 where id = ?", FIELD_SEP.join(fields), now, nid)


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"), col.db.scalar("select usn from col"),
            col.db.scalar("select sum(due) + sum(ivl) + sum(reps) + sum(queue) from cards"))


def main(argv=None) -> None:
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--table", default=TABLE)
    args = ap.parse_args(argv)
    if args.col:  # 試しは本物の記録に書かない
        common.LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(args.col)), "coach.log")
    try:
        t = load(args.table)
    except common.CoachStop as e:
        common.fail(str(e))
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
        p = plan(col, t)
        for nid, why in p["bad"]:
            common.log(f"問いの直し: 書かない {nid}: {why}")
        if not p["write"]:
            common.log(f"問いの直し: 変える物はありません(もう入っている {len(p['done'])} 件)")
            return
        common.log(f"問いの直し: {t['欄']} に条件を足す {len(p['write'])} 件(もう入っている {len(p['done'])} 件)")
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = totals(col)
        if auth:
            col, dst = common.backup(col, "before_question_fix")
            common.log(f"問いの直し: 書く前の写し {dst}")
        try:
            # transact の中で書く = コレクションの変更の印(col.mod)が進み、閉じて開き直した後の同期でも送られる。
            # 途中で落ちた時は書いた分が戻る(12/9 置く前の見直し A:直の execute だけだと col.mod が進まない)
            col.db.transact(lambda: write(col, t, p["write"]))
            problems = []
            if totals(col) != before:
                problems.append(f"数・全同期の印・カードの予定が {before} のはずが {totals(col)}")
            again = plan(col, t)
            if again["write"] or {n for n, _w in p["write"]} - set(again["done"]):
                problems.append("書いた後にもまだ足す物が残っている")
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
            left = common.unsent(col, ("notes",))
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った")
        common.log(f"問いの直し: {len(p['write'])} 件に条件を足しました" + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        common.log("問いの直し: 止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
