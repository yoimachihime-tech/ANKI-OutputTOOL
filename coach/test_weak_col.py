"""コレクションの写しで、03 の弱点の型を通しで確かめる(設計書「03 の作り直し」の完了の条件 7)。

1. 見本 6 ノート(weak_samples.json = 本物の AI で作った物。3 種類 × 2)を、取り込みと同じ組み立て(capture.build_apkg)
   → 取り込み(import_apkg)で写しに入れる。ノート +6・カード +6(面 1 だけ)・記録と全同期の印は同じ・全部 00。
   表に答えが見えない・表に音声が無い(K5)。音声の段は偽の TTS で回し、Say の欄だけに音声が付くことを数える。
2. 写しの上で答えた形を作り、weak_open.py --col --apply を本物の台本として回す:開けた数だけカードが増え、
   ノート・記録・全同期の印は同じ・2 回目の下見は 0 件。
3. --rebuild-config を渡した時だけ:weak_rebuild.py を写しに --apply で回す(本物の AI を候補の数 = 2 回ほど呼ぶ)。
   元のノートは保留+札・新しいノート +n・全同期の印は同じ。

本物のコレクション(%LOCALAPPDATA%\\AnkiCoach)は開かない。写しは呼ぶ側が %TEMP% の下へ写して渡す。
python coach/test_weak_col.py --col <写し.anki2> [--rebuild-config <config.json>]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
REAL_DATA = os.path.join(os.environ.get("LOCALAPPDATA") or "", "AnkiCoach")
TMP = tempfile.mkdtemp(prefix="test_weak_col_")
os.environ["LOCALAPPDATA"] = TMP  # 記録は一時のフォルダへ
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import capture  # noqa: E402
import import_apkg  # noqa: E402
import weak_gates as g  # noqa: E402
import weak_type as wt  # noqa: E402

BAD = 0


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  ({extra[:600]})" if extra and not cond else ""))


def snap(col):
    return {"cards": col.card_count(), "notes": col.note_count(), "revlog": col.db.scalar("select count() from revlog"),
            "scm": col.db.scalar("select scm from col"), "usn": col.db.scalar("select usn from col")}


def text_of(html_):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_))


def step1(col, samples, day):
    print("--- 1. 見本 6 ノートを取り込みの組み立てで入れる")
    entries = [(s["row"], s["made"]) for s in samples]
    raw = os.path.join(TMP, "raw.apkg")
    counts, _per = capture.build_apkg(entries, col, raw, day)
    ok("組み立て: 弱点 6", counts == {"弱点": 6}, str(counts))
    # 音声の段(偽の TTS:本物は呼ばない)。Say で終わる欄だけに付く
    import tts_core
    calls = []
    tts_core.call_google_tts = lambda text, *a, **k: (calls.append(text), b"ID3" + b"\0" * 64)[1]
    tts_core.call_google_tts_wav = tts_core.call_google_tts
    final = os.path.join(TMP, "final.apkg")
    fake_cfg = {"voice": "en-US-Chirp3-HD-Iapetus", "api_key": "dummy", "language_code": "en-US", "sentence_gap": 1.0,
                "per_sentence_tags": True, "exclude_japanese_sentences": True, "mp3_bitrate": 64}
    n = capture.add_audio(raw, final, fake_cfg)
    say_total = sum(1 for s in samples for it in s["made"]["weak"] for _f in it["faces"])
    ok(f"音声: Say の欄 {say_total} 欄(面の数)に付けた", n == say_total, f"{n}")
    before = snap(col)
    before_ids = set(col.db.list("select id from cards"))
    res = import_apkg.do_import(col, final)
    added = [c for c in col.db.list("select id from cards") if c not in before_ids]
    capture.place_new_cards(col, before_ids)
    probs = capture.verify(col, before, added, 6, f"あなたが追加::{day}")
    after = snap(col)
    ok("取り込みの確かめ(capture.verify)", probs == [], str(probs))
    ok("ノート +6・カード +6(面 1 だけ)", after["notes"] - before["notes"] == 6 and len(added) == 6)
    ok("学習の記録・全同期の印・col の usn は同じ", (after["revlog"], after["scm"], after["usn"]) ==
       (before["revlog"], before["scm"], before["usn"]) and not res["全同期の印が進んだ"])
    m = col.models.by_name(wt.MODEL_NAME)
    ok("型: 欄 22・面 4", m and len(m["flds"]) == 22 and len(m["tmpls"]) == 4)
    nids = col.db.list("select id from notes where mid = ?", m["id"])
    ords = col.db.list(f"select ord from cards where nid in ({','.join(map(str, nids))})")
    ok("印が空の面はカードが無い(面 1 だけ 6 枚)", sorted(ords) == [0] * 6)
    # 表と裏を描く
    first_face = {wt.note_fields(it)[0]: it["faces"][0] for s in samples for it in s["made"]["weak"]}  # Key → 面 1
    sound_front, sound_back, leaks, empty = 0, 0, [], 0
    other_sound = 0
    for nid in nids:
        note = col.get_note(nid)
        for k in note.keys():
            if "[sound:" in note[k] and not k.endswith("Say"):
                other_sound += 1
        card = col.get_card(col.db.scalar("select id from cards where nid = ? and ord = 0", nid))
        q, a = card.question(), card.answer()
        sound_front += len(card.question_av_tags())
        sound_back += len(card.answer_av_tags())
        empty += not text_of(q).strip()
        front = re.sub(r'<ul class="opts">.*?</ul>', " ", q, flags=re.S)  # 選択肢の中は答えがあってよい
        face = first_face[note["Key"]]
        if face["form"] in ("discriminate", "blank"):
            hit = g._leaks(face["answer"], text_of(front.split("<script>")[0]))
            if hit:
                leaks.append((note["Key"], hit))
    ok("表が空のカードは無い", empty == 0)
    ok("表に答えが見えない(選択肢の外)", not leaks, str(leaks))
    ok("表に音声が無い・裏に音声がある(K5)", sound_front == 0 and sound_back == 6, f"表 {sound_front} 裏 {sound_back}")
    ok("Say 以外の欄に音声が無い", other_sound == 0)
    return nids


def write_answers(col, nid, stab, eases):
    from anki.cards import FSRSMemoryState
    cid = col.db.scalar("select id from cards where nid = ? and ord = 0", nid)
    c = col.get_card(cid)
    c.type, c.queue, c.ivl, c.due = 2, 2, int(stab), col.sched.today + int(stab)
    c.memory_state = FSRSMemoryState(stability=float(stab), difficulty=5.0)
    col.update_card(c)
    for i, e in enumerate(eases):
        col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) values (?,?,?,?,?,?,?,?,?)",
                       1765000000000 + i * 1000 + cid % 997, cid, -1, e, int(stab), 1, 0, 5000, 1)


def run_script(name, *args):
    env = dict(os.environ, LOCALAPPDATA=TMP)
    env.pop("ELECTRON_RUN_AS_NODE", None)
    r = subprocess.run([sys.executable, os.path.join(HERE, name), *args], env=env, capture_output=True, text=True,
                       encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def step2(col_path, nids):
    print("--- 2. 写しの上で答えた形を作り、weak_open.py を本物の台本として回す")
    from anki.collection import Collection
    col = Collection(col_path)
    # 正解(手で付けた):0 = 開ける(安定度 10・良い)/ 1 = 開けない(安定度 3)/ 2 = 開けない(直近 難しい)/ 3 = 開ける(簡単)
    plan = [(10, [3]), (3, [3]), (10, [3, 2]), (8, [4])]
    want_open = {nids[0], nids[3]}
    for nid, (stab, eases) in zip(nids, plan):
        write_answers(col, nid, stab, eases)
    before = snap(col)
    col.close()
    code, out = run_script("weak_open.py", "--col", col_path)
    ok("下見: 開ける 2 面を出す・書かない", code == 0 and out.count("面を開ける:") == 2 and "下見だけ" in out, out[-300:])
    code, out = run_script("weak_open.py", "--col", col_path, "--apply")
    ok("--apply が通る", code == 0 and "面を開けました: 2 面" in out, out[-400:])
    col = Collection(col_path)
    after = snap(col)
    inq = ",".join(map(str, nids))
    opened = set(col.db.list(f"select nid from cards where ord = 1 and nid in ({inq})"))
    ok("開けた 2 ノートだけに面 2 のカード", opened == want_open, str(opened))
    ok("カード +2・ノート・記録・全同期の印・col の usn は同じ",
       (after["cards"] - before["cards"], after["notes"], after["revlog"], after["scm"], after["usn"]) ==
       (2, before["notes"], before["revlog"], before["scm"], before["usn"]), f"{before} → {after}")
    same_deck = col.db.scalar("select count() from cards a join cards b on a.nid = b.nid and a.ord = 0 and b.ord = 1 "
                              f"where a.did <> b.did and a.nid in ({inq})")
    ok("面 2 のカードは面 1 と同じデッキ", same_deck == 0)
    q = col.get_card(col.db.scalar(f"select id from cards where ord = 1 and nid in ({inq}) limit 1")).question()
    ok("開けた面の表に音声が無い", "[sound:" not in q and "<audio" not in q)
    col.close()
    code, out = run_script("weak_open.py", "--col", col_path)
    ok("2 回目の下見は 0 件", code == 0 and "変える物はありません" in out, out[-200:])


def step3(col_path, config_path):
    print("--- 3. 作り直し(本物の AI・写し)")
    from anki.collection import Collection
    col = Collection(col_path)
    before = snap(col)
    col.close()
    runner = ("import sys,runpy; sys.path.insert(0,%r); import tts_core; tts_core.CONFIG_PATH=%r; "
              "import urllib.request as u; o=u.urlopen; n=[0]\n"
              "def c(*a,**k):\n n[0]+=1; return o(*a,**k)\n"
              "u.urlopen=c\n"
              "sys.argv=['weak_rebuild.py','--col',%r,'--apply','--no-audio','--today','2026-12-08']\n"
              "try:\n runpy.run_path(%r, run_name='__main__')\n"
              "finally:\n print('AI_CALLS', n[0])") % (REPO, config_path, col_path, os.path.join(HERE, "weak_rebuild.py"))
    env = dict(os.environ, LOCALAPPDATA=TMP)
    r = subprocess.run([sys.executable, "-c", runner], env=env, capture_output=True, text=True, encoding="utf-8")
    out = r.stdout + r.stderr
    print("   " + "\n   ".join(line for line in out.splitlines() if "作り直し" in line or "AI_CALLS" in line or "候補" in line))
    calls = int(re.search(r"AI_CALLS (\d+)", out).group(1)) if "AI_CALLS" in out else -1
    made = int(re.search(r"03 の作り直し: (\d+) ノート", out).group(1)) if re.search(r"03 の作り直し: (\d+) ノート", out) else 0
    ok("作り直しの --apply が通る", r.returncode == 0 and made >= 1, out[-500:])
    col = Collection(col_path)
    after = snap(col)
    old = col.db.list("select id from notes where tags like '% 母艦::作り直し済み::2026-12-08 %'")
    susp_old = col.db.scalar(f"select count() from cards where nid in ({','.join(map(str, old)) or 0}) and queue <> -1")
    new = col.db.scalar("select count() from notes where tags like '% 母艦::作り直し %'")
    ok(f"元のノート {len(old)} は全カード保留+札・新しいノート {new}", len(old) == made and susp_old == 0 and new == made)
    ok("ノート +n・記録・全同期の印・col の usn は同じ",
       (after["notes"] - before["notes"], after["revlog"], after["scm"], after["usn"]) ==
       (made, before["revlog"], before["scm"], before["usn"]), f"{before} → {after}")
    col.close()
    return calls


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--col", required=True)
    ap.add_argument("--samples", default=os.path.join(HERE, "weak_samples.json"))
    ap.add_argument("--rebuild-config")
    args = ap.parse_args()
    col_path = os.path.abspath(args.col)
    if REAL_DATA and os.path.abspath(col_path).lower().startswith(os.path.abspath(REAL_DATA).lower()):
        print("本物のコレクションの場所では回しません")
        return 2
    with open(args.samples, encoding="utf-8") as f:
        samples = json.load(f)
    from anki.collection import Collection
    col = Collection(col_path)
    try:
        nids = step1(col, samples, "2026-12-08")
    finally:
        col.close()
    step2(col_path, nids)
    if args.rebuild_config:
        calls = step3(col_path, args.rebuild_config)
        print(f"作り直しで AI を呼んだ回数: {calls}")
    print("全部 OK" if not BAD else f"NG {BAD}")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
