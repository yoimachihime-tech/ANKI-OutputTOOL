"""subject_hint.py の試験(文字だけ。コレクションは使わない)。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import subject_hint as sh  # noqa: E402

BAD = 0


def ok(name, got, want):
    global BAD
    good = got == want
    print(("OK " if good else "NG ") + name + ("" if good else f"  {got!r} != {want!r}"))
    if not good:
        BAD += 1


P = "[動詞] the [名詞]"
ok("1 We で訳に主語なし → 添える", sh.hint_for("We got to finish this today.[sound:a.mp3]", "今日中にこれを終わらせなきゃ。", P), "(私たちは)")
ok("2 I've の短縮形も I", sh.hint_for("I've got to go now.", "もう行かなくちゃ。", P), "(私は)")
ok("3 訳に主語があれば添えない", sh.hint_for("We should go.", "私たちは行くべきだ。", P), None)
ok("4 It(形式主語)は添えない", sh.hint_for("It's strange that she left.", "彼女が帰ったのは奇妙だ。", P), None)
ok("5 型が同じ代名詞で始まれば添えない", sh.hint_for("You know how it gets cold?", "寒くなるでしょ?", "You know how [文]?"), None)
ok("6 もう括弧で添えた訳は触らない", sh.hint_for("I went.", "(私は)行った。", P), None)
ok("7 代名詞でない主語は添えない", sh.hint_for("Ice melts.", "氷は溶ける。", P), None)
ok("8 Itself など語の頭が同じ別の語は代名詞にしない", sh.hint_for("Items are here.", "品物はここ。", P), None)
ok("9 She で訳に彼女あり", sh.hint_for("She left.", "彼女は帰った。", P), None)
ok("10 HTML の中の英文と訳も読む", sh.hint_for("<b>They</b> left.", "<div>帰った。</div>", P), "(彼らは)")
print("全部 OK" if not BAD else f"NG {BAD} 件")
sys.exit(1 if BAD else 0)
