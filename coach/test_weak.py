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
]
ITEM_CASES = [
    ("K4 面どうしで同じ文", {"faces": [B("Let me check and ___ you.", "get back to"),
                                     {"form": "say", "pattern": "get back to", "topics": ["a"],
                                      "samples": ["Let me check and get back to you.", "x"], "checks": ["c"]}]}, {"K4"}),
    ("K4 元の文と同じ", {"original": "I'm looking forward to seeing you next week.",
                       "faces": [D("I'm looking forward to ___ you next week.", ["see", "seeing"], "seeing")]}, {"K4"}),
    ("K4 違う文なら通る", {"faces": [D("I'm looking forward to ___ you.", ["see", "seeing"], "seeing"),
                                   B("I look forward to ___ from you.", "hearing")]}, set()),
    ("K6 つづりの直し 2 文字", {"original": "I saw teh movie.", "corrected": "I saw the movie.",
                             "faces": [B("I saw ___ film.", "a")]}, {"K6"}),
    ("K6 文法の直しは通る", {"original": "I have lived here since three years.", "corrected": "I have lived here for three years.",
                          "faces": [D("We have known her ___ ten years.", ["since", "for"], "for")]}, set()),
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
