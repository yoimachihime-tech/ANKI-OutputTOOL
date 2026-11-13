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
    print("全部OK" if failures == 0 else f"{failures} 件NG")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
