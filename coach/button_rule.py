"""カードの裏の一番下に、ボタンの基準を 1 行出す(2026-12-08 のユーザーの決め = 案ア。慣れたら消す)。

AnkiMobile ではボタンの文字を変えられないので、意味をすべてのデッキでそろえ、押す時に目に入る所に書く。
  もう一度 = できなかった / 難しい = できたが、きつかった / 正解 = できた / 簡単 = 楽すぎた
しなかった日は押さないでよい(コーチが夜に記録から見分ける)。

どの型に入れるかは表に書かない = 「出すデッキ(SKIP_ROWS 以外)に、止めていないカードがある型」を毎回数える。
新しい型・新しい帳が増えても、コードを直さずに拾う。05 の合図は自分の「押し方」の欄を持つので外す。
裏のテンプレの終わりに印つきの 1 行を足すだけ(印の中だけを書き換える)。テンプレの文の直しは全同期にならない。
取り込みで型が上書きされて 1 行が消えても、夜の仕事がもう一度回せば戻る(同じ物があれば何もしない)。

既定は下見。--apply で、写しを取ってから書き、確かめ、同期する。--remove で 1 行を外す(慣れた後)。
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

SKIP_ROWS = ("05 夜・出口", "99 倉庫(出さない)")
OWN_PRESS_FIELD = "押し方"
RULE = "押し方:もう一度 = できなかった ・ 難しい = できたが、きつかった ・ 正解 = できた ・ 簡単 = 楽すぎた"
START, END = "<!--btnrule-->", "<!--/btnrule-->"
BLOCK = (f'{START}<div class="btnrule" style="margin-top:18px;font-size:12px;opacity:.55;text-align:center">'
         f"{RULE}</div>{END}")
BLOCK_RE = re.compile(re.escape(START) + ".*?" + re.escape(END), re.S)


def new_afmt(afmt: str, remove: bool) -> str:
    if remove and START not in afmt:
        return afmt  # 1 行の無い型には触らない(終わりの空白を削るだけの書き換えをしない)
    base = BLOCK_RE.sub("", afmt).rstrip()
    return base if remove else base + "\n" + BLOCK


def target_mids(col) -> list:
    skip = []
    for row in SKIP_ROWS:
        did = col.decks.id_for_name(row)
        if did:
            skip += [did] + [c[1] for c in col.decks.children(did)]
    q = ",".join(str(x) for x in skip) or "0"
    mids = [r[0] for r in col.db.all(
        f"select distinct n.mid from cards c join notes n on n.id = c.nid "
        f"where c.queue >= 0 and c.did not in ({q}) and c.odid not in ({q})")]
    # 自分の「押し方」の欄を持つ型(05 の合図・00 の使い方)は、その欄が押し方を言うので足さない
    return [m for m in mids if OWN_PRESS_FIELD not in [f["name"] for f in col.models.get(m)["flds"]]]


def plan(col, remove: bool = False) -> list:
    """[(mid, 型の名前, [変わるテンプレの名前])]"""
    out = []
    mids = target_mids(col) if not remove else [m["id"] for m in col.models.all()]
    for mid in mids:
        m = col.models.get(mid)
        names = [t["name"] for t in m["tmpls"] if new_afmt(t["afmt"], remove) != t["afmt"]]
        if names:
            out.append((mid, m["name"], names))
    return out


def write(col, changes, remove: bool):
    for mid, _name, _t in changes:
        m = col.models.get(mid)
        for t in m["tmpls"]:
            t["afmt"] = new_afmt(t["afmt"], remove)
        col.models.update_dict(m)


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"))


def render_ok(col, mid, remove: bool) -> bool:
    """その型の、止めていないカード 1 枚の裏に 1 行が出るか(外したなら出ないか)。"""
    cid = col.db.scalar("select c.id from cards c join notes n on n.id = c.nid where n.mid = ? and c.queue >= 0 limit 1", mid)
    if cid is None:
        return True
    shown = RULE in col.get_card(cid).answer()
    return shown != remove


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--remove", action="store_true", help="1 行を外す(慣れた後)")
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
        changes = plan(col, args.remove)
        for _mid, name, tnames in changes:
            common.log(f"{'外す' if args.remove else '足す'}: {name}(裏 {len(tnames)} 枚: {' / '.join(tnames)})")
        common.log(f"合わせて {len(changes)} 型")
        if not changes:
            common.log("変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        total = totals(col)
        if auth:
            col, dst = common.backup(col, "before_button_rule")
            common.log(f"写しを取りました: {dst}")
        try:
            write(col, changes, args.remove)
            problems = []
            if totals(col) != total:
                problems.append(f"数(カード・ノート・記録・全同期の印)が {total} → {totals(col)}")
            if plan(col, args.remove):
                problems.append("まだ変えていない型が残っている")
            bad = [name for mid, name, _ in changes if not render_ok(col, mid, args.remove)]
            if bad:
                problems.append("裏の表示が思った通りでない: " + " / ".join(bad))
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        common.log("確かめ OK: 数と全同期の印は前と同じ・どの型も裏に 1 行が" + ("消えた" if args.remove else "出る"))
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            pending = col.db.scalar("select count() from notetypes where usn = -1")
            if pending:
                raise common.CoachStop(f"送っていない型が {pending} 個残った(1 回目の同期は済み)")
            common.log("AnkiWeb へ送りました。")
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
