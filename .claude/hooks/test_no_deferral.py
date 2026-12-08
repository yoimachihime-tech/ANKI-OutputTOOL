"""no_deferral.py の試験(偽の会話の記録で)。 C:\\Python314\\python.exe .claude\\hooks\\test_no_deferral.py"""
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import no_deferral as nd  # noqa: E402

FAILS = []


def check(name, ok):
    print(("OK  " if ok else "NG  ") + name)
    if not ok:
        FAILS.append(name)


def run(texts, active=False):
    rows = [{"type": "user", "message": {"content": "前の頼み"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "前の回の文。次の回に回します"}]}},
            {"type": "user", "message": {"content": [{"type": "text", "text": "今の頼み"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "道具の結果"}]}}]
    rows += [{"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}} for t in texts]
    fd, p = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    sys.stdin = io.StringIO(json.dumps({"transcript_path": p, "stop_hook_active": active}))
    err = io.StringIO()
    old, sys.stderr = sys.stderr, err
    try:
        code = nd.main()
    finally:
        sys.stderr = old
        os.remove(p)
    return code


# 当たり(止める)
check("理由なしの「次の回に回します」は止める", run(["残りは次の回に回します。"]) == 2)
check("理由なしの「後日やります」は止める", run(["これは後日やります"]) == 2)
check("一覧へ回す(理由なし)は止める", run(["残り 9 件は設計書の一覧へ回しました。"]) == 2)
check("「明日から」は理由に数えない(止める)", run(["明日から後回しの分をやります。"]) == 2)
check("「これから」は理由に数えない(止める)", run(["これから次の回に回します。"]) == 2)
check("「要るから」は理由(通す)", run(["答えが要るから次の回にします。"]) == 0)
# 当たりでない(通す)
check("理由のある後回しは通す", run(["週の報告は 1 週間分の答えが要るので 12/19 にします。"]) == 0)
check("判断待ちの後回しは通す", run(["E はあなたの判断が要るので次の回にします。"]) == 0)
check("後回しの言葉が無ければ通す", run(["全部今日置きました。"]) == 0)
check("前の回の文は見ない", run(["今日置きました"]) == 0)
check("決まりの説明は通す", run(["理由なく後回しにしないフックを置きました。"]) == 0)
check("2 回目(stop_hook_active)は通す", run(["次の回に回します"], active=True) == 0)
check("コードの中は見ない", run(["`next_round = '次の回'` を足した"]) == 0)
print("全部 OK" if not FAILS else f"NG {len(FAILS)} 件")
sys.exit(1 if FAILS else 0)
