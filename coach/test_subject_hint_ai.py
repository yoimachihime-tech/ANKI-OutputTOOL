"""subject_hint_ai.py の試験(AI は偽物。コレクションは使わない)。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import subject_hint_ai as sa  # noqa: E402
import tempfile  # noqa: E402

sa.common.LOG_PATH = os.path.join(tempfile.mkdtemp(prefix="test_subject_hint_ai_"), "coach.log")  # 本物の記録に書かない

BAD = 0


def ok(name, got, want):
    global BAD
    good = got == want
    print(("OK " if good else "NG ") + name + ("" if good else f"  {got!r} != {want!r}"))
    if not good:
        BAD += 1


ok("1 括弧書きの形だけ通す", sa.valid_hint("(子どもたちは)"), "(子どもたちは)")
ok("2 半角の括弧は全角へそろえる", sa.valid_hint("(私が)"), "(私が)")
ok("3 英語の入った添えは捨てる", sa.valid_hint("(children は)"), "")
ok("4 長すぎる添えは捨てる", sa.valid_hint("(このレポートを書くということは)"), "")
ok("5 訳にもう同じ主語があれば添えない", sa.already_there("(彼は)", "He", "彼は医師になる予定です。"), True)
ok("6 代名詞の主語の語が訳にあれば添えない", sa.already_there("(人々が)", "They", "彼らは英語が上手だと言う。"), True)
ok("7 訳に無い主語は添える", sa.already_there("(子どもたちは)", "children", "遊園地は何歳まで無料で入場できますか?"), False)

rows = [(1, "I1Ex1JP", "Up to what age can children enter for free?", "何歳まで無料ですか?"),
        (1, "I1Ex2JP", "He is a doctor.", "彼は医者だ。"),
        (2, "I1Ex1JP", "We got to go.", "行かなきゃ。")]
calls = []


def fake(prompt, schema):
    calls.append(prompt)
    return json.dumps([{"index": 1, "subject_en": "children", "hint": "(子どもたちは)"},
                       {"index": 2, "subject_en": "He", "hint": "(彼は)"}])  # 3 つ目は答えなし


cache = {}
n = sa.ask(rows, cache, fake)
ok("8 聞いた件数", n, 3)
ok("9 答えの無い組は溜めない(次にもう一度聞く)", len(cache), 2)
p = sa.plan(rows, cache)
ok("10 添えるのは訳に主語が無い物だけ", [(x[0], x[1], x[3]) for x in p], [(1, "I1Ex1JP", "(子どもたちは)何歳まで無料ですか?")])
sa.ask(rows, cache, lambda pr, s: json.dumps([{"index": 1, "subject_en": "We", "hint": "(私たちは)"}]))
ok("11 2 回目は答えの無かった組だけ聞く", len(sa.plan(rows, cache)), 2)
print("全部 OK" if not BAD else f"NG {BAD} 件")
sys.exit(1 if BAD else 0)
