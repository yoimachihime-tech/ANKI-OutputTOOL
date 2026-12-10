"""write_cue.py の試験(一時のコレクションで。本物には触らない)。"""
import html
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from anki.collection import Collection  # noqa: E402
import make_signal_cards as sig  # noqa: E402
import write_cue as wc  # noqa: E402

BAD = 0
TMP = tempfile.mkdtemp(prefix="test_write_cue_")


def ok(name, cond, info=""):
    global BAD
    print(("OK " if cond else "NG ") + name + ("" if cond else f"  {info}"))
    if not cond:
        BAD += 1


def title(ep, name):
    return f'<div class="series">TEST CAFÉ</div><div class="ep">第{ep}話 {html.escape(name)}</div><div class="bar"></div>'


def make_col(path):
    col = Collection(path)
    m = col.models.new(wc.STORY_MODEL)
    for f in ("Title", "Listen"):
        col.models.add_field(m, col.models.new_field(f))
    for i in range(2):
        t = col.models.new_template(f"c{i}")
        t["qfmt"], t["afmt"] = "{{Title}}" + ("" if i == 0 else " 2"), "{{Listen}}"
        col.models.add_template(m, t)
    col.models.add(m)
    m = col.models.by_name(wc.STORY_MODEL)
    did = col.decks.id_for_name("01") or col.decks.add_normal_deck_with_name("01").id
    nids = []
    for ep, name in ((1, "はじまり"), (2, "<秘密> & 約束")):
        n = col.new_note(m)
        n["Title"], n["Listen"] = title(ep, name), "x"
        n.tags = ["mokan_2026w50"]
        col.add_note(n, did)
        nids.append(n.id)
    sm_ = sig.ensure_model(col)
    sdid = col.decks.add_normal_deck_with_name(sig.DECK).id
    n = col.new_note(sm_)
    n.guid = sig.guid_for(wc.KEY)
    n.fields[:] = ["書く:今日の 3 文", "古い文", "https://example.com", "フォームを開く", "押し方"]
    col.add_note(n, sdid)
    return col, nids, n.id


STORIES = {"2026-W50": ("x.json", {"episodes": [
    {"ep": 1, "retell_keywords": ["new neighbor", "coffee"]},
    {"ep": 2, "retell_keywords": ["secret", "Tuesday <night>"]},
]})}
pick = os.path.join(TMP, "pick.json")
with open(pick, "w", encoding="utf-8") as f:
    json.dump({"current": {"title": "Cats & dogs – level 2"}}, f)

try:
    col, nids, wnid = make_col(os.path.join(TMP, "c.anki2"))

    # 1. まだ学んでいない = 次の新規(位置の小さい順 = 第 1 話)
    nid, todo, what = wc.plan(col, STORIES, pick)
    ok("1 まだ学んでいない日は次の新規の話", "これから出る次の話" in what and "第1話" in what, what)
    ok("1 キーワードが元データから載る", "new neighbor · coffee" in todo, todo)
    ok("1 今日の 1 本の題が escape して載る", "Cats &amp; dogs – level 2" in todo, todo)
    ok("1 3 つの問いが載る", all(q in todo for q in wc.QUESTIONS), todo)
    ok("1 見本の言い直しは載せない(元データに無い語が出ない)", "retell" not in todo)

    # 2. 今日 第 2 話を学んだ = その話(題とキーワードは escape)
    cid = col.db.scalar("select id from cards where nid = ? and ord = 0", nids[1])
    now = int(time.time() * 1000)
    col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type)"
                   " values (?, ?, -1, 3, 1, 0, 2500, 1000, 0)", now, cid)
    col.db.execute("update cards set type = 1, queue = 2 where id = ?", cid)
    nid, todo, what = wc.plan(col, STORIES, pick)
    ok("2 今日学んだ話を選ぶ", "今日学んだ話" in what and "第2話" in what, what)
    ok("2 題とキーワードを escape する", "&lt;秘密&gt; &amp; 約束" in todo and "Tuesday &lt;night&gt;" in todo, todo)

    # 3. 書いた後はもう変えない・make_signal_cards は「すること」を触らない
    note = col.get_note(wnid)
    note.fields[wc.FIELD] = todo
    col.update_note(note)
    nid, todo2, what = wc.plan(col, STORIES, pick)
    ok("3 同じ中身なら変える物なし", todo2 is None)
    cfg = {"capture_form": {"url": "https://example.com"}}
    _did, _m, adds, edits, _p = sig.plan(col, cfg)
    ok("3 make_signal_cards は書くカードの「すること」を戻さない",
       all(e[1] != "write3" or e[2][1] == todo for e in edits), edits)

    # 4. 元データが無い週 = 題だけ(キーワードの行なし)
    nid, todo, what = wc.plan(col, {}, pick)
    ok("4 元データが無ければ題だけ", "第2話" in todo and "キーワード" not in todo, todo)

    # 5. 物語が無い・今日の 1 本の記録も無い = 問いだけ
    col.remove_notes(nids)
    nid, todo, what = wc.plan(col, STORIES, os.path.join(TMP, "none.json"))
    ok("5 物語も 1 本も無ければ問いだけ", "今日の物語" not in todo and "今日の 1 本" not in todo
       and all(q in todo for q in wc.QUESTIONS), todo)
    col.close()
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("全部 OK" if not BAD else f"NG {BAD} 件")
sys.exit(1 if BAD else 0)
