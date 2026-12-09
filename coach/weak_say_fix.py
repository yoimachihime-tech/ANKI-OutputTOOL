"""03 の弱点の型「母艦 弱点 v1」の、古い形の「場面で言う」の面を、決まった 1 文の形に書き直す(1 回きり)。

2026-12-09 のユーザーの頼み:「型 + 日替わりのお題 + 自分の 1 文を声に出す」は答えがぶれる → 「型 + 日本語の 1 文 →
決まった英文 1 つ」に(設計書「03 弱点の面「場面で言う」を決まった 1 文に」)。新しく作る面は weak_type._say が
この形で描く。この台本は、前の形で作った面(表にお題の並び class="topics" がある面)だけを直す。

- AI(Gemini。鍵は weak_make と同じ config.json)に、全部の面をまとめて 1 回で pattern・ja・answer・checks を作らせる。
  answer はなるべく今の音声の文のまま(音声を作り直さない)。
- 機械の関所(weak_gates.check_face・ほかの面の文との K4)→ K3(AI に表だけ解かせ、答えと同じ英文か。まとめて 1 回)
  → 落ちた面だけ作り直し 1 回 → その面だけ K3 1 回。呼び出しは最大 4 回。まだ落ちる面は書かずに残し記録に出す。
- 書く欄はその面の FnFront・FnBack・FnSay だけ。答えが今の音声の文と同じなら FnSay は触らない。違えば新しい英文に
  取り込みと同じ部品(tts_core.generate_tts_for_collection)で音声を付ける。

既定は下見(AI は呼ばない)。--apply で AI → 同期 → 書く前の写し → 書く → 確かめ → 音声の同期 → 同期 → 送っていない行 0。
確かめ・同期で止まったら書く前の写しへ戻す(weak_open と同じ形)。--col は写しの試し(同期しない・記録はその写しの
フォルダの coach.log)。--no-audio は試し用(音声を付けない)。--config は config.json の場所(写しのリポジトリから回す時)。
全同期の印(scm)・col の usn・カードには触らない。
"""
import argparse
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import weak_gates as g  # noqa: E402
import weak_make as wm  # noqa: E402
import weak_type as wt  # noqa: E402

PROMPT = os.path.join(HERE, "prompts", "weak_say_fix.txt")
OLD_MARK = 'class="topics"'  # 前の形(日替わりのお題)の表にだけある印
FORM = "say"
MAX_CALLS = 4
SOUND_RE = re.compile(r"\[sound:[^\]]*\]")
TAG_RE = re.compile(r"<[^>]+>")
BATCH_NOTE = ("\n\n(この頼みでは、面ごとに「## 番号 n」が付いています。faces は配列にして、要素ごとに index(その番号)と"
              "上の欄を入れてください。)")
CARD_COLS = "id, nid, did, ord, type, queue, due, ivl, factor, reps, lapses, left, odue, odid, flags, data"


def plain(h: str) -> str:
    """欄の HTML を素の文字に(音声の印・タグを外す)。"""
    t = SOUND_RE.sub(" ", h or "")
    t = TAG_RE.sub(" ", t.replace("<br>", " "))
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def parse_old(front: str, back: str, say: str) -> dict:
    """前の形の面(型・お題・見本・チェック)を読む。見本の 1 つ目は FnSay(音声の文)。"""
    m = re.search(r"型:(.*?)</div>", front or "", re.S)
    ul = re.search(r'<ul class="topics">(.*?)</ul>', front or "", re.S)
    topics = [plain(x) for x in re.findall(r"<li>(.*?)</li>", ul.group(1) if ul else "", re.S)]
    samples = [plain(say)] + [plain(x) for x in re.findall(r'<div class="en">(.*?)</div>', back or "", re.S)]
    ck = re.search(r'<ul class="check">(.*?)</ul>', back or "", re.S)
    checks = [plain(x) for x in re.findall(r"<li>(.*?)</li>", ck.group(1) if ck else "", re.S)]
    return {"pattern": plain(m.group(1)) if m else "", "topics": [t for t in topics if t],
            "samples": [s for s in samples if s], "checks": [c for c in checks if c]}


def targets(col) -> list:
    """直す面(前の形の場面で言う)。[{nid, n, key, kind, why, old, say_html, others, card}]"""
    m = col.models.by_name(wt.MODEL_NAME)
    if not m:
        return []
    names = [f["name"] for f in m["flds"]]
    out = []
    for nid, flds in col.db.all("select id, flds from notes where mid = ? order by id", m["id"]):
        v = dict(zip(names, flds.split("\x1f")))
        for n in range(1, wt.N_FACES + 1):
            front = v.get(f"F{n}Front", "")
            if wt.face_form(v, n) != FORM or OLD_MARK not in front:
                continue
            others = [plain(v.get(f"F{k}Say", "")) for k in range(1, wt.N_FACES + 1) if k != n and v.get(f"F{k}Say")]
            card = col.db.first("select id, type, queue, reps from cards where nid = ? and ord = ?", nid, n - 1)
            out.append({"nid": nid, "n": n, "key": plain(v.get("Key", "")), "kind": plain(v.get("Kind", "")),
                        "why": plain(v.get("Why", "")), "old": parse_old(front, v.get(f"F{n}Back", ""), v.get(f"F{n}Say", "")),
                        "say_html": v.get(f"F{n}Say", ""), "others": [o for o in others if o],
                        "card": {"id": card[0], "type": card[1], "queue": card[2], "reps": card[3]} if card else None})
    return out


# ---------------------------------------------------------------------------
# AI で作る・関所
# ---------------------------------------------------------------------------
def items_text(ts: list, idx: list, faces: dict = None) -> str:
    out = []
    for i in idx:
        t = ts[i - 1]
        o = t["old"]
        lines = [f"## 番号 {i}", f"Key: {t['key']}", f"種類: {t['kind']}", f"なぜ間違えやすいか: {t['why'] or 'なし'}",
                 f"今の型: {o['pattern']}", "今の見本(1 つ目が今の音声の文): " + " / ".join(o["samples"]),
                 "今のお題: " + " / ".join(o["topics"]), "ほかの面の文: " + (" / ".join(t["others"]) or "なし")]
        f = (faces or {}).get(i)
        if f:
            lines.append(f"前の案: 型 {f['pattern']} / 日本語 {f['ja']} / 英文 {f['answer']}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def _array_schema(props: dict) -> dict:
    item = {"type": "OBJECT", "properties": dict({"index": {"type": "INTEGER"}}, **props),
            "required": ["index"] + list(props)}
    return {"type": "OBJECT", "properties": {"faces": {"type": "ARRAY", "items": item}}, "required": ["faces"]}


def make_schema() -> dict:
    return _array_schema(wm.FORM_SCHEMAS[FORM])


def solve_schema() -> dict:
    return _array_schema(wm.SOLVE_FACE)


def _by_index(raw: dict) -> dict:
    out = {}
    for x in raw.get("faces") or [] if isinstance(raw, dict) else []:
        if isinstance(x, dict):
            try:
                out.setdefault(int(x.get("index")), x)
            except (TypeError, ValueError):
                continue
    return out


def machine_problems(face, t: dict) -> list:
    if face is None:
        return ["形が崩れている(欄が足りない)"]
    try:
        why = g.check_face(face)
        wt.FORMS[FORM](face)
    except (KeyError, ValueError, TypeError, IndexError) as e:
        return [f"形が崩れている({e})"]
    if any(g._similar(face["answer"], o) for o in t["others"]):
        why.append("K4 ほかの面と同じ文")
    return why


def make(ts, idx, call, key, model, table, problems=None, faces=None) -> dict:
    text = wm._prompt(PROMPT, face_spec=table["forms"][FORM], items=items_text(ts, idx, faces),
                      problems="\n".join(f"- 番号 {i}: {' / '.join(problems[i])}" for i in idx) if problems else "なし")
    raw = wm._parse(call(text, key, model, response_schema=make_schema()))
    got = _by_index(raw)
    return {i: wm.normalize_face(FORM, got.get(i), str(ts[i - 1]["nid"])) for i in idx}


def solve(ts, faces: dict, idx, call, key, model, table) -> tuple:
    """K3 をまとめて 1 回。({番号: [理由]}, [判定できなかった番号])。呼ぶ段の失敗(上限・回線)はそのまま投げる。"""
    text = wm._prompt(os.path.join(HERE, table["solve"]["prompt"]),
                      faces="\n\n".join(f"## 番号 {i}\n" + wm.solve_text(faces[i]) for i in idx)) + BATCH_NOTE
    try:
        raw = wm._parse(call(text, key, model, response_schema=solve_schema()))
    except Exception as e:  # noqa: BLE001
        import gemini_client as gc
        if isinstance(e, ValueError) or (isinstance(e, gc.GeminiClientError) and not isinstance(e, gc.GeminiCallError)):
            return {}, list(idx)  # 答えが読めない = 落とさない(weak_make の K3 と同じ)
        raise
    got = _by_index(raw)
    probs, unjudged = {}, []
    for i in idx:
        why = wm.judge_solved(faces[i], got.get(i))
        if why is None:
            unjudged.append(i)
        elif why:
            probs[i] = why
    return probs, unjudged


UNJUDGED = "K3 の判定なし(答えがぶれないか確かめられないので、この台本では書かない)"


def fix_faces(ts: list, call, key: str, model: str, table: dict, fixed: dict = None) -> tuple:
    """({番号: 面}, 記録 {calls, k3_fails, redone, dropped: {番号: 理由}, unjudged})。番号は 1 から。

    fixed = {番号: 面の欄}:手で決めた面(12/9 ユーザーの選び「日本語に条件を手で足す」)。AI で作らず、関所と K3 だけ通す。
    K3 で落ちても作り直さない(手で決めた物を AI に変えさせない)。
    K3 の判定なし(答えが読めない)の面は書かない(12/9 置く前の見直し 3:何度でも回せる台本なので、確かめられない物は残す)。
    """
    if FORM not in (table.get("solve") or {}).get("forms", []):
        raise wm.SetupError("kinds.json の solve.forms に say がありません(場面で言うは K3 にかける決まり)")
    fixed = fixed or {}
    idx = list(range(1, len(ts) + 1))
    log = {"calls": 0, "k3_fails": {}, "redone": [], "dropped": {}, "unjudged": []}
    by_ai = [i for i in idx if i not in fixed]
    faces = {}
    if by_ai:
        faces = make(ts, by_ai, call, key, model, table)
        log["calls"] += 1
    for i, f in fixed.items():
        faces[i] = wm.normalize_face(FORM, dict(f), str(ts[i - 1]["nid"]))
    probs = {i: machine_problems(faces[i], ts[i - 1]) for i in idx}
    todo = [i for i in idx if not probs[i]]
    if todo:
        k3, unj = solve(ts, faces, todo, call, key, model, table)
        log["calls"] += 1
        log["unjudged"] += unj
        log["k3_fails"].update(k3)
        for i, rs in k3.items():
            probs[i] = rs
        for i in unj:
            probs[i] = [UNJUDGED]
    bad = [i for i in idx if probs[i] and i not in fixed]
    if bad:
        log["redone"] = list(bad)
        try:
            again = make(ts, bad, call, key, model, table, problems=probs,
                         faces={i: faces[i] for i in bad if faces[i]})
        except ValueError:
            again = {}
        log["calls"] += 1
        for i in bad:
            faces[i] = again.get(i)
            probs[i] = machine_problems(faces[i], ts[i - 1])
        todo = [i for i in bad if not probs[i]]
        if todo:
            k3, unj = solve(ts, faces, todo, call, key, model, table)
            log["calls"] += 1
            log["unjudged"] += unj
            for i, rs in k3.items():
                probs[i] = rs
            for i in unj:
                probs[i] = [UNJUDGED]
    for i in idx:
        if probs[i]:
            log["dropped"][i] = probs[i]
    assert log["calls"] <= MAX_CALLS
    return {i: faces[i] for i in idx if not probs[i]}, log


# ---------------------------------------------------------------------------
# 書く・確かめ
# ---------------------------------------------------------------------------
def snapshot(col) -> dict:
    return {"totals": (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                       col.db.scalar("select scm from col"), col.db.scalar("select usn from col")),
            "cards": {r[0]: tuple(r) for r in col.db.all(f"select {CARD_COLS} from cards")},
            "notes": {nid: flds.split("\x1f") for nid, flds in col.db.all("select id, flds from notes")}}


def write(col, ts: list, faces: dict) -> tuple:
    """面を書く。({nid: {書いた欄の番号}}, [(nid, 音声を付ける欄の番号)])"""
    names = [f["name"] for f in col.models.by_name(wt.MODEL_NAME)["flds"]]
    written, audio = {}, []
    for i, face in sorted(faces.items()):
        t = ts[i - 1]
        n = t["n"]
        front, back, say = wt.FORMS[FORM](face)
        note = col.get_note(t["nid"])
        note[f"F{n}Front"], note[f"F{n}Back"] = front, back
        idx = {names.index(f"F{n}Front"), names.index(f"F{n}Back")}
        if plain(t["say_html"]) != say:  # 答えが今の音声の文と違う = 新しい英文と音声
            note[f"F{n}Say"] = html.escape(say)
            idx.add(names.index(f"F{n}Say"))
            audio.append((t["nid"], names.index(f"F{n}Say")))
        col.update_note(note)
        written.setdefault(t["nid"], set()).update(idx)
    return written, audio


def add_audio(col, todo: list, cfg: dict) -> int:
    """取り込みと同じ部品・今の TTS の設定で、FnSay に音声を付ける(capture.add_audio と同じ値の渡し方)。"""
    import tts_core
    if not todo:
        return 0
    voice = cfg.get("voice", "")
    api_key = tts_core.tts_api_key_for_voice(voice, cfg)
    if not api_key:
        raise common.CoachStop("音声の API キーがありません(config.json)")
    res = tts_core.generate_tts_for_collection(
        col, wt.MODEL_NAME, todo, api_key=api_key, voice=voice, lang=cfg.get("language_code", "en-US"),
        gap_seconds=float(cfg.get("sentence_gap") or 0), bitrate=int(cfg.get("mp3_bitrate") or 64),
        per_sentence=bool(cfg.get("per_sentence_tags")), force_regen=False,
        volume_gain_db=float(cfg.get("volume_gain_db") or 0),
        source_transform=tts_core.default_source_transform(wt.MODEL_NAME, bool(cfg.get("exclude_japanese_sentences"))),
        log=lambda m: None)
    return res.processed


def check(col, before: dict, ts: list, faces: dict, written: dict, audio: list, with_audio: bool) -> list:
    after = snapshot(col)
    p = []
    if after["totals"] != before["totals"]:
        p.append(f"数(カード・ノート・記録・全同期の印・col の usn)が {before['totals']} のはずが {after['totals']}")
    if after["cards"] != before["cards"]:
        moved = [c for c in set(before["cards"]) | set(after["cards"]) if before["cards"].get(c) != after["cards"].get(c)]
        p.append(f"カードの id・学習の欄が変わった: {len(moved)} 枚")
    for nid, flds in after["notes"].items():
        old = before["notes"].get(nid)
        diff = {k for k, (a, b) in enumerate(zip(old or [], flds)) if a != b} if old and len(old) == len(flds) else {-1}
        if diff and not diff <= written.get(nid, set()):
            p.append(f"ノート {nid} の書いてはいけない欄が変わった: {sorted(diff - written.get(nid, set()))}")
    names = [f["name"] for f in col.models.by_name(wt.MODEL_NAME)["flds"]]
    for i in faces:
        t = ts[i - 1]
        v = dict(zip(names, after["notes"][t["nid"]]))
        if OLD_MARK in v[f"F{t['n']}Front"] or wt.face_form(v, t["n"]) != FORM:
            p.append(f"ノート {t['nid']} の面 {t['n']} が新しい形の場面で言うになっていない")
    if with_audio:
        for nid, k in audio:
            if "[sound:" not in after["notes"][nid][k]:
                p.append(f"ノート {nid} の欄 {k} に音声が無い")
    left = {(t["nid"], t["n"]) for t in targets(col)}
    want = {(ts[i - 1]["nid"], ts[i - 1]["n"]) for i in range(1, len(ts) + 1) if i not in faces}
    if left != want:
        p.append(f"直したはずの面が残っている: {sorted(left - want)}")
    return p


def describe(t: dict, face=None) -> str:
    o = t["old"]
    card = t["card"]
    st = "カード無し(未開)" if not card else f"カード type {card['type']}・queue {card['queue']}・答え {card['reps']} 回"
    head = f"ノート {t['nid']} の面 {t['n']}「{t['key']}」({st})"
    before = f"前: 型 {o['pattern']} / お題 {len(o['topics'])} 個(1 つ目「{(o['topics'] or [''])[0]}」)/ 音声の文 {(o['samples'] or [''])[0]}"
    if face is None:
        return head + "\n    " + before
    return (head + "\n    " + before + f"\n    後: 型 {face['pattern']} / 日本語 {face['ja']} / 英文 {face['answer']}"
            f" / チェック {' / '.join(face['checks'])}")


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col", help="写しのコレクション(同期しない・記録はその写しのフォルダへ)")
    ap.add_argument("--no-audio", action="store_true", help="試し用: 音声を付けない")
    ap.add_argument("--config", help="config.json の場所(既定はこのリポジトリの config.json)")
    ap.add_argument("--out", help="試し用: 前と後を JSON に書く場所")
    ap.add_argument("--fixed", help="手で決めた面の表(JSON の配列 [{nid, n, pattern, ja, answer, checks}])。"
                                    "私的な文なのでリポジトリの外に置く")
    args = ap.parse_args()
    import tts_core
    import gemini_client
    if args.config:
        tts_core.CONFIG_PATH = args.config
    if args.no_audio and not args.col:
        common.fail("--no-audio は写し(--col)の時だけ")
    if args.col:
        here = os.path.dirname(os.path.abspath(args.col))
        common.DATA_DIR, common.LOG_PATH = here, os.path.join(here, "coach.log")  # 本物の coach.log に書かない
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        ts = targets(col)
        common.log(f"03 の場面で言うを決まった 1 文に: 直す面 {len(ts)}")
        for t in ts:
            common.log("  " + describe(t))
        if not ts:
            return
        if not args.apply:
            common.log("下見だけです(--apply で AI を呼んで書きます)")
            return
        try:
            table = wm.check_setup()
            wm._read(PROMPT)
        except wm.SetupError as e:
            raise common.CoachStop(str(e))
        cfg = tts_core.load_config()
        gemini_client.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gemini_client.DEFAULT_FALLBACK_MODEL)
        if not args.no_audio and not tts_core.tts_api_key_for_voice(cfg.get("voice", ""), cfg):
            raise common.CoachStop("音声の API キーがありません(config.json)。AI を呼ぶ前に止めました")
        key, model = cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest"
        if not key:
            raise common.CoachStop("Gemini の API キーがありません(config.json)")
        fixed = {}
        if args.fixed:
            with open(args.fixed, encoding="utf-8-sig") as f:
                rows = json.load(f)
            where = {(t["nid"], t["n"]): i for i, t in enumerate(ts, 1)}
            for r in rows:
                i = where.get((int(r["nid"]), int(r["n"])))
                if i is None:
                    common.log(f"  手で決めた面: 直す面に無いので使いません: {r.get('nid')} 面 {r.get('n')}")
                    continue
                fixed[i] = {k: r[k] for k in ("pattern", "ja", "answer", "checks")}
            common.log(f"  手で決めた面 {len(fixed)}(AI で作らず、関所と K3 だけ通す)")
        try:
            faces, info = fix_faces(ts, wm._default_call, key, model, table, fixed)
        except wm.SetupError as e:
            raise common.CoachStop(str(e))
        common.log(f"  AI の呼び出し {info['calls']} 回・K3 で落ちた面 {len(info['k3_fails'])}・作り直し {len(info['redone'])}・"
                   f"書かずに残す面 {len(info['dropped'])}・K3 判定なし {len(info['unjudged'])}")
        for i, rs in sorted(info["k3_fails"].items()):
            common.log(f"  K3(1 回目)番号 {i}: {' / '.join(rs)}")
        for i, rs in sorted(info["dropped"].items()):
            common.log(f"  書かずに残す: {describe(ts[i - 1])} / 理由 {' / '.join(rs)}")
        for i, face in sorted(faces.items()):
            common.log("  " + describe(ts[i - 1], face))
        if args.out:
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump({"targets": ts, "faces": {str(i): fc for i, fc in faces.items()},
                           "info": {k: (v if not isinstance(v, dict) else {str(a): b for a, b in v.items()})
                                    for k, v in info.items()}}, f, ensure_ascii=False, indent=1)
        if not faces:
            common.log("書く面はありません")
            return
        before = snapshot(col)
        if auth:
            col, dst = common.backup(col, "before_weak_say_fix")
        try:
            written, audio = write(col, ts, faces)
            if audio and not args.no_audio:
                common.log(f"  音声: {add_audio(col, audio, cfg)} 欄")
            problems = check(col, before, ts, faces, written, audio, with_audio=not args.no_audio)
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        if auth:
            try:
                if audio:
                    common.sync_media(col, auth)  # 音声を先に(取り込みと同じ順)
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            left = common.unsent(col)
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った")
        common.log(f"03 の場面で言うを決まった 1 文にしました: {len(faces)} 面・新しい音声 {len(audio)} 欄"
                   + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
