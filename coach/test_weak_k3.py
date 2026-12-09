"""関所 K3(AI に表だけ解かせる)の正解の組(設計書「03 弱点」の残りの直し・完了の条件 12)。

正解は AI に聞く前に目で付けた(当たり = 落ちるべき面・当たりでない = 通るべき面)。ノートごとに 1 回の呼び出し。
- 既定: 前に本物の AI が返した答え(weak_k3_answers.json)を判定の部品(weak_make.judge_solved)に通す(AI は呼ばない)。
- --real: 本物の AI(config.json の gemini のキーを読むだけ)に解かせ、答えを weak_k3_answers.json に残す。呼ぶ回数を数える。

python coach/test_weak_k3.py [--real [--only 名前の一部,...] [--limit N]]
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import weak_make as wm  # noqa: E402

ANSWERS = os.path.join(HERE, "weak_k3_answers.json")
D = lambda ja, s, ch, a: {"form": "discriminate", "ja": ja, "sentence": s, "choices": ch, "answer": a}  # noqa: E731
B = lambda ja, s, a: {"form": "blank", "ja": ja, "sentence": s, "answer": a}  # noqa: E731
S = lambda pattern, ja, a, **kw: dict({"form": "say", "pattern": pattern, "ja": ja, "answer": a, "checks": ["c"]}, **kw)  # noqa: E731
# (名前, [(面, 落ちるべき理由の種類 or None)])。理由の種類: "訳" = 日本語訳と英文の食い違い / "2つ" = 正解が 2 つ以上
CASES = [
    ("本物の見本 suggest(主語の食い違い)", [
        (D("彼女は私に明日の会議を欠席するように提案した。", "He suggested ___ I miss the meeting tomorrow.",
           ["that", "me to miss", "for me missing"], "that"), "訳"),
        (B("彼は私にそこでタクシーに乗るように提案した。", "She suggested ___ take a taxi there.", "that I"), "訳"),
    ]),
    ("本物の見本 since・for(当たりでない)", [
        (D("私はこの町に5年間住んでいます。", "I have lived in this town ___ five years.",
           ["from", "since", "for", "during"], "for"), None),
        (B("彼女は先週からずっと忙しい。", "She has been busy ___ last week.", "since"), None),
        # 場面で言う(2026-12-09 夕方に足した):日本語から 1 通りに決まる面は通る
        (S("look forward to + -ing", "私はあなたに会うのを楽しみにしています(進行形で)。", "I am looking forward to seeing you."), None),
    ]),
    ("本物の見本 look forward to(当たりでない)", [
        (D("あなたの返事を聞くのを楽しみにしています。", "I am looking forward to ___ from you soon.",
           ["hear", "to hear", "hearing"], "hearing"), None),
        (B("私たちは週末に旅行に行くのをとても楽しみにしています。", "We are looking forward ___ on a trip this weekend.",
           "to going"), None),
        # 頭文字の骨組みつき(K3 で割れた面に足す形。割れた語だけ頭文字):骨組みに合わせれば 1 通りに決まる = 通る
        # (cues [6, 8] = 骨組みの無い表で本物の AI が答えた I used to have a pet dog as a child. と違った when・was。
        # 2026-12-09 夕方の --real の答え。1 文字の語 I は頭文字を出せないので入らない)
        (S("used to + 動詞の原形", "子どもの頃、私は犬を 1 匹飼っていた。", "I used to have a dog when I was a child.",
           skeleton_cues=[6, 8]), None),
    ]),
    ("may・might(正解 2 つ)と時の食い違い", [
        (D("彼はもう出発したかもしれない。", "He ___ have left already.", ["may", "might", "must"], "may"), "2つ"),
        (B("私は昨日その本を読み終えた。", "I will ___ the book tomorrow.", "finish"), "訳"),
        # 骨組みつき(2026-12-09 夕方の決めの例):割れた語 The・train・is・may だけ頭文字(Trains are ... might と割れた)
        (S("may as well + 動詞の原形", "その電車は遅れているので、私たちは歩いて家に帰ったほうがいい。",
           "The train is delayed, so we may as well walk home.", skeleton_cues=[0, 1, 2, 6]), None),
    ]),
    ("Despite・In spite of(正解 2 つ)", [
        (D("天気が悪かったにもかかわらず、私たちは出かけた。", "___ the bad weather, we went out.",
           ["Despite", "In spite of", "Although"], "Despite"), "2つ"),
        (B("来週あなたに会えるのを楽しみにしています。", "I'm looking forward to ___ you next week.", "seeing"), None),
        # 場面で言う:型の語を時制・人称で変える(lend → lent)のはよい = 通る(見直しの指摘 3)
        (S("lend + 人 + 物", "彼女は昨日私に傘を 1 本貸してくれた。", "She lent me an umbrella yesterday."), None),
    ]),
    ("to call・to phone(正解 2 つ)と数の食い違い", [
        (D("彼に電話するのを忘れないで。", "Don't forget ___ him.", ["to call", "calling", "to phone"], "to call"), "2つ"),
        (B("彼女は猫を3匹飼っている。", "She has two ___.", "cats"), "訳"),
    ]),
    ("肯定と否定の食い違い", [
        (D("彼は昨日学校に行かなかった。", "He ___ to school yesterday.", ["went", "goes", "going"], "went"), "訳"),
        (B("彼女は毎朝バスで通勤している。", "She ___ to work by bus every morning.", "commutes"), None),
        # 場面で言う:日本語と答えの英文が食い違う(人・動詞・時)= AI の答えが違って落ちる
        (S("used to + 動詞の原形", "彼女は昔、毎朝走っていた。", "I used to swim every evening."), "違う"),
    ]),
]
KIND_TEXT = {"訳": "K3 日本語訳と英文の食い違い", "2つ": "K3 正解になりうる選択肢が 2 つ以上", "違う": "K3 AI の答え"}


LIMIT = [15]  # この回で呼んでよい HTTP の回数(--limit N で減らす = 前の回の分を引く)


def main() -> int:
    real = "--real" in sys.argv
    if "--limit" in sys.argv:
        LIMIT[0] = int(sys.argv[sys.argv.index("--limit") + 1])
    table = wm.load_table()
    only = [a for a in sys.argv[sys.argv.index("--only") + 1].split(",")] if "--only" in sys.argv else None
    saved = {}
    if not real or only:
        with open(ANSWERS, encoding="utf-8") as f:
            saved = json.load(f)["answers"]
    calls = [0]
    if real:
        import urllib.request as u
        import gemini_client as gc
        import tts_core
        cfg = tts_core.load_config()  # 読むだけ
        key, model = cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest"
        gc.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gc.DEFAULT_FALLBACK_MODEL)
        opener = u.urlopen

        def counted(*a, **k):
            if calls[0] >= LIMIT[0]:
                raise RuntimeError(f"呼ぶ回数の上限 {LIMIT[0]} に達しました")
            calls[0] += 1
            return opener(*a, **k)
        u.urlopen = counted
        recorded = dict(saved)

        def call(prompt, api_key, model_, response_schema=None):
            if only and not any(o in current[0] for o in only):
                return json.dumps(saved[current[0]], ensure_ascii=False)  # --only の外は前の回の答え
            text = gc.call_gemini(prompt, key, model, timeout=120, response_schema=response_schema)
            recorded[current[0]] = json.loads(text)
            return text
    else:
        def call(prompt, api_key, model_, response_schema=None):
            return json.dumps(saved[current[0]], ensure_ascii=False)
    current = [""]
    bad = hits = miss_ok = 0
    n_hit = n_ok = 0
    for name, faces in CASES:
        current[0] = name
        fs = [(f["form"], f) for f, _w in faces]
        probs, unjudged, _c = wm.solve_problems(fs, range(len(fs)), call, "k", "m", table)
        for i, (face, want) in enumerate(faces):
            got = probs.get(i, [])
            if want:
                n_hit += 1
                good = any(r.startswith(KIND_TEXT[want]) for r in got)
            else:
                n_ok += 1
                good = not got and i not in unjudged
            bad += not good
            hits += bool(want and good)
            miss_ok += bool(not want and good)
            print(("OK " if good else "NG ") + f"{name} / {face['form']}: 正解 {want or '通る'}"
                  + (f"  (判定 {got or '通る'}{' 判定できず' if i in unjudged else ''})" if not good else ""))
    if real:
        with open(ANSWERS, "w", encoding="utf-8") as f:
            json.dump({"_説明": "test_weak_k3.py --real で本物の AI が返した K3 の答え(ノートの名前 → 答え)。",
                       "answers": recorded}, f, ensure_ascii=False, indent=1)
        print(f"本物の AI を呼んだ回数(HTTP): {calls[0]}")
    print(f"組:当たり {hits}/{n_hit}・当たりでない {miss_ok}/{n_ok}")
    print("全部 OK" if not bad else f"NG {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
