"""プリセットごとの 1 日の上限を、表 deck_limits.json と同じにする(設計は DESIGN.md の
「1 日の新規の上限をプリセットの表で」)。

表の 1 行 = プリセット 1 つ。無ければ copy_from を写して作り、set の値(点で区切った道 "new.perDay")を変え、
decks.row の行(children が true なら子すべて)のうち、今のプリセットが replace(既定 [copy_from])の物に付ける。
ほかのプリセットのデッキ(自動再生を切った「音声手動再生」など)は触らずに記録に出す。フィルターデッキは飛ばす。
数はコードに持たない。表と今の設定の差だけを書く = 毎朝回してよい。
S7(DESIGN.md の「S7 返事のボタンと量の自動」):表の「つまみ」の値を deck_knobs.py が答えで動かし(帳面)、
今日の日の種類の値を表の行に足してから書く。デッキの値(デッキごとの上限 newLimit など)は表の decks.deck_set に書いた物だけ。

デッキの設定を変えるので、iPhone が学ぶ前の朝 4:30 の組で回す。
既定は下見。--apply で、写しを取ってから書き、確かめ(カード・ノート・記録・デッキの数・全同期の印・col.usn)、
同期し、送っていない行が 0 かを見る。確かめ・同期で止まったら写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない)。--table <path> は試し用の表。
"""
import argparse
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import deck_knobs  # noqa: E402

TABLE_PATH = os.path.join(HERE, "deck_limits.json")


def load_table(path: str) -> list:
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["presets"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise common.CoachStop(f"表が読めない: {path}: {e}")
    if not isinstance(rows, list):
        raise common.CoachStop("表の presets が並びでない")
    seen = set()
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not r["name"]:
            raise common.CoachStop(f"表の行に name が無い: {r}")
        if r["name"] in seen:
            raise common.CoachStop(f"表に同じプリセットが 2 行: {r['name']}")
        seen.add(r["name"])
        if not isinstance(r.get("set", {}), dict):
            raise common.CoachStop(f"表の set が辞書でない: {r['name']}")
    return rows


def _get(conf: dict, path: str):
    cur = conf
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            raise common.CoachStop(f"プリセット {conf.get('name')} に {path} が無い(表の道を確かめる)")
        cur = cur[k]
    return cur


def _set(conf: dict, path: str, value) -> None:
    keys = path.split(".")
    _get(conf, path)
    cur = conf
    for k in keys[:-1]:
        cur = cur[k]
    cur[keys[-1]] = value


def _confs(col) -> dict:
    out = {}
    for c in col.decks.all_config():
        if c["name"] in out:
            raise common.CoachStop(f"同じ名前のプリセットが 2 つ: {c['name']}")
        out[c["name"]] = c
    return out


def plan(col, rows: list) -> tuple:
    """(変える物の行, 触らない物の行)。変える物が無ければ 1 つ目は空。"""
    confs = _confs(col)
    by_id = {c["id"]: n for n, c in confs.items()}
    changes, skips = [], []
    for r in rows:
        name = r["name"]
        conf = confs.get(name)
        if conf is None:
            src = r.get("copy_from")
            if not src or src not in confs:
                raise common.CoachStop(f"プリセット {name} が無く、写す元 {src!r} も無い")
            conf = json.loads(json.dumps(confs[src]))
            changes.append(f"作る: プリセット {name}({src} を写す)")
        for path, want in r.get("set", {}).items():
            have = _get(conf, path)
            if have != want:
                changes.append(f"値: {name} の {path} {have} → {want}")
        d = r.get("decks")
        if d:
            replace = set(r.get("replace") or ([r["copy_from"]] if r.get("copy_from") else []))
            did, _row = common.row_deck(col, str(d["row"]))
            ids = col.decks.deck_and_child_ids(did) if d.get("children") else [did]
            for i in ids:
                deck = col.decks.get(i)
                if deck.get("dyn"):
                    continue
                for key, want in (d.get("deck_set") or {}).items():
                    if deck.get(key) != want:
                        changes.append(f"デッキの値: {deck['name']} の {key} {deck.get(key)} → {want}")
                now = by_id.get(deck.get("conf"), f"id {deck.get('conf')}")
                if now == name:
                    continue
                if now in replace:
                    changes.append(f"付ける: {deck['name']}({now} → {name})")
                else:
                    skips.append(f"触らない: {deck['name']}(プリセット {now} = 表の replace に無い)")
    return changes, skips


def write(col, rows: list) -> None:
    for r in rows:
        name = r["name"]
        confs = _confs(col)
        conf = confs.get(name)
        if conf is None:
            conf = col.decks.get_config(col.decks.add_config_returning_id(name, clone_from=confs[r["copy_from"]]))
        changed = False
        for path, want in r.get("set", {}).items():
            if _get(conf, path) != want:
                _set(conf, path, want)
                changed = True
        if changed:
            col.decks.update_config(conf)
        d = r.get("decks")
        if not d:
            continue
        by_id = {c["id"]: n for n, c in _confs(col).items()}
        replace = set(r.get("replace") or ([r["copy_from"]] if r.get("copy_from") else []))
        did, _row = common.row_deck(col, str(d["row"]))
        for i in (col.decks.deck_and_child_ids(did) if d.get("children") else [did]):
            deck = col.decks.get(i)
            if deck.get("dyn"):
                continue
            dirty = False
            for key, want in (d.get("deck_set") or {}).items():
                if deck.get(key) != want:
                    deck[key] = want
                    dirty = True
            if deck.get("conf") != conf["id"] and by_id.get(deck.get("conf")) in replace:
                deck["conf"] = conf["id"]
                dirty = True
            if dirty:
                col.decks.save(deck)


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            len(col.decks.all_names_and_ids()), col.db.scalar("select scm from col"),
            col.db.scalar("select usn from col"))


def new_today(col) -> str:
    """一番上の段のデッキごとの今日の新規の数(見るだけ)。"""
    return " / ".join(f"{n.name[:2]} {n.new_count}" for n in col.sched.deck_due_tree().children)


def restore_to(dst):
    import tidy_cards
    tidy_cards.restore(dst)
    return common.open_col()


def knob_rows(col, rows: list, today: dt.date, data_dir: str, studied: int) -> tuple:
    """S7:答えで段を動かし(帳面の写し)、今日の日の種類の値を表の行に足す。(行, 新しい帳面, 足す判断, 記録の行)"""
    import board
    spec = deck_knobs.load_spec(TABLE_PATH_USED[0])
    deck_knobs.check_overlap(spec, rows)
    p = deck_knobs.paths(data_dir)
    led = deck_knobs.load_ledger(p["ledger"])
    answers = {a.get("id"): a for a in deck_knobs.read_json(p["answers"], []) if isinstance(a, dict)}
    new_led, notes, new_decs = deck_knobs.settle(spec, led, deck_knobs.all_decisions(p), answers, today, bool(studied))
    if studied:
        notes.append(f"今日はもう学んだ(答え {studied} 件)ので、段は動かしません(次の朝に)")
    board.CALENDAR_PATH = os.path.join(data_dir, "calendar.json")
    kinds = board.kinds_of(board.Days(col, today, board.load_rules()), today)
    skip = set()
    for knob in spec.get("つまみ") or []:
        shared = deck_knobs.shared_decks(col, knob)
        if shared:
            skip.add(knob["名前"])
            notes.append(f"{knob['名前']}: プリセット {knob['プリセット']} を行の外のデッキも使うので書きません: {shared[:3]}")
    out, more = deck_knobs.inject(spec, new_led, kinds, rows, skip)
    notes.append(f"今日の日の種類: {' ・ '.join(kinds)}")
    return out, new_led, new_decs, notes + more


TABLE_PATH_USED = [TABLE_PATH]


def save_knobs(data_dir: str, led: dict, new_decs: list) -> None:
    p = deck_knobs.paths(data_dir)
    if new_decs:
        cur = deck_knobs.read_json(p["auto"], [])
        have = {d.get("id") for d in cur if isinstance(d, dict)}
        deck_knobs.write_json(p["auto"], cur + [d for d in new_decs if d["id"] not in have])
    deck_knobs.write_json(p["ledger"], led)


def main(argv=None) -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--table", default=TABLE_PATH)
    ap.add_argument("--today", help="試し用:この日の朝として(YYYY-MM-DD。--col の時だけ)")
    ap.add_argument("--data-dir", help="試し用:帳面・答え・判断の場所(--col の時。無ければ本物を読むだけで書かない)")
    ap.add_argument("--ignore-studied", action="store_true", help="試し用:今日の答えがあっても書く(--col の時だけ)")
    args = ap.parse_args(argv)
    if (args.today or args.data_dir or args.ignore_studied) and not args.col:
        common.fail("--today・--data-dir・--ignore-studied は写し(--col)の時だけ")
    TABLE_PATH_USED[0] = args.table
    data_dir = args.data_dir or common.DATA_DIR
    save_led = bool(args.apply and (not args.col or args.data_dir))
    try:
        rows = load_table(args.table)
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
        import board
        today = dt.date.fromisoformat(args.today) if args.today else board.anki_today(col)
        studied = 0 if args.ignore_studied else deck_knobs.studied_today(col, today)
        rows, led, new_decs, knob_notes = knob_rows(col, rows, today, data_dir, studied)
        for line in knob_notes:
            common.log("量の自動: " + line)
        changes, skips = plan(col, rows)
        for line in skips:
            common.log("新規の上限: " + line)
        if not changes:
            common.log("新規の上限: 変える物はありません")
            if save_led:
                save_knobs(data_dir, led, new_decs)
            return
        for line in changes:
            common.log("新規の上限: " + line)
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before_new = new_today(col)
        total = totals(col)
        if auth:
            col, dst = common.backup(col, "before_deck_limits")
            common.log(f"写しを取りました: {dst}")
        try:
            write(col, rows)
            problems = []
            after = totals(col)
            if after != total:
                problems.append("数(カード・ノート・記録・デッキ・全同期の印・col.usn)が "
                                f"{total} のはずが {after}")
            left, _ = plan(col, rows)
            if left:
                problems.append("まだ変えていない物が残っている: " + " / ".join(left))
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                col = restore_to(dst)
            raise
        common.log(f"確かめ OK: 変えた {len(changes)} 件・数と全同期の印は前と同じ {after[:5]}")
        common.log(f"今日の新規(行ごと): 前 {before_new} → 後 {new_today(col)}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                col = restore_to(dst)
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            pending = col.db.scalar("select (select count() from decks where usn = -1)"
                                    " + (select count() from deck_config where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないデッキ・プリセットが {pending} 個残った(1 回目の同期は済み)")
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
        if save_led:
            save_knobs(data_dir, led, new_decs)  # 書いて確かめて送れた後にだけ(途中で止まれば次の朝にやり直す)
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
