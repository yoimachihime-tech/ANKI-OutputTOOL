"""gemini_client の予備のモデル(2026-11-13)の試験。

本物の Gemini は呼ばない(urllib.request.urlopen を偽物に差し替える)。
docs/lib/gemini.js 側の同じ試験は tools/test_gemini.mjs の [6]。
使い方: C:\\Python314\\python.exe test_gemini_fallback.py
"""
import io
import json
import re
import sys
import urllib.error
import urllib.request

import gemini_client as g

failures = 0


def check(cond, message):
    global failures
    print(("  OK " if cond else "  NG ") + message)
    if not cond:
        failures += 1


OK_BODY = json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code, text):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(text.encode()))


SCENARIOS = {
    "503が続く": lambda: _http_error(503, '{"error":{"code":503,"status":"UNAVAILABLE"}}'),
    "時間切れ": lambda: TimeoutError("The read operation timed out"),
    "文章用の1日の上限": lambda: _http_error(
        429, "Quota exceeded for quota metric GenerateRequestsPerDayPerProjectPerModel-FreeTier"),
}
NO_SWITCH = {
    "前払いクレジット切れ": lambda: _http_error(429, "Your prepayment credits are depleted."),
    "キーの誤り(400)": lambda: _http_error(400, "API key not valid"),
}


def run(fail_primary, primary="gemini-3.5-flash", fallback="gemini-flash-lite-latest"):
    used, notices = [], []
    g._sticky_fallbacks.clear()
    g.FALLBACK_MODEL = fallback
    g.ON_MODEL_FALLBACK = lambda a, b, r: notices.append((a, b, r))

    def fake_urlopen(req, timeout=None):
        model = re.search(r"/models/([^:]+):", req.full_url).group(1)
        used.append(model)
        if model == primary:
            raise fail_primary()
        return _Resp(OK_BODY)

    real, real_sleep = urllib.request.urlopen, g.time.sleep
    urllib.request.urlopen = fake_urlopen
    g.time.sleep = lambda s: None
    text, error = None, None
    try:
        text = g.call_gemini("hello", "k", primary)
    except g.GeminiClientError as e:
        error = e
    finally:
        urllib.request.urlopen = real
        g.time.sleep = real_sleep
        g.FALLBACK_MODEL = ""
        g.ON_MODEL_FALLBACK = None
    return text, error, used, notices


def check_sticky():
    """一度切り替えたら、次の呼び出しは最初から予備を使い、知らせは1回だけ。"""
    used, notices = [], []
    g._sticky_fallbacks.clear()
    g.FALLBACK_MODEL = "gemini-flash-lite-latest"
    g.ON_MODEL_FALLBACK = lambda a, b, r: notices.append(r)

    def fake_urlopen(req, timeout=None):
        model = re.search(r"/models/([^:]+):", req.full_url).group(1)
        used.append(model)
        if model == "gemini-3.5-flash":
            raise SCENARIOS["文章用の1日の上限"]()
        return _Resp(OK_BODY)

    real = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen
    try:
        g.call_gemini("a", "k", "gemini-3.5-flash")
        first = len(used)
        g.call_gemini("b", "k", "gemini-3.5-flash")
        g.call_gemini("c", "k", "gemini-3.5-flash")
        later = used[first:]
        check(later == ["gemini-flash-lite-latest"] * 2 and len(notices) == 1,
              "1日の上限で切り替えた後は最初から予備を使う(知らせは1回)")
        used.clear()
        g.FALLBACK_MODEL = "gemini-other-lite"
        g.call_gemini("d", "k", "gemini-3.5-flash")
        check(used[0] == "gemini-3.5-flash", "予備を変えたら選んだモデルから試し直す")
    finally:
        urllib.request.urlopen = real
        g._sticky_fallbacks.clear()
        g.FALLBACK_MODEL = ""
        g.ON_MODEL_FALLBACK = None


def check_split_parts():
    """答えが 2 つ以上の parts に分かれて返る形(2026-12-08、8 回に 1 回起きた)を全部つなげて読む。"""
    data = {"candidates": [{"content": {"parts": [
        {"text": '[\n {\n  "index": 1,\n  "reading": "/skaʊld/",\n'},
        {"text": '  "meaning": "顔をしかめた"\n }\n]'},
    ]}, "finishReason": "STOP"}]}
    text = g.text_from_result(data)
    check(json.loads(text)[0]["meaning"] == "顔をしかめた", "全部の parts をつなげて読む")
    thought = {"candidates": [{"content": {"parts": [{"text": "考え", "thought": True}, {"text": '{"a":1}'}]}}]}
    check(g.text_from_result(thought) == '{"a":1}', "考えの途中(thought)の部分は除く")
    try:
        g.text_from_result({"candidates": [{"content": {"parts": []}}]})
        check(False, "文の無い答えは例外にする")
    except g.GeminiClientError:
        check(True, "文の無い答えは例外にする")


def main():
    print("gemini_client 予備のモデル")
    rescued = 0
    for name, fail in SCENARIOS.items():
        text, error, used, notices = run(fail)
        good = text == "ok" and used[-1] == "gemini-flash-lite-latest" and len(notices) == 1
        rescued += good
        check(good, f"{name}: 予備で成功し、切り替えを知らせる({' → '.join(used)})")
    print(f"  物差し: 予備で救えた形 {rescued}/{len(SCENARIOS)}")
    for name, fail in NO_SWITCH.items():
        _, error, used, notices = run(fail)
        check(error is not None and "gemini-flash-lite-latest" not in used and not notices,
              f"{name}: 予備へは切り替えない")
    _, error, used, _ = run(SCENARIOS["503が続く"], fallback="")
    check(error is not None and set(used) == {"gemini-3.5-flash"}, "予備が空なら今までどおり")
    _, error, used, _ = run(SCENARIOS["503が続く"], primary="gemini-3.8-flash-tts")
    check(error is not None and "gemini-flash-lite-latest" not in used, "TTSのモデルは切り替えない")
    _, error, used, _ = run(SCENARIOS["503が続く"], fallback="gemini-3.5-flash")
    check(error is not None, "予備が選んだモデルと同じなら切り替えない")
    # 点検で見つけた漏れ: -tts の後ろに続く名前(PC版の音声の一覧にある)
    _, error, used, _ = run(SCENARIOS["503が続く"], primary="gemini-3.1-flash-tts-preview")
    check(error is not None and "gemini-flash-lite-latest" not in used,
          "TTSのプレビュー版(-tts-preview)も切り替えない")
    # 接続の時間切れ(urllib は URLError(reason=TimeoutError) で返す)
    text, _, used, _ = run(lambda: urllib.error.URLError(TimeoutError("timed out")))
    check(text == "ok" and used[-1] == "gemini-flash-lite-latest", "接続の時間切れでも予備へ切り替える")
    # 回線そのものの失敗は予備でも同じなので切り替えない
    _, error, used, _ = run(lambda: urllib.error.URLError(OSError("getaddrinfo failed")))
    check(error is not None and "gemini-flash-lite-latest" not in used, "時間切れ以外の通信失敗は切り替えない")
    # coach 見直し 30: 頼みの中身の 400 は呼ぶ所の失敗にしない(夜の取り込みで後ろの行を止めない)。
    # キーの誤り(Google は 400 で返す)・上限・混雑は呼ぶ所の失敗のまま
    kinds = {}
    for name, fail in {"中身の400": lambda: _http_error(400, '{"error":{"status":"INVALID_ARGUMENT"}}'),
                       "キーの400": NO_SWITCH["キーの誤り(400)"],
                       "前払い切れ": NO_SWITCH["前払いクレジット切れ"]}.items():
        _, error, _, _ = run(fail, fallback="")
        kinds[name] = isinstance(error, g.GeminiCallError)
    check(kinds == {"中身の400": False, "キーの400": True, "前払い切れ": True},
          f"呼ぶ所の失敗の見分け {kinds}")
    check_sticky()
    check_split_parts()
    print("全部OK" if failures == 0 else f"{failures} 件NG")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
