"""deck_limits.py の試験(本物のコレクションの写しで。本物は開かない)。

python coach/test_deck_limits.py [--src <collection.anki2>]
既定の --src は %LOCALAPPDATA%\\AnkiCoach\\collection.anki2(ファイルを %TEMP% へ写して使うだけ)。
台本は本物の形(subprocess・--col)で回し、終了コードを見る。記録は一時のフォルダへ。
完了の条件(作る前に決めた。DESIGN.md の「1 日の新規の上限をプリセットの表で」):
1. 表どおりの値と付け替え。写した元のほかの値(復習の上限・望む正答率など)は同じ。Default は変わらない。
   ほかのプリセットのデッキは触らない。カード・ノート・記録・デッキの数・scm・col.usn は同じ。99 の今日の新規は 0。
2. 2 回目は何も書かない(デッキとプリセットの mod が進まない)。
3. 表の値を変えると、その差だけを書く(つまみの値は S7 の test_deck_knobs.py)。
4. 無いプリセットで写す元が無い・行が無い・値の道が無い時は止まる(終了コード 2・何も書かない)。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
REAL = os.path.join(os.environ.get("LOCALAPPDATA") or "", "AnkiCoach", "collection.anki2")
TMP = tempfile.mkdtemp(prefix="test_deck_limits_")
os.environ["LOCALAPPDATA"] = TMP  # 記録は一時のフォルダへ
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "deck_limits.py")
TABLE = os.path.join(HERE, "deck_limits.json")
from anki.collection import Collection  # noqa: E402

BAD = 0
SKIP_KEYS = {"id", "name", "mod", "usn"}


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  {extra}" if extra else ""))


def run(path, *args):
    env = dict(os.environ, LOCALAPPDATA=TMP, PYTHONUTF8="1")
    r = subprocess.run([sys.executable, SCRIPT, "--col", path, *args],
                       capture_output=True, text=True, encoding="utf-8", env=env)
    return r.returncode, r.stdout + r.stderr


def copy(src, name):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    dst = os.path.join(d, "collection.anki2")
    shutil.copy2(src, dst)
    if os.path.exists(src + "-wal"):
        shutil.copy2(src + "-wal", dst + "-wal")
    return dst


def table_file(name, presets, knobs=None):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"presets": presets, "つまみ": knobs or []}, f, ensure_ascii=False)
    return p


def snap(path):
    col = Collection(path)
    try:
        confs = {c["name"]: c for c in col.decks.all_config()}
        decks = {d["name"]: d for d in col.decks.all()}
        tree = {n.name[:2]: n.new_count for n in col.sched.deck_due_tree().children}
        tot = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
               len(decks), col.db.scalar("select scm from col"), col.db.scalar("select usn from col"))
        mods = (col.db.all("select id, mtime_secs, usn from decks order by id"),
                col.db.all("select id, mtime_secs, usn from deck_config order by id"))
        return confs, decks, tree, tot, mods
    finally:
        col.close(downgrade=False)


def strip(conf):
    c = json.loads(json.dumps(conf))
    for k in SKIP_KEYS:
        c.pop(k, None)
    c["new"].pop("perDay", None)
    return c


def subtree(decks, head):
    top = [n for n in decks if "::" not in n and n.startswith(head + " ")]
    assert len(top) == 1, top
    return [n for n in decks if (n == top[0] or n.startswith(top[0] + "::")) and not decks[n].get("dyn")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=REAL)
    args = ap.parse_args()
    with open(TABLE, encoding="utf-8") as f:
        table = json.load(f)
    rows = table["presets"]
    # 決まった値:presets の set と、日の種類で変わらないつまみ(S7)の初めの値。03(日の種類ごと)は段のどれか
    want = {r["name"]: r["set"]["new.perDay"] for r in rows if "new.perDay" in r.get("set", {})}
    want.update({k["プリセット"]: k["初めの値"] for k in table.get("つまみ", []) if not isinstance(k["段"], dict)})
    by_kind = {k["プリセット"]: sorted({v for lad in k["段"].values() for v in lad})
               for k in table.get("つまみ", []) if isinstance(k["段"], dict)}

    # 1. 表どおりに書く
    p = copy(args.src, "a")
    confs0, decks0, tree0, tot0, _ = snap(p)
    rc, out = run(p, "--apply")
    ok("1. --apply が終了コード 0", rc == 0, out[-300:] if rc else "")
    confs1, decks1, tree1, tot1, mods1 = snap(p)
    print("   今日の新規(前):", tree0)
    print("   今日の新規(後):", tree1)
    for name, n in want.items():
        ok(f"1. {name} の新規/日 = {n}", confs1.get(name, {}).get("new", {}).get("perDay") == n)
    for name, vals in by_kind.items():
        ok(f"1. {name} の新規/日は日の種類の段のどれか {vals}", confs1.get(name, {}).get("new", {}).get("perDay") in vals)
    ok("1. Default は変わらない", strip(confs1["Default"]) == strip(confs0["Default"])
       and confs1["Default"]["new"]["perDay"] == confs0["Default"]["new"]["perDay"])
    for name in ("母艦 04 帳", "母艦 99 倉庫"):
        ok(f"1. {name} のほかの値は Default のまま(復習の上限・望む正答率ほか)",
           strip(confs1[name]) == strip(confs0["Default"]))
    for name in ("母艦 03 弱点", "母艦 02 声", "母艦 01 物語"):
        ok(f"1. {name} のほかの値は前のまま", strip(confs1[name]) == strip(confs0[name]))
    ids = {c["id"]: n for n, c in confs1.items()}
    ids0 = {c["id"]: n for n, c in confs0.items()}
    for head, name in (("04", "母艦 04 帳"), ("99", "母艦 99 倉庫")):
        names = subtree(decks1, head)
        moved = [n for n in names if ids0[decks0[n]["conf"]] == "Default"]
        kept = [n for n in names if ids0[decks0[n]["conf"]] != "Default"]
        ok(f"1. {head} の Default だったデッキ {len(moved)} 個が {name} に",
           moved and all(ids[decks1[n]["conf"]] == name for n in moved))
        ok(f"1. {head} のほかのプリセットのデッキ {len(kept)} 個は触らない",
           all(decks1[n]["conf"] == decks0[n]["conf"] for n in kept), str(kept))
        if head == "04":  # 表の deck_set {"newLimit": null}(2026-12-08 夜の決め:04 も新規を出す)
            ok("1. 04 のデッキごとの上限(newLimit)を外す", all(decks1[n].get("newLimit") is None for n in names))
        else:
            ok(f"1. {head} のデッキごとの上限(newLimit)は触らない",
               all(decks1[n].get("newLimit") == decks0[n].get("newLimit") for n in names))
    others = [n for n in decks1 if n.split(" ")[0] not in ("04", "99") and not decks1[n].get("dyn")]
    ok("1. 04・99 の外のデッキのプリセットは同じ", all(decks1[n]["conf"] == decks0[n]["conf"] for n in others))
    ok("1. カード・ノート・記録・デッキの数・scm・col.usn は同じ", tot1 == tot0, f"{tot0} → {tot1}")
    ok("1. 99 の今日の新規は 0", tree1.get("99") == 0, str(tree1.get("99")))

    # 2. 2 回目は何も書かない
    rc, out = run(p, "--apply")
    mods2 = snap(p)[4]
    ok("2. 2 回目は「変える物はありません」・終了コード 0", rc == 0 and "変える物はありません" in out, out[-200:])
    ok("2. 2 回目はデッキとプリセットの mod が進まない", mods2 == mods1)

    # 3. 表の値を変えると差だけ(S7 の形)
    t3 = table_file("t3.json", [dict(r, set={"new.perDay": 1}) if r["name"] == "母艦 99 倉庫" else r for r in rows],
                    knobs=table.get("つまみ"))
    rc, out = run(p, "--apply", "--table", t3)
    confs3, _d, _t, tot3, mods3 = snap(p)
    lines = [ln for ln in out.splitlines() if "値:" in ln or "作る:" in ln or "付ける:" in ln]
    ok("3. 表の 99 を 1 にすると、その 1 件だけ書く", rc == 0 and len(lines) == 1 and confs3["母艦 99 倉庫"]["new"]["perDay"] == 1,
       str(lines))
    ok("3. デッキの mod は進まない・数と scm は同じ", mods3[0] == mods1[0] and tot3 == tot0)

    # 4. 止まる形(何も書かない)
    q = copy(args.src, "b")
    before = snap(q)[4]
    bad = {
        "写す元が無い": [{"name": "母艦 77 無い", "copy_from": "無いプリセット", "set": {"new.perDay": 1}}],
        "行が無い": [{"name": "母艦 77 無い", "copy_from": "Default", "decks": {"row": "77", "children": True},
                     "set": {"new.perDay": 1}}],
        "値の道が無い": [{"name": "母艦 01 物語", "set": {"new.perDayX": 1}}],
        "表が壊れている": None,
    }
    for label, presets in bad.items():
        if presets is None:
            t = os.path.join(TMP, "broken.json")
            with open(t, "w", encoding="utf-8") as f:
                f.write("{")
        else:
            # 先頭に正しい 1 行を置き、後ろの行で止まっても前の行を書いていないことも見る
            t = table_file(f"bad_{len(label)}_{label}.json",
                           [{"name": "母艦 05 合図", "set": {"new.perDay": 9}}] + presets)
        rc, out = run(q, "--apply", "--table", t)
        ok(f"4. {label}: 終了コード 2", rc == 2, out[-200:])
        ok(f"4. {label}: 何も書かない", snap(q)[4] == before)

    shutil.rmtree(TMP, ignore_errors=True)
    print("NG", BAD, "件" if BAD else "件(全部 OK)")
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
