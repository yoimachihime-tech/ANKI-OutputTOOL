"""02 の声のカードを、同じ話の 01 の物語のカードを学んだ後に出す(設計書の「02 の声を 01 の物語の後に出す」)。

表 story_rules.json の「後に出す」= [{前の型, 後の型, 組の欄, 組の札の頭}]・「待ちの札」。
- 後の型のノートで、カードが全部新規の物を、同じ週の札(組の札の頭で始まる札)・同じ組の欄の前の型のノートと組にする。
- 前の型のノートに新規のカードが残る → 後の型の新規カードを保留にして待ちの札を付ける。
- 残らない(全部一度学んだ)→ 待ちの札のある物だけ、保留を外して札を取る。
- 組が見つからない物・学んだ後のカード・札の無い保留(手で止めた物)には触らない。
- 前の型の新規カードのうち保留の物は数えない(物語を手で保留にしても、声が待ち続けない)。
- 保留にしたカードの id を状態のファイル(voice_gate_held.json)にも残す = 札だけ消えても外せる。
- 手で保留を外して学んだ声に残った待ちの札は取る(カードには触らない)。

朝の組(4:30・12:00)で story_put の後に回す。既定は下見。--apply で、写しを取ってから書き、確かめ、同期する。
--col <path> は試し用(同期しない・写しを取らない)。変わるのは後の型のカードの queue とノートの札だけ。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import story_make as sm  # noqa: E402


def _pair_key(col, note, field: str, prefix: str):
    names = [f["name"] for f in col.models.get(note.mid)["flds"]]
    if field not in names:
        return None
    weeks = sorted(t.lower() for t in note.tags if t.lower().startswith(prefix.lower()))
    if not weeks:
        return None
    return weeks[0], note.fields[names.index(field)].strip()


def state_path(col_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(col_path)), "voice_gate_held.json")


def load_held(path: str) -> set:
    try:
        with open(path, encoding="utf-8") as f:
            return {int(c) for c in json.load(f)}
    except FileNotFoundError:
        return set()


def save_held(path: str, held: set) -> None:
    data = json.dumps(sorted(held)).encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def plan(col, rules: dict, held_cids: set = frozenset()) -> dict:
    """{"hold": [(nid, [cid...])], "free": [(nid, [cid...])], "lone": [nid...], "untag": [nid...]}"""
    tag = rules["待ちの札"]
    out = {"hold": [], "free": [], "lone": [], "untag": [], "skipped": []}
    for row in rules.get("後に出す", []):
        before = col.models.by_name(row["前の型"])
        after = col.models.by_name(row["後の型"])
        if not before or not after:
            continue
        open_keys = {}
        skipped_keys = set()
        for nid in col.db.list("select id from notes where mid = ?", before["id"]):
            k = _pair_key(col, col.get_note(nid), row["組の欄"], row["組の札の頭"])
            if k is None:
                continue
            new_left = col.db.scalar("select count() from cards where nid = ? and type = 0 and queue != -1", nid) or 0
            # 物語のカードが全部「新規のまま保留」= 手で飛ばした物語。声も待たせたまま
            # (2026-12-10 ユーザーの判断 voice-skip-story)
            states = col.db.all("select type, queue from cards where nid = ?", nid)
            skipped = bool(states) and all(t == 0 and q == -1 for t, q in states)
            if skipped:
                skipped_keys.add(k)
            open_keys[k] = open_keys.get(k, False) or bool(new_left) or skipped
        for nid in col.db.list("select id from notes where mid = ?", after["id"]):
            note = col.get_note(nid)
            cards = col.db.all("select id, type, queue from cards where nid = ?", nid)
            if not cards:
                continue
            if any(t != 0 for _c, t, _q in cards):  # 一度でも学んだ物のカードは触らない
                if note.has_tag(tag):  # 手で保留を外して学んだ = 札だけ取る
                    out["untag"].append(nid)
                continue
            tagged = note.has_tag(tag)
            mine = [c for c, _t, q in cards if q == -1 and (tagged or c in held_cids)]
            held = bool(mine)
            k = _pair_key(col, note, row["組の欄"], row["組の札の頭"])
            if k is None or k not in open_keys:
                out["lone"].append(nid)
                if held:  # 待っていた物語が無くなった = 待つ物が無いので出す
                    out["free"].append((nid, mine))
                continue
            if open_keys[k]:
                if k in skipped_keys:
                    out["skipped"].append(nid)
                live = [c for c, _t, q in cards if q != -1]
                if live:  # 札の無い保留(手で止めた物)は live が空 = 触らない
                    out["hold"].append((nid, live))
            elif held:
                out["free"].append((nid, mine))
    return out


def write(col, p: dict, tag: str) -> None:
    hold = [c for _n, cs in p["hold"] for c in cs]
    if hold:
        col.sched.suspend_cards(hold)
    for nid, _cs in p["hold"]:
        note = col.get_note(nid)
        if not note.has_tag(tag):
            note.add_tag(tag)
            col.update_note(note)
    free = [c for _n, cs in p["free"] for c in cs]
    if free:
        col.sched.unsuspend_cards(free)
    for nid in [n for n, _cs in p["free"]] + p.get("untag", []):
        note = col.get_note(nid)
        if note.has_tag(tag):
            note.remove_tag(tag)
            col.update_note(note)


def next_held(held: set, p: dict) -> set:
    out = set(held)
    out |= {c for _n, cs in p["hold"] for c in cs}
    out -= {c for _n, cs in p["free"] for c in cs}
    return out


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"))


def main(argv=None) -> None:
    if sys.stdout is not None:  # pythonw(朝のタスク)では stdout が無い
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--rules", help="試し用の表")
    args = ap.parse_args(argv)
    rules = sm.load_rules(args.rules)
    tag = rules["待ちの札"]
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        try:
            auth = common.load_auth()
        except common.CoachStop as e:
            common.fail(str(e))
        col = common.open_col()
    if args.col:  # 試しは本物の記録に書かない
        common.LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(args.col)), "coach.log")
    spath = state_path(args.col or common.COL_PATH)
    held = load_held(spath)
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        held &= set(col.db.list("select id from cards"))  # 消えたカードは忘れる
        p = plan(col, rules, held)
        n_hold = sum(len(cs) for _n, cs in p["hold"])
        n_free = sum(len(cs) for _n, cs in p["free"])
        if p["lone"]:
            common.log(f"声の待ち: 組の物語が見つからない声のノート {len(p['lone'])} 件(触りません)")
        if p["skipped"]:
            common.log(f"声の待ち: 物語を全部保留(飛ばした)にした組の声 {len(p['skipped'])} 件は待たせたまま")
        if not p["hold"] and not p["free"] and not p["untag"]:
            common.log("声の待ち: 変える物はありません")
            return
        common.log(f"声の待ち: 物語がまだの声を保留 {n_hold} 枚・物語を学んだ声の保留を外す {n_free} 枚"
                   + (f"・学んだ声に残った待ちの札を取る {len(p['untag'])} 件" if p["untag"] else ""))
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = totals(col)
        if auth:
            col, dst = common.backup(col, "before_voice_gate")
            common.log(f"声の待ち: 書く前の写し {dst}")
        try:
            write(col, p, tag)
            problems = []
            if totals(col) != before:
                problems.append(f"全体の数(カード・ノート・記録・全同期の印)が {before} のはずが {totals(col)}")
            new_held = next_held(held, p)
            again = plan(col, rules, new_held)
            if any(cs for _n, cs in again["hold"]) or again["free"] or again["untag"]:
                problems.append("書いた後にもまだ変える物が残っている")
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
            left = common.unsent(col, ("notes", "cards"))
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った")
        save_held(spath, new_held)
        common.log(f"声の待ち: 保留 {n_hold} 枚・保留を外した {n_free} 枚" + ("・AnkiWeb へ送りました" if auth else ""))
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
        common.log("声の待ち: 止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
