"""夜と朝の仕事の入口(23:00 のタスクが引数なし = 夜、4:30 のタスクが morning = 朝 を回す)。
下の段を順に 1 つずつ回す(同時に回さない = コレクションと同期は 1 つ)。

1 つが止まっても、次の段は回す(段どうしは別の仕事。止まった理由は coach.log に残る)。
段を足す時は SETS のその組に 1 行足す。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

# (名前, 台本と引数, 時間の上限 分)。上限を越えたら止めて次の段へ(残った子がコレクションを握り続けないように)
SETS = {
    "夜": [
        # Web ツールの予定と判断の画面との受け渡し(publish.py。隠しタブ _Coach。DESIGN.md の「Web ツールを「予定と判断」の画面に」)
        ("予定と判断の答えを読む", ["publish.py", "--pull"], 10),
        ("取り込み(フォーム → カード)", ["capture.py", "--apply"], 180),
        # 03 弱点 v1(DESIGN.md の「03 弱点」)。新しいカードにも裏の基準の 1 行が付くよう、その段より前に
        ("03 弱点の面を開ける", ["weak_open.py", "--apply"], 20),
        # 台本の中の時間の予算(weak_rules.json の time_budget_min = 15 分)で AI を止め、残りで音声・写し・同期
        ("03 忘れたカードの作り直し", ["weak_rebuild.py", "--apply"], 40),
        # S6 物語の自動(DESIGN.md の S6)。作るのは水〜日の晩だけ・入れるのは日曜の晩(台本の中で曜日と答えを見る)
        ("物語を作る", ["story_make.py", "--apply"], 30),
        ("物語を入れる(日曜の夜)", ["story_put.py", "--apply", "--set", "夜"], 120),
        ("裏のボタンの基準の 1 行", ["button_rule.py", "--apply"], 20),
        ("今日の 1 本", ["today_pick.py", "--apply"], 20),
        # 使い方のカード(guide_card.py)は外した = そのノートは予定カードに作り替え、持ち主は朝の board.py(2026-12-08)
        ("予定と判断を書く", ["publish.py", "--push"], 10),
    ],
    # 朝 4:30・12:00:昨日の分が出そろってから、看板と予定カード(DESIGN.md の S2+S3)
    "朝": [
        ("予定と判断の答えを読む", ["publish.py", "--pull"], 10),  # カレンダーの印を看板より先に
        # 1 回きり(済めば %LOCALAPPDATA%/AnkiCoach/move_shuujuku.done があり何もしない)。デッキの変更なので学ぶ前の朝に
        ("習熟用を 02 へ移す(1 回きり)", ["move_shuujuku.py", "--apply"], 10),
        # 表 deck_limits.json との差だけを書く(デッキの設定の変更なので学ぶ前の朝に。S7 量の自動はこの表を書き換える)
        ("1 日の新規の上限(表 deck_limits.json)", ["deck_limits.py", "--apply"], 10),
        # 表 card_look.json との差だけを書く(型の見た目と出し方。DESIGN.md の「今あるカードの見た目と出し方の改修」。
        # 型の文の変更なので学ぶ前の朝に。2 回目からは「変える物はありません」)
        ("カードの見た目(表 card_look.json)", ["card_look.py", "--apply"], 10),
        # 日曜の晩に入れ損ねた時だけ、月曜の学ぶ前に(09:00 より後・学んだ後は台本の中で入れない)
        ("物語を入れる(月曜の朝)", ["story_put.py", "--apply", "--set", "朝"], 120),
        # 02 の声は、同じ話の 01 の物語を学んだ後に出す(表 story_rules.json の「後に出す」。DESIGN.md の
        # 「02 の声を 01 の物語の後に出す」)。物語を入れた後・看板の前に回す
        ("声の待ち(物語の後に出す)", ["voice_gate.py", "--apply"], 10),
        # 05 の書くカードに今日の物語・今日の 1 本と 3 つの問いを載せる(DESIGN.md の「書くカードに今日の材料を載せる」)。
        # 12:00 の回では朝に学んだ話に合わせ直す
        ("書くカードの材料", ["write_cue.py", "--apply"], 10),
        ("00 の看板と予定カード", ["board.py", "--apply"], 20),
        ("予定と判断を書く", ["publish.py", "--push"], 10),
    ],
}


def main() -> int:
    which = "朝" if sys.argv[1:] == ["morning"] else "夜"
    if sys.argv[1:] not in ([], ["morning"]):
        common.log(f"夜と朝の仕事: 知らない引数 {sys.argv[1:]}(使えるのは 引数なし = 夜 と morning = 朝 だけ)")
        return 2
    lock = take_lock(which)
    if lock is None:
        return 5
    try:
        return run_set(which)
    finally:
        lock.close()


LOCK_PATH = os.path.join(common.DATA_DIR, "nightly.lock")
LOCK_WAIT_MIN = 60


def take_lock(which: str):
    """夜と朝の回が重ならないように(夜が長引いて 4:30 にかかった時など)。後から来た方は最大 60 分待つ"""
    import msvcrt
    import time
    f = open(LOCK_PATH, "a+")
    start = time.time()
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            if time.time() - start > LOCK_WAIT_MIN * 60:
                common.log(f"{which}の仕事: もう 1 つの回が {LOCK_WAIT_MIN} 分たっても終わらないので、この回は回しません")
                f.close()
                return None
            time.sleep(30)


def run_set(which: str) -> int:
    worst = 0
    for name, cmd, minutes in SETS[which]:
        common.log(f"{which}の仕事: {name} を始めます")
        env = dict(os.environ)
        env.pop("ELECTRON_RUN_AS_NODE", None)
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, cmd[0])] + cmd[1:], cwd=os.path.dirname(HERE),
                               env=env, timeout=minutes * 60)
        except subprocess.TimeoutExpired:
            common.log(f"{which}の仕事: {name} が {minutes} 分を越えたので止めました。次の段へ進みます")
            worst = max(worst, 4)
            continue
        if r.returncode:
            common.log(f"{which}の仕事: {name} は止まりました(終了コード {r.returncode})。次の段へ進みます")
            worst = max(worst, r.returncode)
    common.log(f"{which}の仕事: 終わり")
    return worst


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる(点検の N3)
        import traceback
        common.log("夜の仕事の入口が止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
