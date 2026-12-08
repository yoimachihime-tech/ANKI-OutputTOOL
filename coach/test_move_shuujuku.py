"""move_shuujuku.py の試験(本物のコレクションの写しで。本物は開かない)。

python coach/test_move_shuujuku.py [--src <collection.anki2>]
既定の --src は %LOCALAPPDATA%\\AnkiCoach\\collection.anki2(ファイルを %TEMP% へ写して使うだけ)。
台本は本物の形(subprocess・--col)で回し、終了コードを見る。記録は一時のフォルダへ。
完了の条件(作る前に決めた):
1. 名前替え:デッキの id はそのまま・行き先にカードが全部・ノート/記録/カード/デッキの数・scm・col.usn は同じ・2 回目は移す物なし
2. フィルターデッキに入っているカードは、家(odid)ごと移り、フィルターデッキからは出ない
3. 行き先がもうある:カードを移して元を消す・フィルターのカードの家も行き先に・scm と col.usn は同じ・デッキは 1 つ減る
4. 済みの印があれば、コレクションも同期キーも見ずに終わる(終了コード 0)
5. 元が 2 つあれば止まる(終了コード 2・何も書かない)
6. 今日もう学んでいたら(00 の外の答え)、--apply でも動かさない(終了コード 0・何も書かない・次の朝へ)
1〜5 は写しの今日の答えに左右されないよう --ignore-studied で回す。
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8")
REAL = os.path.join(os.environ.get("LOCALAPPDATA") or "", "AnkiCoach", "collection.anki2")
TMP = tempfile.mkdtemp(prefix="test_move_shuujuku_")
os.environ["LOCALAPPDATA"] = TMP  # 記録・済みの印は一時のフォルダへ
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "move_shuujuku.py")
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from anki.collection import Collection  # noqa: E402

BAD = 0
TARGET = "02 昼・声に出す::習熟用"


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  {extra}" if extra else ""))


def run(path, *args):
    env = dict(os.environ, LOCALAPPDATA=TMP, PYTHONUTF8="1")
    r = subprocess.run([sys.executable, SCRIPT, *args] + (["--col", path] if path else []),
                       capture_output=True, text=True, encoding="utf-8", env=env)
    return r.returncode, r.stdout + r.stderr


def copy(src, name):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    dst = os.path.join(d, "collection.anki2")
    shutil.copy2(src, dst)
    if os.path.exists(src + "-wal"):
        shutil.copy2(src + "-wal", dst + "-wal")
    # 本物は 12/9 4:30 に移し終えた = 写しの中だけで移す前の名前へ戻してから試す(本物は触らない。2026-12-09 の総点検)
    col = Collection(dst)
    if not [d for d in col.decks.all_names_and_ids() if d.name.endswith("::習熟用") and d.name != TARGET]:
        did = col.decks.id_for_name(TARGET)
        if did:
            deck = col.decks.get(did)
            deck["name"] = "03 すきま・自分の弱点::習熟用"
            col.decks.save(deck)
    col.close(downgrade=False)
    return dst


def src_deck(col):
    hits = [d for d in col.decks.all_names_and_ids() if d.name.endswith("::習熟用") and d.name != TARGET]
    assert len(hits) == 1, hits
    return hits[0]


def stats(path):
    col = Collection(path)
    try:
        return {
            "cards": col.card_count(), "notes": col.note_count(),
            "revlog": col.db.scalar("select count() from revlog"),
            "decks": len(col.decks.all_names_and_ids()),
            "scm": col.db.scalar("select scm from col"), "usn": col.db.scalar("select usn from col"),
        }
    finally:
        col.close(downgrade=False)


def add_answer_now(col, did):
    """写しに「いま答えた」記録を 1 件足す(00 の外のデッキのカード)= 今日もう学んだ形"""
    cid = col.db.scalar("select id from cards where did = ? limit 1", did)
    col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
                   "values (?, ?, -1, 3, 1, 0, 2500, 5000, 1)", int(time.time() * 1000) - 60000, cid)


def check_own_preset(col, did, src_conf, tag):
    """移した後は専用のプリセット(元の値の写し)で、S7 の「03 の新規」のつまみが分け合いで止まらない(止める物 B)"""
    import deck_knobs
    conf = col.decks.get_config(col.decks.get(did)["conf"])
    ok(f"{tag} 行き先は専用のプリセット 母艦 02 習熟用", conf["name"] == "母艦 02 習熟用", conf["name"])
    same = (conf["new"]["perDay"], conf["rev"]["perDay"], conf.get("desiredRetention")) == \
           (src_conf["new"]["perDay"], src_conf["rev"]["perDay"], src_conf.get("desiredRetention"))
    ok(f"{tag} 専用のプリセットは元の値(新規・復習の上限・望む正答率)のまま", same)
    spec = deck_knobs.load_spec(os.path.join(HERE, "deck_limits.json"))
    for knob in spec.get("つまみ") or []:
        shared = deck_knobs.shared_decks(col, knob)
        ok(f"{tag} つまみ {knob['名前']} は習熟用と分け合わない", not any("習熟用" in n for n in shared), str(shared[:3]))


def pythonw_check():
    """stdout が無い(pythonw の朝のタスク)形でも落ちない(止める物 A)。済みの印のある近道で回す"""
    code = ("import sys, runpy; sys.stdout = None; sys.stderr = None; sys.argv = ['move_shuujuku.py', '--apply']\n"
            "runpy.run_path(r'" + SCRIPT + "', run_name='__main__')")
    env = dict(os.environ, LOCALAPPDATA=TMP, PYTHONUTF8="1")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=env)
    ok("7 stdout が無くても(pythonw)終了コード 0", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def make_filtered(col, did, n=3):
    """元のデッキのカードを n 枚、フィルターデッキへ入れる。入れたカードの id を返す。"""
    cids = col.db.list("select id from cards where did = ? and queue >= 0 limit ?", did, n)
    fid = col.decks.new_filtered("試しのフィルター")
    deck = col.decks.get(fid)
    deck["terms"] = [["cid:" + ",".join(str(c) for c in cids), 100, 0]]
    col.decks.save(deck)
    col.sched.rebuild_filtered_deck(fid)
    got = col.db.list("select id from cards where did = ? and odid = ?", fid, did)
    return fid, sorted(got)


def main():
    global BAD
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=REAL)
    args = ap.parse_args()

    # --- 1・2 名前替え(フィルターデッキ入りのカードを含む) ---
    p1 = copy(args.src, "rename")
    col = Collection(p1)
    s = src_deck(col)
    n_src = col.db.scalar("select count() from cards where did = ? or odid = ?", s.id, s.id)
    fid, fcids = make_filtered(col, s.id)
    src_conf_rename = col.decks.get_config(col.decks.get(s.id)["conf"])
    col.close(downgrade=False)
    before = stats(p1)
    code, out = run(p1)
    ok("1 下見は終了コード 0", code == 0, out.strip().splitlines()[-1] if out.strip() else "")
    ok("1 下見は何も変えない", stats(p1) == before)
    print(out.strip())
    code, out = run(p1, "--apply", "--ignore-studied")
    ok("1 --apply は終了コード 0", code == 0, out.strip())
    after = stats(p1)
    ok("1 数・scm・col.usn は同じ", after == before, f"{before} → {after}")
    col = Collection(p1)
    ok("1 デッキの id はそのまま・名前は行き先", col.decks.name(s.id) == TARGET, col.decks.name(s.id))
    n_t = col.db.scalar("select count() from cards where did = ? or odid = ?", s.id, s.id)
    ok(f"1 行き先にカード {n_src} 枚", n_t == n_src, str(n_t))
    still = sorted(col.db.list("select id from cards where did = ? and odid = ?", fid, s.id))
    ok(f"2 フィルターのカード {len(fcids)} 枚はフィルターに入ったまま・家は行き先", still == fcids and len(fcids) > 0)
    check_own_preset(col, s.id, src_conf_rename, "1")
    col.close(downgrade=False)
    code, out = run(p1)
    ok("1 2 回目の下見は移す物なし", code == 0 and "移す物はありません" in out, out.strip())
    print(f"   前後: {before} → {after}")

    # --- 3 行き先がもうある(Web から新しい名前で取り込まれた形) ---
    p3 = copy(args.src, "merge")
    col = Collection(p3)
    s = src_deck(col)
    src_conf = col.decks.get_config(col.decks.get(s.id)["conf"])
    tid = col.decks.id(TARGET, create=True)  # 取り込みでできた形 = 既定のプリセット
    pre = col.db.list("select id from cards where did = ? limit 2", s.id)
    col.set_deck(pre, tid)  # 行き先に先に 2 枚
    n_all = col.db.scalar("select count() from cards where did in (?, ?) or odid in (?, ?)", s.id, tid, s.id, tid)
    fid, fcids = make_filtered(col, s.id)
    col.close(downgrade=False)
    before = stats(p3)
    code, out = run(p3, "--apply", "--ignore-studied")
    ok("3 --apply は終了コード 0", code == 0, out.strip())
    after = stats(p3)
    ok("3 カード・ノート・記録・scm・col.usn は同じ・デッキは 1 減る",
       after == dict(before, decks=before["decks"] - 1), f"{before} → {after}")
    col = Collection(p3)
    ok("3 元のデッキは消えた", col.decks.get(s.id, default=False) is None)
    n_t = col.db.scalar("select count() from cards where did = ? or odid = ?", tid, tid)
    ok(f"3 行き先にカード {n_all} 枚", n_t == n_all, str(n_t))
    still = sorted(col.db.list("select id from cards where did = ? and odid = ?", fid, tid))
    ok(f"3 フィルターのカード {len(fcids)} 枚の家は行き先・フィルターに入ったまま", still == fcids and len(fcids) > 0)
    check_own_preset(col, tid, src_conf, "3")
    col.close(downgrade=False)
    code, out = run(p3)
    ok("3 2 回目の下見は移す物なし", code == 0 and "移す物はありません" in out, out.strip())

    # --- 5 元が 2 つ → 止まる ---
    p5 = copy(args.src, "two")
    col = Collection(p5)
    col.decks.id("A.旧デッキ::02.単語・MindTips::習熟用", create=True)
    col.close(downgrade=False)
    before = stats(p5)
    code, out = run(p5, "--apply", "--ignore-studied")
    ok("5 元が 2 つなら終了コード 2", code == 2, out.strip())
    ok("5 何も書かない", stats(p5) == before)

    # --- 6 学んだ後は動かさない ---
    p6 = copy(args.src, "studied")
    col = Collection(p6)
    s6 = src_deck(col)
    add_answer_now(col, s6.id)
    col.close(downgrade=False)
    before = stats(p6)
    code, out = run(p6, "--apply")
    ok("6 学んだ後の --apply は終了コード 0・次の朝へ", code == 0 and "次の朝" in out, out.strip()[-200:])
    col = Collection(p6)
    ok("6 デッキは動かない(元の名前のまま)", col.decks.name(s6.id) == s6.name, col.decks.name(s6.id))
    col.close(downgrade=False)
    ok("6 数・scm・col.usn は同じ", stats(p6) == before)
    ok("6 --ignore-studied は --col の時だけ", run(None, "--ignore-studied")[0] == 2)

    # --- 4 済みの印 ---
    os.makedirs(os.path.join(TMP, "AnkiCoach"), exist_ok=True)
    flag = os.path.join(TMP, "AnkiCoach", "move_shuujuku.done")
    code, out = run(None, "--apply")
    ok("4 印が無く同期キーも無ければ止まる(終了コード 2)", code == 2, out.strip())
    with open(flag, "w", encoding="utf-8") as f:
        f.write("done\n")
    code, out = run(None, "--apply")
    ok("4 済みの印があれば何もせず終了コード 0", code == 0 and "済み" in out, out.strip())
    pythonw_check()

    shutil.rmtree(TMP, ignore_errors=True)
    print("全部 OK" if BAD == 0 else f"NG {BAD} 件")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
