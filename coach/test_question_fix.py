"""question_fix.py の試験(一時のコレクションと一時の表で。本物には触らない)。"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from anki.collection import Collection  # noqa: E402
import common  # noqa: E402
import question_fix as qf  # noqa: E402

BAD = 0
TMP = tempfile.mkdtemp(prefix="test_question_fix_")
TYPE = "Grammar Multi (文法・複数出題形式)"


def ok(name, cond, info=""):
    global BAD
    print(("OK " if cond else "NG ") + name + ("" if cond else f"  {info}"))
    if not cond:
        BAD += 1


def model(col, name, fields):
    m = col.models.new(name)
    for f in fields:
        col.models.add_field(m, col.models.new_field(f))
    for i in (1, 2):  # 面 2 つ(どちらも Question で出る)
        t = col.models.new_template(str(i))
        t["qfmt"] = "{{Question}} " + str(i)
        t["afmt"] = "{{FrontSide}}<hr>{{Answer}}"
        col.models.add_template(m, t)
    col.models.add(m)
    return col.models.by_name(name)


def note(col, m, q, a):
    n = col.new_note(m)
    n["Pattern"] = "記述式"
    n["Question"] = q
    n["Answer"] = a
    col.add_note(n, col.decks.id("d"))
    return n.id


def main():
    path = os.path.join(TMP, "c.anki2")
    col = Collection(path)
    try:
        gm = model(col, TYPE, ["Pattern", "Question", "Answer"])
        other = model(col, "ほかの型", ["Pattern", "Question", "Answer"])
        a = note(col, gm, "2 文を 1 文に。", "He wore a coat so as not to catch a cold.[sound:x.mp3]")
        b = note(col, gm, "控えめに書き換え。", "You don't happen to be busy, do you?")
        c = note(col, other, "ほか", "as well")
        d = note(col, gm, "目印が違う", "Something else.")
        cards0 = col.db.all("select id, due, ivl, queue, type from cards order by id")
    finally:
        col.close()
    table = os.path.join(TMP, "question_fix.json")
    rows = [{"nid": a, "answer_has": "so as not to", "add": "書き出し:He wore <a coat> ..."},
            {"nid": b, "answer_has": "happen to be busy", "add": "happen to を使う。"},
            {"nid": c, "answer_has": "as well", "add": "型が違う行"},
            {"nid": d, "answer_has": "as well", "add": "目印が無い行"},
            {"nid": 999, "answer_has": "x", "add": "無いノート"}]
    with open(table, "wb") as f:
        f.write(json.dumps({"型": TYPE, "欄": "Question", "行": rows}, ensure_ascii=False).encode("utf-8"))
    col = Collection(path)
    try:
        p = qf.plan(col, qf.load(table))
        ok("書くのは型と目印が合う 2 件", [n for n, _v in p["write"]] == [a, b], str(p["write"]))
        ok("型が違う・目印が無い・無いノートは書かずに理由を出す",
           {n for n, _w in p["bad"]} == {c, d, 999}, str(p["bad"]))
        ok("足す文の HTML の印は逃がし、<br><br> の後に足す",
           dict(p["write"])[a].endswith("<br><br>書き出し:He wore &lt;a coat&gt; ..."))
        # 先頭の欄を書く表は止まる(並べ替え・csum の元)
        p0 = qf.plan(col, {"型": TYPE, "欄": "Pattern", "行": rows})
        ok("先頭の欄(並べ替え・csum の元)は直に書かない", not p0["write"] and p0["bad"][0][0] is None, str(p0["bad"]))
    finally:
        col.close()
    col = Collection(path)
    try:
        col.db.execute("update notes set usn = 0, mod = 0")  # 送った後の形にしておく
        mod0 = col.mod
        nmod0 = dict(col.db.all("select id, mod from notes"))
    finally:
        col.close()
    logs = []
    saved = common.log
    real_log = common.LOG_PATH
    common.log = lambda m: logs.append(m)
    # 書く間に Anki の普通の書き方(update_note = 面の条件を見直し、消したカードを作り直す道)を通らないこと
    saved_update = Collection.update_note
    used = []
    Collection.update_note = lambda self, *a, **k: used.append(1) or saved_update(self, *a, **k)
    try:
        qf.main(["--col", path, "--table", table])
        ok("下見は書かない", any("下見だけ" in m for m in logs), " / ".join(logs))
        ok("試しの記録は試しのフォルダへ", os.path.dirname(common.LOG_PATH) == os.path.dirname(path), common.LOG_PATH)
        logs.clear()
        qf.main(["--col", path, "--table", table, "--apply"])
        ok("--apply で 2 件に足した", any("2 件に条件を足しました" in m for m in logs), " / ".join(logs))
        logs.clear()
        qf.main(["--col", path, "--table", table, "--apply"])
        ok("2 回目は変える物なし(もう入っている 2 件)", any("変える物はありません(もう入っている 2 件)" in m for m in logs),
           " / ".join(logs))
    finally:
        common.log = saved
        common.LOG_PATH = real_log
        Collection.update_note = saved_update
    ok("書くのに update_note を使わない(消したカードを作り直さない)", not used, f"{len(used)} 回")
    col = Collection(path)
    try:
        ok("送る印(usn = -1)は書いた 2 件のノートだけ",
           sorted(col.db.list("select id from notes where usn = -1")) == sorted([a, b]),
           str(col.db.list("select id from notes where usn = -1")))
        nmod1 = dict(col.db.all("select id, mod from notes"))
        ok("書いた 2 件だけ mod が進み、ほかは同じ",
           all((nmod1[n] != nmod0[n]) == (n in (a, b)) for n in nmod0), str(nmod1))
        ok("コレクションの変更の印(col.mod)が進む = 開き直した後の同期でも送られる", col.mod > mod0, f"{mod0} → {col.mod}")
        ok("Answer(音声の印)は変わらない", col.get_note(a)["Answer"].endswith("[sound:x.mp3]"))
        ok("足したのは 1 回だけ", col.get_note(b)["Question"].count("happen to を使う。") == 1)
        ok("表の外のノートは変わらない", col.get_note(c)["Question"] == "ほか" and col.get_note(d)["Question"] == "目印が違う")
        ok("カードの id と予定は変わらない(消した面 1 のカードも作り直さない)",
           col.db.all("select id, due, ivl, queue, type from cards order by id") == cards0)
    finally:
        col.close()
    print("全部 OK" if not BAD else f"NG {BAD}")
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
