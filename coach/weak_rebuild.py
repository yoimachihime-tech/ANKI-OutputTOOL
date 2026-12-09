"""何度も忘れたカードを、新しい型「母艦 弱点 v1」で作り直す(夜の組。設計書「03 の作り直し」・E4 で 04 にも)。

- 範囲の行は表 weak_rules.json の rebuild.rows(今は 03・04。行を足すのは表だけ)。
  その行とその下(フィルターデッキに入っているカードは家のデッキで数える)の、保留でないカードのうち、忘れ(lapses)が 3 以上(弱点の型は開けた面 = 面 2 以降で 2 以上)。
- 作り直せなかったノート(関所などで max_fails 回落ちた物)は、元のカードを保留で止め、札(tag_stop)を付ける(E4)。
  止めたことは帳面(stopped)と coach.log に残す。小さい直し(K6)で作らなかった物は止めない(skipped)。
- 1 日 8 ノートまで(表 weak_rules.json の max_per_day。その日 = Anki の日・区切り 4 時。数は元のノートの札「母艦::作り直し済み::<日付>」で数える)。
- 元の型ごとの種類と読む欄は表 weak_rules.json の rebuild.sources(新しい型も 1 行で足せる)。表に無い型は飛ばす。
- 今夜の枠は表の share で行ごとに分ける(03 を 4・04 を 4・余れば相手へ)。
- 新しいノートは元のカードと同じデッキへ(表の dest のある行は、その行き先 = 04 の物は 03 の下の「04 の作り直し」。
  無ければ作り、プリセットは行き先の行と同じ)・札「母艦::作り直し」。元のノートは消さず、全カードを保留にして
  札「母艦::作り直し済み」を付ける(判定の時にまとめて聞く)。型の付け替えはしない(全同期になるため)。
- 3 回作れなかったノートは飛ばす(帳面 %LOCALAPPDATA%\\AnkiCoach\\weak_rebuild.json)。AI の上限・回線の失敗は数えない。
- 音声は取り込みと同じ部品(.apkg を組み、名前が Say で終わる欄に音声 → 取り込み)。音声のキーが無ければ AI を呼ぶ前に止める。
- 作った中身は帳面に残し、書く・送るで落ちても次の晩は AI を呼び直さない(送れたら消す)。新しいカードは家のデッキの新規の先頭(E)。

既定は下見(候補を出すだけ。AI は呼ばない)。--apply で作って書き、ふつうの同期で送る。--col で写しに回す(同期しない)。
全同期の印(scm)・usn には触らない。確かめで食い違い・同期の失敗は、書く前の写しへ戻す。
"""
import argparse
import datetime as _dt
import html
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import weak_make  # noqa: E402
import weak_open  # noqa: E402
import weak_type as wt  # noqa: E402

STATE_PATH = os.path.join(common.DATA_DIR, "weak_rebuild.json")
GUID_PREFIX = "bokan-weak-rebuild"
SAME_KIND = "同じ"


def load_state(path: str = None) -> dict:
    import json_store
    d = json_store.read_json(path or STATE_PATH, {})
    return d if isinstance(d, dict) else {}


def save_state(state: dict, path: str = None) -> None:
    import json_store
    os.makedirs(common.DATA_DIR, exist_ok=True)
    json_store.write_json(path or STATE_PATH, state)


def row_dids(col, rows) -> dict:
    """表の行(03・04 など)とその下の家のデッキ(フィルターデッキは除く = 新しいノートの行き先にしない。見直し D)。
    行のデッキが 1 つも無い行は飛ばす(2 つ以上は止まる = common.row_deck)。"""
    out = {}
    for head in rows:
        if not any("::" not in d.name and d.name.startswith(head + " ") for d in col.decks.all_names_and_ids()):
            continue
        did, name = common.row_deck(col, head)
        out.update({d.id: d.name for d in col.decks.all_names_and_ids()
                    if (d.id == did or d.name.startswith(name + "::")) and not col.decks.get(d.id).get("dyn")})
    return out


def rows_label(rules: dict) -> str:
    return "・".join(rules["rebuild"]["rows"])


def anki_day(col) -> str:
    """Anki の日(区切りの時刻 = 既定 4 時。col.sched.today と同じ日)の日付。夜 0〜4 時は前の日(見直し F)。"""
    return _dt.date.fromtimestamp(col.sched.day_cutoff - 86400).isoformat()


def has_tag(tags: str, tag: str) -> bool:
    t = tag.lower()
    return any(x == t or x.startswith(t + "::") for x in tags.lower().split())


def done_today(col, rb: dict, day: str) -> int:
    return col.db.scalar("select count() from notes where lower(tags) like ?", f"% {rb['tag_old'].lower()}::{day} %")


def candidates(col, rules: dict, state: dict) -> list:
    """作り直す候補(ノートごとに 1 つ・忘れの多い順)。[{nid, cid, did, model, kind, lapses, guid}]"""
    rb = rules["rebuild"]
    dids = row_dids(col, rb["rows"])
    if not dids:
        return []
    row_of = {}
    for head in rb["rows"]:
        for d in row_dids(col, [head]):
            row_of.setdefault(d, head)
    q = ",".join(map(str, dids))
    best = {}
    # 家のデッキ(フィルターデッキに入っているカードは odid)で数える(見直し D)
    for cid, nid, did, ord_, lapses, queue, mid, tags, guid in col.db.all(
            f"select c.id, c.nid, case when c.odid then c.odid else c.did end, c.ord, c.lapses, c.queue, n.mid, n.tags, "
            f"n.guid from cards c join notes n on n.id = c.nid "
            f"where (case when c.odid then c.odid else c.did end) in ({q})"):
        if queue == -1 or has_tag(tags, rb["tag_old"]):
            continue
        m = col.models.get(mid)
        src = rb["sources"].get(m["name"])
        if not src:
            continue
        if m["name"] == wt.MODEL_NAME:
            if ord_ < 1 or lapses < rb["weak_opened_min_lapses"]:  # 開けた面(面 2 以降)で 2 回忘れた
                continue
        elif lapses < rb["min_lapses"]:
            continue
        if state.get(guid, {}).get("fails", 0) >= rb.get("max_fails", 3):
            continue
        if col.db.scalar("select 1 from notes where guid = ?", new_guid(guid)):
            continue  # 作り直したノートがもうある(前の回が取り込みの後で止まった等)。AI を呼ぶ前に外す(見直し C)
        if nid not in best or lapses > best[nid]["lapses"]:
            best[nid] = {"nid": nid, "cid": cid, "did": did, "deck": dids[did], "model": m["name"],
                         "lapses": lapses, "guid": guid, "row": row_of.get(did, "")}
    return sorted(best.values(), key=lambda c: (-c["lapses"], c["cid"]))


def pick(col, rules: dict, state: dict, day: str) -> tuple:
    """(今夜作り直す候補, 候補の全数, 今日もう作り直した数)"""
    rb = rules["rebuild"]
    allc = candidates(col, rules, state)
    done = done_today(col, rb, day)
    return share_pick(allc, rb, max(0, rb["max_per_day"] - done)), len(allc), done


def share_pick(allc: list, rb: dict, room: int) -> list:
    """今夜の枠 room を、表の share(行ごとの数)で分ける。余った枠は、ほかの行の候補で忘れの多い順に埋める
    (eff-4a の答え「03 を 4・04 を 4(余れば相手へ)」)。share の無い表は今までどおり忘れの多い順。並びは忘れの多い順。"""
    share = rb.get("share") or {}
    if not share:
        return allc[:room]
    took = []
    for head in rb["rows"]:
        mine = [c for c in allc if c.get("row") == head]
        took += mine[: min(int(share.get(head, 0)), max(0, room - len(took)))]
    ids = {c["nid"] for c in took}
    took += [c for c in allc if c["nid"] not in ids][: max(0, room - len(took))]
    order = {c["nid"]: i for i, c in enumerate(allc)}
    return sorted(took, key=lambda c: order[c["nid"]])


def dest_did(col, rules: dict, row: str, create: bool):
    """作り直したカードの行き先(表の dest = {元の行: {"行": 行き先の行, "名前": その下のデッキ}})。
    無い行は None(元のデッキへ)。create のとき無ければ作り、プリセットは行き先の行のデッキと同じにする
    (eff-4b の答え「03 の下の「04 の作り直し」へ」)。"""
    d = (rules["rebuild"].get("dest") or {}).get(row)
    if not d:
        return None
    pdid, pname = common.row_deck(col, str(d["行"]))
    name = f"{pname}::{d['名前']}"
    did = col.decks.id(name, create=False)
    if did or not create:
        return did
    did = col.decks.id(name, create=True)
    deck = col.decks.get(did)
    deck["conf"] = col.decks.get(pdid)["conf"]
    col.decks.save(deck)
    return did


def stop_list(col, rules: dict, state: dict) -> list:
    """作り直せなかった(帳面の fails が max_fails 以上・小さい直しで作らなかった物は除く)ノートのうち、
    範囲の行に保留でないカードが残る物。[{nid, guid, model, lapses, cids}](E4:元のカードを保留で止める)"""
    rb = rules["rebuild"]
    mx = rb.get("max_fails", 3)
    dids = row_dids(col, rb["rows"])
    out = []
    for g, st in state.items():
        if not isinstance(st, dict) or st.get("fails", 0) < mx or st.get("skipped") or st.get("stopped"):
            continue
        nid = col.db.scalar("select id from notes where guid = ?", g)
        if not nid:
            continue
        cards = col.db.all("select id, case when odid then odid else did end, queue, lapses from cards where nid = ?", nid)
        if not any(d in dids for _c, d, _q, _l in cards):
            continue
        live = [c for c, _d, q, _l in cards if q != -1]
        if not live:
            continue
        out.append({"nid": nid, "guid": g, "model": col.models.get(col.db.scalar("select mid from notes where id = ?", nid))["name"],
                    "lapses": max(l for _c, _d, _q, l in cards), "cids": live})
    return sorted(out, key=lambda s: s["nid"])


SOUND_RE = re.compile(r"\[sound:[^\]]*\]")


def clean(text: str) -> str:
    text = SOUND_RE.sub(" ", text or "")
    text = re.sub(r"<br\s*/?>|</div>|</li>", " / ", text, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip(" /")


def source_of(col, c: dict, rules: dict) -> dict:
    """候補のノートから、頼みの材料・種類・K6 の元の文を読む(表 rebuild.sources)。"""
    src = rules["rebuild"]["sources"][c["model"]]
    note = col.get_note(c["nid"])
    keys = note.keys()
    kind = src["kind"]
    if kind == SAME_KIND:
        kind = clean(note["Kind"]) if "Kind" in keys else ""
    lines = [f"{f}: {clean(note[f])}" for f in src["fields"] if f in keys and clean(note[f])]
    material = (f"何度も忘れた Anki のカード(型: {c['model']}・忘れ {c['lapses']} 回)の中身。"
                f"学ぶ人がここで取り違えている点を 1 つ選んでください:\n" + "\n".join(lines))
    def get(name):
        if not (src.get(name) and src[name] in keys):
            return ""
        raw = note[src[name]]
        sep = src.get(name + "_after")
        if sep and sep in raw:
            raw = raw.split(sep)[-1]  # DailyConversation の Question = 「指示 … <br><br>元の英文」(見直し L)
        return clean(raw)
    return {"kind": kind, "material": material, "original": get("original"), "corrected": get("corrected")}


def new_guid(old_guid: str) -> str:
    import genanki
    return genanki.guid_for(GUID_PREFIX, old_guid)


def drop_made(st: dict) -> None:
    st.pop("made", None)
    st.pop("made_at", None)


def made_expired(st: dict, rules: dict, now=None) -> bool:
    """取り置き(made)が表の made_keep_days より古い(作った時刻が無い・読めない物も古い扱い)。"""
    days = float(rules["rebuild"].get("made_keep_days", 14))
    try:
        at = _dt.datetime.fromisoformat(st.get("made_at") or "")
    except (TypeError, ValueError):
        return True
    return ((now or _dt.datetime.now()) - at).total_seconds() > days * 86400


def made_problem(st: dict, old_guid: str, rules: dict, now=None) -> str:
    """取り置きを使えない理由(空 = 使える)。使う前に試しに描く(見直しの一覧 2)。"""
    made = st.get("made")
    if not isinstance(made, dict) or made.get("guid") != new_guid(old_guid):
        return "形が違う"
    if made_expired(st, rules, now):
        return f"{rules['rebuild'].get('made_keep_days', 14)} 日より古い"
    try:
        wt.note_fields(made)
    except (KeyError, ValueError, TypeError, IndexError, AttributeError) as e:
        return f"カードに描けない: {e}"
    return ""


def prune_made(state: dict, keep_guids, rules: dict, now=None) -> int:
    """候補から外れたノート・期限の過ぎた取り置きを帳面から消す。消した数(見直しの一覧 2)。"""
    n = 0
    for g, st in state.items():
        if isinstance(st, dict) and "made" in st and (g not in keep_guids or made_expired(st, rules, now)):
            drop_made(st)
            n += 1
    return n


def build_apkg_safe(made: list, rules: dict, out_path: str, state: dict) -> int:
    """build_apkg が落ちたら、組めない取り置きを帳面から消して止める(次の晩に同じ所で落ちない。見直しの一覧 2)。"""
    try:
        return build_apkg(made, rules, out_path)
    except Exception as e:  # noqa: BLE001
        bad = []
        for c, item in made:
            try:
                weak_make.build_notes([item], [rules["rebuild"]["tag_new"]])
            except Exception:  # noqa: BLE001
                bad.append(c)
        for c in bad or [c for c, _i in made]:
            drop_made(state.get(c["guid"], {}))
        raise common.CoachStop(f"作り直しの .apkg を組めませんでした(取り置き {len(bad) or len(made)} 件を捨てました): {e}")


def make_items(col, picks: list, rules: dict, cfg: dict, state: dict, *, call=None, table=None,
               save=None, deadline=None) -> list:
    """候補ごとに AI で中身を作る。[(候補, item)]。作れなかった候補は帳面の数を 1 つ進めて飛ばす。
    呼ぶ段の失敗(上限・回線)はそこで止めて残りも呼ばない(数えない)。
    save(state) があれば 1 件ごとに帳面を書く(夜の上限で打ち切られても作れた分を失わない。見直しの一覧 1)。
    deadline() が time.monotonic() の締め切りを返し、越えたら AI を呼ばずに抜ける(残りは次の晩。数えない)。"""
    import time
    import capture
    table = table or weak_make.load_table()
    key, model = cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest"
    out = []

    def keep():
        if save:
            save(state)
    for c in picks:
        s = source_of(col, c, rules)
        st = state.setdefault(c["guid"], {})
        if s["kind"] not in table["kinds"]:
            common.log(f"  作り直し: ノート {c['nid']} の種類「{s['kind']}」が kinds.json に無いので飛ばします")
            continue
        if "made" in st:
            bad = made_problem(st, c["guid"], rules)
            if bad:
                # 描けない・古い取り置きは捨てて作り直す(使えば毎晩同じ所で落ちる。見直しの一覧 2)
                drop_made(st)
                keep()
                common.log(f"  作り直し: ノート {c['nid']} の取り置きを捨てます({bad})")
            else:
                # 前の晩に作ったのに、書く・送るで落ちた中身(帳面)。AI を呼び直さずに使う(見直し M)
                out.append((c, st["made"]))
                common.log(f"  作り直し: ノート {c['nid']} は前の晩に作った中身を使います(AI を呼ばない)")
                continue
        if deadline is not None and time.monotonic() >= deadline():
            common.log(f"  作り直し: 時間の予算({rules['rebuild'].get('time_budget_min')} 分)を越えたので、"
                       f"残り {len(picks) - picks.index(c)} ノートは次の晩に回します")
            break
        try:
            item = weak_make.make_item(s["kind"], s["material"], key, model, guid_src=c["guid"],
                                       source=f"作り直し({c['model']}・忘れ {c['lapses']} 回)",
                                       original=s["original"], corrected=s["corrected"], call=call, table=table)
        except weak_make.SetupError:
            raise  # 種類の表・頼みの文が読めない = 回全体を止める(見直し J)
        except Exception as e:  # noqa: BLE001 — 1 ノートの失敗で全体を止めない
            if capture.is_call_error(e):
                common.log(f"  作り直し: AI を呼べないので今夜はここまで: {str(e).splitlines()[0][:120]}")
                break
            st["fails"] = st.get("fails", 0) + 1
            st["last_error"] = str(e)[:200]
            common.log(f"  作り直し: ノート {c['nid']} を作れませんでした({st['fails']} 回目): {str(e)[:120]}")
            keep()
            continue
        if item.get("skip"):
            st["fails"] = rules["rebuild"].get("max_fails", 3)  # 小さい直し = 作り直さない(もう候補にしない)
            st["skipped"] = True  # 作れなかったのではない = 元のカードを保留で止めない(E4)
            st["last_error"] = item["skip"]
            common.log(f"  作り直し: ノート {c['nid']} は {item['skip']} なので作りません")
            keep()
            continue
        item["guid"] = new_guid(c["guid"])
        st["made"] = item  # 書く・送るで落ちても、次の晩は呼び直さない(送れたら消す。見直し M)
        st["made_at"] = _dt.datetime.now().isoformat(timespec="seconds")  # 期限(表 made_keep_days)で消す
        keep()  # 1 件ごとに書く(夜の上限 30 分で打ち切られても、作れた分は次の晩に使える。見直しの一覧 1)
        out.append((c, item))
        dropped = f"・外した面 {[d[0] for d in item['dropped']]}" if item["dropped"] else ""
        common.log(f"  作り直し: ノート {c['nid']}({c['model']}・忘れ {c['lapses']})→「{item['key']}」"
                   f" 面 {len(item['faces'])}{dropped}")
    return out


def build_apkg(made: list, rules: dict, out_path: str) -> int:
    import genanki
    decks = {}
    for c, item in made:
        d = decks.setdefault(c["did"], genanki.Deck(c["did"], c["deck"]))
        for note in weak_make.build_notes([item], [rules["rebuild"]["tag_new"]]):
            d.add_note(note)
    pkg = [d for d in decks.values() if d.notes]
    if pkg:
        genanki.Package(pkg).write_to_file(out_path)
    return sum(len(d.notes) for d in pkg)


def totals(col) -> dict:
    return {"cards": col.card_count(), "notes": col.note_count(), "revlog": col.db.scalar("select count() from revlog"),
            "scm": col.db.scalar("select scm from col"), "susp": col.db.scalar("select count() from cards where queue = -1")}


def write(col, made: list, apkg: str, rules: dict, day: str, stops: list = ()) -> dict:
    """取り込み → 新しいカードを元のデッキへ → 元のノートを保留+札。
    stops(作り直せなかったノート)は保留+札(tag_stop)だけ。確かめに使う数を返す。"""
    import import_apkg
    rb = rules["rebuild"]
    before_ids = set(col.db.list("select id from cards"))
    res = import_apkg.do_import(col, apkg) if made else {}
    added = [c for c in col.db.list("select id from cards") if c not in before_ids]
    for c, _item in made:
        to = dest_did(col, rules, c.get("row", ""), create=True)
        c["to_did"] = to or c["did"]
    want_did = {item["guid"]: c["to_did"] for c, item in made}
    order = {item["guid"]: i for i, (_c, item) in enumerate(made)}
    guid_of = {}
    for cid in added:
        g = col.db.scalar("select n.guid from notes n join cards c on c.nid = n.id where c.id = ?", cid)
        guid_of[cid] = g
        did = want_did.get(g)
        if did and col.db.scalar("select did from cards where id = ?", cid) != did:
            col.set_deck([cid], did)
    # 作り直したカードは家のデッキの新規の先頭に出す(並びは候補の順。ほかのカードは動かさない。ユーザーの決め E)
    weak_open.place_first(col, sorted(added, key=lambda x: (order.get(guid_of[x], len(order)), x)))
    old_cids = []
    for c, _item in made:
        cids = col.db.list("select id from cards where nid = ?", c["nid"])
        old_cids += [x for x in cids if col.db.scalar("select queue from cards where id = ?", x) != -1]
        note = col.get_note(c["nid"])
        note.add_tag(rb["tag_old"])
        note.add_tag(f"{rb['tag_old']}::{day}")
        col.update_note(note)
    if old_cids:
        col.sched.suspend_cards(old_cids)
    stop_cids = []
    for s in stops:
        live = [x for x in col.db.list("select id from cards where nid = ? and queue <> -1", s["nid"])]
        stop_cids += live
        note = col.get_note(s["nid"])
        note.add_tag(rb["tag_stop"])
        note.add_tag(f"{rb['tag_stop']}::{day}")
        col.update_note(note)
    if stop_cids:
        col.sched.suspend_cards(stop_cids)
    return {"added": added, "old_cids": old_cids, "stop_cids": stop_cids, "import": res}


def check(col, before: dict, made: list, w: dict, rules: dict, stops: list = ()) -> list:
    after = totals(col)
    k = len(made)
    p = []
    n_susp = len(w["old_cids"]) + len(w.get("stop_cids", []))
    if after["notes"] - before["notes"] != k:
        p.append(f"増えたノート {after['notes'] - before['notes']} が {k} と違う")
    if len(w["added"]) != k or after["cards"] - before["cards"] != k:
        p.append(f"増えたカード {after['cards'] - before['cards']} が {k}(面 1 だけ)と違う")
    if after["revlog"] != before["revlog"]:
        p.append("学習の記録の数が変わった")
    if after["scm"] != before["scm"] or w["import"].get("全同期の印が進んだ"):
        p.append("全同期の印が進んだ")
    if after["susp"] - before["susp"] != n_susp:
        p.append(f"保留の数 +{after['susp'] - before['susp']} が {n_susp} と違う")
    for s in stops:
        if col.db.scalar("select count() from cards where nid = ? and queue <> -1", s["nid"]):
            p.append(f"止めたノート {s['nid']} に保留でないカード")
        if not has_tag(col.db.scalar("select tags from notes where id = ?", s["nid"]), rules["rebuild"]["tag_stop"]):
            p.append(f"止めたノート {s['nid']} に札が無い")
    if made:
        p += wt.mid_problems(col, [item["guid"] for _c, item in made])  # 同じ名前の別の型が増えていない(見直し K)
    for c, item in made:
        nid = col.db.scalar("select id from notes where guid = ?", item["guid"])
        if not nid:
            p.append(f"新しいノートが無い(元 {c['nid']})")
            continue
        if col.db.scalar("select count() from cards where nid = ? and did <> ?", nid, c.get("to_did", c["did"])):
            p.append(f"新しいノート {nid} のカードが行き先のデッキの外")
        if col.db.scalar("select count() from cards where nid = ? and queue <> -1", c["nid"]):
            p.append(f"元のノート {c['nid']} に保留でないカード")
        if not has_tag(col.db.scalar("select tags from notes where id = ?", c["nid"]), rules["rebuild"]["tag_old"]):
            p.append(f"元のノート {c['nid']} に札が無い")
    return p


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col", help="写しのコレクション(同期しない)")
    ap.add_argument("--no-audio", action="store_true", help="試し用: 音声を付けない")
    ap.add_argument("--today", help="試し用: この日として数える(YYYY-MM-DD。--col の時だけ)")
    args = ap.parse_args()
    import time
    started = time.monotonic()  # 時間の予算は台本の始まり(同期の前)から数える(夜の上限は台本全体に掛かるため)
    if args.today and not args.col:
        common.fail("--today は写し(--col)の時だけ")
    import tts_core
    import gemini_client
    cfg = tts_core.load_config()
    gemini_client.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gemini_client.DEFAULT_FALLBACK_MODEL)
    rules = weak_open.load_rules()
    day = args.today  # 無ければ同期の後に Anki の日(区切り 4 時)で決める(見直し F)
    state = load_state() if not args.col else {}  # 下見も帳面を読む(3 回作れなかった候補は出さない。見直し M)
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    dst = None
    work = tempfile.mkdtemp(prefix="weak_rebuild_")
    try:
        if auth:
            col, _ = common.sync(col, auth)
        day = day or anki_day(col)
        picks, n_all, done = pick(col, rules, state, day)
        if not args.col and args.apply:
            gone = prune_made(state, {c["guid"] for c in candidates(col, rules, state)}, rules)
            if gone:
                common.log(f"  作り直し: 候補から外れた・古い取り置き {gone} 件を帳面から消しました")
                save_state(state)
        label = rows_label(rules)
        stops = stop_list(col, rules, state)
        common.log(f"{label} の作り直し: 候補 {n_all} ノート・今日もう {done}・今夜 {len(picks)}"
                   f"(1 日 {rules['rebuild']['max_per_day']} まで)・作り直せず止める {len(stops)}")
        if n_all:
            by_model = {}
            for c in candidates(col, rules, state):
                by_model[c["model"]] = by_model.get(c["model"], 0) + 1
            common.log("  型ごとの候補: " + " / ".join(f"{m} {n}" for m, n in sorted(by_model.items(), key=lambda x: -x[1])))
        for c in picks:
            to = (rules["rebuild"].get("dest") or {}).get(c.get("row", ""))
            where = f"・行き先 {to['行']} の下の「{to['名前']}」" if to else ""
            common.log(f"  候補: ノート {c['nid']}({c['model']}・忘れ {c['lapses']}・{c['deck']}{where})")
        for s in stops:
            common.log(f"  止める: ノート {s['nid']}({s['model']}・忘れ {s['lapses']}・作り直せなかった)")
        if not picks and not stops:
            return
        if not args.apply:
            common.log("下見だけです(--apply で AI を呼んで作ります)")
            return
        made = []
        if picks:
            made = make_and_log(col, picks, rules, cfg, state, args, started)
            stops = stop_list(col, rules, state)  # 今夜 max_fails に達した物も止める(E4)
        if not made and not stops:
            return
        final = None
        if made:
            raw = os.path.join(work, "rebuild_raw.apkg")
            try:
                build_apkg_safe(made, rules, raw, state)
            finally:
                if not args.col:
                    save_state(state)
            final = raw
            if not args.no_audio:
                import capture
                final = os.path.join(work, "rebuild.apkg")
                common.log(f"音声: {capture.add_audio(raw, final, cfg)} 欄")
        before = totals(col)
        if auth:
            col, dst = common.backup(col, "before_weak_rebuild")
        try:
            w = write(col, made, final, rules, day, stops=stops)
            problems = check(col, before, made, w, rules, stops=stops)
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
                if made:
                    common.sync_media(col, auth)  # 音声を先に(取り込みと同じ順)
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            left = weak_open.unsent(col)
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った")
        for c, _item in made:
            state.get(c["guid"], {}).pop("made", None)  # 送れた = 帳面の中身はもう要らない
        for s in stops:
            st = state.setdefault(s["guid"], {})
            st["stopped"] = day  # 止めた(帳面。次の晩からは数えない)
            common.log(f"  作り直せなかったので元のカードを保留で止めました: ノート {s['nid']}({s['model']}・"
                       f"{len(s['cids'])} 枚・札「{rules['rebuild']['tag_stop']}」)")
        if not args.col:
            save_state(state)
        common.log(f"{label} の作り直し: {len(made)} ノート・止めた {len(stops)} ノート"
                   + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)
        shutil.rmtree(work, ignore_errors=True)


def make_and_log(col, picks: list, rules: dict, cfg: dict, state: dict, args, started: float) -> list:
    """AI で作る段(種類の表・音声のキーの確かめ → make_items → 関所の数の 1 行)。"""
    import tts_core
    try:
        table = weak_make.check_setup()  # 種類の表・頼みの文が読めなければ回全体を止める(見直し J)
    except weak_make.SetupError as e:
        raise common.CoachStop(str(e))
    if not args.no_audio:
        voice = cfg.get("voice", "")
        if not tts_core.tts_api_key_for_voice(voice, cfg):
            # 音声のキーが無いと、AI で作った後に音声の段で止まる = AI を呼ぶ前に止める(見直し M)
            raise common.CoachStop("音声の API キーがありません(config.json)。AI を呼ぶ前に止めました")
    budget = float(rules["rebuild"].get("time_budget_min", 15)) * 60
    weak_make.reset_stats()
    try:
        made = make_items(col, picks, rules, cfg, state, table=table,
                          save=None if args.col else save_state,
                          deadline=lambda: started + budget)
    except weak_make.SetupError as e:
        if not args.col:
            save_state(state)
        raise common.CoachStop(str(e))
    finally:
        stats = weak_make.stats_line("作り直し")  # 関所の数を毎晩 1 行(見直しの一覧 10)
        if stats:
            common.log(stats)
    if not args.col:
        save_state(state)
    return made


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
