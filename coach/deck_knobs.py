"""S7 返事のボタンと量の自動(設計は DESIGN.md の「S7 返事のボタンと量の自動」)。

表 deck_limits.json の「つまみ」= 提案の答えで動かしてよいプリセットの欄。deck_limits.py(朝の組)がこのモジュールで
1. 答え(answers.json)と判断(decisions.json・decisions_auto.json)を読んで、段を 1 つ動かす・戻す・閉じる
2. 今日の日の種類(board.kinds_of)の値を、表の presets の行に足す
をしてから、今までどおり表と今の設定の差だけを書く。数・行の番号・日の種類の名前はコードに書かない(表で決める)。
帳面 %LOCALAPPDATA%/AnkiCoach/deck_knobs.json(持ち主 = PC)は、書いて確かめて送れた後にだけ書く。
"""
import copy
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

TABLE_PATH = os.path.join(HERE, "deck_limits.json")
LEDGER_NAME = "deck_knobs.json"
AUTO_NAME = "decisions_auto.json"
# 判断の一覧のファイル(持ち主ごとに 1 つ = 書く時に重ならない。読む所 all_decisions・publish が合わせる。2026-12-08 の完了の点検)
# decisions.json = Claude(会話)・auto = 量の自動(この台本)・story = 物語(story_make)・report = 週の報告(report)
DECISION_FILES = {"decisions": "decisions.json", "auto": AUTO_NAME, "story": "decisions_story.json",
                  "report": "decisions_report.json"}
UNDO_PREFIX = "undo-"
# 帳面の判断の状態のうち、答えが無いまま閉じた物(Web に出さない)
CLOSED_UNANSWERED = ("閉じた(答え無し)", "そのまま(答え無し)")


# ---- 表 ----

def load_spec(path: str = TABLE_PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        raise common.CoachStop(f"表が読めない: {path}: {e}")
    knobs = spec.get("つまみ") or []
    if not isinstance(knobs, list):
        raise common.CoachStop("表のつまみが並びでない")
    names = set()
    for k in knobs:
        for key in ("名前", "行", "プリセット", "道", "段", "初めの値", "下限", "上限"):
            if key not in k:
                raise common.CoachStop(f"表のつまみ {k.get('名前')} に {key} が無い")
        if k["名前"] in names:
            raise common.CoachStop(f"表に同じつまみが 2 行: {k['名前']}")
        names.add(k["名前"])
        ladders = k["段"] if isinstance(k["段"], dict) else {None: k["段"]}
        starts = k["初めの値"] if isinstance(k["段"], dict) else {None: k["初めの値"]}
        if isinstance(k["段"], dict) and (not isinstance(starts, dict) or set(starts) != set(ladders)):
            raise common.CoachStop(f"表のつまみ {k['名前']}: 初めの値の日の種類が段と合わない")
        for kind, lad in ladders.items():
            if not lad or not isinstance(lad, list) or lad != sorted(lad):
                raise common.CoachStop(f"表のつまみ {k['名前']}: 段 {kind} が小さい順の並びでない")
            if any(not (k["下限"] <= v <= k["上限"]) for v in lad):
                raise common.CoachStop(f"表のつまみ {k['名前']}: 段 {kind} の値が下限 {k['下限']}・上限 {k['上限']} の外")
            if starts[kind] not in lad:
                raise common.CoachStop(f"表のつまみ {k['名前']}: 初めの値 {starts[kind]} が段 {kind} に無い")
    for row, m in (spec.get("決まりとつまみ") or {}).items():
        if m.get("向き") not in (1, -1):
            raise common.CoachStop(f"表の決まりとつまみ {row}: 向きが 1 か -1 でない")
    return spec


def check_overlap(spec: dict, rows: list) -> None:
    """同じプリセットの同じ欄を presets の set とつまみの両方に書かない(持ち主は 1 つ)"""
    fixed = {(r["name"], p) for r in rows for p in (r.get("set") or {})}
    for k in spec.get("つまみ") or []:
        if (k["プリセット"], k["道"]) in fixed:
            raise common.CoachStop(f"表の presets の set とつまみ {k['名前']} が同じ欄 {k['プリセット']} の {k['道']}")


def knob_by_name(spec: dict, name: str):
    return next((k for k in spec.get("つまみ") or [] if k["名前"] == name), None)


# ---- 帳面と判断のファイル ----

def paths(data_dir: str) -> dict:
    out = {k: os.path.join(data_dir, n) for k, n in DECISION_FILES.items()}
    out.update(ledger=os.path.join(data_dir, LEDGER_NAME), answers=os.path.join(data_dir, "answers.json"))
    return out


def read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise common.CoachStop(f"{os.path.basename(path)} が読めない: {e}")


def write_json(path: str, data) -> None:
    body = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")  # 先に作ってから開く(E116)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(body)
    os.replace(path + ".tmp", path)


def load_ledger(path: str) -> dict:
    led = read_json(path, {})
    if not isinstance(led, dict):
        raise common.CoachStop("帳面 deck_knobs.json が辞書の形でない")
    led.setdefault("値", {})
    led.setdefault("判断", {})
    led.setdefault("記録", [])
    return led


def all_decisions(p: dict) -> list:
    out = []
    for key in DECISION_FILES:
        cur = read_json(p[key], [])
        if not isinstance(cur, list):
            raise common.CoachStop(f"{os.path.basename(p[key])} が並びの形でない")
        out += [d for d in cur if isinstance(d, dict)]
    return out


def closed_ids(data_dir: str = None) -> set:
    """帳面で処理し終えた判断の id(publish・board が Web と判断の数から外す)。読めなければ空。
    答えが無いまま閉じた物だけでなく、書いた・変えない・端・表に無い・戻した・そのまま も外す
    (帳面に済みの印がある答えは PC がもう使わない = Web で「変える」を押しても何も起きないため。2026-12-09 の総点検)"""
    try:
        led = load_ledger(paths(data_dir or common.DATA_DIR)["ledger"])
    except common.CoachStop:
        return set()
    return {i for i, s in led["判断"].items() if isinstance(s, dict) and s.get("状態")}


# ---- 値と段 ----

def _snap(lad: list, v) -> object:
    """段に無い値(表の段を変えた後など)は、一番近い段の値に(同じ近さなら小さい方)"""
    if v in lad:
        return v
    return min(lad, key=lambda x: (abs(x - v) if isinstance(v, (int, float)) else 0, x))


def current(knob: dict, led: dict):
    have = led["値"].get(knob["名前"])
    if isinstance(knob["段"], dict):
        have = have if isinstance(have, dict) else {}
        return {kind: _snap(lad, have.get(kind, knob["初めの値"][kind])) for kind, lad in knob["段"].items()}
    return _snap(knob["段"], knob["初めの値"] if have is None or isinstance(have, dict) else have)


def stepped(knob: dict, value, direction: int, kinds=None):
    """1 段動かした値(全部が端なら None)"""
    def one(lad, v):
        i = lad.index(v) + direction
        return lad[i] if 0 <= i < len(lad) else v
    if isinstance(knob["段"], dict):
        targets = [k for k in (kinds or knob["段"]) if k in knob["段"]]
        new = dict(value)
        for k in targets:
            new[k] = one(knob["段"][k], value[k])
        return None if new == value else new
    new = one(knob["段"], value)
    return None if new == value else new


def change_text(before, after) -> str:
    if isinstance(before, dict):
        return "・".join(f"{k} {before[k]} → {after[k]}" for k in before if before[k] != after.get(k)) or "変わらない"
    return f"{before} → {after}"


def today_value(spec: dict, knob: dict, value, kinds: list):
    """今日書く値(日の種類ごとの物は今日の種類の値。2 つ当たれば表の「2 つの種類の日」)。段に無い種類なら None"""
    if not isinstance(knob["段"], dict):
        return value
    vals = [value[k] for k in kinds if k in value]
    if not vals:
        return None
    return max(vals) if spec.get("2 つの種類の日") == "大きい方" else min(vals)


# ---- 提案 → つまみ ----

def proposal_number(rr: dict, day: dt.date) -> int:
    first = dt.date.fromisoformat(rr["提案の最初の日"])
    return (day - first).days // rr["提案の間隔の日"] + 1


def knob_for_rule(rr: dict, rule: dict, f: dict, day: dt.date, spec: dict = None, led: dict = None):
    """提案の決まり 1 行に当たるつまみ(無ければ None)。report.proposal_decision が判断に付ける"""
    spec = spec or load_spec()
    m = (spec.get("決まりとつまみ") or {}).get(str(rule.get("行")))
    if not m:
        return None
    try:
        name = m["つまみ"].format(**{k: ("?" if v is None else v) for k, v in f.items()})
    except (KeyError, IndexError):
        return None
    knob = knob_by_name(spec, name)
    if knob is None:
        return None
    n = proposal_number(rr, day)
    # 下げる向きは 3 回目から自動。ただし表の「いつもはいを待つ」の行(10 行目 = 提案→はい)はずっと「はい」を待つ
    auto = m["向き"] < 0 and not m.get("いつもはいを待つ") and n > int(spec.get("はいを待つ提案の回", 0))
    out = {"日": day.isoformat(), "つまみ": name, "向き": m["向き"], "回": n, "自動": auto,
           "閉じるまでの日": int(spec.get("閉じるまでの日", 14))}
    if m.get("日の種類"):
        out["日の種類"] = list(m["日の種類"])
    if led is None:
        try:
            led = load_ledger(paths(common.DATA_DIR)["ledger"])
        except common.CoachStop:
            led = {"値": {}, "判断": {}, "記録": []}
    before = current(knob, led)
    after = stepped(knob, before, m["向き"], out.get("日の種類"))
    out["見込み"] = f"{name}:" + (change_text(before, after) if after is not None else "端なので変わりません")
    return out


# ---- 朝の回:答えで動かす ----

def _day_of(d: dict, today: dt.date) -> dt.date:
    s = (d.get("knob") or d.get("undo") or {}).get("日") or str(d.get("asked_at", ""))[:10]
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return today


def settle(spec: dict, led: dict, decisions: list, answers: dict, today: dt.date, studied: bool) -> tuple:
    """(新しい帳面, 記録の行, 足す判断の並び)。帳面は写しを返す(書くのは呼ぶ側 = 送れた後)。
    学んだ後(studied)は値を動かさない(閉じるのは書かないのでする)"""
    led = copy.deepcopy(led)
    notes, new_decs = [], []
    close_days = int(spec.get("閉じるまでの日", 14))
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    undo_choices = spec.get("戻しますかの選択肢") or ["そのまま", "戻す"]
    for d in decisions:
        did = d.get("id")
        knob_info, undo = d.get("knob"), d.get("undo")
        if not did or did in led["判断"] or not (knob_info or undo):
            continue
        day = _day_of(d, today)
        if day > today:
            continue
        ans = answers.get(did)
        age = (today - day).days
        choices = d.get("choices") or []
        if knob_info:
            if ans:
                go, why = ans.get("choice") == (choices[0] if choices else None), "答え " + str(ans.get("choice"))
            elif knob_info.get("自動") and today > day:
                go, why = True, "自動(下げる向き)"
            elif age >= close_days:
                led["判断"][did] = {"状態": CLOSED_UNANSWERED[0], "日": today.isoformat()}
                notes.append(f"{did}: 答えが無いまま {age} 日たったので閉じました(変えていません)")
                continue
            else:
                continue
            if not go:
                led["判断"][did] = {"状態": "変えない", "日": today.isoformat(), "答え": ans.get("choice") if ans else None}
                notes.append(f"{did}: {why}なので変えません")
                continue
            knob = knob_by_name(spec, knob_info.get("つまみ"))
            if knob is None:
                led["判断"][did] = {"状態": "表に無い", "日": today.isoformat()}
                notes.append(f"{did}: つまみ {knob_info.get('つまみ')} が表に無いので書きません(Claude への判断)")
                continue
            if studied:
                notes.append(f"{did}: 今日はもう学んだので、次の朝に書きます({why})")
                continue
            before = current(knob, led)
            after = stepped(knob, before, int(knob_info.get("向き", 0)), knob_info.get("日の種類"))
            if after is None:
                led["判断"][did] = {"状態": "端", "日": today.isoformat()}
                notes.append(f"{did}: {knob['名前']} は端なので、これ以上は変えません")
                continue
            led["値"][knob["名前"]] = after
            rec = {"at": now, "日": today.isoformat(), "判断": did, "つまみ": knob["名前"], "前": before, "後": after,
                   "どうして": why}
            led["記録"].append(rec)
            led["判断"][did] = {"状態": "書いた", "日": today.isoformat()}
            notes.append(f"{did}: {knob['名前']} {change_text(before, after)}({why})")
            new_decs.append({
                "id": UNDO_PREFIX + did, "asked_at": now,
                "question": f"戻しますか:{knob['名前']} {change_text(before, after)}",
                "detail": (f"{today.month}/{today.day} の朝に PC が書きました({why})。"
                           f"「{undo_choices[-1]}」を押すと、次の朝 4:30(まだ学んでいない時)に前の値へ戻します。"
                           f"{close_days} 日押さなければ「{undo_choices[0]}」として閉じます。"),
                "choices": list(undo_choices), "allow_note": True,
                "undo": {"日": today.isoformat(), "判断": did, "つまみ": knob["名前"], "前": before, "後": after}})
        else:
            if ans and ans.get("choice") == undo_choices[-1]:
                knob = knob_by_name(spec, undo.get("つまみ"))
                if knob is None:
                    led["判断"][did] = {"状態": "表に無い", "日": today.isoformat()}
                    notes.append(f"{did}: つまみ {undo.get('つまみ')} が表に無いので戻せません(Claude への判断)")
                    continue
                if studied:
                    notes.append(f"{did}: 今日はもう学んだので、次の朝に戻します")
                    continue
                before = current(knob, led)
                back = undo.get("前")
                if isinstance(before, dict):
                    # その記録で変わった種類だけを戻す(後の別の判断で変えた種類は残す。見直しの 3)
                    moved = undo.get("後") if isinstance(undo.get("後"), dict) else {}
                    after = dict(before)
                    after.update({k: v for k, v in (back or {}).items() if k in before and moved.get(k, v) != v})
                else:
                    after = back
                after = current(knob, {"値": {knob["名前"]: after}})  # 段に無い値は段へ寄せる
                led["値"][knob["名前"]] = after
                led["記録"].append({"at": now, "日": today.isoformat(), "判断": did, "つまみ": knob["名前"],
                                    "前": before, "後": after, "どうして": "戻す"})
                led["判断"][did] = {"状態": "戻した", "日": today.isoformat()}
                notes.append(f"{did}: {knob['名前']} を戻しました {change_text(before, after)}")
            elif ans:
                led["判断"][did] = {"状態": "そのまま", "日": today.isoformat()}
                notes.append(f"{did}: そのままにします")
            elif age >= close_days:
                led["判断"][did] = {"状態": CLOSED_UNANSWERED[1], "日": today.isoformat()}
                notes.append(f"{did}: 答えが無いまま {age} 日たったので、そのままで閉じました")
    return led, notes, new_decs


def inject(spec: dict, led: dict, kinds: list, rows: list, skip: set = ()) -> tuple:
    """表の presets の行に、つまみの今日の値を足した並び(と記録の行)"""
    rows = copy.deepcopy(rows)
    notes = []
    for knob in spec.get("つまみ") or []:
        if knob["名前"] in skip:
            continue
        v = today_value(spec, knob, current(knob, led), kinds)
        if v is None:
            notes.append(f"{knob['名前']}: 今日の日の種類 {kinds} が段に無いので書きません")
            continue
        row = next((r for r in rows if r["name"] == knob["プリセット"]), None)
        if row is None:
            row = {"name": knob["プリセット"], "set": {}}
            rows.append(row)
        row.setdefault("set", {})[knob["道"]] = v
    return rows, notes


# ---- コレクションを見る(読むだけ) ----

def studied_today(col, today: dt.date, now: dt.datetime = None) -> int:
    """今日の答え(00 の外の学習の記録)の数。写しの過去の日なら、その日の終わりまで"""
    rollover = int(col.get_config("rollover", 4) or 4)
    start = dt.datetime.combine(today, dt.time(rollover))
    end = start + dt.timedelta(days=1)
    now = now or dt.datetime.now()
    end = min(end, now) if start <= now else end
    ms = lambda x: int(x.timestamp() * 1000)  # noqa: E731
    zero = [d.id for d in col.decks.all_names_and_ids() if d.name.split("::")[0].startswith("00 ")]
    q = ",".join(str(i) for i in zero) or "-1"  # 00 の行が無い時:"0" だと odid = 0(ふつうのカード)まで外れて 0 件になる
    return col.db.scalar(f"select count() from revlog r join cards c on c.id = r.cid where r.id >= ? and r.id < ? "
                         f"and c.did not in ({q}) and c.odid not in ({q})", ms(start), ms(end))


def shared_decks(col, knob: dict) -> list:
    """つまみのプリセットを使っている、行の外のデッキの名前(あれば書かない)"""
    conf = next((c for c in col.decks.all_config() if c["name"] == knob["プリセット"]), None)
    if conf is None:
        return []
    return [d["name"] for d in col.decks.all() if not d.get("dyn") and d.get("conf") == conf["id"]
            and not d["name"].split("::")[0].startswith(str(knob["行"]) + " ")]


# ---- 予定カードの下の行 ----

def mark_written(spec: dict, led: dict, start: int, kinds: list, skip: set = ()) -> None:
    """今回の朝に足した記録(led["記録"][start:])に「書いた」を付ける。
    True = 今日の値が変わったので今朝 Anki へ書いた / False = 帳面だけ(今日の日の種類の値は同じ・書かないつまみ)。
    呼ぶのは書いて確かめて送れた後(または変える物が無い時)だけ = True は本当に書いた時だけ(見直しの 2)"""
    for r in led["記録"][start:]:
        knob = knob_by_name(spec, r.get("つまみ"))
        if knob is None or knob["名前"] in skip:
            r["書いた"] = False
            continue
        a, b = today_value(spec, knob, r.get("後"), kinds), today_value(spec, knob, r.get("前"), kinds)
        r["書いた"] = a is not None and a != b


def set_morning_notes(led: dict, today: dt.date, lines: list) -> None:
    """予定カードに出す今朝の知らせ(学んだので書かなかった・プリセットが無くて飛ばした)。毎回入れ替える"""
    led["朝の知らせ"] = {"日": today.isoformat(), "行": list(lines)}


def board_lines(today: dt.date, data_dir: str = None) -> list:
    try:
        spec = load_spec()
        led = load_ledger(paths(data_dir or common.DATA_DIR)["ledger"])
    except common.CoachStop:
        return []
    days = int(spec.get("変えた知らせを出す日", 7))
    out = []
    morning = led.get("朝の知らせ")
    if isinstance(morning, dict) and morning.get("日") == today.isoformat():
        out += [str(x) for x in morning.get("行") or []]
    for r in led["記録"]:
        try:
            d = dt.date.fromisoformat(r["日"])
        except (KeyError, ValueError):
            continue
        if 0 <= (today - d).days < days:
            back = r.get("どうして") == "戻す"
            if r.get("書いた") is False:  # 帳面だけ動いた(今日の値は同じ)= Anki へはその日の種類の朝に書く
                verb = "帳面だけ戻しました" if back else "帳面だけ変えました"
                tail = "(Anki へは、その日の種類の朝に書きます)"
            else:
                verb = "戻しました" if back else "変えました"
                tail = "" if back else "(戻すなら予定と判断の画面で)"
            out.append(f"{verb}:{r['つまみ']} {change_text(r['前'], r['後'])}{tail}")
    return out
