"""voice_gate.py の試験(一時のコレクションで。本物には触らない)。"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from anki.collection import Collection  # noqa: E402
import story_make as sm  # noqa: E402
import voice_gate as vg  # noqa: E402

BAD = 0
TMP = tempfile.mkdtemp(prefix="test_voice_gate_")


def ok(name, cond, info=""):
    global BAD
    print(("OK " if cond else "NG ") + name + ("" if cond else f"  {info}"))
    if not cond:
        BAD += 1


def model(col, name, fields, n_tmpl):
    m = col.models.new(name)
    for f in fields:
        col.models.add_field(m, col.models.new_field(f))
    for i in range(n_tmpl):
        t = col.models.new_template(f"c{i}")
        t["qfmt"] = "{{" + fields[0] + "}}" + f" {i}"
        t["afmt"] = "{{FrontSide}}"
        col.models.add_template(m, t)
    col.models.add(m)
    return col.models.by_name(name)


def note(col, m, title, week, deck):
    n = col.new_note(m)
    n.fields[0] = title
    n.tags = ["母艦::物語", week]
    col.add_note(n, col.decks.id(deck))
    return n.id


def learn(col, nid):
    for cid in col.db.list("select id from cards where nid = ?", nid):
        col.db.execute("update cards set type = 2, queue = 2, ivl = 3, due = 10 where id = ?", cid)


def cards(col, nid):
    return [tuple(r) for r in col.db.all("select type, queue from cards where nid = ?", nid)]


def main():
    rules = sm.load_rules()
    tag = rules["待ちの札"]
    ok("表に 物語 → 声 の 1 行と待ちの札", rules["後に出す"][0]["前の型"] == "母艦 物語 v1"
       and rules["後に出す"][0]["後の型"] == "母艦 声 v2" and tag == "母艦::声待ち")
    path = os.path.join(TMP, "c.anki2")
    col = Collection(path)
    try:
        sm_ = model(col, "母艦 物語 v1", ["Title", "Listen"], 2)
        vm = model(col, "母艦 声 v2", ["Title", "Count"], 1)
        s = [note(col, sm_, f"第{i}話", "mokan_2026w50", "01 朝") for i in (1, 2, 3)]
        v = [note(col, vm, f"第{i}話", "mokan_2026w50", "02 昼") for i in (1, 2, 3)]
        lone = note(col, vm, "第9話", "mokan_2026w50", "02 昼")  # 組の物語が無い
        other = note(col, vm, "第1話", "mokan_2026w49", "02 昼")  # 別の週(組なし)
        learn(col, s[0])  # 第 1 話の物語は学んだ
        learn(col, v[2])  # 第 3 話の声はもう学んだ(触らない)
        # 第 2 話の物語は 1 枚だけ学んだ(まだ新規が残る)
        c0 = col.db.list("select id from cards where nid = ? order by ord", s[1])[0]
        col.db.execute("update cards set type = 2, queue = 2 where id = ?", c0)
        p = vg.plan(col, rules)
        held = {n for n, _c in p["hold"]}
        ok("物語に新規が残る話(第 2 話)の声は保留へ", held == {v[1]}, str(p))
        ok("学んだ物語(第 1 話)の声・学んだ声(第 3 話)は触らない", v[0] not in held and v[2] not in held and not p["free"])
        ok("組の無い声は触らず数えるだけ", set(p["lone"]) == {lone, other}, str(p["lone"]))
        before = vg.totals(col)
        vg.write(col, p, tag)
        ok("書いた後:第 2 話の声は保留+札・全体の数は同じ", cards(col, v[1]) == [(0, -1)]
           and col.get_note(v[1]).has_tag(tag) and vg.totals(col) == before)
        p2 = vg.plan(col, rules)
        ok("2 回目は変える物なし", not p2["hold"] and not p2["free"], str(p2))
        # 手で止めた声(札なし)は、物語がまだでも触らない
        col.sched.suspend_cards(col.db.list("select id from cards where nid = ?", v[0]))
        learn(col, s[0])
        col.db.execute("update cards set type = 0, queue = 0 where nid = ?", s[0])  # 第 1 話の物語を新規に戻す
        p3 = vg.plan(col, rules)
        ok("札の無い保留(手で止めた物)は触らない", not any(n == v[0] for n, _c in p3["hold"] + p3["free"]), str(p3))
        learn(col, s[0])
        col.sched.unsuspend_cards(col.db.list("select id from cards where nid = ?", v[0]))
        # 第 2 話の物語を全部学ぶ → 次の回で外れる
        learn(col, s[1])
        p4 = vg.plan(col, rules)
        ok("物語を全部学んだら、待ちの札の声の保留を外す", [n for n, _c in p4["free"]] == [v[1]] and not p4["hold"], str(p4))
        vg.write(col, p4, tag)
        ok("外した後:第 2 話の声は新規・札なし", cards(col, v[1]) == [(0, 0)] and not col.get_note(v[1]).has_tag(tag))
        # 待っていた物語が消えた → 出す
        vg.write(col, {"hold": [(v[1], col.db.list("select id from cards where nid = ?", v[1]))], "free": [], "lone": []}, tag)
        col.remove_notes([s[1]])
        p5 = vg.plan(col, rules)
        ok("待っていた物語が無くなった声は出す", v[1] in [n for n, _c in p5["free"]], str(p5))
        # 見直しの一覧 1・2・5(別の週で)
        s51 = note(col, sm_, "第1話", "mokan_2026w51", "01 朝")
        v51 = note(col, vm, "第1話", "mokan_2026w51", "02 昼")
        v51c = col.db.list("select id from cards where nid = ?", v51)
        pa = vg.plan(col, rules)
        ok("新しい週の声は保留へ", v51 in [n for n, _c in pa["hold"]], str(pa))
        vg.write(col, pa, tag)
        held = vg.next_held(set(), pa)
        ok("状態に保留にしたカードが入る", set(v51c) <= held)
        col.sched.suspend_cards(col.db.list("select id from cards where nid = ?", s51))  # 物語を手で保留
        pb = vg.plan(col, rules, held)
        ok("(1) 物語を全部手で保留(飛ばした)にしたら声も待たせたまま",
           v51 not in [n for n, _c in pb["free"]] and pb["skipped"] == [v51], str(pb))
        s51c = col.db.list("select id from cards where nid = ?", s51)
        learn(col, s51)
        col.sched.suspend_cards(s51c)  # 学んでから保留 = 飛ばしたのではない
        pb2 = vg.plan(col, rules, held)
        ok("(1) 学んでから保留にした物語なら声は出す", v51 in [n for n, _c in pb2["free"]] and not pb2["skipped"], str(pb2))
        col.db.execute("update cards set type = 0, queue = 0 where nid = ?", s51)
        col.sched.unsuspend_cards(col.db.list("select id from cards where nid = ?", s51))
        n51 = col.get_note(v51)
        n51.remove_tag(tag)
        col.update_note(n51)  # 札だけ消えた
        learn(col, s51)
        pc = vg.plan(col, rules, held)
        ok("(2) 札が消えても状態の id で外す", (v51, v51c) in pc["free"], str(pc))
        pc0 = vg.plan(col, rules, set())
        ok("(2) 状態にも札にも無い保留(手で止めた物)は触らない", v51 not in [n for n, _c in pc0["free"]], str(pc0))
        vg.write(col, pc, tag)
        ok("外した後は新規", cards(col, v51) == [(0, 0)])
        n51 = col.get_note(v51)
        n51.add_tag(tag)
        col.update_note(n51)
        learn(col, v51)  # 札が残ったまま手で外して学んだ
        pd = vg.plan(col, rules, set())
        ok("(5) 学んだ声に残った札は取る(カードは触らない)", pd["untag"] == [v51] and not pd["free"], str(pd))
        vg.write(col, pd, tag)
        ok("(5) 札が取れ、学んだ状態のまま", not col.get_note(v51).has_tag(tag) and cards(col, v51) == [(2, 2)])
    finally:
        col.close()
    # 台本として:--col で下見と --apply
    col = Collection(path)
    try:
        col.db.execute("update cards set type = 0, queue = 0 where nid in (select id from notes where mid = ?)",
                       col.models.by_name("母艦 物語 v1")["id"])
    finally:
        col.close()
    import common
    logs = []
    saved = common.log
    real_log = common.LOG_PATH
    common.log = lambda m: logs.append(m)
    try:
        vg.main(["--col", path])
        ok("下見は書かない", any("下見だけ" in m for m in logs), " / ".join(logs))
        ok("(7) --col の試しは記録の置き場を試しのフォルダへ", os.path.dirname(common.LOG_PATH) == os.path.dirname(path),
           common.LOG_PATH)
        logs.clear()
        vg.main(["--col", path, "--apply"])
        ok("--apply で状態のファイルを試しのフォルダに書く", os.path.exists(vg.state_path(path)))
        logs.clear()
        vg.main(["--col", path, "--apply"])
        ok("--apply の後の 2 回目は「変える物はありません」", any("変える物はありません" in m for m in logs), " / ".join(logs))
    finally:
        common.log = saved
        common.LOG_PATH = real_log
    print("全部 OK" if not BAD else f"NG {BAD}")
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
