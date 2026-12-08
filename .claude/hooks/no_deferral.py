"""返事の終わり(Stop)のフック:理由の無い後回しを止める(2026-12-08 ユーザー「基本的に理由なく後回しにしないでください」「覚書は確実ではないのでフックで対応して」)。

その回の Claude の文を読み、後へ回す言葉(次の回・後日・後回し…)がある文に、理由の言葉(ため・ので・要る・待つ・判断…)が
同じ文の中に無ければ、返事を止めて書き直させる。言葉の表は下の 2 つだけ(数え方の決まり)。
"""
import json
import re
import sys

DEFER = re.compile(r"次の回|次回|後日|後回し|あとまわし|後ろ倒し|先送り|後に回|あとに回|一覧へ回|一覧に回|次の機会|いずれ|そのうち")
REASON = re.compile(r"理由|ため|ので|(?:だ|です|ます|ない|る|た|い)から|要る|いる時|必要|待つ|待ち|判断|決め|データ|答えの数|重なる|決まり|間に合わない|できない|でき次第")
# 決まりそのものを説明している文・引用は数えない
SKIP = re.compile(r"理由なく|理由の無い|理由のない|後回しにしない|後回しをしない")


def this_turn_text(path: str) -> str:
    """最後の(道具の結果でない)ユーザーの言葉より後の、Claude の文だけ"""
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    start = 0
    for i, r in enumerate(rows):
        if r.get("type") != "user":
            continue
        content = (r.get("message") or {}).get("content")
        if isinstance(content, str) or (isinstance(content, list) and any(
                isinstance(c, dict) and c.get("type") == "text" for c in content)):
            start = i + 1
    out = []
    for r in rows[start:]:
        if r.get("type") != "assistant":
            continue
        for c in (r.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text":
                out.append(c.get("text", ""))
    return "\n".join(out)


def bad_sentences(text: str) -> list:
    text = re.sub(r"`[^`]*`", "", text)  # コードの中は見ない
    out = []
    for s in re.split(r"[。\n]", text):
        if DEFER.search(s) and not REASON.search(s) and not SKIP.search(s):
            out.append(s.strip())
    return out


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("stop_hook_active"):
        return 0  # 書き直しの後の 2 回目は通す(止め続けない)
    path = data.get("transcript_path")
    if not path:
        return 0
    try:
        bad = bad_sentences(this_turn_text(path))
    except OSError:
        return 0
    if not bad:
        return 0
    if hasattr(sys.stderr, "reconfigure"):  # PATH の python(PC ごとに版が違う)でも、知らせは UTF-8 で(Windows の既定は cp932)
        sys.stderr.reconfigure(encoding="utf-8")
    sys.stderr.write(
        "このプロジェクトの決まり(理由の無い後回しをしない):次の文は後へ回していますが、同じ文に理由がありません。\n"
        + "\n".join("- " + b[:120] for b in bad[:5])
        + "\n今日できる物は今の回に入れて進めるか、後に回す理由(データが要る・あなたの判断が要る・毎日の回と重なる など)を"
        "その文に書き足してください。前の返事は繰り返さず、足りない所だけを短く。\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
