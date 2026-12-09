"""E5 02 の FSRS の値の求め直し(1 回きり。設計は DESIGN.md の「学習の効率の提案の決め」の E5)。

表 deck_limits.json の「FSRS の求め直し」のプリセットごとに:
1. 直近「比べに残す日」の記録を消した写し(学ぶ用)で、Anki の計算 compute_fsrs_params で値を求め直す。
2. 残した日の当たり具合(log loss)を、今の値と新しい値で比べる。Anki の evaluate_params_legacy は全部の項目の平均しか
   返さないので、全部の記録の写しと学ぶ用の写しの平均と項目の数から、残した日の項目だけの平均を出す
   (学ぶ用の項目は全部の記録の項目の前の部分と同じ = 差が残した日の項目)。項目の数の差は SQL でも数えて確かめる。
3. 新しい値で付け直した写しで、「期日を見る日」先までの期日の数が今の ±「期日の幅」の中かを見る。
4. 2 で「良くなる幅」以上良く、3 が幅の中の時だけ入れる(Anki の画面の保存と同じ update_deck_configs。付け直しはしない
   = 期日はそのまま・記憶の状態だけ Anki が計算し直す)。
結果(比べの数)は coach.log に。済んだら %LOCALAPPDATA%/AnkiCoach/fsrs_refit.done(結果の JSON)を置き、次からは何もしない。

プリセットを書くので、iPhone が学ぶ前の朝 4:30 の組で回す。今日もう学んでいたら(00 の外の答えが 1 件でも)何も書かず、
済みの印も置かずに次の朝へ。形は deck_limits.py と同じ:同期 → 写し → 書く → 確かめ → 同期 → 送っていない行 0。
確かめ・同期で止まったら写しへ戻す。col.usn には触らない。
既定は下見(比べだけ)。--apply で書く。--col <path> は試し用(同期も写しもしない。--data-dir を渡した時だけ印を書く)。
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import deck_knobs  # noqa: E402

TABLE_PATH = os.path.join(HERE, "deck_limits.json")
DONE_NAME = "fsrs_refit.done"
KEYS = ("プリセット", "比べに残す日", "良くなる幅", "期日を見る日", "期日の幅", "比べの最少の項目", "項目の数の食い違いの幅")


def load_spec(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)["FSRS の求め直し"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise common.CoachStop(f"表の「FSRS の求め直し」が読めない: {path}: {e}")
    for k in KEYS:
        if k not in spec:
            raise common.CoachStop(f"表の「FSRS の求め直し」に {k} が無い")
    return spec


# ---- 写し ----

def copy_col(src: str, dst_dir: str, name: str) -> str:
    d = os.path.join(dst_dir, name)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, "collection.anki2")
    shutil.copy2(src, dst)
    if os.path.exists(src + "-wal"):
        shutil.copy2(src + "-wal", dst + "-wal")
    return dst


def open_path(path: str):
    from anki.collection import Collection
    return Collection(path)


def conf_by_name(col, name: str):
    return next((c for c in col.decks.all_config() if c["name"] == name), None)


def day_start_ms(col, today: dt.date) -> int:
    rollover = int(col.get_config("rollover", 4) or 4)
    return int(dt.datetime.combine(today, dt.time(rollover)).timestamp() * 1000)


def ignore_ms(conf: dict) -> int:
    s = conf.get("ignoreRevlogsBeforeDate") or ""
    try:
        d = dt.date.fromisoformat(s)
    except ValueError:
        return 0
    return 0 if d <= dt.date(1970, 1, 2) else int(dt.datetime.combine(d, dt.time()).timestamp() * 1000)


def due_count(col, search: str, days: int) -> int:
    """「days」日先までに期日が来る復習のカードの数(期日を過ぎた物も入れる)"""
    cids = col.find_cards(search)
    if not cids:
        return 0
    q = ",".join(map(str, cids))
    return col.db.scalar(f"select count() from cards where id in ({q}) and queue in (2, 3) and due <= ?",
                         col.sched.today + days)


def recent_items(col, search: str, cutoff_ms: int) -> int:
    """残した日の項目の数を SQL で数える(確かめ用):残した日の答えのうち、カードごと・Anki の 1 日ごとに 1 つ、
    その前の日にも答えのある物。手で変えた記録(type 4・5)と押していない物(ease 0)は数えない"""
    cids = col.find_cards(search)
    if not cids:
        return 0
    q = ",".join(map(str, cids))
    roll = int(col.get_config("rollover", 4) or 4)
    # Anki の 1 日 = 地元の時刻で rollover 時から。地元の時差は今の物で数える(30 日の中で変わらない前提)
    off = int(dt.datetime.now().astimezone().utcoffset().total_seconds()) - roll * 3600
    day = f"((r.id / 1000 + {off}) / 86400)"
    return col.db.scalar(
        f"select count() from (select distinct r.cid, {day} as d from revlog r where r.cid in ({q}) and r.id >= ? "
        f"and r.type in (0, 1, 2, 3) and r.ease > 0) x where exists (select 1 from revlog p where p.cid = x.cid "
        f"and p.type in (0, 1, 2, 3) and p.ease > 0 and ((p.id / 1000 + {off}) / 86400) < x.d)", cutoff_ms)


def apply_params(col, name: str, params: list, reschedule: bool) -> None:
    """Anki の画面の保存と同じ update_deck_configs で、プリセットの FSRS の値だけを変える(付けるデッキ・ほかの値は同じ)"""
    from anki.deck_config_pb2 import UpdateDeckConfigsMode
    conf = conf_by_name(col, name)
    did = next(d["id"] for d in col.decks.all() if not d.get("dyn") and d.get("conf") == conf["id"])
    be = col._backend
    upd = be.get_deck_configs_for_update(did)
    cfg = next(x.config for x in upd.all_config if x.config.id == conf["id"])
    del cfg.config.fsrs_params_6[:]
    cfg.config.fsrs_params_6.extend(params)
    be.update_deck_configs(target_deck_id=did, configs=[cfg], removed_config_ids=[],
                           mode=UpdateDeckConfigsMode.UPDATE_DECK_CONFIGS_MODE_NORMAL,
                           card_state_customizer=upd.card_state_customizer, limits=upd.current_deck.limits,
                           new_cards_ignore_review_limit=upd.new_cards_ignore_review_limit, fsrs=upd.fsrs,
                           apply_all_parent_limits=upd.apply_all_parent_limits, fsrs_reschedule=reschedule,
                           fsrs_health_check=False)


def same_params(a, b) -> bool:
    return len(a) == len(b) and all(abs(x - y) < 1e-5 for x, y in zip(a, b))


# ---- 比べ ----

def analyze(src: str, name: str, spec: dict, today: dt.date, work: str) -> dict:
    """写し src(閉じた物)から、プリセット 1 つを比べる。返す辞書の「入れる」が True の時だけ入れる"""
    from anki.errors import InvalidInput
    out = {"プリセット": name, "入れる": False}
    full = copy_col(src, work, name + "_full")
    train = copy_col(src, work, name + "_train")
    trial = copy_col(src, work, name + "_trial")
    cf, ct = open_path(full), open_path(train)
    try:
        conf = conf_by_name(cf, name)
        if conf is None:
            out["状態"] = "プリセットが無い"
            return out
        cur = [float(x) for x in conf.get("fsrsParams6") or []]
        if not cur:
            out["状態"] = "今の値(fsrsParams6)が無い"
            return out
        search = f'preset:"{name}"'
        steps = len(conf["lapse"]["delays"])
        ign = ignore_ms(conf)
        cutoff = day_start_ms(cf, today) - int(spec["比べに残す日"]) * 86400 * 1000
        out["残した日の始め"] = dt.datetime.fromtimestamp(cutoff / 1000).isoformat(timespec="minutes")
        ct.db.execute("delete from revlog where id >= ?", cutoff)
        out["カード"] = len(cf.find_cards(search))
        out["記録"] = cf.db.scalar("select count() from revlog r where r.cid in (select id from cards c where c.id in "
                                   f"({','.join(map(str, cf.find_cards(search))) or '-1'}))")
        be_f, be_t = cf._backend, ct._backend
        try:
            rt = be_t.compute_fsrs_params(search=search, current_params=cur, ignore_revlogs_before_ms=ign,
                                          num_of_relearning_steps=steps, health_check=False)
            rf = be_f.compute_fsrs_params(search=search, current_params=cur, ignore_revlogs_before_ms=ign,
                                          num_of_relearning_steps=steps, health_check=False)
        except InvalidInput as e:
            out["状態"] = f"記録が足りない({e})"
            return out
        new = [float(x) for x in rt.params]
        n_t, n_f = int(rt.fsrs_items), int(rf.fsrs_items)
        out.update(新しい値=new, 今の値=cur, 学ぶ項目=n_t, 全部の項目=n_f)
        if n_t < int(spec["比べの最少の項目"]):
            # 記録が少ないと Anki は今の値をそのまま返す(02 声は 12/9 でカード 4・記録 1)
            out["状態"] = f"記録が足りない(学ぶ項目 {n_t}・比べの最少 {spec['比べの最少の項目']})"
            return out
        if not new or same_params(new, cur):
            out["状態"] = "求め直しても今の値と同じ"
            return out
        n_r = n_f - n_t
        sql_r = recent_items(cf, search, cutoff)
        out.update(残した日の項目=n_r, 残した日の項目_SQL=sql_r)
        if n_r < int(spec["比べの最少の項目"]):
            out["状態"] = f"残した日の項目が {n_r} で、比べの最少 {spec['比べの最少の項目']} より少ない"
            return out
        if abs(n_r - sql_r) > float(spec["項目の数の食い違いの幅"]) * max(sql_r, 1):
            out["状態"] = f"残した日の項目の数が合わない(Anki {n_r} / SQL {sql_r})= 比べを信じない"
            return out
        try:
            ev = {}
            for label, params in (("今", cur), ("新", new)):
                ef = be_f.evaluate_params_legacy(params=params, search=search, ignore_revlogs_before_ms=ign)
                et = be_t.evaluate_params_legacy(params=params, search=search, ignore_revlogs_before_ms=ign)
                ev[label] = {"残した日の log loss": (ef.log_loss * n_f - et.log_loss * n_t) / n_r,
                             "全部の log loss": ef.log_loss, "全部の RMSE": ef.rmse_bins,
                             "学ぶ用の log loss": et.log_loss}
        except InvalidInput as e:
            out["状態"] = f"記録が足りない(比べ: {e})"
            return out
        out["比べ"] = ev
        gain = (ev["今"]["残した日の log loss"] - ev["新"]["残した日の log loss"]) * 100
        out["良くなった幅"] = gain
        days = int(spec["期日を見る日"])
        before = due_count(cf, search, days)
    finally:
        cf.close(downgrade=False)
        ct.close(downgrade=False)
    cd = open_path(trial)
    try:
        apply_params(cd, name, new, reschedule=True)
        after = due_count(cd, search, days)
    finally:
        cd.close(downgrade=False)
    ratio = (after / before) if before else (1.0 if after == 0 else float("inf"))
    out.update(期日の数_今=before, 期日の数_付け直し=after, 期日の比=ratio)
    ok_gain = gain >= float(spec["良くなる幅"])
    ok_due = abs(ratio - 1) <= float(spec["期日の幅"])
    out["入れる"] = ok_gain and ok_due
    out["状態"] = ("入れる" if out["入れる"] else "入れない") + (
        f"(当たり具合 {gain:+.2f} ポイント{'・' if ok_gain else ' < '}{spec['良くなる幅']}"
        f"{'以上' if ok_gain else ''}/{days} 日先までの期日 {before} → {after}"
        f"({(ratio - 1) * 100:+.0f}%{'・幅の中' if ok_due else '・幅の外'}))")
    return out


def summary(r: dict) -> str:
    head = f"{r['プリセット']}: {r.get('状態')}"
    if "比べ" in r:
        e = r["比べ"]
        head += (f" / 残した日の log loss 今 {e['今']['残した日の log loss']:.4f} → 新 {e['新']['残した日の log loss']:.4f}"
                 f"(項目 {r['残した日の項目']}・SQL {r['残した日の項目_SQL']})"
                 f" / 全部の RMSE 今 {e['今']['全部の RMSE'] * 100:.2f}% → 新 {e['新']['全部の RMSE'] * 100:.2f}%(参考)")
    elif "カード" in r:
        head += f"(カード {r['カード']}・記録 {r['記録']})"
    return head


# ---- 書く ----

def snapshot_confs(col) -> dict:
    out = {}
    for c in col.decks.all_config():
        x = json.loads(json.dumps(c))
        for k in ("mod", "usn"):
            x.pop(k, None)
        out[c["name"]] = x
    return out


def deck_state(col) -> dict:
    keys = ("conf", "newLimit", "reviewLimit", "newLimitToday", "reviewLimitToday", "desiredRetention")
    return {d["id"]: tuple(json.dumps(d.get(k), sort_keys=True) for k in keys) for d in col.decks.all()}


def totals(col) -> tuple:
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            len(col.decks.all_names_and_ids()), col.db.scalar("select scm from col"),
            col.db.scalar("select usn from col"))


def check_written(col, before_confs, before_decks, before_tot, todo: list) -> list:
    problems = []
    after = totals(col)
    if after != before_tot:
        problems.append(f"数(カード・ノート・記録・デッキ・全同期の印・col.usn)が {before_tot} のはずが {after}")
    confs = snapshot_confs(col)
    names = {r["プリセット"]: r for r in todo}
    for n, c in before_confs.items():
        now = confs.get(n)
        if now is None:
            problems.append(f"プリセット {n} が消えた")
            continue
        if n in names:
            if not same_params([float(x) for x in now.get("fsrsParams6") or []], names[n]["新しい値"]):
                problems.append(f"{n} の FSRS の値が新しい値になっていない")
            a, b = dict(c), dict(now)
            for k in ("fsrsParams6",):
                a.pop(k, None)
                b.pop(k, None)
            if a != b:
                problems.append(f"{n} の FSRS の値のほかの欄が変わった: {[k for k in a if a.get(k) != b.get(k)]}")
        elif now != c:
            problems.append(f"ほかのプリセット {n} が変わった")
    if deck_state(col) != before_decks:
        problems.append("デッキのプリセット・上限が変わった")
    return problems


def write_done(path: str, results: list, applied: bool) -> None:
    body = json.dumps({"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "入れた": applied,
                       "結果": results}, ensure_ascii=False, indent=1).encode("utf-8")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(body)
    os.replace(path + ".tmp", path)


def restore_to(dst):
    import tidy_cards
    tidy_cards.restore(dst)
    return common.open_col()


def main(argv=None) -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--table", default=TABLE_PATH)
    ap.add_argument("--today", help="試し用:この日の朝として(YYYY-MM-DD。--col の時だけ)")
    ap.add_argument("--data-dir", help="試し用:済みの印の場所(--col の時。無ければ印を書かない)")
    ap.add_argument("--ignore-studied", action="store_true", help="試し用:今日の答えがあっても書く(--col の時だけ)")
    args = ap.parse_args(argv)
    if (args.today or args.data_dir or args.ignore_studied) and not args.col:
        common.fail("--today・--data-dir・--ignore-studied は写し(--col)の時だけ")
    data_dir = args.data_dir or common.DATA_DIR
    done = os.path.join(data_dir, DONE_NAME)
    save_done = bool(args.apply and (not args.col or args.data_dir))
    if (not args.col or args.data_dir) and os.path.exists(done):
        common.log(f"FSRS の求め直し: 済み({done})なので何もしません")
        return
    try:
        spec = load_spec(args.table)
    except common.CoachStop as e:
        common.fail(str(e))
    if args.col:
        col_path, col, auth = args.col, open_path(args.col), None
    else:
        try:
            auth = common.load_auth()
        except common.CoachStop as e:
            common.fail(str(e))
        col_path, col = common.COL_PATH, common.open_col()
    work = tempfile.mkdtemp(prefix="fsrs_refit_")
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        import board
        today = dt.date.fromisoformat(args.today) if args.today else board.anki_today(col)
        studied = 0 if args.ignore_studied else deck_knobs.studied_today(col, today)
        if studied and args.apply:
            common.log(f"FSRS の求め直し: 今日はもう学んだ(答え {studied} 件)ので、書きません(次の朝に)")
            return
        # 比べは閉じた写しで(本物・試しの col は読むだけ)
        col.close(downgrade=False)
        snap = copy_col(col_path, work, "snap")
        col = common.open_col() if not args.col else open_path(args.col)
        results = []
        for name in spec["プリセット"]:
            r = analyze(snap, name, spec, today, work)
            results.append(r)
            common.log("FSRS の求め直し: " + summary(r))
        todo = [r for r in results if r["入れる"]]
        if not args.apply:
            common.log("FSRS の求め直し: 下見だけです(--apply で書きます)")
            return
        if not todo:
            common.log("FSRS の求め直し: 入れる物はありません(1 回きりなので済みにします)")
            if save_done:
                write_done(done, results, False)
            return
        if auth:
            col, dst = common.backup(col, "before_fsrs_refit")
            common.log(f"写しを取りました: {dst}")
        before = (snapshot_confs(col), deck_state(col), totals(col))
        try:
            for r in todo:
                apply_params(col, r["プリセット"], r["新しい値"], reschedule=False)
            problems = check_written(col, *before, todo)
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                col = restore_to(dst)
            raise
        common.log(f"FSRS の求め直し: 確かめ OK・入れた {[r['プリセット'] for r in todo]}(期日はそのまま)")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                col = restore_to(dst)
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            if save_done:  # 1 回目の同期で送れている = 送っていない行の確かめで止まる時も、2 回目を走らせない
                write_done(done, results, True)
            pending = common.unsent(col, ("decks", "deck_config", "cards", "notes"))
            if pending:
                raise common.CoachStop(f"送っていない行が {pending} 個残った(1 回目の同期は済み・済みの印は置いた)")
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
        elif save_done:
            write_done(done, results, True)
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
