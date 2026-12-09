"""S7 返事のボタンと量の自動の試験(deck_knobs.py・deck_limits.py。本物のコレクションの写しで。本物は開かない)。

python coach/test_deck_knobs.py [--src <collection.anki2>]
台本は本物の形(subprocess・--col・--today・--data-dir)で回し、終了コードを見る。答え・判断・帳面・記録は一時のフォルダへ。
完了の条件は DESIGN.md の「S7 返事のボタンと量の自動」の 1〜3。
"""
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
REAL = os.path.join(os.environ.get("LOCALAPPDATA") or "", "AnkiCoach", "collection.anki2")
TMP = tempfile.mkdtemp(prefix="test_deck_knobs_")
os.environ["LOCALAPPDATA"] = TMP  # 記録・帳面は一時のフォルダへ(import の前に)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "deck_limits.py")
TABLE = os.path.join(HERE, "deck_limits.json")
from anki.collection import Collection  # noqa: E402
import board  # noqa: E402
import deck_knobs  # noqa: E402
import report  # noqa: E402

BAD = 0
D = dt.date
RR = report.load_rules()
SPEC = deck_knobs.load_spec(TABLE)


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  {extra}" if extra else ""))


def run(path, data, today, *args):
    env = dict(os.environ, LOCALAPPDATA=TMP, PYTHONUTF8="1")
    r = subprocess.run([sys.executable, SCRIPT, "--col", path, "--apply", "--data-dir", data, "--today", today.isoformat(),
                        *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return r.returncode, r.stdout + r.stderr


def copy(src, name):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    dst = os.path.join(d, "collection.anki2")
    shutil.copy2(src, dst)
    if os.path.exists(src + "-wal"):
        shutil.copy2(src + "-wal", dst + "-wal")
    # 写しの中だけ、デッキの今日の数えを 0 に戻す(本物でその日 04 を学び終えると「04 の今日の新規」が 0 になり
    # 落ちたため。test_deck_limits.copy と同じ。2026-12-09 昼)
    from anki.collection import Collection
    col = Collection(dst)
    try:
        for d_ in col.decks.all_names_and_ids():
            deck = col.decks.get(d_.id)
            changed = False
            for k in ("newToday", "revToday", "lrnToday", "timeToday"):
                if k in deck and deck[k][1]:
                    deck[k] = [deck[k][0], 0]
                    changed = True
            if changed:
                col.decks.save(deck)
    finally:
        col.close(downgrade=False)
    return dst


def folder(name, decisions=(), answers=(), ledger=None, calendar=None):
    d = os.path.join(TMP, "data_" + name)
    os.makedirs(d)
    for fn, v in (("decisions.json", list(decisions)), ("answers.json", list(answers))):
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False)
    if ledger is not None:
        with open(os.path.join(d, "deck_knobs.json"), "w", encoding="utf-8") as f:
            json.dump(ledger, f, ensure_ascii=False)
    if calendar is not None:
        with open(os.path.join(d, "calendar.json"), "w", encoding="utf-8") as f:
            json.dump(calendar, f, ensure_ascii=False)
    return d


def led(d):
    return deck_knobs.load_ledger(os.path.join(d, "deck_knobs.json"))


def auto_decs(d):
    return deck_knobs.read_json(os.path.join(d, "decisions_auto.json"), [])


def presets(path):
    col = Collection(path)
    try:
        return {c["name"]: c["new"]["perDay"] for c in col.decks.all_config()}
    finally:
        col.close(downgrade=False)


def retention(path, name="母艦 04 帳"):
    col = Collection(path)
    try:
        return next(c["desiredRetention"] for c in col.decks.all_config() if c["name"] == name)
    finally:
        col.close(downgrade=False)


def snap(path):
    col = Collection(path)
    try:
        tot = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
               len(col.decks.all_names_and_ids()), col.db.scalar("select scm from col"), col.db.scalar("select usn from col"))
        mods = (col.db.all("select id, mtime_secs, usn from decks order by id"),
                col.db.all("select id, mtime_secs, usn from deck_config order by id"))
        tree = {n.name[:2]: n.new_count for n in col.sched.deck_due_tree().children}
        lim = [d.get("newLimit") for d in col.decks.all() if d["name"].startswith("04 ") and not d.get("dyn")]
        return tot, mods, tree, lim
    finally:
        col.close(downgrade=False)


def proposal(rule_row, day, f=None, choice_override=None):
    rule = next(r for r in RR["決まり"] if r["行"] == rule_row)
    dec = report.proposal_decision(RR, rule, f or {"一番重い行": "03", "溜まりの一番の行": "03"}, day)
    return dec


def answer(dec_id, choice):
    return {"id": dec_id, "choice": choice, "note": "", "at": "2026-12-30T10:00:00+09:00"}


def kinds_on(path, day, cal=None):
    board.CALENDAR_PATH = os.path.join(TMP, "none.json") if cal is None else cal
    col = Collection(path)
    try:
        return board.kinds_of(board.Days(col, day, board.load_rules()), day)
    finally:
        col.close(downgrade=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=REAL)
    args = ap.parse_args()
    p = copy(args.src, "a")
    tot0, _m, tree0, lim0 = snap(p)

    # 0. report の判断につまみが付く(1・2 回目は全部はい待ち・3 回目から下げる向きは自動・表に無い行は付かない)
    d5 = proposal("5", D(2026, 12, 23))
    ok("0. 5 行目(上げる・1 回目):はい / いいえ・つまみ 03 の新規・自動でない",
       d5["choices"] == ["はい", "いいえ"] and d5["knob"]["つまみ"] == "03 の新規" and not d5["knob"]["自動"], str(d5.get("knob")))
    ok("0. 見込みに 10 → 12", "ふつうの日 10 → 12" in d5["detail"], d5["detail"])
    d4b = proposal("4", D(2027, 1, 6))
    ok("0. 4 行目(下げる・2 回目)は はい 待ち", d4b["knob"]["自動"] is False and d4b["choices"] == ["はい", "いいえ"])
    d4c = proposal("4", D(2027, 1, 20))
    ok("0. 4 行目(下げる・3 回目)は自動:わかりました / 今回はやめる",
       d4c["knob"]["自動"] is True and d4c["choices"] == ["わかりました", "今回はやめる"])
    d5c = proposal("5", D(2027, 1, 20))
    ok("0. 5 行目(上げる・3 回目)はずっと はい 待ち", d5c["knob"]["自動"] is False)
    ok("0. 1 行目(新規を 0)はつまみなし(Claude への判断)", "knob" not in proposal("1", D(2026, 12, 23)))
    ok("0. 一番重い行が 05 ならつまみなし", "knob" not in proposal("4", D(2027, 1, 20), {"一番重い行": "05"}))
    d4_04 = proposal("4", D(2027, 1, 20), {"一番重い行": "04"})
    ok("0. 一番重い行が 04 なら 04 の新規", d4_04.get("knob", {}).get("つまみ") == "04 の新規")

    # 1. 日の種類ごとの 03 の新規(写しの過去の朝を探す)
    want = {"ふつうの日": 10, "休みの日": 0, "片付けの日": 0, "休みの前の日": 5}
    found = {}
    for i in range(1, 21):
        day = D(2026, 12, 8) - dt.timedelta(days=i)
        ks = kinds_on(p, day)
        if len(ks) == 1 and ks[0] in want and ks[0] not in found:
            found[ks[0]] = day
    ok("1. 写しに 4 つの種類の朝がある", set(found) == set(want), str(found))
    for kind, day in sorted(found.items(), key=lambda x: x[1]):
        d = folder("kind_" + day.isoformat())
        rc, out = run(p, d, day, "--ignore-studied")
        got = presets(p).get("母艦 03 弱点")
        ok(f"1. {day} {kind}:03 の新規 = {want[kind]}", rc == 0 and got == want[kind], out[-300:] if rc else str(got))
    if "ふつうの日" in found:
        day = found["ふつうの日"]
        d = folder("short", calendar={day.isoformat(): "短い日"})
        rc, out = run(p, d, day, "--ignore-studied")
        ok(f"1. {day} を短い日にすると 03 の新規 = 5", rc == 0 and presets(p).get("母艦 03 弱点") == 5, out[-300:])
    pr = presets(p)
    ok("1. 04 帳 10・02 声 2・01 物語 2・99 倉庫 0", (pr.get("母艦 04 帳"), pr.get("母艦 02 声"), pr.get("母艦 01 物語"),
                                                      pr.get("母艦 99 倉庫")) == (10, 2, 2, 0), str(pr))
    tot1, mods1, tree1, lim1 = snap(p)
    print("   今日の新規(前):", tree0)
    print("   今日の新規(後):", tree1)
    # 前の形は本物しだい(12/9 の朝の回で本物はもう外れた)= 後が全部外れていることだけを見る
    # E2 04 の新規の順:新規の残る最初の帳だけ開け(None)、ほかは 0(前の形は本物しだい)
    ok("1. 04 のデッキごとの上限は 04 の新規の順で開く・閉じる(None と 0)", bool(lim1) and set(lim1) == {None, 0}, str(set(lim1)))
    ok("1. 04 の今日の新規が 0 より多い", tree1.get("04", 0) > 0, str(tree1.get("04")))
    ok("1. カード・ノート・記録・デッキの数・scm・col.usn は同じ", tot1 == tot0, f"{tot0} → {tot1}")
    last = found["休みの前の日"]
    run(p, folder("again1"), last, "--ignore-studied")
    mods1 = snap(p)[1]
    rc, out = run(p, folder("again2"), last, "--ignore-studied")
    ok("1. 同じ朝の 2 回目は「変える物はありません」・mod が進まない",
       rc == 0 and "変える物はありません" in out and snap(p)[1] == mods1, out[-200:])

    # 2. はい → 次の朝に 1 段・同じ答えで二度動かない・戻すで戻る
    d = folder("yes", [d5], [answer(d5["id"], "はい")])
    rc, out = run(p, d, D(2026, 12, 24))
    v = led(d)["値"].get("03 の新規", {})
    ok("2. はい:ふつうの日 10 → 12・休みの前の日 5 → 6・短い日 5 → 6・片付け 0",
       rc == 0 and (v.get("ふつうの日"), v.get("休みの前の日"), v.get("短い日"), v.get("片付けの日")) == (12, 6, 6, 0),
       out[-300:] if rc else str(v))
    undo = [x for x in auto_decs(d) if x["id"] == "undo-" + d5["id"]]
    ok("2. 戻しますかが 1 件(そのまま / 戻す)", len(undo) == 1 and undo[0]["choices"] == ["そのまま", "戻す"])
    rc, out = run(p, d, D(2026, 12, 25))
    ok("2. 同じ答えでもう一度回しても動かない", rc == 0 and len(led(d)["記録"]) == 1 and len(auto_decs(d)) == 1)
    with open(os.path.join(d, "answers.json"), "w", encoding="utf-8") as f:
        json.dump([answer(d5["id"], "はい"), answer(undo[0]["id"], "戻す")], f, ensure_ascii=False)
    rc, out = run(p, d, D(2026, 12, 26))
    v = led(d)["値"].get("03 の新規", {})
    ok("2. 戻す:次の朝に 10・5 に戻る", rc == 0 and (v.get("ふつうの日"), v.get("休みの前の日")) == (10, 5), str(v))
    ok("2. 知らせの行(変えた・戻した)", len(deck_knobs.board_lines(D(2026, 12, 26), d)) == 2,
       str(deck_knobs.board_lines(D(2026, 12, 26), d)))

    # 3. 押さない → 13 日目は待ち・14 日目に閉じる(変えない)
    d = folder("silent", [d5])
    run(p, d, D(2027, 1, 5))
    ok("3. 13 日目は待ち", d5["id"] not in led(d)["判断"])
    rc, out = run(p, d, D(2027, 1, 6))
    st = led(d)["判断"].get(d5["id"], {}).get("状態")
    ok("3. 14 日目に閉じる・値は初めのまま", rc == 0 and st == "閉じた(答え無し)" and "03 の新規" not in led(d)["値"], str(st))
    ok("3. 閉じた判断は Web に出さない(closed_ids)", d5["id"] in deck_knobs.closed_ids(d))

    # 4. 2 回目までは下げる向きも はい を待つ
    d = folder("wait2", [d4b])
    run(p, d, D(2027, 1, 7))
    ok("4. 2 回目の下げる提案は、答えが無いと動かない", "03 の新規" not in led(d)["値"] and d4b["id"] not in led(d)["判断"])

    # 5. 3 回目からは下げる向きだけ自動
    d = folder("auto", [d4c])
    rc, out = run(p, d, D(2027, 1, 21))
    v = led(d)["値"].get("03 の新規", {})
    ok("5. 3 回目の下げる提案は、答えが無くても次の朝に 10 → 8", rc == 0 and v.get("ふつうの日") == 8, out[-300:])
    d = folder("auto_up", [d5c])
    run(p, d, D(2027, 1, 21))
    ok("5. 上げる提案は答えが無いと動かない", "03 の新規" not in led(d)["値"])
    d = folder("auto_no", [d4c], [answer(d4c["id"], "今回はやめる")])
    run(p, d, D(2027, 1, 21))
    ok("5. 「今回はやめる」なら動かない", "03 の新規" not in led(d)["値"]
       and led(d)["判断"].get(d4c["id"], {}).get("状態") == "変えない")
    d6 = proposal("6", D(2027, 1, 20))
    d = folder("row6", [d6])
    run(p, d, D(2027, 1, 21))
    v = led(d)["値"].get("03 の新規", {})
    ok("5. 6 行目は休みの前の日だけ 5 → 4", (v.get("ふつうの日"), v.get("休みの前の日")) == (10, 4), str(v))

    # 6. 端では動かない
    d = folder("edge", [d5], [answer(d5["id"], "はい")],
               ledger={"値": {"03 の新規": {"ふつうの日": 12, "休みの前の日": 6, "短い日": 6, "片付けの日": 0, "休みの日": 0}}})
    run(p, d, D(2026, 12, 24))
    ok("6. 一番上で はい でも動かない(端)", led(d)["判断"].get(d5["id"], {}).get("状態") == "端" and not led(d)["記録"])

    # 7. 学んだ後の朝は段を動かさない(写しの今日 = 答えのある日)
    dd = dict(d5, id="proposal-2026-12-01", knob=dict(d5["knob"], 日="2026-12-01"))
    d = folder("studied", [dd], [answer(dd["id"], "はい")])
    mods7 = snap(p)[1]
    rc, out = run(p, d, D(2026, 12, 8))
    ok("7. 答えのある日は書かない(次の朝に回す)", rc == 0 and "03 の新規" not in led(d)["値"]
       and dd["id"] not in led(d)["判断"], out[-300:])
    ok("7. 答えのある日はデッキとプリセットの mod が進まない", snap(p)[1] == mods7)
    ok("7. 予定カードに「今日はもう学んだので…明日の朝に書きます」",
       "今日はもう学んだので、量の設定は明日の朝に書きます" in deck_knobs.board_lines(D(2026, 12, 8), d))

    # 10. 「戻す」はその記録で変わった種類だけを戻す(後の別の判断で変えた種類は残す。見直しの 3)
    led0 = {"値": {}, "判断": {}, "記録": []}
    d6a = proposal("6", D(2027, 1, 20))  # 休みの前の日だけ 5 → 4(3 回目 = 自動)
    l1, _n, nd1 = deck_knobs.settle(SPEC, led0, [d6a], {}, D(2027, 1, 21), False)
    d5a = proposal("5", D(2026, 12, 23))  # 全部の種類を 1 段上げる
    l2, _n, _x = deck_knobs.settle(SPEC, l1, [d6a, d5a], {d5a["id"]: answer(d5a["id"], "はい")}, D(2027, 1, 22), False)
    undo6 = next(x for x in nd1 if x["id"] == "undo-" + d6a["id"])
    l3, _n, _x = deck_knobs.settle(SPEC, l2, [d6a, d5a, undo6], {d5a["id"]: answer(d5a["id"], "はい"),
                                                                  undo6["id"]: answer(undo6["id"], "戻す")},
                                   D(2027, 1, 23), False)
    v2, v3 = l2["値"]["03 の新規"], l3["値"]["03 の新規"]
    ok("10. 戻す前:ふつうの日 12・休みの前の日 5・短い日 6", (v2["ふつうの日"], v2["休みの前の日"], v2["短い日"]) == (12, 5, 6), str(v2))
    ok("10. 6 行目の戻すは休みの前の日だけ(ふつうの日 12・短い日 6 は残す)",
       (v3["ふつうの日"], v3["休みの前の日"], v3["短い日"]) == (12, 5, 6), str(v3))

    # 12. 00 の行が無いコレクションでも、学んだ数を正しく数える(除く並びが空 = "0" だと odid = 0 のカードが全部外れる)
    fake = os.path.join(TMP, "no00", "collection.anki2")
    os.makedirs(os.path.dirname(fake))
    col = Collection(fake)
    try:
        did = col.decks.id("01 試し", create=True)
        note = col.new_note(col.models.current())
        note.fields[0] = "試し"
        col.add_note(note, did)
        cid = col.db.scalar("select id from cards where nid = ?", note.id)
        now_ms = int(dt.datetime.now().timestamp() * 1000) - 60000
        for i in range(2):
            col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
                           "values (?, ?, -1, 3, 1, 0, 2500, 5000, 1)", now_ms + i, cid)
        ok("12. 00 の行が無い時も、今日の答え 2 件を 2 と数える",
           deck_knobs.studied_today(col, board.anki_today(col)) == 2,
           str(deck_knobs.studied_today(col, board.anki_today(col))))
    finally:
        col.close(downgrade=False)

    # 11. 知らせの行:今朝 Anki へ書いた時と、帳面だけ動いた時を分ける(見直しの 2)
    # 写しの先の日は片付けの日になるので、写しの過去のふつうの日(1. で見つけた朝)で回す
    plain = found.get("ふつうの日")
    ok("11. 写しにふつうの日の朝がある", plain is not None)
    if plain:
        back = (plain - dt.timedelta(days=2)).isoformat()
        d6x = dict(d6a, id="proposal-x6", knob=dict(d6a["knob"], 日=back))
        d5x = dict(d5a, id="proposal-x5", knob=dict(d5a["knob"], 日=back))
        d = folder("written", [d6x, d5x], [answer(d5x["id"], "はい")])
        rc, out = run(p, d, plain, "--ignore-studied")
        lines = deck_knobs.board_lines(plain, d)
        ok("11. 6 行目(休みの前の日だけ)は「帳面だけ変えました」", rc == 0 and any(
            x.startswith("帳面だけ変えました:03 の新規 休みの前の日 5 → 4") for x in lines), str(lines) + out[-200:])
        ok("11. 5 行目(今日のふつうの日も変わる)は「変えました」", any(
            x.startswith("変えました:03 の新規 ふつうの日 10 → 12") for x in lines), str(lines))
        ok("11. 今日のふつうの日の値 12 を Anki へ書いた", presets(p).get("母艦 03 弱点") == 12)

    # 8. 表が壊れていると止まる(終了コード 2・何も書かない)
    with open(TABLE, encoding="utf-8") as f:
        base = json.load(f)
    before = snap(p)[1]
    bads = {"段の値が上限の外": lambda t: t["つまみ"][1].update({"段": [1, 2, 3, 9]}),
            "set とつまみが同じ欄": lambda t: t["presets"].append({"name": "母艦 02 声", "set": {"new.perDay": 3}}),
            "初めの値が段に無い": lambda t: t["つまみ"][1].update({"初めの値": 7})}
    for label, fn in bads.items():
        t = json.loads(json.dumps(base))
        fn(t)
        tp = os.path.join(TMP, f"bad_{len(label)}.json")
        with open(tp, "w", encoding="utf-8") as f:
            json.dump(t, f, ensure_ascii=False)
        rc, out = run(p, folder("bad_" + str(len(label))), D(2026, 12, 24), "--table", tp)
        ok(f"8. {label}:終了コード 2・何も書かない", rc == 2 and snap(p)[1] == before, out[-200:])

    # 13. E3 04 の望む正答率:初めの値 0.85・10 行目の提案は下げる向きでも ずっと はい 待ち・はい で 0.85 → 0.80
    ok("13. 母艦 04 帳の望む正答率 = 0.85(初めの値)", abs(retention(p) - 0.85) < 1e-6, str(retention(p)))
    d10 = proposal("10", D(2027, 1, 20))
    ok("13. 10 行目(3 回目)はつまみ 04 の望む正答率・自動でない・はい / いいえ",
       d10.get("knob", {}).get("つまみ") == "04 の望む正答率" and d10["knob"]["自動"] is False
       and d10["choices"] == ["はい", "いいえ"], str(d10.get("knob")))
    ok("13. 見込みに 0.85 → 0.8", "0.85 → 0.8" in d10["detail"], d10["detail"])
    d = folder("ret_silent", [d10])
    run(p, d, D(2027, 1, 21))
    ok("13. 答えが無いと動かない", "04 の望む正答率" not in led(d)["値"] and abs(retention(p) - 0.85) < 1e-6)
    d = folder("ret_yes", [d10], [answer(d10["id"], "はい")])
    rc, out = run(p, d, D(2027, 1, 21))
    ok("13. はい:次の朝に 0.85 → 0.8 を書く", rc == 0 and led(d)["値"].get("04 の望む正答率") == 0.8
       and abs(retention(p) - 0.8) < 1e-6, out[-300:] if rc else str(retention(p)))
    rc, out = run(p, folder("ret_back"), D(2027, 1, 22))
    ok("13. 帳面の無い朝は初めの値 0.85 に書き戻す(持ち主は表)", rc == 0 and abs(retention(p) - 0.85) < 1e-6)

    ok("9. 最後まで数・scm・col.usn は同じ", snap(p)[0] == tot0)
    shutil.rmtree(TMP, ignore_errors=True)
    print("NG", BAD, "件" if BAD else "件(全部 OK)")
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
