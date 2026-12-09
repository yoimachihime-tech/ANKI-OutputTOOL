"""weak_say_fix.py(前の形の「場面で言う」を決まった 1 文に書き直す・2026-12-09)の試験。
本物の AI・TTS・本物のコレクションには触らない(一時のフォルダに作る小さなコレクション・偽の AI・偽の TTS)。
正解は作る前に手で付けた(設計書「03 弱点の面「場面で言う」を決まった 1 文に」の完了の条件 3)。

python coach/test_weak_say_fix.py
"""
import html
import json
import os
import re
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
TMP = tempfile.mkdtemp(prefix="test_weak_say_fix_")
os.environ["LOCALAPPDATA"] = TMP  # 記録は一時のフォルダへ(本物の AnkiCoach に書かない)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import tts_core  # noqa: E402
import weak_make as wm  # noqa: E402
import weak_say_fix as wsf  # noqa: E402
import weak_type as wt  # noqa: E402

assert common.DATA_DIR.startswith(TMP)
BAD = 0


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  ({str(extra)[:500]})" if extra and not cond else ""))


def old_say(pattern, topics, samples, checks):
    """前の形の場面で言う(2026-12-08 の weak_type._say が描いた形そのまま)。"""
    e = html.escape
    t = "".join(f"<li>{e(x)}</li>" for x in topics)
    front = (f'<span class="tag">場面で言う</span><div class="en">型:{e(pattern)}</div>'
             f'<div class="ja">お題(日替わり):</div><ul class="topics">{t}</ul>'
             '<div class="hint">自分の 1 文を声に出す</div>')
    s = "".join(f'<div class="en">{e(x)}</div>' for x in samples[1:])
    c = "".join(f"<li>{e(x)}</li>" for x in checks)
    back = f'<div class="ja">見本</div><div class="more">{s}<ul class="check">{c}</ul></div>'
    return front, back, e(samples[0])


BLANK = {"form": "blank", "ja": "会場が満員だったので何百人も断られた。", "sentence": "Hundreds of people were ___ because the hall was full.",
         "answer": "turned away"}
NEW_SAY = {"form": "say", "pattern": "be used to + -ing", "ja": "私は早起きに慣れている。", "answer": "I am used to getting up early.",
           "checks": ["c"]}
# Key → (面の並び, 前の形の場面で言う(型・お題・見本・チェック)の位置)
OLD = {
    "get back to": ("get back to + 人", ["上司に返事を待ってもらう", "友だちの誘いに後で答える"],
                    ["I'll get back to you tomorrow.", "Can I get back to you on that?"], ["人を入れた"]),
    "may as well": ("may as well + 動詞の原形", ["電車が遅れている時"], ["The train is late, so we may as well walk.", "x"], ["原形"]),
    "object to": ("object to + -ing", ["残業に反対する時"], ["I object to working late.", "They object to it."], ["-ing"]),
}
# 偽の AI の答え(Key → 1 回目の面)。get back to は今の音声の文のまま・may as well は新しい文・object to は K3 で落ち続ける
AI_FACE = {
    "get back to": {"pattern": "get back to + 人", "ja": "明日あなたに折り返し連絡します。", "answer": "I'll get back to you tomorrow.",
                    "checks": ["人を入れた"]},
    "may as well": {"pattern": "may as well + 動詞の原形", "ja": "電車が遅れているので、私たちは歩いて帰ったほうがいい。",
                    "answer": "The train is late, so we may as well walk home.", "checks": ["原形を続けた"]},
    "object to": {"pattern": "object to + -ing", "ja": "私は遅くまで働くことに反対だ。", "answer": "I object to working late.",
                  "checks": ["-ing にした"]},
}
K3_WRONG = {"私は遅くまで働くことに反対だ。": "I'm against working late."}  # 日本語 → 偽の K3 の答え(無ければ正解どおり)


class FakeAI:
    def __init__(self, k3_wrong=None, k3_skip=()):
        self.make_prompts, self.k3_prompts = [], []
        self.k3_wrong = dict(K3_WRONG if k3_wrong is None else k3_wrong)
        self.k3_skip = set(k3_skip)  # この日本語の面は K3 の答えを返さない(判定なし)
        self.answers = {}  # 日本語 → 答え(作った面の正解)

    def __call__(self, prompt, api_key, model, response_schema=None):
        props = response_schema["properties"]["faces"]["items"]["properties"]
        secs = re.findall(r"## 番号 (\d+)\n(.*?)(?=\n## 番号 |\Z)", prompt, re.S)
        out = []
        if "answer_text" in props:
            self.k3_prompts.append(prompt)
            for i, body in secs:
                ja = re.search(r"日本語: (.*)", body).group(1).strip()
                if ja in self.k3_skip:
                    continue
                a = self.k3_wrong.get(ja, self.answers.get(ja, ""))
                out.append({"index": int(i), "answer": a, "answer_text": a, "two_correct": False, "two_correct_reason": "",
                            "mismatch": False, "mismatch_reason": ""})
        else:
            self.make_prompts.append(prompt)
            for i, body in secs:
                key = re.search(r"Key: (.*)", body).group(1).strip()
                f = dict(AI_FACE[key])
                self.answers[f["ja"]] = f["answer"]
                out.append(dict(f, index=int(i)))
        return json.dumps({"faces": out}, ensure_ascii=False)


def build_col(name):
    """弱点の型のノート 4(前の形の場面で言う 3・新しい形 1)と、学んだカード・記録。"""
    import genanki
    import import_apkg
    from anki.collection import Collection
    col = Collection(os.path.join(TMP, name))
    deck = "03 すきま・自分の弱点::00 あなたが追加"
    d = genanki.Deck(col.decks.id(deck), deck)
    model = wt.genanki_model()
    specs = [("get back to", "表現", [BLANK, NEW_SAY], 2), ("may as well", "文法の取り違え", [NEW_SAY], 1),
             ("object to", "文法の取り違え", [BLANK, NEW_SAY], 2), ("new form", "表現", [NEW_SAY], 0)]
    for key, kind, faces, old_at in specs:
        item = {"key": key, "kind": kind, "why": "w", "detail": "d", "source": "s", "faces": faces}
        v = dict(zip(wt.FIELDS, wt.note_fields(item)))
        if old_at:
            fr, bk, sy = old_say(*OLD[key])
            v[f"F{old_at}Front"], v[f"F{old_at}Back"] = fr, bk
            v[f"F{old_at}Say"] = sy + "<br>[sound:tts_old_%s.mp3]" % old_at
        if key == "object to":
            v["F1Say"] = "Many fans were turned away at the gate."
        d.add_note(genanki.Note(model=model, fields=[v[f] for f in wt.FIELDS], guid=f"g-{key}"))
    p = os.path.join(TMP, name + ".apkg")
    genanki.Package([d]).write_to_file(p)
    import_apkg.do_import(col, p)
    # may as well の面 1 = 学んだカード(場面で言うが面 1)
    nid = col.db.scalar("select id from notes where guid = 'g-may as well'")
    cid = col.db.scalar("select id from cards where nid = ? and ord = 0", nid)
    c = col.get_card(cid)
    c.type, c.queue, c.ivl, c.due, c.reps = 2, 2, 5, 100, 3
    col.update_card(c)
    col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) values (?,?,?,?,?,?,?,?,?)",
                   1710000000000, cid, -1, 3, 5, 1, 2500, 1000, 1)
    return col


def fake_tts():
    calls = []

    def per(text, voice, lang, api_key, gain=0.0):
        calls.append(text)
        return [b"ID3 fake " + text.encode()]

    def gaps(text, voice, lang, api_key, gap, bitrate, gain=0.0):
        calls.append(text)
        return b"ID3 fake " + text.encode(), "mp3"
    tts_core.synthesize_per_sentence, tts_core.synthesize_with_gaps = per, gaps
    return calls


CFG = {"voice": "en-US-Chirp3-HD-Iapetus", "api_key": "k", "per_sentence_tags": True, "language_code": "en-US"}


def t_parts():
    print("--- 読み方・決まり")
    fr, bk, sy = old_say(*OLD["get back to"])
    o = wsf.parse_old(fr, bk, sy + "<br>[sound:x.mp3]")
    ok("前の形の面を読む(型・お題・見本の 1 つ目は音声の文・チェック)",
       o == {"pattern": "get back to + 人", "topics": ["上司に返事を待ってもらう", "友だちの誘いに後で答える"],
             "samples": ["I'll get back to you tomorrow.", "Can I get back to you on that?"], "checks": ["人を入れた"]}, o)
    ok("台本の場面で言うは K3 にかけるのが決まり(表 solve.forms)", "say" in wm.load_table()["solve"]["forms"])


def t_flow():
    print("--- 下見・作る・書く・確かめ(小さなコレクション・偽の AI・偽の TTS)")
    col = build_col("flow.anki2")
    try:
        ts = wsf.targets(col)
        keys = [t["key"] for t in ts]
        ok("直す面は前の形の場面で言う 3 つだけ(新しい形は触らない)", keys == ["get back to", "may as well", "object to"], keys)
        ok("面の番号", [t["n"] for t in ts] == [2, 1, 2], [t["n"] for t in ts])
        ok("ほかの面の文(K4 用)を読む", ts[2]["others"] == ["Many fans were turned away at the gate."], ts[2]["others"])
        ai = FakeAI()
        faces, info = wsf.fix_faces(ts, ai, "k", "m", wm.load_table())
        ok("呼び出しは最大 4 回(作る・K3・作り直し・K3)", info["calls"] == 4 and len(ai.make_prompts) == 2
           and len(ai.k3_prompts) == 2, info)
        ok("K3 で答えが違い続けた面は書かない(object to)", sorted(faces) == [1, 2] and list(info["dropped"]) == [3]
           and "K3 AI の答え" in info["dropped"][3][0], info)
        ok("作り直しは落ちた面だけ・理由に K3 の答え", "## 番号 3" in ai.make_prompts[1] and "## 番号 1" not in ai.make_prompts[1]
           and "I'm against working late." in ai.make_prompts[1], ai.make_prompts[1][-400:])
        ok("K3 の頼みに答え・チェック・お題を見せない", all("I'll get back to you tomorrow." not in p and "人を入れた" not in p
                                                    and "上司に返事を待ってもらう" not in p for p in ai.k3_prompts), ai.k3_prompts[0])
        ok("作る頼みに今の見本・お題・ほかの面の文", "Can I get back to you on that?" in ai.make_prompts[0]
           and "上司に返事を待ってもらう" in ai.make_prompts[0] and "Many fans were turned away" in ai.make_prompts[0]
           and "{{" not in ai.make_prompts[0])
        before = wsf.snapshot(col)
        say_a_before = col.get_note(ts[0]["nid"])["F2Say"]
        tts_calls = fake_tts()
        written, audio = wsf.write(col, ts, faces)
        n = wsf.add_audio(col, audio, CFG)
        probs = wsf.check(col, before, ts, faces, written, audio, with_audio=True)
        ok("確かめが通る(数・scm・col の usn・カード・書いた欄だけ・新しい形・音声・2 回目の下見)", probs == [], probs)
        ok("答えが今の音声の文と同じなら FnSay は触らない(get back to)",
           col.get_note(ts[0]["nid"])["F2Say"] == say_a_before and ts[0]["nid"] not in [a[0] for a in audio])
        nb = col.get_note(ts[1]["nid"])
        ok("答えが違えば FnSay は新しい英文と音声(may as well)", n == 1 and tts_calls == ["The train is late, so we may as well walk home."]
           and nb["F1Say"].startswith("The train is late, so we may as well walk home.") and "[sound:" in nb["F1Say"], nb["F1Say"])
        ok("書いた欄は面の Front・Back・Say だけ", all(
            {wt.FIELDS[k] for k in ks} <= {f"F{t['n']}{x}" for t in ts if t["nid"] == nid for x in ("Front", "Back", "Say")}
            for nid, ks in written.items()), written)
        ok("新しい表は型・日本語・語の数(お題は無い)", "明日あなたに折り返し連絡します。" in col.get_note(ts[0]["nid"])["F2Front"]
           and "topics" not in col.get_note(ts[0]["nid"])["F2Front"] and "(6 語)" in col.get_note(ts[0]["nid"])["F2Front"])
        left = [t["key"] for t in wsf.targets(col)]
        ok("2 回目の下見は書かなかった面だけ", left == ["object to"], left)
        ok("学んだカードの学習の欄は同じ", col.db.first("select type, queue, ivl, due, reps from cards where nid = ? and ord = 0",
                                                ts[1]["nid"]) == [2, 2, 5, 100, 3])
        # 確かめが食い違いを拾う(当たり)
        nd = col.get_note(ts[0]["nid"])
        nd["Why"] = "書き換えた"
        col.update_note(nd)
        p2 = wsf.check(col, before, ts, faces, written, audio, with_audio=True)
        ok("確かめ: 書いてはいけない欄の変化を拾う", any("書いてはいけない欄" in x for x in p2), p2)
        c = col.get_card(col.db.scalar("select id from cards where nid = ?", ts[0]["nid"]))
        c.due += 1
        col.update_card(c)
        p3 = wsf.check(col, before, ts, faces, written, audio, with_audio=True)
        ok("確かめ: カードの学習の欄の変化を拾う", any("カードの id・学習の欄" in x for x in p3), p3)
    finally:
        col.close()


FIXED_OBJ = {"pattern": "object to + -ing", "ja": "私は毎晩遅くまで残業させられることに反対している。",
             "answer": "I object to working late every night.", "checks": ["-ing にした"]}


def t_fixed():
    print("--- 手で決めた面(--fixed)と、K3 の判定なしは書かない")
    col = build_col("fixed.anki2")
    try:
        ts = wsf.targets(col)
        ai = FakeAI()
        ai.answers[FIXED_OBJ["ja"]] = FIXED_OBJ["answer"]  # K3 は正解どおり答える
        faces, info = wsf.fix_faces(ts, ai, "k", "m", wm.load_table(), {3: dict(FIXED_OBJ)})
        ok("手で決めた面は AI に作らせない(作る頼みに番号 3 が無い)",
           len(ai.make_prompts) == 1 and "## 番号 3" not in ai.make_prompts[0], ai.make_prompts)
        ok("手で決めた面も K3 にかける", any(FIXED_OBJ["ja"] in p for p in ai.k3_prompts), ai.k3_prompts)
        ok("手で決めた面が K3 を通れば書く(答えは手で決めた文)",
           sorted(faces) == [1, 2, 3] and faces[3]["answer"] == FIXED_OBJ["answer"], (sorted(faces), info))
        # 手で決めた面が K3 で落ちたら、作り直さずに落とす
        ai2 = FakeAI(k3_wrong={FIXED_OBJ["ja"]: "I'm against overtime."})
        faces2, info2 = wsf.fix_faces(ts, ai2, "k", "m", wm.load_table(), {3: dict(FIXED_OBJ)})
        ok("手で決めた面が K3 で落ちたら作り直さず書かない",
           3 not in faces2 and 3 in info2["dropped"] and len(ai2.make_prompts) == 1, info2)
        # K3 の答えが返らない面(判定なし)は書かない
        ai3 = FakeAI(k3_wrong={}, k3_skip={AI_FACE["get back to"]["ja"]})
        faces3, info3 = wsf.fix_faces(ts, ai3, "k", "m", wm.load_table())
        ok("K3 の判定なしの面は書かない", 1 not in faces3 and 1 in info3["unjudged"]
           and wsf.UNJUDGED in info3["dropped"].get(1, []), info3)
        ok("判定なし以外の面は書く", 2 in faces3 and 3 in faces3, sorted(faces3))
    finally:
        col.close()


def t_main():
    print("--- 台本(--col の試し・偽の AI・偽の TTS)")
    path = os.path.join(TMP, "main", "c.anki2")
    os.makedirs(os.path.dirname(path))
    col = build_col("main_src.anki2")
    col.close()
    shutil.copy2(os.path.join(TMP, "main_src.anki2"), path)
    cfg_path = os.path.join(TMP, "config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(dict(CFG, gemini_api_key="k", gemini_model="m"), f)
    ai = FakeAI(k3_wrong={})
    wm._default_call = ai
    fake_tts()
    real_log = common.LOG_PATH

    def run(*args):
        argv = sys.argv
        sys.argv = ["weak_say_fix.py", "--col", path, "--config", cfg_path] + list(args)
        code = 0
        try:
            wsf.main()
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = argv
        return code
    code = run()
    ok("下見は AI を呼ばず何も書かない", code in (0, None) and not ai.make_prompts and not ai.k3_prompts)
    ok("--col の記録は写しのフォルダの coach.log(本物の記録に書かない)",
       common.LOG_PATH == os.path.join(os.path.dirname(path), "coach.log") and os.path.exists(common.LOG_PATH)
       and not os.path.exists(real_log), common.LOG_PATH)
    code = run("--apply")
    from anki.collection import Collection
    col = Collection(path)
    try:
        ok("--apply で 3 面を書く(K3 が合う偽の AI)", code in (0, None) and wsf.targets(col) == [], code)
        log = open(common.LOG_PATH, encoding="utf-8").read()
        ok("記録に前と後・呼び出しの回数", "後: 型" in log and "AI の呼び出し 2 回" in log and "決まった 1 文にしました: 3 面" in log, log[-600:])
    finally:
        col.close()
    code = run("--apply")
    ok("2 回目は直す面 0 で何もしない", code in (0, None) and "直す面 0" in open(common.LOG_PATH, encoding="utf-8").read())


def main():
    for t in (t_parts, t_flow, t_fixed, t_main):
        try:
            t()
        except Exception as e:  # noqa: BLE001 — 例外は NG として数える
            import traceback
            traceback.print_exc()
            ok(f"{t.__name__} が例外で止まらない", False, f"{type(e).__name__}: {e}")
    print("全部 OK" if not BAD else f"NG {BAD}")
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
