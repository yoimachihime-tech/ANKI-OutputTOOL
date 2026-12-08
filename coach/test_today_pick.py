"""today_pick の試験(本物のコレクション・番組には触らない)。答えは作る前に手で付けた。
python coach/test_today_pick.py
"""
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import today_pick as tp  # noqa: E402

DAY = 86400000
T0 = 1_800_000_000_000
TIERS = {"start_tier": 1, "tiers": [
    {"tier": n, "name": f"番組{n}", "feed": f"feed{n}", "hosts": ["ok.example"], "link_text": "開く", "todo": "聞く"}
    for n in (1, 2, 3)]}
FEED = """<rss><channel>
<item><title>悪い場所</title><link>http://evil.example/x</link></item>
<item><title>新しい回</title><link>http://ok.example/{n}/new</link></item>
<item><title>前の回</title><link>http://ok.example/{n}/old</link></item>
</channel></rss>"""


def make_col(d):
    from anki.collection import Collection
    col = Collection(os.path.join(d, "t.anki2"))
    m = col.models.by_name("Basic")
    note = col.new_note(m)
    note.guid = tp.sig.guid_for(tp.KEY)
    note.fields[0] = "題"
    col.add_note(note, 1)
    return col, col.db.scalar("select id from cards where nid = ?", note.id)


def press(col, cid, at_ms, ease):
    col.db.execute("insert into revlog values (?,?,?,?,?,?,?,?,?)", at_ms, cid, -1, ease, 1, 1, 2500, 1000, 1)


def main():
    d = tempfile.mkdtemp()
    feeds = {}
    for n in (1, 2, 3):
        feeds[n] = os.path.join(d, f"f{n}.xml")
        with open(feeds[n], "w", encoding="utf-8") as f:
            f.write(FEED.format(n=n))
    col, cid = make_col(d)
    bad = 0

    def step(name, state, now, want_tier, want_new, want_title=None, feed_ok=True):
        nonlocal bad
        tier_now = state["tier"] if state["current"] else TIERS["start_tier"]
        ff = feeds.get(tier_now) if feed_ok else os.path.join(d, "無い.xml")
        # 段が動いた後の番組を読むため、plan の中で段に合うファイルを渡す
        orig = tp.fetch_items
        tp.fetch_items = lambda feed, _f=None: orig(feed, feeds[int(feed[-1])] if feed_ok else ff)
        try:
            st, fields, why = tp.plan(col, state, TIERS, now)
        finally:
            tp.fetch_items = orig
        got_new = fields is not None
        ok = st["tier"] == want_tier and got_new == want_new
        if want_title:
            ok = ok and st["current"]["title"] == want_title
        if got_new:
            ok = ok and "evil" not in fields[1] and fields[1].startswith("https://ok.example/")
        bad += not ok
        print(("OK " if ok else "NG ") + f"{name}: 段 {st['tier']}(欲しい {want_tier})・書き換え {got_new}(欲しい {want_new})・{why}")
        return st

    s = tp.load_state(os.path.join(d, "無い.json"), TIERS)
    s = step("初めての晩は段 1 の新しい回(悪い場所は飛ばす)", s, T0, 1, True, "新しい回")
    s = step("押さないで 1 晩 → 残す", s, T0 + DAY, 1, False)
    s = step("押さないで 3 晩 → 同じ段の次の回(出した回は飛ばす)", s, T0 + 3 * DAY, 1, True, "前の回")
    press(col, cid, s["current"]["at"] + 1000, 4)
    # 段 1 の回を使い切ったので、試験の番組を増やして続ける
    with open(feeds[1], "w", encoding="utf-8") as f:
        f.write(FEED.format(n=1).replace("/new", "/new2").replace("/old", "/old2"))
    s = step("簡単 1 回目 → 段はそのまま・次の回", s, T0 + 4 * DAY, 1, True)
    press(col, cid, s["current"]["at"] + 1000, 4)
    s = step("簡単 2 回目 → 段 2 へ", s, T0 + 5 * DAY, 2, True)
    press(col, cid, s["current"]["at"] + 1000, 3)
    with open(feeds[2], "w", encoding="utf-8") as f:
        f.write(FEED.format(n=2).replace("/new", "/new2"))
    s = step("正解 → そのまま(数え直し)", s, T0 + 6 * DAY, 2, True)
    press(col, cid, s["current"]["at"] + 1000, 2)
    keep = s
    s2 = step("番組が取れない晩 → 残す・数えない", s, T0 + 7 * DAY, 2, False, feed_ok=False)
    ok = s2["hard"] == keep["hard"] and s2["current"]["at"] == keep["current"]["at"]
    bad += not ok
    print(("OK " if ok else "NG ") + "取れない晩は押した数を進めない")
    with open(feeds[2], "w", encoding="utf-8") as f:
        f.write(FEED.format(n=2).replace("/new", "/new3").replace("/old", "/old3"))
    s = step("難しい 1 回目 → そのまま", s, T0 + 8 * DAY, 2, True)
    press(col, cid, s["current"]["at"] + 1000, 1)
    s = step("もう一度(2 回目)→ 段 1 へ", s, T0 + 9 * DAY, 1, True)
    col.close()
    print("全部 OK" if not bad else f"NG {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
