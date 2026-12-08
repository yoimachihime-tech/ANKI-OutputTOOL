"""取り込み(案ア):Google フォームの回答を、夜にカードにして AnkiWeb へ送る(2026-12-08 のユーザーの決め)。

設計は coach/DESIGN.md の「取り込み」。
- フォームの回答のタブ(config.json の capture_form.sheet_name)の、「カード化」の列が空の行を読む。
- 種類(単語 / 表現 / 英文 / 文法の質問 / Tips)ごとに、今ある部品でカードを作る。
- カードは「03 すきま・自分の弱点::00 あなたが追加」に入れ、札「あなたが追加::<日付>」を付ける。
- 音声を付け、写しに取り込み、AnkiWeb へ送る。送れた後に「カード化」の列へ「済み」と書く。
- どの種類を 03 の新しい型「母艦 弱点 v1」で作るかは表 kinds.json の routes(weak_make.py。2026-12-08 夜)。

1 行ごとに、作った中身を %LOCALAPPDATA%\\AnkiCoach\\capture_state.json に残す。途中で止まっても、
次の回は AI を呼び直さずに続きから進む(料金と上限のむだを防ぐ)。

既定は下見(写しのコピーに取り込んで数えるだけ。シートには書かない・送らない)。
--apply で本物に取り込んで送る。--rows-json <file> で、シートの代わりに試しの行を読む(試し用)。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import common  # noqa: E402

CAPTURE_DECK = "03 すきま・自分の弱点::00 あなたが追加"
CAPTURE_DECK_ID = 1796700000111  # 01 物語のデッキ(…101)と別の値にする
TIPS_MODEL_ID = 1796700000010
TIPS_MODEL_NAME = "母艦 Tips v1"
STATE_PATH = os.path.join(common.DATA_DIR, "capture_state.json")
STATUS_HEADER = "カード化"
MAX_FAILS = 3
MAX_WAIT_NIGHTS = 7  # 同じ行が「待ち」を起こし続けたら止める晩の数(見直し 30)
STOP_AFTER_APPEND = ("止め: 添削結果への追記の後で止まりました。添削結果の表にこの英文が入っていないか確かめ、"
                     "この印を消すとやり直します。")
KINDS = ("単語", "表現", "英文", "文法の質問", "Tips")
# 音声を付ける欄(名前で決める。新しい型が来てもこの規則で拾う)
TTS_FIELD_NAMES = {"Answer", "Example", "English"}
TTS_FIELD_RE = re.compile(r"^I\d+Ex\d+EN$")
TTS_FIELD_SUFFIX = "Say"  # 03 の弱点の型(母艦 弱点 v1)の読み上げる欄 F1Say〜F4Say(裏にだけある = K5)


def is_tts_field(name: str) -> bool:
    return name in TTS_FIELD_NAMES or bool(TTS_FIELD_RE.match(name)) or name.endswith(TTS_FIELD_SUFFIX)


# ---------------------------------------------------------------------------
# 帳面(1 行ごとの状態)
# ---------------------------------------------------------------------------
def load_state() -> dict:
    import json_store
    data = json_store.read_json(STATE_PATH, {})
    return data if isinstance(data, dict) else {}


def save_state(state: dict) -> None:
    import json_store
    os.makedirs(common.DATA_DIR, exist_ok=True)
    json_store.write_json(STATE_PATH, state)


def row_key(row: dict) -> str:
    """行を見分ける鍵(送った時刻 + 中身)。シートの並びが変わっても同じ行を指す。"""
    raw = "\x1f".join([row.get("timestamp", ""), row.get("kind", ""), row.get("text", ""), row.get("context", "")])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# シート(フォームの回答のタブ)
# ---------------------------------------------------------------------------
HEADER_ALIASES = {
    "timestamp": ("タイムスタンプ", "Timestamp"),
    "kind": ("種類",),
    "text": ("本文",),
    "context": ("文脈・メモ", "文脈", "メモ"),
    "source": ("出どころ",),
    "status": (STATUS_HEADER,),
}


def _col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class FormSheet:
    def __init__(self, cfg: dict):
        import sheets_writer
        cred = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")
        if not cred:
            raise common.CoachStop("環境変数 SHEETS_WRITER_CREDENTIALS がありません")
        form = cfg.get("capture_form") or {}
        self.spreadsheet_id = form.get("spreadsheet_id") or cfg.get("sheets_spreadsheet_id", "")
        self.sheet_name = form.get("sheet_name", "")
        if not self.spreadsheet_id or not self.sheet_name:
            raise common.CoachStop("config.json の capture_form.sheet_name(フォームの回答のタブ)がありません")
        self.service = sheets_writer._get_service(cred)

    def _values(self) -> list:
        res = self.service.spreadsheets().values().get(
            spreadsheetId=self.spreadsheet_id, range=f"'{self.sheet_name}'").execute()
        return res.get("values", [])

    def read_rows(self, write_header: bool = True) -> list:
        """write_header=False(下見)では、「カード化」の列が無くても見出しを書かない(下見はシートに書かない)。"""
        values = self._values()
        if not values:
            return []
        headers = values[0]
        idx = {}
        for key, names in HEADER_ALIASES.items():
            for n in names:
                if n in headers:
                    idx[key] = headers.index(n)
                    break
        for need in ("kind", "text"):
            if need not in idx:
                raise common.CoachStop(f"フォームの回答のタブに「{HEADER_ALIASES[need][0]}」の列がありません: {headers}")
        if "status" not in idx:
            idx["status"] = len(headers)
            if write_header:
                self._write_cell(0, idx["status"], STATUS_HEADER)
        self.idx = idx
        rows = []
        for n, raw in enumerate(values[1:], start=1):
            cell = lambda k: (raw[idx[k]] if k in idx and idx[k] < len(raw) else "").strip()  # noqa: E731
            if not cell("text") and not cell("kind"):
                continue
            rows.append({"sheet_row": n, "timestamp": cell("timestamp"), "kind": cell("kind"),
                         "text": cell("text"), "context": cell("context"), "source": cell("source"),
                         "status": cell("status")})
        return rows

    def _write_cell(self, row0: int, col0: int, value: str) -> None:
        rng = f"'{self.sheet_name}'!{_col_letter(col0)}{row0 + 1}"
        self.service.spreadsheets().values().update(
            spreadsheetId=self.spreadsheet_id, range=rng, valueInputOption="RAW",
            body={"values": [[value]]}).execute()

    def write_status(self, rows_by_key: dict) -> int:
        """行を鍵で探し直してから書く(読んだ後に行が増えても、別の行に書かない)。
        全部の行を 1 回の呼び出しで書く(途中で止まって一部の行だけ書かれるのを防ぐ。見直し 22)。"""
        if not rows_by_key:
            return 0
        current = {row_key(r): r for r in self.read_rows()}
        data = []
        for key, text in rows_by_key.items():
            r = current.get(key)
            if r:
                rng = f"'{self.sheet_name}'!{_col_letter(self.idx['status'])}{r['sheet_row'] + 1}"
                data.append({"range": rng, "values": [[text]]})
        if data:
            self.service.spreadsheets().values().batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={"valueInputOption": "RAW", "data": data}).execute()
        return len(data)


# ---------------------------------------------------------------------------
# 種類ごとに中身を作る(AI を呼ぶ)
# ---------------------------------------------------------------------------
def correction_to_raw_row(c: dict, row_id: str) -> dict:
    """添削の結果を、sheets_reader.fetch_pending_rows の行の形にする(DailyConversation のカード用)。"""
    def to_int(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None
    sim = c.get("similar_expressions") or []
    return {"id": row_id, "original": c.get("original", ""), "corrected": c.get("corrected", ""),
            "explanation": c.get("explanation", ""), "category": c.get("category", ""),
            "similar_en_list": [s.get("expression", "") for s in sim if s.get("expression")],
            "similar_ja_list": [s.get("note", "") for s in sim if s.get("note")],
            "grammar_score": to_int(c.get("grammar_score")),
            "naturalness_score": to_int(c.get("naturalness_score")),
            "comprehensibility_score": to_int(c.get("comprehensibility_score")),
            "score_comment": c.get("score_comment", "")}


def is_call_error(e: BaseException) -> bool:
    """行の中身ではなく、呼ぶ所(AI の上限・キー・混雑・回線・シート)の失敗か(見直し 21)。
    こちらは行の失敗に数えない = 3 晩の「止め」にしない。中身の失敗(AI の答えが壊れている・
    作れなかった)だけを数える。種類で見分けるので、新しい失敗の文が出てもコードを直さずに済む。"""
    import gemini_client
    if isinstance(e, (gemini_client.GeminiCallError, OSError, TimeoutError)):  # URLError も OSError の子
        return True
    try:
        from googleapiclient.errors import HttpError
    except ImportError:
        return False
    return isinstance(e, HttpError)


GROUP_PROMPT = """You group English expressions for flashcards. A learner sent these expressions:
{items}

Put expressions in the same group ONLY when they are closely related and worth studying side by side
(variants of the same phrase, near-synonyms that are easy to confuse, or a contrasting pair).
Unrelated expressions must each be in their own group. If unsure, keep them separate.
Return every number exactly once."""
GROUP_SCHEMA = {"type": "OBJECT", "properties": {"groups": {"type": "ARRAY", "items": {
    "type": "ARRAY", "items": {"type": "INTEGER"}}}}, "required": ["groups"]}


def group_phrases(phrases: list, key: str, model: str) -> list:
    """似た表現だけを同じ組にする(2026-12-08 のユーザーの決め:イ)。返り値は phrases の位置の組のリスト。
    AI の答えが崩れている(番号の抜け・重なり)時は全部別々にする(ユーザーの決め「迷ったら別々」)。
    呼ぶ段の失敗(上限・回線)はそのまま投げる = 行の失敗に数えず、夜をまたいでやり直す。"""
    if len(phrases) < 2:
        return [list(range(len(phrases)))]
    import gemini_client as gc
    text = gc.call_gemini(GROUP_PROMPT.format(items="\n".join(f"{i + 1}. {p}" for i, p in enumerate(phrases))),
                          key, model, response_schema=GROUP_SCHEMA)
    separate = [[i] for i in range(len(phrases))]
    try:
        groups = [[int(n) - 1 for n in g] for g in json.loads(text)["groups"] if g]
    except (ValueError, KeyError, TypeError):
        return separate
    flat = sorted(i for g in groups for i in g)
    if flat != list(range(len(phrases))):
        return separate
    return groups


# ---------------------------------------------------------------------------
# 記録(1 行 1 件の jsonl):小さい直し(S2)と「できた」英文(U1)。2026-12-08 夜
# ---------------------------------------------------------------------------
def read_jsonl(path: str) -> list:
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue  # 途中で切れた行は飛ばす(ほかの行は読む)
            if isinstance(d, dict):
                out.append(d)
    return out


def append_jsonl(path: str, rows: list) -> None:
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def count_slip(original: str, corrected: str, rid: str, apply: bool):
    """小さい直し(weak_gates.fix_kind が small)を記録して数える。
    同じ組(大小を無視)が「数える日数」以内に「カードにする回数」以上なら None(= カードにする)。
    まだなら記録だけの印 {before, after, sentence, count}。小さい直しでなければ None。
    記録は --apply の時だけ書く。同じ (id・組) は二重に書かず、数える時も id ごとに 1 回。"""
    import weak_gates as g
    import weak_open
    if g.fix_kind(original, corrected) != "small":
        return None
    rules = weak_open.load_rules()
    before, after = g.slip_pair(original, corrected)
    path = os.path.join(common.DATA_DIR, rules.get("小さい直しの記録", "small_slips.jsonl"))
    since = _dt.datetime.now() - _dt.timedelta(days=rules.get("小さい直しを数える日数", 60))
    ids = set()
    for r in read_jsonl(path):
        if str(r.get("before", "")).lower() != before or str(r.get("after", "")).lower() != after:
            continue
        try:
            when = _dt.datetime.fromisoformat(str(r.get("at", "")))
        except ValueError:
            continue
        if when >= since:
            ids.add(r.get("id"))
    mine = any(r.get("id") == rid and str(r.get("before", "")).lower() == before
               and str(r.get("after", "")).lower() == after for r in read_jsonl(path))
    if apply and not mine:
        append_jsonl(path, [{"before": before, "after": after, "sentence": original, "corrected": corrected,
                             "at": _now(), "id": rid}])
    ids.add(rid)
    n = len(ids)
    if n >= rules.get("小さい直しをカードにする回数", 2):
        common.log(f"  小さい直し「{before} → {after}」が {n} 回目なのでカードにします")
        return None
    return {"before": before, "after": after, "sentence": original, "count": n}


def write_done_records(records: list, rid: str) -> int:
    """「記録だけ」の行き先(kinds.json の records)へ、送れた後に 1 行 1 件 {文・日時・種類・元の行の id}。
    同じ (id・文) は二重に書かない。書いた数を返す。"""
    import weak_make
    table = weak_make.load_table()
    by_path = {}
    for r in records or []:
        dest = weak_make.record_dest(r.get("to", ""), table)
        if not dest:
            common.log(f"  記録の行き先「{r.get('to')}」が kinds.json に無いので記録しません")
            continue
        by_path.setdefault(os.path.join(common.DATA_DIR, dest["file"]), []).append(r)
    n = 0
    for path, rs in by_path.items():
        seen = {(d.get("id"), d.get("text")) for d in read_jsonl(path)}
        new = []
        for r in rs:
            if (rid, r["text"]) in seen:
                continue
            seen.add((rid, r["text"]))
            new.append({"text": r["text"], "at": _now(), "kind": r.get("kind", ""), "id": rid})
        append_jsonl(path, new)
        n += len(new)
    return n


def weak_render_error(made: dict) -> str:
    """弱点の型の中身が描けるか(組み立ての前に見る。帳面に前の回の中身が残っていた時の守り。見直し S1)。"""
    import weak_type as wt
    for it in made.get("weak") or []:
        try:
            wt.note_fields(it)
        except Exception as e:  # noqa: BLE001 — どんな崩れでもこの行だけの失敗にする
            return f"「{it.get('key', '')}」: {type(e).__name__}: {e}"
    return ""


def weak_mid_problems(col, entries: list) -> list:
    """取り込んだ弱点のノートの型が「母艦 弱点 v1」の MODEL_ID か(同じ名前の別の型が増えたら止める。見直し K)。"""
    import weak_make
    import weak_type as wt
    guids = [it.get("guid") or weak_make.guid(it) for _r, made in entries for it in made.get("weak") or []]
    return wt.mid_problems(col, guids)


def generate_for_row(row: dict, cfg: dict, sheet, apply: bool, before_append=None) -> dict:
    """1 行から作る中身(JSON にできる形)。{"word": [...], "shuujuku": [...], "grammar": [...],
    "daily_rows": [...], "tips": [...]}。作れなければ例外。
    before_append: 添削結果のシートへ追記する直前に呼ぶ(帳面に「追記を始めた」と残すため。見直し 23)。

    03 の新しい型(母艦 弱点 v1)で作る種類は表 kinds.json の routes で決める(weak_make)。
    新しい型の中身は "weak"(K6 の小さい直しで作らなかった物は "weak_skipped")。"""
    import gemini_client as gc
    import weak_make
    key, model = cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest"
    kind, text, ctx = row["kind"], row["text"], row["context"]
    table = weak_make.load_table()
    out = {}

    def weak(to: str, material: str, guid_src: str, original: str = "", corrected: str = "") -> dict:
        return weak_make.make_item(to, material, key, model, guid_src=guid_src, source=row.get("source", ""),
                                   original=original, corrected=corrected, table=table)

    def add_weak(items: list) -> None:
        out.setdefault("weak", []).extend(i for i in items if not i.get("skip"))
        skipped = [i["skip"] for i in items if i.get("skip")]
        if skipped:
            out.setdefault("weak_skipped", []).extend(skipped)

    if kind not in KINDS:
        raise ValueError(f"種類「{kind}」が分かりません({' / '.join(KINDS)} のどれか)")
    if not text:
        raise ValueError("本文が空です")
    to = weak_make.route(kind, table)
    if kind != "英文" and weak_make.record_dest(to, table):
        # 行き先が「記録だけ」(表の records)。カードは作らず、送れた後の「済み」で記録する(U1)
        out["done_records"] = [{"text": text, "kind": kind, "to": to}]
        return out
    if kind == "単語" and to == weak_make.OLD:
        res = gc.generate_vocab_cards_from_words([(text, ctx)], key, model)
        if not res or res[0] is None:
            raise ValueError("単語カードを作れませんでした")
        out["word"] = [res[0]]
    elif kind == "表現":
        phrases = [p.strip() for p in text.splitlines() if p.strip()]
        # 似た表現だけを 1 枚にまとめ、ほかは別々のカードにする(2026-12-08 のユーザーの決め:イ)
        groups = [[phrases[i] for i in g] for g in group_phrases(phrases, key, model)]
        if to == weak_make.OLD:
            out["shuujuku"] = [gc.generate_shuujuku_item_from_phrases(g, key, model) for g in groups]
        else:
            add_weak([weak(to, weak_make.material_phrase(g, ctx), " | ".join(sorted(weak_make.norm(p) for p in g)))
                      for g in groups])
    elif kind == "文法の質問":
        if to == weak_make.OLD:
            q = text if not ctx else f"{text}\n(文脈: {ctx})"
            out["grammar"] = gc.generate_grammar_multi_items_from_question(q, key, model)
        else:
            add_weak([weak(to, weak_make.material_question(text, ctx), text)])
    elif kind == "Tips" and to == weak_make.OLD:
        memo = ctx or (gc.translate_to_japanese([text], key, model)[0] or "")
        out["tips"] = [{"english": text, "memo": memo, "source": row.get("source", "")}]
    elif kind == "英文":
        corrections = gc.correct_english_text(text, key, model)
        good = [c.get("original", "") for c in corrections if c.get("category") == "誤りなし" and c.get("original")]
        bad = [c for c in corrections if c.get("category") != "誤りなし"]
        to_good, to_bad = weak_make.route("英文の正しい文", table), weak_make.route("英文の誤り", table)
        if good and to_good == weak_make.OLD:
            items = gc.generate_shuujuku_items_from_sentences(good, key, model)
            # 作れなかった文を黙って捨てない(2026-12-08 の見直し)。添削結果への追記より前で止めるので、
            # やり直しても追記は二重にならない。
            if len(items) != len(good) or any(i is None for i in items) or getattr(items, "batch_error", ""):
                raise ValueError("正しい英文のカードを作れなかった文があります")
            out["shuujuku"] = list(items)
        elif good and weak_make.record_dest(to_good, table):
            # 正しかった英文はカードにせず「できた」記録だけ(2026-12-08 夜 U1)
            out["done_records"] = [{"text": s, "kind": "英文の正しい文", "to": to_good} for s in good]
        elif good:
            add_weak([weak(to_good, f"学ぶ人が書いた正しい英文: {s}", s) for s in good])
        if bad and to_bad != weak_make.OLD:
            # 新しい型の AI は、添削結果への追記より前に呼ぶ(追記の後で止まると二重に追記する窓を広げない)
            # 小さい直しは数えて、同じ組が表の回数に届いた時だけカードにする(2026-12-08 夜 S2)
            cards = []
            for c in bad:
                slip = count_slip(c.get("original", ""), c.get("corrected", ""), row_key(row), apply)
                if slip:
                    out.setdefault("slips", []).append(slip)
                    continue
                cards.append(weak(to_bad, weak_make.material_error(c), c.get("original", ""),
                                  original=c.get("original", ""), corrected=c.get("corrected", "")))
            add_weak(cards)
        if bad:
            import uuid
            if apply:
                import sheets_writer
                if before_append:
                    before_append()
                ids = sheets_writer.append_correction_rows(
                    sheet.spreadsheet_id, cfg.get("sheets_sheet_name", "添削結果"), bad,
                    os.environ["SHEETS_WRITER_CREDENTIALS"], log=common.log)
            else:
                ids = [f"preview-{uuid.uuid4()}" for _ in bad]
            if to_bad == weak_make.OLD:
                out["daily_rows"] = [correction_to_raw_row(c, i) for c, i in zip(bad, ids)]
            else:
                # 添削結果の記録は今のまま。Web の DailyConversation に未出力で出ないよう「Anki出力済み」も書く
                out["daily_mark_ids"] = list(ids)
        if not any(out.values()):
            raise ValueError("英文のカードを作れませんでした")
    else:
        # 単語・Tips を新しい型へ回す経路(表で選んだ時だけ)
        add_weak([weak(to, f"{kind}: {text}\n文脈・メモ: {ctx or 'なし'}", text)])
    return out


# ---------------------------------------------------------------------------
# .apkg を組み立てる
# ---------------------------------------------------------------------------
TIPS_CSS = """
.card{background:#0b1220;color:#e8eefa;font-family:-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif;
 margin:0;padding:18px 16px;text-align:left}
.tag{display:inline-block;font-size:12px;font-weight:700;color:#0d2420;background:#8fd3c1;border-radius:12px;padding:3px 10px}
.en{margin-top:16px;border-radius:18px;background:#16203a;padding:18px;font-size:20px;line-height:1.6}
.src{margin-top:10px;font-size:12px;color:#9fb0cc}
.memo{margin-top:14px;border-radius:18px;background:#16203a;padding:16px;font-size:16px;line-height:1.8;color:#c7d3ea}
hr#answer{border:none;height:0;margin:0}
"""
TIPS_FRONT = '<span class="tag">03 Tips</span><div class="en">{{English}}</div>{{#Source}}<div class="src">出どころ:{{Source}}</div>{{/Source}}'
TIPS_BACK = '{{FrontSide}}<hr id="answer"><div class="memo">{{Memo}}</div>'


def tips_model():
    import genanki
    return genanki.Model(
        TIPS_MODEL_ID, TIPS_MODEL_NAME,
        fields=[{"name": "English"}, {"name": "Memo"}, {"name": "Source"}],
        templates=[{"name": "表 英語 → 裏 メモ", "qfmt": TIPS_FRONT, "afmt": TIPS_BACK}],
        css=TIPS_CSS)


def next_shuujuku_num(col) -> int:
    import build_shuujuku_v1 as bs
    m = col.models.get(bs.MODEL_ID)
    if not m:
        return 1
    num_idx = [f["name"] for f in m["flds"]].index("Num")
    best = 0
    for flds in col.db.list("select flds from notes where mid = ?", bs.MODEL_ID):
        digits = re.sub(r"\D", "", flds.split("\x1f")[num_idx])
        if digits:
            best = max(best, int(digits))
    return best + 1


def build_apkg(entries: list, col, out_path: str, day: str) -> dict:
    """entries: [(row, made)]。中身を全部 1 つのデッキ(CAPTURE_DECK)にまとめた .apkg を書く。"""
    import genanki
    import deck_names
    deck_names.apply()
    import card_defs
    import card_def_builder
    import grammar_multi_builder
    import build_shuujuku_v1
    import deck_builder

    card_defs.seed_default_word_def_if_missing()
    target = genanki.Deck(CAPTURE_DECK_ID, CAPTURE_DECK)
    tag = f"あなたが追加::{day}"
    counts = {}
    per_row = {}
    shu_num = next_shuujuku_num(col)
    tmodel = tips_model()

    def exists(guid: str) -> bool:
        return bool(col.db.scalar("select 1 from notes where guid = ?", guid))

    def take(notes, label, key):
        """前から Anki にある同じノート(同じ guid)は入れない(2026-12-08 のユーザーの決め:イ。
        中身も学習の記録も触らず、シートに「済み(前からある)」と書く)。"""
        st = per_row.setdefault(key, {"new": 0, "existing": 0})
        for note in notes:
            if exists(note.guid):
                st["existing"] += 1
                continue
            note.tags = list(note.tags or []) + [tag]
            target.add_note(note)
            st["new"] += 1
            counts[label] = counts.get(label, 0) + 1

    for row, made in entries:
        key = row_key(row)
        per_row.setdefault(key, {"new": 0, "existing": 0})
        if made.get("word"):
            take(card_def_builder.build_deck_from_def(card_defs.get_def("word"), made["word"]).notes, "単語", key)
        if made.get("shuujuku"):
            items = [dict(i, source_key=tuple(i["source_key"])) for i in made["shuujuku"]]
            take(build_shuujuku_v1.build_deck(items, start_num=shu_num).notes, "習熟用", key)
            shu_num += len(items)
        if made.get("grammar"):
            take(grammar_multi_builder.build_deck(made["grammar"]).notes, "文法", key)
        if made.get("daily_rows"):
            deck, _ = deck_builder.build_deck_and_row_map(made["daily_rows"])
            take(deck.notes, "添削", key)
        tips = [genanki.Note(model=tmodel, fields=[t["english"], t["memo"], t.get("source", "")],
                             guid=genanki.guid_for("mokan-tips", t["english"].strip().lower()))
                for t in made.get("tips") or []]
        take(tips, "Tips", key)
        if made.get("weak"):  # 03 の新しい型(母艦 弱点 v1)
            import weak_make
            take(weak_make.build_notes(made["weak"], []), "弱点", key)
        if made.get("weak_skipped"):
            per_row[key]["skipped"] = len(made["weak_skipped"])
        if made.get("slips"):
            per_row[key]["slips"] = len(made["slips"])
        if made.get("done_records"):
            per_row[key]["recorded"] = len(made["done_records"])
    if target.notes:
        genanki.Package(target).write_to_file(out_path)
    return counts, per_row


def status_text(st: dict) -> str:
    when = f"{_dt.datetime.now():%Y-%m-%d %H:%M}"
    # 大小・句読点だけの直し(K6)で作らなかった数・小さい直しを記録した数・「できた」記録の数(新しい型の時だけ付く)
    skip = f"(大小・句読点だけの直しで作らない {st['skipped']})" if st.get("skipped") else ""
    skip += f"(小さい直しを記録 {st['slips']})" if st.get("slips") else ""
    skip += f"(できた記録 {st['recorded']})" if st.get("recorded") else ""
    if st["new"] and st["existing"]:
        return f"済み {when} / ノート {st['new']}(前からある {st['existing']}){skip}"
    if st["existing"]:
        return f"済み(前からある) {when} / 前からあるノート {st['existing']}{skip}"
    return f"済み {when} / ノート {st['new']}{skip}"


def add_audio(apkg_in: str, apkg_out: str, cfg: dict) -> int:
    """今の TTS の設定で、決まった欄に音声を付けて書き出す(PC 版・ローカルの TTS ツールと同じ部品)。"""
    import tts_core
    voice = cfg.get("voice", "")
    api_key = tts_core.tts_api_key_for_voice(voice, cfg)
    if not api_key:
        raise common.CoachStop("音声の API キーがありません(config.json)")
    work = tempfile.mkdtemp(prefix="capture_tts_")
    col = tts_core.load_collection(apkg_in, os.path.join(work, "c.anki2"))
    done = 0
    try:
        for nt in col.models.all():
            if not col.find_notes(f'note:"{nt["name"]}"'):
                continue
            idx = [i for i, f in enumerate(nt["flds"]) if is_tts_field(f["name"])]
            if not idx:
                continue
            transform = tts_core.default_source_transform(nt["name"], bool(cfg.get("exclude_japanese_sentences")))
            todo, _, _, _ = tts_core.analyze_targets(col, nt["name"], idx, False, source_transform=transform)
            if not todo:
                continue
            res = tts_core.generate_tts_for_collection(
                col, nt["name"], todo, api_key=api_key, voice=voice, lang=cfg.get("language_code", "en-US"),
                gap_seconds=float(cfg.get("sentence_gap") or 0), bitrate=int(cfg.get("mp3_bitrate") or 64),
                per_sentence=bool(cfg.get("per_sentence_tags")), force_regen=False,
                volume_gain_db=float(cfg.get("volume_gain_db") or 0), source_transform=transform,
                log=lambda m: None)
            done += res.processed
        tts_core.export_collection(col, apkg_out)
    finally:
        col.close(downgrade=False)
        shutil.rmtree(work, ignore_errors=True)
    return done


# ---------------------------------------------------------------------------
# 取り込みの後
# ---------------------------------------------------------------------------
def place_new_cards(col, before_ids: set) -> list:
    """取り込みで増えた新規のカードを、00 あなたが追加 の中で今までの後ろに並べる(送った順)。"""
    did = col.decks.id_for_name(CAPTURE_DECK)
    new = col.db.list(f"select id from cards where did = ? and type = 0 order by nid, ord", did)
    added = [c for c in new if c not in before_ids]
    if added:
        old = [c for c in new if c in before_ids]
        start = (col.db.scalar(f"select max(due) from cards where id in ({','.join(map(str, old))})") + 1) if old else 1
        col.sched.reposition_new_cards(added, starting_from=start, step_size=1, randomize=False, shift_existing=False)
    return added


def snapshot(col) -> dict:
    return {"cards": col.card_count(), "notes": col.note_count(),
            "revlog": col.db.scalar("select count() from revlog"), "scm": col.db.scalar("select scm from col")}


def verify(col, before: dict, added: list, expect_notes: int, tag: str) -> list:
    """added は取り込みで増えた全部のカード(00 の中に限らない。見直し 27 = 00 の外に入ったカードを拾うため)。"""
    after = snapshot(col)
    p = []
    if after["revlog"] != before["revlog"]:
        p.append(f"学習の記録 {before['revlog']} → {after['revlog']}")
    if after["scm"] != before["scm"]:
        p.append("全同期の印が進んだ")
    if after["notes"] - before["notes"] != expect_notes:
        p.append(f"増えたノート {after['notes'] - before['notes']} が見込み {expect_notes} と違う")
    if added:
        q = ",".join(map(str, added))
        did = col.decks.id_for_name(CAPTURE_DECK)
        outside = col.db.scalar(f"select count() from cards where id in ({q}) and did <> ?", did)
        if outside:
            p.append(f"00 あなたが追加 の外のカード {outside}")
        untagged = col.db.scalar(
            f"select count() from notes where id in (select nid from cards where id in ({q})) and tags not like ?", f"%{tag}%")
        if untagged:
            p.append(f"札の無いノート {untagged}")
    return p


def mark_done(entries: list, per_row: dict, state: dict, sheet, cfg: dict) -> None:
    """送れた後(または送る物が無い時)に、帳面とシートへ「済み」を書く。
    先に帳面へ「書くべき印」を残してから書く。シートへの書き込みで止まっても、次の回の
    write_pending_marks が印だけ書き直す(見直し 22)。
    「記録だけ」の行き先の物(done_records)は、済みの前に記録へ書く(同じ id・文は二重に書かない = U1)。"""
    for r, made in entries:
        if made.get("done_records"):
            write_done_records(made["done_records"], row_key(r))
    for r, made in entries:
        st = state[row_key(r)]
        st["done"] = True
        st["status_text"] = status_text(per_row.get(row_key(r), {"new": 0, "existing": 0}))
        # 新しい型で作った英文の誤りも、添削結果の行には「Anki出力済み」を書く(daily_mark_ids)
        st["daily_pending"] = [d["id"] for d in made.get("daily_rows") or []] + list(made.get("daily_mark_ids") or [])
    save_state(state)
    write_pending_marks(state, sheet, cfg, {row_key(r): r["status"] for r, _ in entries})


def write_pending_marks(state: dict, sheet, cfg: dict, sheet_status: dict) -> int:
    """帳面で済みなのに、シートにまだ「済み」が無い行(と、添削結果の「Anki出力済み」が残っている行)へ
    印だけ書く。sheet_status: 行の鍵 → シートの今の印。書いた行の数を返す。"""
    texts, daily_ids, keys = {}, [], []
    for k, st in state.items():
        if not st.get("done"):
            continue
        if st.get("status_text") and not str(sheet_status.get(k, "")).startswith("済み"):
            texts[k] = st["status_text"]
        if st.get("daily_pending"):
            daily_ids += st["daily_pending"]
            keys.append(k)
    texts = {k: v for k, v in texts.items() if k in sheet_status}  # シートから消えた行には書かない
    if texts:
        sheet.write_status(texts)
    if daily_ids:
        import sheets_writer
        sheets_writer.mark_rows_as_exported(cfg["sheets_spreadsheet_id"], cfg.get("sheets_sheet_name", "添削結果"),
                                            daily_ids, os.environ["SHEETS_WRITER_CREDENTIALS"], log=common.log)
        for k in keys:
            state[k]["daily_pending"] = []
        save_state(state)
    return len(texts)


# ---------------------------------------------------------------------------
# フォームの設定(1 回だけ)
# ---------------------------------------------------------------------------
PREFILL_MARKS = {"text": "HONBUN", "context": "BUNMYAKU", "source": "DEDOKORO"}


def parse_prefill_link(link: str) -> dict:
    """フォームの「事前入力した URL を取得」で、本文 = HONBUN・文脈・メモ = BUNMYAKU・出どころ = DEDOKORO と
    入れて作ったリンクから、フォームの URL と欄の番号(entry.N)を読み取る。"""
    from urllib.parse import parse_qsl, urlsplit, urlunsplit
    parts = urlsplit(link.strip())
    if "docs.google.com" not in parts.netloc or "/forms/" not in parts.path:
        raise ValueError("Google フォームのリンクではありません")
    found = {}
    for k, v in parse_qsl(parts.query):
        for name, mark in PREFILL_MARKS.items():
            if v.strip().upper() == mark and k.startswith("entry."):
                found[name] = k
    missing = [PREFILL_MARKS[n] for n in PREFILL_MARKS if n not in found]
    if missing:
        raise ValueError(f"目印の語 {' / '.join(missing)} がリンクに見つかりません(事前入力で入れてからリンクを取ってください)")
    return {"url": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")), "entries": found}


def set_form(link: str, sheet_name: str) -> None:
    import tts_core
    form = parse_prefill_link(link)
    cfg = tts_core.load_config()
    cfg["capture_form"] = dict(cfg.get("capture_form") or {}, **form, sheet_name=sheet_name)
    tts_core.save_config(cfg)
    common.log(f"取り込みのフォームを設定しました: 欄 {form['entries']} / 回答のタブ「{sheet_name}」")


# ---------------------------------------------------------------------------
def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--rows-json", help="試し用: シートの代わりにこの JSON の行を読む(送らない)")
    ap.add_argument("--no-audio", action="store_true", help="試し用: 音声を付けない")
    ap.add_argument("--set-form", metavar="LINK", help="フォームの事前入力のリンクを読んで config.json に書く(1 回だけ)")
    ap.add_argument("--sheet-name", default="フォームの回答 1", help="--set-form と使う: 回答のタブの名前")
    args = ap.parse_args()
    if args.set_form:
        try:
            set_form(args.set_form, args.sheet_name)
        except ValueError as e:
            common.fail(str(e))
        return
    if args.apply and args.rows_json:
        common.fail("--rows-json は下見だけで使えます")

    import tts_core
    import gemini_client
    cfg = tts_core.load_config()
    gemini_client.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gemini_client.DEFAULT_FALLBACK_MODEL)
    gemini_client.ON_MODEL_FALLBACK = lambda a, b, r: common.log(f"AI のモデルを {a} から {b} へ切り替えました({r})")
    day = _dt.date.today().isoformat()
    state = {} if args.rows_json else load_state()

    sheet = None
    if args.rows_json:
        with open(args.rows_json, encoding="utf-8") as f:
            rows = json.load(f)
        for i, r in enumerate(rows, start=1):
            r.setdefault("sheet_row", i)
            r.setdefault("status", "")
    else:
        try:
            sheet = FormSheet(cfg)
            rows = sheet.read_rows(write_header=args.apply)
        except common.CoachStop as e:
            common.fail(str(e))
            return

    # 0. 前の回に済みになったのに、シートへ印を書けなかった行へ、印だけ書く(見直し 22)
    if args.apply and sheet:
        try:
            n = write_pending_marks(state, sheet, cfg, {row_key(r): r["status"] for r in rows})
            if n:
                common.log(f"前の回に書けなかった印を {n} 行に書きました")
        except Exception as e:  # noqa: BLE001 — 印だけの書き直しが落ちても、今夜の取り込みは続ける(見直し 31)
            common.log(f"前の回の印をシートへ書けませんでした(次の回にまた書きます): {e}")

    # 1. 作る行を選ぶ(済み・止めの行は飛ばす)
    todo, failed = [], {}
    for r in rows:
        k = row_key(r)
        st = state.get(k, {})
        if r["status"].startswith(("済み", "止め")) or st.get("done"):
            continue
        if st.get("fails", 0) >= MAX_FAILS or (st.get("append_started") and not st.get("made")):
            if not st.get("stop_written"):
                # 止めの印をまだシートへ書けていない(前の回が途中で落ちた)。やり直さずに印を書く。
                # 今の印(失敗(2 回目)・待ち)が残っていても先にこちらを見る(見直し 29 = 古い印のまま永久に飛ばされた)
                failed[k] = st.get("stop_text") or (
                    STOP_AFTER_APPEND if st.get("append_started")
                    else f"止め: {MAX_FAILS} 回作れませんでした。この印を消すとやり直します。")
                continue
            if r["status"]:
                continue
            # 書いた「止め」の印をユーザーが消した = やり直しの合図(見直し 21。帳面の数だけで飛ばし続けない)
            for x in ("append_started", "stop_written", "stop_text", "wait_nights"):
                st.pop(x, None)
            st["fails"] = 0
            common.log(f"  「{r['text'][:30]}」: 止めの印が消されたので、やり直します")
        todo.append((k, r))
    # 前の晩に「待ち」を起こした行は後ろへ回す(その行だけの時間切れなどで、ほかの行まで毎晩飛ばさない。見直し 30)
    todo.sort(key=lambda kr: state.get(kr[0], {}).get("wait_nights", 0))
    common.log(f"取り込み: フォームの行 {len(rows)} / これから作る {len(todo)}")
    if not todo and not failed:  # 止めの印だけ書く行がある時は、下で書いてから終わる
        return

    # 2. 中身を作る(帳面にあれば使う)
    # 弱点の型の表(kinds.json)と頼みの文が読めなければ、行の失敗に数えず回全体を止める(見直し J)
    import weak_make
    try:
        weak_make.check_setup()
    except weak_make.SetupError as e:
        common.fail(f"弱点の型の設定を読めません(行の失敗に数えません): {e}")
        return
    entries = []
    call_stop = ""
    weak_make.reset_stats()
    for k, r in todo:
        st = state.setdefault(k, {})
        if not st.get("made"):
            if call_stop:
                failed[k] = f"待ち(AI・シートを呼べず、今夜は飛ばしました: {call_stop})"[:300]
                continue

            def note_append(st=st):  # 添削結果へ追記する直前に、帳面へ残す(見直し 23)
                if args.apply:
                    st["append_started"] = True
                    save_state(state)
            try:
                st["made"] = generate_for_row(r, cfg, sheet, args.apply, before_append=note_append)
            except weak_make.SetupError as e:
                # 途中で表・頼みの文が読めなくなった = 行の中身の失敗ではない。数えずに回全体を止める(見直し J)
                if args.apply:
                    save_state(state)
                common.fail(f"弱点の型の設定を読めません(行の失敗に数えません): {e}")
                return
            except Exception as e:  # noqa: BLE001 — 1 行の失敗で全体を止めない
                if st.get("append_started"):
                    # 追記した後に止まった。作り直すと二重に追記するので、ユーザーに確かめてもらう
                    st["fails"] = MAX_FAILS
                    failed[k] = f"{STOP_AFTER_APPEND}{e}"[:300]
                elif is_call_error(e) and st.get("wait_nights", 0) + 1 < MAX_WAIT_NIGHTS:
                    # 上限・キー・回線: 行の失敗に数えない。残りの行も同じ目に遭うので、今夜は呼ばない。
                    # ただし同じ行が MAX_WAIT_NIGHTS 晩続けて起こしたら、その行だけの物とみて止める
                    st["wait_nights"] = st.get("wait_nights", 0) + 1
                    call_stop = str(e).splitlines()[0][:120]
                    failed[k] = f"待ち(AI・シートを呼べず: {call_stop})"[:300]
                elif is_call_error(e):
                    st["fails"] = MAX_FAILS
                    failed[k] = f"止め: {MAX_WAIT_NIGHTS} 晩続けて AI・シートを呼べませんでした。この印を消すとやり直します。{e}"[:300]
                else:
                    st["fails"] = st.get("fails", 0) + 1
                    word = "止め" if st["fails"] >= MAX_FAILS else f"失敗({st['fails']} 回目)"
                    failed[k] = f"{word}: {e}"[:300]
                if failed[k].startswith("止め"):
                    st["stop_text"] = failed[k]
                common.log(f"  {r['kind']} 「{r['text'][:30]}」: {failed[k]}")
                if args.apply:
                    save_state(state)
                continue
            st.pop("append_started", None)
            if args.apply:
                save_state(state)
        bad_render = weak_render_error(st["made"])
        if bad_render:
            # 描けない中身(帳面に前の回の物が残っていた時など)。組み立てで全部が止まらないよう、この行だけ止める(見直し S1)
            appended = bool(st["made"].get("daily_mark_ids") or st["made"].get("daily_rows"))
            st.pop("made", None)
            st["fails"] = MAX_FAILS
            failed[k] = (f"{STOP_AFTER_APPEND}" if appended else "止め: 作った中身をカードに描けませんでした。この印を消すとやり直します。") \
                + bad_render
            failed[k] = failed[k][:300]
            st["stop_text"] = failed[k]
            common.log(f"  {r['kind']} 「{r['text'][:30]}」: {failed[k]}")
            if args.apply:
                save_state(state)
            continue
        entries.append((r, st["made"]))
        common.log(f"  {r['kind']} 「{r['text'][:30]}」: 作りました")
    stats = weak_make.stats_line("取り込み")  # 関所の数を毎晩 1 行(K4・種類ごとの作り直しと外した数。見直しの一覧 10)
    if stats:
        common.log(stats)

    if args.apply and failed and sheet:
        try:
            sheet.write_status(failed)
        except Exception as e:  # noqa: BLE001 — 止め・待ちの印が書けなくても、作れた行は取り込む(見直し 31)
            common.log(f"止め・待ちの印をシートへ書けませんでした(止めの印は次の回に書きます): {e}")
        else:
            for k, text in failed.items():
                if text.startswith("止め"):
                    state.setdefault(k, {})["stop_written"] = True
        save_state(state)
    if not entries:
        return

    # 3. 組み立て → 音声 → 取り込み
    work = tempfile.mkdtemp(prefix="capture_")
    auth = None if not args.apply else common.load_auth()
    col = common.open_col()
    try:
        if auth:
            col, _ = common.sync(col, auth)
        raw = os.path.join(work, "capture_raw.apkg")
        counts, per_row = build_apkg(entries, col, raw, day)
        expect_notes = sum(counts.values())
        existing = sum(s["existing"] for s in per_row.values())
        common.log(f"組み立て: {counts}(前からあるので入れない {existing})")
        if not expect_notes:
            # 全部が前からある物(イ)。取り込みも送りもせず、印だけ書く
            if not args.apply:
                common.log("下見だけです。新しいノートはありません(前からある物だけ)")
                return
            # 前の晩に入れたのに送れなかった物(音声・カード)があれば、ここで送ってから印を書く(2026-12-09 の総点検)
            common.sync_media(col, auth)
            col, _ = common.sync(col, auth)
            mark_done(entries, per_row, state, sheet, cfg)
            return
        final = raw
        if not args.no_audio:
            final = os.path.join(work, "capture.apkg")
            common.log(f"音声: {add_audio(raw, final, cfg)} 欄")

        import import_apkg
        target = col
        if not args.apply:
            col.close(downgrade=False)
            tmp = os.path.join(work, "preview.anki2")
            shutil.copy2(common.COL_PATH, tmp)
            from anki.collection import Collection
            target = col = Collection(tmp)
        dst = None
        if auth:
            col, dst = common.backup(col, "before_capture")
            target = col
        try:
            before = snapshot(target)
            before_all = set(target.db.list("select id from cards"))
            res = import_apkg.do_import(target, final)
            common.log(f"取り込み: {res}")
            added_all = [c for c in target.db.list("select id from cards") if c not in before_all]
            added = place_new_cards(target, before_all)
            problems = verify(target, before, added_all, expect_notes, f"あなたが追加::{day}")
            problems += weak_mid_problems(target, entries)  # 弱点のノートの型(見直し K)
            if res.get("全同期の印が進んだ"):
                problems.append("取り込みで全同期の印が進んだ")
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
            common.log(f"確かめ OK: 新しいカード {len(added)} 枚")
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        if not args.apply:
            common.log(f"下見だけです(--apply で送ります)。下見の写し: {target.path}")
            return

        # 4. 送る → 送れた後に印
        # 音声を先に送る(見直し 26。カードだけ先に届くと、iPhone が音声の無いカードを先に出しうる。import_apkg と同じ順)
        try:
            common.sync_media(col, auth)
            col, _ = common.sync(col, auth)
        except BaseException as e:
            # ほかの台本と同じく、送れなければ書く前の写しへ戻す(印も書かない = 次の晩に作り直す。2026-12-09 の総点検)
            col.close(downgrade=False)
            import tidy_cards
            tidy_cards.restore(dst)
            col = common.open_col()
            raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない・印なし): {e!r}")
        pending = col.db.scalar("select count() from cards where usn = -1") + col.db.scalar("select count() from notes where usn = -1")
        if pending:
            raise common.CoachStop(f"送っていない行が {pending} 残った")
        mark_done(entries, per_row, state, sheet, cfg)
        common.log(f"AnkiWeb へ送りました({len(entries)} 行)。iPhone で同期すると 03 の先頭に出ます。")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)
        if args.apply:
            shutil.rmtree(work, ignore_errors=True)  # 下見は写しを残す(描いて確かめるため)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる(見直し 24)
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
