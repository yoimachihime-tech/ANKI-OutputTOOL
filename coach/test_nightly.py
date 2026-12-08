"""nightly.py の夜と朝の組の試験(台本を回さない・コレクションも開かない = anki 無しで回る)。

python coach/test_nightly.py
完了の条件(作る前に決めた。2026-12-08 の完了の点検):
1. 組のどの段の台本もある・Python として読める
2. 段に渡す引数(--apply・--set など)を、その台本が受け付ける(add_argument に同じ名前がある)
3. どの台本も pythonw(stdout が無い)で落ちない守りと、思わぬ誤りを記録に残す包み(traceback)を持つ
4. Windows のタスクの上限(register_*.ps1 の ExecutionTimeLimit)が、組の段の上限の合計 + 待ち(LOCK_WAIT_MIN)より長い
5. 夜と朝のタスクは PC を起こす(-WakeToRun)
"""
import ast
import os
import re
import sys

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("LOCALAPPDATA", os.path.join(HERE, "_no_data"))
import nightly  # noqa: E402

BAD = 0
TASKS = {"夜": "register_capture_task.ps1", "朝": "register_morning_task.ps1"}


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  {extra}" if extra else ""))


def task_hours(ps1: str) -> float:
    s = open(os.path.join(HERE, ps1), encoding="utf-8").read()
    m = re.search(r"-ExecutionTimeLimit \(New-TimeSpan -Hours (\d+)\)", s)
    return float(m.group(1)) if m else 0.0


def main() -> int:
    for which, steps in nightly.SETS.items():
        for name, cmd, minutes in steps:
            path = os.path.join(HERE, cmd[0])
            if not os.path.exists(path):
                ok(f"1 {which}/{name}: {cmd[0]} がある", False)
                continue
            src = open(path, encoding="utf-8").read()
            try:
                ast.parse(src)
                ok(f"1 {which}/{name}: {cmd[0]} は読める", True)
            except SyntaxError as e:
                ok(f"1 {which}/{name}: {cmd[0]} は読める", False, str(e))
            for flag in [a for a in cmd[1:] if a.startswith("--")]:
                ok(f"2 {which}/{name}: {cmd[0]} は {flag} を受け付ける", f'"{flag}"' in src)
            unguarded = [ln for ln in src.splitlines() if "sys.stdout.reconfigure" in ln
                         and "if sys.stdout is not None" not in ln]
            guarded = "sys.stdout is not None" in src
            ok(f"3 {which}/{name}: {cmd[0]} は stdout が無くても落ちない", not unguarded or guarded,
               unguarded[:1] and unguarded[0].strip())
            ok(f"3 {which}/{name}: {cmd[0]} は思わぬ誤りを記録に残す", "traceback.format_exc()" in src)
        total = sum(m for _n, _c, m in steps)
        need = total + nightly.LOCK_WAIT_MIN
        hours = task_hours(TASKS[which])
        ok(f"4 {which}: タスクの上限 {hours:g} 時間 > 段の合計 {total} 分 + 待ち {nightly.LOCK_WAIT_MIN} 分",
           hours * 60 > need, f"{need} 分")
        s = open(os.path.join(HERE, TASKS[which]), encoding="utf-8").read()
        ok(f"5 {which}: タスクは PC を起こす(-WakeToRun)", "-WakeToRun" in s)
    print("全部 OK" if BAD == 0 else f"NG {BAD} 件")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
