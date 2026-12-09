"""fsrs_refit.py(E5 02 の FSRS の値の求め直し)の試験。本物のコレクションの写しで。本物は開かない。

python coach/test_fsrs_refit.py [--src <collection.anki2>]
既定の --src は %LOCALAPPDATA%/AnkiCoach/collection.anki2(%TEMP% へ写して使うだけ)。台本は本物の形(subprocess・--col)。
完了の条件(DESIGN.md の「学習の効率の提案の決め」の E5):
1. 下見は何も書かない・済みの印も置かない。比べの数(残した日の log loss の今と新・期日の数)が記録に出る。
2. 残した日の項目の数(Anki の全部と学ぶ用の差)が SQL で数えた数と合う(比べ方の確かめ)・学ぶ用は直近を除いている。
3. 表のとおりの判断:当たり具合が「良くなる幅」以上で、期日の数が ±「期日の幅」の中の時だけ入れる。
   記録が足りないプリセット(02 声)は入れない。入れない時も済みの印を置き、2 回目は何もしない。
4. 入れる時(幅を広げた試しの表):プリセットの FSRS の値だけが新しい値に・ほかの欄とほかのプリセット・デッキのプリセットと
   上限は同じ・カード・ノート・記録・デッキの数・scm・col.usn は同じ・期日は付け直さない(カードの due が同じ)。2 回目は何もしない。
5. 良くなる幅を大きくすると入れない。
6. 今日もう学んでいたら書かない・済みの印も置かない。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8")
REAL = os.path.join(os.environ.get("LOCALAPPDATA") or "", "AnkiCoach", "collection.anki2")
TMP = tempfile.mkdtemp(prefix="test_fsrs_refit_")
os.environ["LOCALAPPDATA"] = TMP  # 記録は一時のフォルダへ
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fsrs_refit.py")
TABLE = os.path.join(HERE, "deck_limits.json")
from anki.collection import Collection  # noqa: E402

BAD = 0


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


def data_dir(name):
    d = os.path.join(TMP, "data_" + name)
    os.makedirs(d)
    return d


def table_with(name, **change):
    with open(TABLE, encoding="utf-8") as f:
        t = json.load(f)
    t["FSRS の求め直し"].update(change)
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(t, f, ensure_ascii=False)
    return p


def snap(path):
    col = Collection(path)
    try:
        confs = {}
        for c in col.decks.all_config():
            x = json.loads(json.dumps(c))
            for k in ("mod", "usn"):
                x.pop(k, None)
            confs[c["name"]] = x
        decks = {d["id"]: (d.get("conf"), d.get("newLimit"), d.get("reviewLimit")) for d in col.decks.all()}
        tot = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
               len(decks), col.db.scalar("select scm from col"), col.db.scalar("select usn from col"))
        mods = col.db.all("select id, mtime_secs, usn from deck_config order by id")
        due = col.db.all("select id, due, ivl, queue from cards order by id")
        return confs, decks, tot, mods, due
    finally:
        col.close(downgrade=False)


def done_of(d):
    p = os.path.join(d, "fsrs_refit.done")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def add_answer_now(path):
    col = Collection(path)
    try:
        zero = [d.id for d in col.decks.all_names_and_ids() if d.name.split("::")[0].startswith("00 ")]
        q = ",".join(str(i) for i in zero) or "-1"
        cid = col.db.scalar(f"select id from cards where did not in ({q}) and odid = 0 limit 1")
        col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
                       "values (?, ?, -1, 3, 1, 0, 2500, 5000, 1)", int(time.time() * 1000) - 60000, cid)
    finally:
        col.close(downgrade=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=REAL)
    args = ap.parse_args()
    with open(TABLE, encoding="utf-8") as f:
        spec = json.load(f)["FSRS の求め直し"]

    # 1. 下見は何も書かない
    p = copy(args.src, "look")
    s0 = snap(p)
    d = data_dir("look")
    rc, out = run(p, "--data-dir", d, "--ignore-studied")
    print("   " + "\n   ".join(ln for ln in out.splitlines() if "FSRS の求め直し:" in ln))
    ok("1. 下見:終了コード 0・「下見だけ」", rc == 0 and "下見だけです" in out, out[-300:])
    ok("1. 下見:何も書かない(プリセット・デッキ・カード・数)", snap(p) == s0)
    ok("1. 下見:済みの印を置かない", done_of(d) is None)
    ok("1. 比べの数が記録に出る(残した日の log loss・期日)", "残した日の log loss 今" in out and "日先までの期日" in out)

    # 3. 表のとおり:入れない時も済みの印・2 回目は何もしない
    p = copy(args.src, "real_table")
    s0 = snap(p)
    d = data_dir("real_table")
    rc, out = run(p, "--apply", "--data-dir", d, "--ignore-studied")
    res = done_of(d)
    ok("3. 本物の表で --apply:終了コード 0・済みの印", rc == 0 and res is not None, out[-300:])
    by = {r["プリセット"]: r for r in (res or {}).get("結果", [])}
    for name in spec["プリセット"]:
        r = by.get(name, {})
        want = (r.get("良くなった幅", -1) >= spec["良くなる幅"] and abs(r.get("期日の比", 9) - 1) <= spec["期日の幅"])
        ok(f"3. {name}:判断が表のとおり(入れる = {want})", r.get("入れる") == want, r.get("状態", ""))
    voice = by.get("母艦 02 声", {})
    ok("3. 02 声は記録が足りないので入れない", not voice.get("入れる") and "足りない" in voice.get("状態", ""),
       voice.get("状態", ""))
    if not any(r.get("入れる") for r in by.values()):
        ok("3. 入れない時は何も書かない", snap(p) == s0)
    sh = by.get("母艦 02 習熟用", {})
    # 2. 比べ方の確かめ
    ok("2. 残した日の項目が SQL の数と合う", sh.get("残した日の項目") and abs(sh["残した日の項目"] - sh["残した日の項目_SQL"])
       <= spec["項目の数の食い違いの幅"] * sh["残した日の項目_SQL"], f"{sh.get('残した日の項目')} / {sh.get('残した日の項目_SQL')}")
    ok("2. 学ぶ用は直近を除く(学ぶ項目 < 全部の項目)", 0 < sh.get("学ぶ項目", 0) < sh.get("全部の項目", 0),
       f"{sh.get('学ぶ項目')} / {sh.get('全部の項目')}")
    mods = snap(p)[3]
    rc, out = run(p, "--apply", "--data-dir", d, "--ignore-studied")
    ok("3. 2 回目は「済み」で何もしない", rc == 0 and "済み" in out and snap(p)[3] == mods, out[-200:])

    # 4. 入れる時(期日の幅を広げた試しの表)
    t_wide = table_with("wide.json", **{"期日の幅": 1000})
    p = copy(args.src, "install")
    s0 = snap(p)
    d = data_dir("install")
    rc, out = run(p, "--apply", "--data-dir", d, "--ignore-studied", "--table", t_wide)
    res = done_of(d) or {}
    s1 = snap(p)
    put = [r for r in res.get("結果", []) if r.get("入れる")]
    ok("4. 幅を広げると習熟用を入れる(終了コード 0・入れた)", rc == 0 and res.get("入れた") is True
       and [r["プリセット"] for r in put] == ["母艦 02 習熟用"], out[-300:])
    if put:
        new = put[0]["新しい値"]
        got = s1[0]["母艦 02 習熟用"]["fsrsParams6"]
        ok("4. 習熟用の FSRS の値が新しい値", len(got) == len(new) and all(abs(a - b) < 1e-5 for a, b in zip(got, new)))
        a, b = dict(s0[0]["母艦 02 習熟用"]), dict(s1[0]["母艦 02 習熟用"])
        a.pop("fsrsParams6")
        b.pop("fsrsParams6")
        ok("4. 習熟用のほかの欄は同じ", a == b, str([k for k in a if a.get(k) != b.get(k)]))
    ok("4. ほかのプリセットは同じ", {n: c for n, c in s1[0].items() if n != "母艦 02 習熟用"}
       == {n: c for n, c in s0[0].items() if n != "母艦 02 習熟用"})
    ok("4. デッキのプリセットと上限は同じ", s1[1] == s0[1])
    ok("4. カード・ノート・記録・デッキの数・scm・col.usn は同じ", s1[2] == s0[2], f"{s0[2]} → {s1[2]}")
    ok("4. 期日は付け直さない(カードの due・間隔・queue が同じ)", s1[4] == s0[4])
    rc, out = run(p, "--apply", "--data-dir", d, "--ignore-studied", "--table", t_wide)
    ok("4. 2 回目は「済み」で何もしない", rc == 0 and "済み" in out and snap(p)[3] == s1[3], out[-200:])

    # 5. 良くなる幅を大きくすると入れない
    t_high = table_with("high.json", **{"期日の幅": 1000, "良くなる幅": 1000})
    p = copy(args.src, "high")
    s0 = snap(p)
    d = data_dir("high")
    rc, out = run(p, "--apply", "--data-dir", d, "--ignore-studied", "--table", t_high)
    ok("5. 良くなる幅が届かないと入れない・何も書かない", rc == 0 and (done_of(d) or {}).get("入れた") is False
       and snap(p) == s0, out[-200:])

    # 6. 学んだ後は書かない・済みの印も置かない
    p = copy(args.src, "studied")
    add_answer_now(p)
    s0 = snap(p)
    d = data_dir("studied")
    rc, out = run(p, "--apply", "--data-dir", d, "--table", t_wide)
    ok("6. 学んだ後:終了コード 0・「次の朝に」・何も書かない・印なし",
       rc == 0 and "次の朝に" in out and snap(p) == s0 and done_of(d) is None, out[-200:])

    shutil.rmtree(TMP, ignore_errors=True)
    print("NG", BAD, "件" if BAD else "件(全部 OK)")
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
