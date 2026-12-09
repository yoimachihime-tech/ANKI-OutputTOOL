"""プリセットごとの 1 日の上限を、表 deck_limits.json と同じにする(設計は DESIGN.md の
「1 日の新規の上限をプリセットの表で」)。

表の 1 行 = プリセット 1 つ。無ければ copy_from を写して作り、set の値(点で区切った道 "new.perDay")を変え、
decks.row の行(children が true なら子すべて)のうち、今のプリセットが replace(既定 [copy_from])の物に付ける。
ほかのプリセットのデッキ(自動再生を切った「音声手動再生」など)は触らずに記録に出す。フィルターデッキは飛ばす。
数はコードに持たない。表と今の設定の差だけを書く = 毎朝回してよい。
E2(DESIGN.md の「学習の効率の提案の決め」):表の「04 の新規の順」で、新規が残る最初の帳だけデッキの上限を開ける。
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


def _same(a, b) -> bool:
    """値が同じか(小数 = 望む正答率などは、Anki が f32 で持つので小さな差は同じとみなす)"""
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 1e-6
        except (TypeError, ValueError):
            return False
    return a == b


def _deck_want(d: dict, did) -> dict:
    """デッキに書く値 = 行の deck_set に、デッキごとの値(deck_each = 04 の新規の順)を重ねた物"""
    want = dict(d.get("deck_set") or {})
    want.update((d.get("deck_each") or {}).get(str(did), {}))
    return want


def load_order(path: str):
    """表の「04 の新規の順」(無ければ None)。DESIGN.md の「学習の効率の提案の決め」の E2"""
    try:
        with open(path, encoding="utf-8") as f:
            order = json.load(f).get("04 の新規の順")
    except (OSError, ValueError, AttributeError) as e:
        raise common.CoachStop(f"表が読めない: {path}: {e}")
    if order is None:
        return None
    if not isinstance(order, dict) or not order.get("行") or not isinstance(order.get("帳"), list) \
            or not isinstance(order.get("開く"), dict) or not isinstance(order.get("閉じる"), dict):
        raise common.CoachStop("表の「04 の新規の順」に 行・帳・開く・閉じる が無い")
    for b in order["帳"]:
        if not isinstance(b, dict) or not b.get("名前") or not isinstance(b.get("見分け"), list) or not b["見分け"]:
            raise common.CoachStop(f"表の「04 の新規の順」の帳に 名前・見分け が無い: {b}")
    return order


def order_rows(col, rows: list, order) -> tuple:
    """E2:表の帳の順で、新規(queue = 0 = 保留でない)が残っている最初の帳とその子・その上の段だけを「開く」、
    行のほかのデッキを「閉じる」(デッキの値)にする。帳は「見分け」= 行の下の段ごとの名前の頭で探す
    (名前の後ろが変わっても当たる)。表の帳の後は、行の直下のデッキを名前の順に。(行, 記録の行)"""
    if not order:
        return rows, []
    rows = json.loads(json.dumps(rows))
    head = str(order["行"])
    target = next((r for r in rows if r.get("decks") and str(r["decks"].get("row")) == head), None)
    if target is None:
        raise common.CoachStop(f"表の「04 の新規の順」の行 {head} が presets に無い")
    did, rname = common.row_deck(col, head)
    by_name = {}
    for i in col.decks.deck_and_child_ids(did):
        deck = col.decks.get(i)
        if not deck.get("dyn"):
            by_name[deck["name"]] = i
    depth = rname.count("::")

    def find(heads):
        cur = [rname]
        for h in heads:
            cur = [n for n in by_name for c in cur
                   if n.startswith(c + "::") and n.count("::") == c.count("::") + 1
                   and n.split("::")[-1].startswith(h)]
        return cur

    notes, books = [], []
    for b in order["帳"]:
        hits = find(b["見分け"])
        if len(hits) > 1:
            raise common.CoachStop(f"04 の新規の順:帳 {b['名前']} の見分け {b['見分け']} に当たるデッキが 2 つ以上: {hits}")
        if not hits:
            notes.append(f"04 の新規の順:帳 {b['名前']}(見分け {b['見分け']})のデッキが見つからないので飛ばします")
            continue
        books.append((b["名前"], hits[0]))
    listed = {n for _l, n in books}
    others = sorted(n for n in by_name if n.count("::") == depth + 1 and n not in listed)
    chosen = None
    for label, name in books + [(n.split("::")[-1], n) for n in others]:
        sub = [i for n, i in by_name.items() if n == name or n.startswith(name + "::")]
        left = col.db.scalar(f"select count() from cards where queue = 0 and did in ({','.join(map(str, sub))})")
        if left:
            chosen = (label, name, left)
            break
    if chosen is None:
        notes.append("04 の新規の順:新規が残っている帳がありません(デッキの値は行の deck_set のまま)")
        return rows, notes
    label, name, left = chosen
    parts = name.split("::")
    open_names = {"::".join(parts[:k]) for k in range(depth + 1, len(parts) + 1)}
    open_names |= {n for n in by_name if n.startswith(name + "::")}
    target["decks"]["deck_each"] = {str(i): dict(order["開く"] if n in open_names else order["閉じる"])
                                    for n, i in by_name.items()}
    notes.append(f"04 の新規の順:今日の帳 = {label}({name}・新規の残り {left} 枚)。開くデッキ {len(open_names)} 個")
    return rows, notes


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
            if not _same(have, want):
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
                for key, want in _deck_want(d, i).items():
                    if not _same(deck.get(key), want):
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
            if not _same(_get(conf, path), want):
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
            for key, want in _deck_want(d, i).items():
                if not _same(deck.get(key), want):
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


STUDIED_LINE = "今日はもう学んだので、量の設定は明日の朝に書きます"


def knob_rows(col, rows: list, today: dt.date, data_dir: str, studied: int) -> tuple:
    """S7:答えで段を動かし(帳面の写し)、今日の日の種類の値を表の行に足す。
    (行, 新しい帳面, 足す判断, 記録の行, その他 = spec・日の種類・書かないつまみ・今回の記録の始め・予定カードの行・先送りの数)"""
    import board
    spec = deck_knobs.load_spec(TABLE_PATH_USED[0])
    deck_knobs.check_overlap(spec, rows)
    p = deck_knobs.paths(data_dir)
    led = deck_knobs.load_ledger(p["ledger"])
    start = len(led["記録"])
    answers = {a.get("id"): a for a in deck_knobs.read_json(p["answers"], []) if isinstance(a, dict)}
    decisions = deck_knobs.all_decisions(p)
    new_led, notes, new_decs = deck_knobs.settle(spec, led, decisions, answers, today, bool(studied))
    deferred = 0
    if studied:
        notes.append(f"今日はもう学んだ(答え {studied} 件)ので、段は動かしません(次の朝に)")
        deferred = sum(1 for d in decisions if (d.get("knob") or d.get("undo")) and d.get("id") in answers
                       and d.get("id") not in new_led["判断"])
    board.CALENDAR_PATH = os.path.join(data_dir, "calendar.json")
    kinds = board.kinds_of(board.Days(col, today, board.load_rules()), today)
    skip, board_out = set(), []
    have = {c["name"] for c in col.decks.all_config()}
    made = {r["name"] for r in rows if r.get("copy_from") in have}
    for knob in spec.get("つまみ") or []:
        if knob["プリセット"] not in have and knob["プリセット"] not in made:
            # その行だけ飛ばす(ほかのつまみ・表の行は書く。見直しの 7)
            skip.add(knob["名前"])
            line = f"{knob['名前']}: プリセット {knob['プリセット']} が無いので書きませんでした(Claude への判断)"
            notes.append(line)
            board_out.append(line)
            continue
        shared = deck_knobs.shared_decks(col, knob)
        if shared:
            skip.add(knob["名前"])
            notes.append(f"{knob['名前']}: プリセット {knob['プリセット']} を行の外のデッキも使うので書きません: {shared[:3]}")
    out, more = deck_knobs.inject(spec, new_led, kinds, rows, skip)
    notes.append(f"今日の日の種類: {' ・ '.join(kinds)}")
    info = {"spec": spec, "kinds": kinds, "skip": skip, "start": start, "board": board_out, "deferred": deferred}
    return out, new_led, new_decs, notes + more, info


TABLE_PATH_USED = [TABLE_PATH]


def save_knobs(data_dir: str, led: dict, new_decs: list, info: dict = None, today: dt.date = None,
               board_lines: list = None) -> None:
    """帳面(と足す判断)を書く。info があれば、今回の記録に「書いた」を付け、予定カードの今朝の知らせを入れる"""
    p = deck_knobs.paths(data_dir)
    if info is not None:
        deck_knobs.mark_written(info["spec"], led, info["start"], info["kinds"], info["skip"])
        deck_knobs.set_morning_notes(led, today, info["board"] if board_lines is None else board_lines)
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
        order = load_order(args.table)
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
        rows, led, new_decs, knob_notes, info = knob_rows(col, rows, today, data_dir, studied)
        for line in knob_notes:
            common.log("量の自動: " + line)
        rows, order_notes = order_rows(col, rows, order)
        for line in order_notes:
            common.log(line)
        changes, skips = plan(col, rows)
        for line in skips:
            common.log("新規の上限: " + line)
        if studied and (changes or info["deferred"]):
            # 学んだ後はデッキもプリセットも書かない(iPhone がもう学んだ日の量を変えない)。帳面の「閉じる」だけは保存する
            for line in changes:
                common.log("新規の上限(書かない・次の朝に): " + line)
            common.log(f"新規の上限: 今日はもう学んだ(答え {studied} 件)ので、デッキとプリセットは書きません(次の朝に)")
            if save_led:
                save_knobs(data_dir, led, new_decs, info, today, [STUDIED_LINE] + info["board"])
            return
        if not changes:
            common.log("新規の上限: 変える物はありません")
            if save_led:
                save_knobs(data_dir, led, new_decs, info, today)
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
            # 1 回目の同期で値はもう送れている = 送っていない行の確かめで止まる時も、先に帳面を保存する(見直しの 1)
            if save_led:
                save_knobs(data_dir, led, new_decs, info, today)
            pending = col.db.scalar("select (select count() from decks where usn = -1)"
                                    " + (select count() from deck_config where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないデッキ・プリセットが {pending} 個残った(1 回目の同期は済み・帳面は保存した)")
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
        elif save_led:
            save_knobs(data_dir, led, new_decs, info, today)  # 書いて確かめた後にだけ(途中で止まれば次の朝にやり直す)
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
