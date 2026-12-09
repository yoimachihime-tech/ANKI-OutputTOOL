"""新しい型と関所の試験(読むだけ・本物には触らない)。正解は作る前に手で付けた(当たり = 落ちるべき・当たりでない = 通るべき)。
python coach/test_weak.py
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weak_gates as g  # noqa: E402
import weak_type as wt  # noqa: E402

D = lambda s, ch, a, ja="日本語の文。": {"form": "discriminate", "ja": ja, "sentence": s, "choices": ch, "answer": a}  # noqa: E731
B = lambda s, a, ja="日本語の文。": {"form": "blank", "ja": ja, "sentence": s, "answer": a}  # noqa: E731
S = lambda a, ja="明日あなたに折り返し連絡します。", pattern="get back to + 人": {  # noqa: E731
    "form": "say", "pattern": pattern, "ja": ja, "answer": a, "checks": ["c"]}
# (名前, 面, 落ちる関所の頭の集合)。空の集合 = 通るべき
FACE_CASES = [
    ("見分ける・正しい", D("The residents ___ the new fee.", ["object", "oppose", "are opposed"], "oppose"), set()),
    ("見分ける・答えが文に出る", D("They oppose it, so they ___ the fee.", ["object", "oppose"], "oppose"), {"K1"}),
    ("見分ける・答えの変化形が日本語の外の文に出る", D("He opposed it and ___ the fee again.", ["object", "oppose"], "oppose"), {"K1"}),
    ("見分ける・短い語が文に出る", D("I waited for him ___ three hours.", ["since", "for"], "for"), {"K1"}),
    ("見分ける・答えが選択肢に無い", D("I ___ home.", ["go", "goes"], "went"), {"K3"}),
    ("見分ける・同じ選択肢が 2 つ", D("I ___ home.", ["went", "went", "go"], "went"), {"K3"}),
    ("見分ける・長すぎる", D("A " * 70 + "___.", ["x", "y"], "x"), {"K2"}),
    ("穴・正しい", B("Hundreds of people were ___ because the hall was full.", "turned away"), set()),
    ("穴・答えが日本語の外に出る", B("They turned him away; we were ___ too.", "turned away"), {"K1"}),
    ("穴・4 語", B("I ___ now.", "am going to leave"), {"K3"}),
    ("穴・穴が無い", B("I am going now.", "going"), {"K3"}),
    ("穴・穴が 2 つ", B("I ___ and ___.", "go"), {"K3"}),
    ("穴・Most(文の頭)", B("___ students come by bus.", "Most"), set()),
    ("穴・1 文字の答えはヒントで見せない", B("I saw ___ film.", "a"), set()),
    # 場面で言う = 型 + 日本語の 1 文 → 英文 1 つ(2026-12-09 のユーザーの頼み)
    ("言う・正しい", S("I'll get back to you tomorrow."), set()),
    ("言う・日本語に答えの語が見える", S("I'll get back to you tomorrow.", ja="明日 back します。"), {"K1"}),
    ("言う・型の語を使っていない", S("I'll call you tomorrow."), {"K3"}),
    ("言う・答えが 2 文", S("I'll get back to you. Please wait here."), {"K3"}),
    ("言う・答えが長い", S("I " + "really " * 20 + "will get back to you."), {"K2"}),
    ("言う・不規則な形でも型の語がある(went before)",
     S("The plan went before the board last week.", ja="その計画は先週、役員会にかけられた。", pattern="go before + 権威ある相手"), set()),
    ("言う・型に 4 文字以上の語が無ければ型は見ない", S("It is up to you.", ja="それはあなた次第です。", pattern="be up to + 人"), set()),
]
ITEM_CASES = [
    ("K4 面どうしで同じ文", {"faces": [B("Let me check and ___ you.", "get back to"),
                                     S("Let me check and get back to you.")]}, {"K4"}),
    ("K4 元の文と同じ", {"original": "I'm looking forward to seeing you next week.",
                       "faces": [D("I'm looking forward to ___ you next week.", ["see", "seeing"], "seeing")]}, {"K4"}),
    ("K4 違う文なら通る", {"faces": [D("I'm looking forward to ___ you.", ["see", "seeing"], "seeing"),
                                   B("I look forward to ___ from you.", "hearing")]}, set()),
    # K6 は「文字だけ見て同じ」(大小・句読点・空白だけの違い)の時だけ(2026-12-08 夜の見直し S2)
    ("K6 大小と句読点だけの直し", {"original": "i saw the movie", "corrected": "I saw the movie.",
                              "faces": [B("I saw ___ film.", "a")]}, {"K6"}),
    ("K6 空白と句読点だけの直し", {"original": "Hello , world", "corrected": "Hello, world!",
                              "faces": [B("I saw ___ film.", "a")]}, {"K6"}),
    ("K6 つづりの直しは通る(teh → the)", {"original": "I saw teh movie.", "corrected": "I saw the movie.",
                                     "faces": [B("I saw ___ film.", "a")]}, set()),
    ("K6 三単現は通る(go → goes)", {"original": "He go to school.", "corrected": "He goes to school.",
                                 "faces": [B("She ___ to work by bus.", "goes")]}, set()),
    ("K6 過去形は通る(walk → walked)", {"original": "I walk there yesterday.", "corrected": "I walked there yesterday.",
                                    "faces": [B("We ___ home last night.", "walked")]}, set()),
    ("K6 複数形は通る(cat → cats)", {"original": "I have two cat.", "corrected": "I have two cats.",
                                 "faces": [B("She has three ___.", "dogs")]}, set()),
    # K4 の足し:同じノートの面どうしで答えの語が同じなら後の面を作り直しへ(2026-12-08 夜)
    ("K4 同じ答えの語(見分けると穴)", {"faces": [
        D("I am very ___ in science.", ["interest", "interested", "interesting"], "interested"),
        B("She is ___ in her new job.", "interested")]}, {"K4"}),
    ("K4 同じ答えの語(大小・句読点の違いも同じ)", {"faces": [
        D("___ two years, he lived here.", ["Since", "For"], "For"), B("We waited ___ an hour.", "for.")]}, {"K4"}),
    ("K4 答えの語が違えば通る(for と since)", {"faces": [
        D("I have lived here ___ five years.", ["since", "for"], "for"), B("She has been busy ___ Monday.", "since")]}, set()),
    ("K4 場面で言う(答えの語が無い)は数えない", {"faces": [
        B("Let me check and ___ you.", "get back to"),
        S("I'll call you back tomorrow.")]}, set()),
    ("K6 文法の直しは通る", {"original": "I have lived here since three years.", "corrected": "I have lived here for three years.",
                          "faces": [D("We have known her ___ ten years.", ["since", "for"], "for")]}, set()),
]


# 同じ英文とみなすか(K3 の場面で言うの比べ。2026-12-09。作る前に手で付けた正解の組)
SAME_CASES = [
    ("I'll get back to you tomorrow.", "I will get back to you tomorrow"),
    ("It's supposed to rain this afternoon.", "It is supposed to rain this afternoon."),
    ("She's finished the report.", "She has finished the report."),
    ("I can't go.", "I cannot go."),
    ("I can't go.", "I can not go"),
    ("We won't stop.", "We will not stop."),
    ("THE TRAIN IS LATE!", "the train is late."),
    ("This well-known shop is busy.", "This well known shop is busy"),
    ("Let's go home.", "Let us go home."),
    ("I\u2019m looking forward to it.", "I am looking forward to it."),
    ("He'd already left.", "He had already left."),
    ("  I  object to   working late. ", "I object to working late."),
    ("John's car is red.", "John's car is red."),
]
DIFF_CASES = [
    ("I'll go.", "I go."),
    ("She has finished.", "She had finished."),
    ("This park lends itself to walks.", "This park lend itself to walks."),
    ("I object to increasing our hours.", "I object to increase our hours."),
    ("The new bill will go before parliament tomorrow.", "The new bill goes before parliament tomorrow."),
    ("I'd go.", "I will go."),
    ("He's gone.", "He was gone."),
    ("I can go.", "I can't go."),
    ("This layout lends itself to easy team communication.", "This arrangement lends itself to easy communication within the team."),
    ("We may as well walk home.", "We might as well walk home."),
]


def heads(reasons):
    return {r.split()[0] for r in reasons}


def main():
    bad = 0
    for name, face, want in FACE_CASES:
        got = heads(g.check_face(face))
        ok = got == want
        bad += not ok
        print(("OK " if ok else "NG ") + f"{name}: 欲しい {sorted(want)} / 出た {sorted(got)}")
    for name, item, want in ITEM_CASES:
        got = heads(r for rs in g.check_item(item).values() for r in rs)
        ok = got == want
        bad += not ok
        print(("OK " if ok else "NG ") + f"{name}: 欲しい {sorted(want)} / 出た {sorted(got)}")
    # K6 の分け方(2026-12-08 夜 S2):same = 大小・句読点・空白だけ / small = 小さい直し / "" = 大きい直し
    for o, c, want in [("i saw the movie", "I saw the movie.", "same"), ("Hello , world", "Hello, world!", "same"),
                       ("He go to school.", "He goes to school.", "small"), ("I walk there.", "I walked there.", "small"),
                       ("I have two cat.", "I have two cats.", "small"), ("I saw teh movie.", "I saw the movie.", "small"),
                       ("I have lived here since three years.", "I have lived here for three years.", "")]:
        got = g.fix_kind(o, c) if hasattr(g, "fix_kind") else "なし"
        bad += got != want
        print(("OK " if got == want else "NG ") + f"直しの分け: {o} → {c}: 欲しい {want!r} / 出た {got!r}")
    same = getattr(g, "same_sentence", None)
    for a, b in SAME_CASES + DIFF_CASES:
        want = (a, b) in SAME_CASES
        got = same(a, b) if same else None
        bad += got != want
        print(("OK " if got == want else "NG ") + f"同じ英文: {a!r} / {b!r}: 欲しい {want} / 出た {got}")
    pairs = [("He go to school.", "He goes to school.", ("go", "goes")),
             ("I Walk there.", "I walked there.", ("walk", "walked"))]
    for o, c, want in pairs:
        got = g.slip_pair(o, c) if hasattr(g, "slip_pair") else None
        bad += got != want
        print(("OK " if got == want else "NG ") + f"直す前と後の語: {o} → {c}: 欲しい {want} / 出た {got}")
    # 型:表のテンプレに読み上げの欄が無い(K5)・面 2〜4 は開ける印が無いと出ない・ヒントの下線の数
    k5 = all("Say" not in t["qfmt"] for t in wt.TEMPLATES)
    gate = all(f"{{{{#Open{n}}}}}" in wt.TEMPLATES[n - 1]["qfmt"] for n in range(2, wt.N_FACES + 1))
    hint = wt.hint_for("get back to") == "g__ b___ t_" and wt.hint_for("a lot") == "_ l__"
    for name, ok in (("K5 表に読み上げの欄が無い", k5), ("面 2〜4 は開ける印つき", gate), ("ヒントの下線の数", hint)):
        bad += not ok
        print(("OK " if ok else "NG ") + name)
    want_pos = sum(1 for _, _, w in FACE_CASES + ITEM_CASES if w)
    print(f"組:当たり {want_pos}・当たりでない {len(FACE_CASES) + len(ITEM_CASES) - want_pos}")
    print("全部 OK" if not bad else f"NG {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
