"""夜の仕事の入口(23:00 のタスクが回す)。下の段を順に 1 つずつ回す(同時に回さない = コレクションと同期は 1 つ)。

1 つが止まっても、次の段は回す(段どうしは別の仕事。止まった理由は coach.log に残る)。
段を足す時は STEPS に 1 行足す。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

STEPS = [
    ("取り込み(フォーム → カード)", ["capture.py", "--apply"]),
    ("裏のボタンの基準の 1 行", ["button_rule.py", "--apply"]),
    ("今日の 1 本", ["today_pick.py", "--apply"]),
    ("00 の使い方のカード(押されていたら新規に戻す)", ["guide_card.py", "--apply"]),
]


def main() -> int:
    worst = 0
    for name, cmd in STEPS:
        common.log(f"夜の仕事: {name} を始めます")
        env = dict(os.environ)
        env.pop("ELECTRON_RUN_AS_NODE", None)
        r = subprocess.run([sys.executable, os.path.join(HERE, cmd[0])] + cmd[1:], cwd=os.path.dirname(HERE), env=env)
        if r.returncode:
            common.log(f"夜の仕事: {name} は止まりました(終了コード {r.returncode})。次の段へ進みます")
            worst = max(worst, r.returncode)
    common.log("夜の仕事: 終わり")
    return worst


if __name__ == "__main__":
    sys.exit(main())
