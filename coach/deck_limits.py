"""プリセットごとの 1 日の上限を、表 deck_limits.json と同じにする(設計は DESIGN.md の
「1 日の新規の上限をプリセットの表で」)。

表の 1 行 = プリセット 1 つ。無ければ copy_from を写して作り、set の値(点で区切った道 "new.perDay")を変え、
decks.row の行(children が true なら子すべて)のうち、今のプリセットが replace(既定 [copy_from])の物に付ける。
ほかのプリセットのデッキ(自動再生を切った「音声手動再生」など)は触らずに記録に出す。フィルターデッキは飛ばす。
数はコードに持たない(S7 の量の自動は表を書き換えるだけ)。表と今の設定の差だけを書く = 毎朝回してよい。
デッキごとの「このデッキ」の上限(newLimit)には触らない。

デッキの設定を変えるので、iPhone が学ぶ前の朝 4:30 の組で回す。
既定は下見。--apply で、写しを取ってから書き、確かめ(カード・ノート・記録・デッキの数・全同期の印・col.usn)、
同期し、送っていない行が 0 かを見る。確かめ・同期で止まったら写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない)。--table <path> は試し用の表。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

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
            if deck.get("dyn") or deck.get("conf") == conf["id"]:
                continue
            if by_id.get(deck.get("conf")) in replace:
                deck["conf"] = conf["id"]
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


def main(argv=None) -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--table", default=TABLE_PATH)
    args = ap.parse_args(argv)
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
        changes, skips = plan(col, rows)
        for line in skips:
            common.log("新規の上限: " + line)
        if not changes:
            common.log("新規の上限: 変える物はありません")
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
