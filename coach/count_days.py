"""S1 読むだけの台本: 同期して、直近 14 日の「行ごとの分・枚数」と「学習の日 / 休み」を数える。

Anki には何も書かない(同期は取り込みのため。写しに自分の変更は無いので送る物も無い)。
結果は %LOCALAPPDATA%\\AnkiCoach\\days.json に書き、画面にも表で出す。

- 1 日の切り替えは Anki の設定(rollover、既定 4 時)に合わせる。
- 行 = 一番上のデッキの名前の先頭 2 文字(00〜05・99)。それ以外(A.旧デッキ など)は「その他」。
- 00 以外で答えたカードが 0 枚の日は「休み」(連続の日数は数えない)。
- --col <path> で、渡したコレクションを読む(試し用。同期しない)。
"""
import argparse
import collections
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

DAYS = 14
OUT_PATH = os.path.join(common.DATA_DIR, "days.json")


def row_of(deck_name: str) -> str:
    top = deck_name.split("::")[0]
    head = top[:2]
    return head if head.isdigit() and top[2:3] == " " else "その他"


MOVES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "row_moves.json")


def load_moves(path: str = None) -> list:
    """デッキを別の行へ移した記録(row_moves.json の「付け替え」)。無い・壊れている時は空(数えは今の行のまま)"""
    try:
        with open(path or MOVES_PATH, encoding="utf-8") as f:
            return [m for m in json.load(f).get("付け替え", []) if isinstance(m, dict)]
    except (OSError, ValueError):
        return []


def row_on(deck_name: str, day: str, moves: list) -> str:
    """その日の行。移した日より前の答えは前の行(習熟用を 03 から 02 へ移した日より前は 03。2026-12-09 の総点検)"""
    r = row_of(deck_name)
    parts = deck_name.split("::")[1:]
    for m in moves:
        if r == m.get("今の行") and m.get("下のデッキ") in parts and day < str(m.get("移した日", "")):
            return m.get("前の行", r)
    return r


def count(col, today: dt.date | None = None, span: int | None = None) -> dict:
    """today までの span 日(既定 DAYS)を数える。span は呼ぶ時に読む(試しで DAYS を差し替えても効くように)"""
    if span is None:
        span = DAYS
    rollover = int(col.get_config("rollover", 4) or 4)
    now = dt.datetime.now()
    if today is None:
        today = (now - dt.timedelta(hours=rollover)).date()
    start = dt.datetime.combine(today - dt.timedelta(days=span - 1), dt.time(rollover))
    names = {d.id: d.name for d in col.decks.all_names_and_ids()}
    moves = load_moves()
    days = {(today - dt.timedelta(days=i)).isoformat(): collections.defaultdict(lambda: [0, 0])
            for i in range(span)}
    rows = col.db.all(
        "select r.id, r.time, c.did, c.odid from revlog r join cards c on c.id = r.cid "
        "where r.id >= ? and r.ease > 0",
        int(start.timestamp() * 1000))
    for rid, ms, did, odid in rows:
        t = dt.datetime.fromtimestamp(rid / 1000) - dt.timedelta(hours=rollover)
        key = t.date().isoformat()
        if key not in days:
            continue
        r = row_on(names.get(odid or did, ""), key, moves)
        days[key][r][0] += 1
        days[key][r][1] += ms
    out = []
    for key in sorted(days):
        per = {r: {"枚": v[0], "分": round(v[1] / 60000, 1)} for r, v in sorted(days[key].items())}
        answered = sum(v["枚"] for r, v in per.items() if r != "00")
        out.append({"日": key, "曜": "月火水木金土日"[dt.date.fromisoformat(key).weekday()],
                    "学習": answered > 0, "枚": answered,
                    # 分も 00(予定カード)を入れない = 「学習」「枚」と同じ数え方(2026-12-09 の総点検)
                    "分": round(sum(v["分"] for r, v in per.items() if r != "00"), 1), "行": per})
    return {"作った時刻": now.isoformat(timespec="seconds"), "切り替え時": rollover, "日": out}


def show(result: dict) -> None:
    for d in result["日"]:
        mark = "学習" if d["学習"] else "休み"
        rows = " ".join(f"{r}:{v['枚']}枚/{v['分']}分" for r, v in d["行"].items())
        print(f"{d['日']}({d['曜']}) {mark} 合計 {d['枚']}枚 {d['分']}分  {rows}")


def main() -> None:
    if sys.stdout is not None:  # pythonw では画面が無い
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--col")
    args = ap.parse_args()
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    try:
        if auth:
            col, _ = common.sync(col, auth)
        result = count(col)
        show(result)
        if auth:
            pending = col.db.scalar("select count() from revlog where usn = -1") + \
                col.db.scalar("select count() from cards where usn = -1")
            if pending:
                raise common.CoachStop(f"写しに送っていない変更が {pending} 件(読むだけのはず)")
            data = json.dumps(result, ensure_ascii=False, indent=1).encode("utf-8")
            with open(OUT_PATH + ".tmp", "wb") as f:
                f.write(data)
            os.replace(OUT_PATH + ".tmp", OUT_PATH)
            common.log(f"数えました: {OUT_PATH}")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
