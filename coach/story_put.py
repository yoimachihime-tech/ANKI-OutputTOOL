"""S6 物語を入れる段(決めは DESIGN.md の「S6 物語の自動」。曜日・答えの決まりは表 story_rules.json)。

入れる日の組(日曜の夜・逃したら月曜の朝)に、次の週の JSON があり、判断の答えが条件に合えば:
同期 → 音声の同期 → 写し → 行 01・02 の新規の位置の最大 + 1 から振って .apkg を作り直す(音声は取ってある)→
取り込み(import_apkg.do_import)→ 全同期の印が進んだら写しへ戻して送らない → 同期 → 音声の同期。
入れた週と、やり残しの話の数(前の週までの物語で新規が残っている話)を story_state.json に書く。

既定は下見(コレクションのコピーに取り込んで数を出すだけ)。--apply で本物の写しに入れて送る。
--col PATH は、そのコレクションに同期せずに入れる(試し・写しのコピー用)。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
import story_make as sm  # noqa: E402
import build_story_apkg as bs  # noqa: E402
import import_apkg  # noqa: E402

ROWS = {"story": bs.STORY_DECK[0].split()[0], "voice": bs.RETELL_DECK[0].split()[0]}  # デッキの名前の頭 = 行の番号


def put_target(today: dt.date, which: str) -> str:
    """入れる週 = 夜の組なら明日から、朝の組なら今日から見て最初の月曜の週"""
    d = today + dt.timedelta(days=1 if which == "夜" else 0)
    return sm.week_id(d + dt.timedelta(days=(7 - d.weekday()) % 7))


def is_put_slot(today: dt.date, which: str, rules: dict) -> bool:
    return any(r["曜日"] == sm.weekday_name(today) and r["組"] == which for r in rules["入れる"])


def allowed(week: str, ws: dict, rules: dict) -> tuple:
    """(入れてよいか, 理由)。最初の数週は「入れる」の答えが要る。その後は「入れない」答えが無ければ入れる"""
    ch = rules["判断の選択肢"]
    ans = sm.answer_of(ws.get("decision_id"))
    if ans in ch["入れない答え"]:
        return False, f"答えが「{ans}」"
    if sm.week_index(rules, week) < rules["はいを待つ週の数"]:
        if ans in ch["入れる答え"]:
            return True, f"答えが「{ans}」"
        return False, "最初の週なので「入れる」の答えを待っています" + ("" if ws.get("decision_id") else "(判断がまだ出ていない)")
    if not ws.get("decision_id"):
        return False, "判断がまだ出ていない(作る段が済んでいない)"
    return True, f"答え {ans or 'なし'} = 止める答えが無いので入れる"


def row_new_max(col, head: str) -> int:
    did, _name = common.row_deck(col, head)
    ids = list(col.decks.deck_and_child_ids(did))
    q = ",".join("?" * len(ids))
    return col.db.scalar(f"select max(due) from cards where type = 0 and (did in ({q}) or odid in ({q}))",
                         *ids, *ids) or 0


def start_positions(col) -> dict:
    return {k: row_new_max(col, h) + 1 for k, h in ROWS.items()}


def leftover_episodes(col, rules: dict, week: str) -> int:
    """前の週までの物語で、行 01 に新規が残っている話の数(札で見る。型の名前で場合分けしない)"""
    did, _name = common.row_deck(col, ROWS["story"])
    ids = list(col.decks.deck_and_child_ids(did))
    q = ",".join("?" * len(ids))
    tag = rules["やり残しを数える札"]
    mine = f"mokan_{week.replace('-', '').lower()}"
    return col.db.scalar(
        f"select count(distinct c.nid) from cards c join notes n on n.id = c.nid where c.type = 0 "
        f"and (c.did in ({q}) or c.odid in ({q})) and (' ' || n.tags || ' ') like ? "
        f"and (' ' || lower(n.tags) || ' ') not like ?", *ids, *ids, f"% {tag} %", f"% {mine} %") or 0


def put_into(col, data: dict, rules: dict, out_dir: str) -> dict:
    """位置を振って .apkg を作り直し、col に取り込む(同期はしない)。結果の数を返す"""
    starts = start_positions(col)
    left = leftover_episodes(col, rules, data["week"])
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, os.path.basename(sm.out_apkg(data, "_put")))
    bs.build(data, path, start_due=starts)
    res = import_apkg.do_import(col, path)
    return dict(res, 始まりの位置=starts, やり残しの話=left, apkg=path)


def run_put(today: dt.date, which: str, *, apply: bool, col_path: str = None, rules: dict = None) -> int:
    rules = rules or sm.load_rules()
    if not is_put_slot(today, which, rules):
        common.log(f"物語を入れる: 今日({sm.weekday_name(today)}・{which})は入れる日でない")
        return 0
    week = put_target(today, which)
    if sm.week_index(rules, week) < 0:
        common.log(f"物語を入れる: {week} は自動の最初の週 {rules['自動の最初の週']} より前")
        return 0
    st = sm.load_state()
    ws = sm.week_state(st, week)
    if ws.get("put_at"):
        common.log(f"物語を入れる: {week} はもう入れてある({ws['put_at']})")
        return 0
    stories = sm.load_stories()
    if week not in stories:
        common.log(f"物語を入れる: {week} の物語が届いていません(01 は前の週の残りが出ます)")
        if apply and which == "朝":
            sm.notify(week, "missing", f"{week} の物語が届いていません",
                      "日曜の夜までに作れませんでした。01 は前の週の残りが出ます。次の会話で Claude が見ます。")
        return 0
    data = stories[week][1]
    probs = sm.week_problems(data, rules)
    if probs:
        common.log(f"物語を入れる: {week} の JSON が関所を通りません: {probs[:3]}")
        return 1
    ok, why = allowed(week, ws, rules)
    common.log(f"物語を入れる: {week} {'入れます' if ok else '入れません'}({why})")
    if not ok:
        return 0
    if not sm.audio_ok(week, data, ws, rules, apply):
        sm.save_state(st)
        return 0
    need = ws.pop("_need")
    if col_path:  # 試し:そのコレクションに同期せずに入れる
        from anki.collection import Collection
        col = Collection(col_path)
        try:
            res = put_into(col, data, rules, sm.OUTPUT_DIR)
        finally:
            col.close(downgrade=False)
        common.log(f"物語を入れる(同期なし {col_path}): {res}")
        if apply:
            ws.update(put_at=sm._now(), leftover_eps=res["やり残しの話"], starts=res["始まりの位置"])
            ws["tts_chars"] += need
            sm.save_state(st)
        return 0
    auth = common.load_auth()
    col = common.open_col()
    try:
        col, _ = common.sync(col, auth)
        if not apply:
            col.close(downgrade=False)
            with tempfile.TemporaryDirectory() as td:
                tmp = os.path.join(td, "c.anki2")
                shutil.copy2(common.COL_PATH, tmp)
                from anki.collection import Collection
                c2 = Collection(tmp)
                try:
                    common.log(f"物語を入れる 下見(コピーに取り込み): {put_into(c2, data, rules, td)}")
                finally:
                    c2.close(downgrade=False)
            col = common.open_col()
            return 0
        common.sync_media(col, auth)
        col, dst = common.backup(col, "before_story")
        common.log(f"写しを取りました: {dst}")
        res = put_into(col, data, rules, sm.OUTPUT_DIR)
        common.log(f"物語を入れる: {res}")
        if res["全同期の印が進んだ"]:
            col.close(downgrade=False)
            shutil.copy2(dst, common.COL_PATH)
            col = common.open_col()
            raise common.CoachStop("全同期の印が進んだので写しへ戻し、送りませんでした: " + dst)
        col, _ = common.sync(col, auth)
        common.sync_media(col, auth)
        ws.update(put_at=sm._now(), leftover_eps=res["やり残しの話"], starts=res["始まりの位置"])
        ws["tts_chars"] += need
        sm.save_state(st)
        common.log(f"物語を入れる: {week} を AnkiWeb へ送りました(やり残しの話 {res['やり残しの話']})")
        return 0
    finally:
        col.close(downgrade=False)


def main() -> int:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--set", choices=["夜", "朝"], default="夜", help="夜の組か朝の組か")
    ap.add_argument("--today", help="試し:今日の日付(YYYY-MM-DD)")
    ap.add_argument("--col", help="試し:このコレクションに同期せずに入れる")
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    try:
        return run_put(today, args.set, apply=args.apply, col_path=args.col)
    except common.CoachStop as e:
        common.log("物語を入れる: 止まりました: " + str(e))
        return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("物語を入れるが止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
