"""今ある型の見た目と出し方を、表 card_look.json と同じにする(設計は DESIGN.md の
「今あるカードの見た目と出し方の改修」。2026-12-09 のユーザーの決め card-1〜4)。

表の 1 行 = 型 1 つ(名前で探す)。書くのは CSS と、面(テンプレ)の表と裏の文だけ。欄・面の数・並び・型の付け替えは
変えない = 全同期にならない(全同期の印 scm が変わったら、書く前の写しへ戻して止まる)。
「持ち主」のある型(母艦 弱点 v1 = weak_type.py・習熟用 = build_shuujuku_v1.py)は、その台本の文を読んで書く
(取り込みのたびに型が上書きされるので、正本は持ち主。表に二重に持たない)。新しい型は表に 1 行足す(コードは直さない)。
裏の一番下のボタンの基準の 1 行(btnrule)は button_rule.py の持ち物 = 比べる時は外し、書く時は今あればそのまま残す。

今と違う型だけ書く = 毎朝回してよい(2 回目は「変える物はありません」)。
書く前の元の文は、型ごとに 1 回だけ %LOCALAPPDATA%\\AnkiCoach\\card_look_orig.json に控える(後から上書きしない)。
--revert <型の名前> で控えの文へ戻し、その型を「戻した型」に入れる(朝の組が書き直さない。--unrevert で外す)。
持ち主のある型を戻す時は、持ち主の台本の文も戻す(戻さないと、次の取り込みで新しい形に戻る)。

手で直した型を消さない(2026-12-09 の見直しの一覧へ 6):持ち主の無い型(表に文を持つ型)の今の文が、控え(元の文)とも
表の文とも、この台本が前に書いた文(控えの「書いた文」)とも違う = ユーザーが Anki で手で直した、と見て書かない
(記録に「手で直した型なので書きません」)。表の文で書き直す時は --force <型の名前> を付ける。
持ち主のある型はいつも書く(正本は持ち主の台本・取り込みのたびに上書きされる = 手直しは持ち主の台本で行う)。

既定は下見。--apply で、同期 → 写しを取る → 控え → 書く → 確かめ(カード・ノート・記録の数・全同期の印・col.usn・
型ごとの欄と面の数・ほかの型が変わらない・もう一度比べて差 0・1 枚描ける)→ 同期 → 送っていない型が 0 かを見る。
確かめ・同期で止まったら、書く前の写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない)。その時は控えの置き場 --orig を必ず渡す(本物の控えを汚さない)。
記録もそのコレクションと同じフォルダの coach.log へ書く(本物の coach.log に試しの行を混ぜない。見直しの一覧へ 7)。
"""
import argparse
import importlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import button_rule  # noqa: E402
import common  # noqa: E402

TABLE_PATH = os.path.join(HERE, "card_look.json")
ORIG_PATH = os.path.join(common.DATA_DIR, "card_look_orig.json")
NOTHING = "カードの見た目: 変える物はありません"


# ---- 表 ----

def _owner_text(mod, attr: str, what: str) -> str:
    v = getattr(mod, attr, None)
    if not isinstance(v, str) or not v:
        raise common.CoachStop(f"表の持ち主 {mod.__name__}.{attr}({what})が文字でない")
    return v


def load_table(path: str) -> list:
    """[{"name", "css": 文字 or None, "tmpls": {面の名前: {"qfmt", "afmt"}}}]"""
    try:
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
        sets, rows = t.get("CSS の組") or {}, t["型"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise common.CoachStop(f"表が読めない: {path}: {e}")
    if not isinstance(rows, list) or not isinstance(sets, dict):
        raise common.CoachStop("表の「型」が並びでない・「CSS の組」が辞書でない")
    out, seen = [], set()
    for r in rows:
        name = r.get("名前") if isinstance(r, dict) else None
        if not isinstance(name, str) or not name:
            raise common.CoachStop(f"表の行に 名前 が無い: {r}")
        if name in seen:
            raise common.CoachStop(f"表に同じ型が 2 行: {name}")
        seen.add(name)
        css, tmpls = None, {}
        owner = r.get("持ち主")
        if owner is not None:
            if r.get("CSS") is not None or r.get("面") is not None:
                raise common.CoachStop(f"表の {name}: 持ち主のある型に CSS・面 を書かない(二重に持たない)")
            try:
                mod = importlib.import_module(str(owner["台本"]))
            except (ImportError, KeyError, TypeError) as e:
                raise common.CoachStop(f"表の {name}: 持ち主の台本が読めない: {e}")
            if getattr(mod, "MODEL_NAME", name) != name:
                raise common.CoachStop(f"表の {name}: 持ち主 {mod.__name__} の型の名前が {mod.MODEL_NAME}")
            if owner.get("CSS"):
                css = _owner_text(mod, owner["CSS"], "CSS")
            for tn, qa in (owner.get("面") or {}).items():
                tmpls[tn] = {"qfmt": _owner_text(mod, qa["表"], f"{tn} の表"),
                             "afmt": _owner_text(mod, qa["裏"], f"{tn} の裏")}
        else:
            parts = r.get("CSS")
            if parts is not None:
                if not isinstance(parts, list) or not parts:
                    raise common.CoachStop(f"表の {name}: CSS が並びでない")
                texts = []
                for p in parts:
                    if not isinstance(p, str):
                        raise common.CoachStop(f"表の {name}: CSS の要素が文字でない")
                    if p.startswith("@"):
                        if p[1:] not in sets:
                            raise common.CoachStop(f"表の {name}: CSS の組 {p[1:]} が無い")
                        p = sets[p[1:]]
                    texts.append(p)
                css = "\n".join(texts)
            for tn, qa in (r.get("面") or {}).items():
                if not isinstance(qa, dict) or not isinstance(qa.get("表"), str) or not isinstance(qa.get("裏"), str):
                    raise common.CoachStop(f"表の {name}: 面 {tn} に 表・裏 の文が無い")
                tmpls[tn] = {"qfmt": qa["表"], "afmt": qa["裏"]}
        if css is None and not tmpls:
            raise common.CoachStop(f"表の {name}: 書く物(CSS か 面)が無い")
        for tn, qa in tmpls.items():
            for side in ("qfmt", "afmt"):
                if button_rule.START in qa[side]:
                    raise common.CoachStop(f"表の {name}: 面 {tn} にボタンの基準の 1 行がある(button_rule.py の持ち物)")
        out.append({"name": name, "css": css, "tmpls": tmpls, "owner": owner is not None})
    return out


# ---- 比べる・書く ----

def strip_rule(s: str) -> str:
    return button_rule.BLOCK_RE.sub("", s).rstrip()


def snap(m: dict) -> dict:
    return {"css": m["css"], "tmpls": {t["name"]: {"qfmt": t["qfmt"], "afmt": t["afmt"]} for t in m["tmpls"]}}


def want_of(m: dict, css, tmpls: dict) -> dict:
    """書いた後の型の文(今の文に、表の CSS・面を重ねる)。ボタンの基準の 1 行は、今あれば残す"""
    cur = snap(m)
    want = json.loads(json.dumps(cur))
    if css is not None:
        want["css"] = css
    for tn, qa in tmpls.items():
        if tn not in cur["tmpls"]:
            raise common.CoachStop(f"型 {m['name']} に面 {tn} が無い(面の名前を確かめる。面は足さない)")
        for side in ("qfmt", "afmt"):
            new = strip_rule(qa[side])
            if button_rule.START in cur["tmpls"][tn][side]:
                new = button_rule.new_afmt(new, False)
            want["tmpls"][tn][side] = new
    return want


def diff(cur: dict, want: dict) -> list:
    """違う所の名前(ボタンの基準の 1 行と終わりの空白は比べない)"""
    out = ["CSS"] if cur["css"] != want["css"] else []
    for tn, qa in want["tmpls"].items():
        c = cur["tmpls"][tn]
        if strip_rule(c["qfmt"]) != strip_rule(qa["qfmt"]):
            out.append(f"{tn} の表")
        if strip_rule(c["afmt"]) != strip_rule(qa["afmt"]):
            out.append(f"{tn} の裏")
    return out


MAX_WRITTEN = 10  # 型ごとに覚える「書いた文」の数(表を直すたびに 1 つ増える。古い方から捨てる)


def part_of(s: dict, r: dict):
    """型の文のうち、表の行が書く所だけ(比べる形。ボタンの基準の 1 行と終わりの空白は外す)"""
    if s is None:
        return None
    t = s.get("tmpls") or {}
    return {"css": s.get("css") if r["css"] is not None else None,
            "tmpls": {tn: ({side: strip_rule(t[tn][side]) for side in ("qfmt", "afmt")} if tn in t else None)
                      for tn in sorted(r["tmpls"])}}


def hand_edited(cur: dict, r: dict, orig: dict) -> bool:
    """今の文が、控え(元の文)とも、この台本が前に書いた文とも違う = 手で直した(表の文と違うことは呼ぶ側で見る)。
    控えが無い型(まだ書いていない)は、今の文が元の文なので手直しではない"""
    o = (orig or {}).get("型", {}).get(r["name"])
    written = (orig or {}).get("書いた文") or {}
    if o is None or r["name"] not in written:
        # 「書いた文」の無い控え = この見分けを入れる前(12/9 12:26)に書いた型。前に書いた文が分からないので、
        # 1 回だけ表の文で書き、その時から覚える(表を直した後の最初の朝に、前の表の文を手直しと取り違えない)
        return False
    known = [part_of(o, r)] + list(written[r["name"]])
    return part_of(cur, r) not in known


def plan(col, rows: list, off, orig=None, force=()) -> tuple:
    """([(mid, 型の名前, 書く文, 違う所)], 記録の行, [(型の名前, 表の文の比べる形)] = 今もう表の文の型)"""
    changes, notes, same = [], [], []
    for r in rows:
        if r["name"] in off:
            notes.append(f"{r['name']}: 戻した型なので書きません(--unrevert で外すと書きます)")
            continue
        m = col.models.by_name(r["name"])
        if m is None:
            notes.append(f"{r['name']}: この型はコレクションに無いので飛ばします")
            continue
        want = want_of(m, r["css"], r["tmpls"])
        cur = snap(m)
        d = diff(cur, want)
        if not d:
            same.append((r["name"], part_of(want, r)))
            continue
        if orig is not None and hand_edited(cur, r, orig):
            if r["owner"]:
                notes.append(f"{r['name']}: 手で直した様子ですが、持ち主のある型なので持ち主の台本の文で書きます"
                             "(手直しは持ち主の台本で)")
            elif r["name"] not in force:
                notes.append(f"手で直した型なので書きません: {r['name']}"
                             f"(表の文で書くなら --force \"{r['name']}\" --apply)")
                continue
        changes.append((m["id"], m["name"], want, d))
    return changes, notes, same


def remember_written(path: str, items: list) -> None:
    """この台本が書いた(または今もう表と同じ)文を控えの「書いた文」に足す。表を直した後、前に書いた文を
    手直しと取り違えないため"""
    if not items:
        return
    d = load_orig(path)
    w = d.setdefault("書いた文", {})
    added = False
    for name, p in items:
        lst = w.setdefault(name, [])
        if p not in lst:
            lst.append(p)
            del lst[:-MAX_WRITTEN]
            added = True
    if added:
        save_orig(path, d)


def write(col, changes: list) -> None:
    for mid, _name, want, _d in changes:
        m = col.models.get(mid)
        m["css"] = want["css"]
        for t in m["tmpls"]:
            if t["name"] in want["tmpls"]:
                t["qfmt"] = want["tmpls"][t["name"]]["qfmt"]
                t["afmt"] = want["tmpls"][t["name"]]["afmt"]
        col.models.update_dict(m)


# ---- 確かめ ----

def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"), col.db.scalar("select usn from col"))


def shapes(col) -> dict:
    """型ごとの欄と面の並び(名前と ord)。書いた後も同じでなければならない"""
    return {m["id"]: ([(f["name"], f["ord"]) for f in m["flds"]], [(t["name"], t["ord"]) for t in m["tmpls"]])
            for m in col.models.all()}


def all_texts(col) -> dict:
    return {m["id"]: snap(m) for m in col.models.all()}


SCRIPT_RE = re.compile(r"<script.*?</script>", re.S)


def render_problems(col, mids) -> list:
    """変えた型ごとに 1 枚を描き、誤りや {{ の残りが無いか"""
    p = []
    for mid in mids:
        cid = col.db.scalar("select c.id from cards c join notes n on n.id = c.nid where n.mid = ? limit 1", mid)
        if cid is None:
            continue
        try:
            c = col.get_card(cid)
            q, a = c.question(), c.answer()
        except Exception as e:  # noqa: BLE001 — どんな誤りでも確かめの食い違いにする
            p.append(f"型 {mid} のカードが描けない: {type(e).__name__}: {e}")
            continue
        if "{{" in SCRIPT_RE.sub("", q + a):
            p.append(f"型 {mid} のカード {cid} に {{{{ が残った")
    return p


def check(col, before: tuple, shape0: dict, texts0: dict, changes: list, rows: list, off, reverting: bool,
          orig=None, force=()) -> list:
    problems = []
    after = totals(col)
    if after != before:
        problems.append(f"数(カード・ノート・記録・全同期の印・col.usn)が {before} のはずが {after}")
    if shapes(col) != shape0:
        problems.append("型の欄か面の数・並びが変わった")
    changed = {mid for mid, _n, _w, _d in changes}
    now = all_texts(col)
    others = [col.models.get(mid)["name"] for mid in now if mid not in changed and now[mid] != texts0.get(mid)]
    if others:
        problems.append(f"表の外の型が変わった: {others[:5]}")
    for mid, name, want, _d in changes:
        if diff(now[mid], want):
            problems.append(f"{name}: 書いた文が入っていない")
    if not reverting:
        left, _n, _s = plan(col, rows, off, orig, force)
        if left:
            problems.append("まだ変えていない型が残っている: " + " / ".join(n for _m, n, _w, _d in left))
    problems += render_problems(col, changed)
    return problems


# ---- 控え ----

def load_orig(path: str) -> dict:
    if not os.path.exists(path):
        return {"型": {}, "戻した型": [], "書いた文": {}}
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if (not isinstance(d.get("型"), dict) or not isinstance(d.get("戻した型", []), list)
                or not isinstance(d.get("書いた文", {}), dict)):
            raise ValueError("形が違う")
    except (OSError, ValueError, AttributeError) as e:
        raise common.CoachStop(f"元の文の控えが読めない(消さずに止まります): {path}: {e}")
    d.setdefault("戻した型", [])
    d.setdefault("書いた文", {})
    return d


def save_orig(path: str, d: dict) -> None:
    data = (json.dumps(d, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def keep_orig(col, path: str, changes: list) -> list:
    """書く型の今の文を、まだ控えていなければ控える(1 回だけ。後から上書きしない)。控えた型の名前"""
    d = load_orig(path)
    added = []
    for mid, name, _w, _d in changes:
        if name not in d["型"]:
            d["型"][name] = snap(col.models.get(mid))
            added.append(name)
    if added:
        save_orig(path, d)
    return added


def revert_plan(col, path: str, name: str) -> list:
    d = load_orig(path)
    if name not in d["型"]:
        raise common.CoachStop(f"{name} の元の文の控えが無い(この型はまだ書いていない。持ち主のある型が取り込みで先に"
                               "新しい形になった時もここに来る = 持ち主の台本の文を前の版へ戻せば、次の朝の --apply が元の形を書く)")
    m = col.models.by_name(name)
    if m is None:
        raise common.CoachStop(f"型 {name} がコレクションに無い")
    o = d["型"][name]
    want = want_of(m, o["css"], o["tmpls"])
    dd = diff(snap(m), want)
    return [(m["id"], name, want, dd)] if dd else []


def set_off(path: str, name: str, on: bool) -> None:
    d = load_orig(path)
    off = [n for n in d["戻した型"] if n != name] + ([name] if on else [])
    if off != d["戻した型"]:
        d["戻した型"] = off
        save_orig(path, d)


# ---- 入口 ----

def restore_to(dst):
    import tidy_cards
    tidy_cards.restore(dst)
    return common.open_col()


def main(argv=None) -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--table", default=TABLE_PATH)
    ap.add_argument("--orig", help="元の文の控えの置き場(--col の時は必ず渡す。既定は %%LOCALAPPDATA%%\\AnkiCoach)")
    ap.add_argument("--revert", metavar="型の名前", help="控えの文へ戻す(--apply で書く)")
    ap.add_argument("--unrevert", metavar="型の名前", help="「戻した型」から外す(次の --apply で表の文を書く)")
    ap.add_argument("--force", metavar="型の名前", action="append", default=[],
                    help="手で直した型でも表の文で書く(何度でも付けられる)")
    args = ap.parse_args(argv)
    if args.col:  # 試しの記録は、そのコレクションの横の coach.log へ(本物の coach.log に混ぜない)
        common.LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(args.col)), "coach.log")
    if args.col and not args.orig:
        common.fail("--col の時は --orig(控えの置き場)を渡してください(本物の控えを汚さない)")
    orig_path = args.orig or ORIG_PATH
    try:
        if args.unrevert:
            set_off(orig_path, args.unrevert, False)
            common.log(f"カードの見た目: {args.unrevert} を「戻した型」から外しました(次の --apply で表の文を書きます)")
            return
        rows = load_table(args.table)
        orig = load_orig(orig_path)
        off = set(orig["戻した型"])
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
        if args.revert:
            changes, notes, same = revert_plan(col, orig_path, args.revert), [], []
        else:
            changes, notes, same = plan(col, rows, off, orig, args.force)
        for line in notes:
            common.log("カードの見た目: " + line)
        if args.apply and same:
            remember_written(orig_path, same)  # 今もう表の文 = この台本の文(表を直した後に手直しと取り違えない)
        if not changes:
            if args.revert and args.apply:
                set_off(orig_path, args.revert, True)
                common.log(f"カードの見た目: {args.revert} はもう元の文です。「戻した型」に入れました")
            else:
                common.log(NOTHING)
            return
        for _mid, name, _w, d in changes:
            common.log(f"カードの見た目: {name}: {' ・ '.join(d)}" + ("(元の文へ戻す)" if args.revert else ""))
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before, shape0, texts0 = totals(col), shapes(col), all_texts(col)
        if auth:
            col, dst = common.backup(col, "before_card_look")
            common.log(f"写しを取りました: {dst}")
        try:
            if not args.revert:
                added = keep_orig(col, orig_path, changes)
                if added:
                    common.log(f"カードの見た目: 元の文を控えました({' / '.join(added)}): {orig_path}")
            by_name = {r["name"]: r for r in rows}
            written = [] if args.revert else [(name, part_of(w, by_name[name])) for _m, name, w, _d in changes]
            write(col, changes)
            problems = check(col, before, shape0, texts0, changes, rows, off, bool(args.revert),
                             load_orig(orig_path), args.force)
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                col = restore_to(dst)
            raise
        common.log(f"確かめ OK: 書いた型 {len(changes)} 個・数と全同期の印は前と同じ {before[:4]}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                col = restore_to(dst)
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
        # 「書いた文」は確かめ OK と同期の後に覚える(写しへ戻した回の文を覚えると、帳に残る前の文が
        # 手直しに見え、持ち主の無い型が書かれなくなる = 12/9 完了の点検 S1)
        remember_written(orig_path, written)
        if args.revert:
            set_off(orig_path, args.revert, True)
            common.log(f"カードの見た目: {args.revert} を元の文へ戻し、「戻した型」に入れました(持ち主の台本があれば、その文も戻す)")
        if auth:
            pending = common.unsent(col, ("notetypes",))
            if pending:
                raise common.CoachStop(f"送っていない型が {pending} 個残った(1 回目の同期は済み)")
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
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
