#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gemini_client.py
-----------------
Gemini API(Generative Language API)への呼び出しをまとめたモジュール。
tts_core.pyのGoogle Cloud TTS呼び出しと同様、urllib.requestで直接REST APIを
叩く方式にしており、公式SDK(google-generativeai等)への依存は持たない。

【現状の位置づけ(2026-07-24時点)】
「AIに質問」タブ、および「習熟用(音読)」ストックへのDailyConversation由来
候補の自動生成、両方からこのモジュールを使う。AI連携はGemini APIを暫定
選択した「仮実装」であり、プロンプトの精度・モデル名は今後の調整が前提。

【APIキー】
config.jsonの"gemini_api_key"に平文で保存する(既存のGoogle Cloud TTSの
"api_key"と同じ方針)。呼び出し側(tts_gui.py)がconfigから読んで渡す。
このモジュール自体はconfig.jsonに依存しない(sheets_writer.py等と同じ設計方針)。

【API消費量の目安(2026-07-28、無料枠の上限に達しやすいため)】
1操作あたりのGemini呼び出し回数:
    - 単語タブ「AIに生成させる」      : 入力した単語1件につき1回(直列)
    - AIに質問タブ「AIに生成させる」  : 2回
      (Grammar Multi 3問で1回 + 習熟用の4問目で1回。この4問目は
       2026-07-28に片桐の要望で追加したもので、消費量が2倍になっている。
       無料枠が厳しい場合はここを任意ボタンに分離する余地がある)
    - DailyConversation「まとめてノート一覧に出力」
                                      : デッキに採用された行1件につき1回(直列)
    - DailyConversation「AIに添削させてシートに追加」
                                      : 1回(複数文をまとめて渡しても1回)
429時のリトライは_MAX_RETRIESで最大2回まで。ただし1日あたりの上限
(_is_daily_quota_error)と判定できた場合は、待っても回復しないため
リトライせず即座に打ち切る。
"""

import base64
import json
import os
import re
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request

GEMINI_ENDPOINT_TMPL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

# プロンプトはWeb版(docs/)と共有するため外部ファイルに切り出してある
# (2026-07-28、片桐の合意により実施)。プロンプトを改善したときに、
# デスクトップ版とWeb版のどちらか片方だけ直して不一致になる事故を防ぐのが目的。
#
# 置き場所を`docs/shared/`にしているのは、GitHub Pagesが`docs/`配下しか
# 配信しないため。リポジトリ直下の`prompts/`に置くとWeb版から`fetch()`できない。
#   - Python側: _load_shared_prompt()が`open()`で読む
#   - Web側   : `fetch('./shared/xxx.txt')`で読む
#
# プレースホルダは`str.format()`ではなく`{{name}}`形式の単純置換にしてある。
# format()だとプロンプト内のJSON例の波括弧を`{{`にエスケープする必要があり、
# JS側と文面が一致しなくなるため(共有ファイルの意味が薄れる)。
SHARED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "shared")


def _load_shared_prompt(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise GeminiClientError(
            f"共有プロンプトファイルを読み込めませんでした: {path}\n{e}"
        ) from e


def _fill_placeholders(template: str, **values) -> str:
    """`{{name}}`形式のプレースホルダを置換する(Web版のJSと同じ方式)。"""
    for name, value in values.items():
        template = template.replace("{{" + name + "}}", str(value))
    return template

# 429(レート制限/無料枠の上限超過)時のリトライ回数。tts_core.call_google_tts
# の3回リトライと同じ考え方(2026-07-27追加)。無料枠は「1日あたり」の上限
# であることが多く、リトライしても解決しない場合があるため、無限リトライは
# せずここで打ち切ってGeminiClientErrorとしてユーザーに伝える。
# 2026-07-28、片桐から「上限に達している時にリトライで無駄にAPIを消費して
# しまう」との指摘を受け、3回→2回に減らした(_is_daily_quota_errorで
# 1日あたりの上限と判定できた場合は、この回数を待たずに即打ち切る)。
_MAX_RETRIES = 2
_DEFAULT_RETRY_DELAY_SECONDS = 5.0
_MAX_RETRY_DELAY_SECONDS = 60.0


class GeminiClientError(Exception):
    """Gemini API呼び出し・応答パースに失敗した場合の例外。"""


class GeminiCallError(GeminiClientError):
    """API を呼ぶ段で失敗した(上限・キー・混雑・回線)。中身の問題ではないので、
    同じ頼みを後でやり直せば通りうる(2026-12-08 取り込みの見直し 21:夜の取り込みが
    これを行の失敗に数えないため)。GeminiClientError の子なので、今までの受け取り方は変わらない。"""


def _extract_retry_delay_seconds(error_detail_text: str):
    """429エラーのJSON本文から、Google側が示す`retryDelay`(例: "17s")を
    秒数で取り出す。見つからなければNone。"""
    try:
        parsed = json.loads(error_detail_text)
    except (json.JSONDecodeError, TypeError):
        return None
    for detail in parsed.get("error", {}).get("details", []):
        retry_delay = detail.get("retryDelay")
        if isinstance(retry_delay, str) and retry_delay.endswith("s"):
            try:
                return float(retry_delay[:-1])
            except ValueError:
                continue
    return None


def _is_daily_quota_error(error_detail_text: str) -> bool:
    """429エラーのJSON本文が「1日あたり」の上限(RPD: Requests Per Day)を
    示しているかを判定する(2026-07-28追加)。GeminiのQuotaFailure詳細には
    通常 quotaId に "PerDay" のような文字列が含まれる(例:
    "GenerateRequestsPerDayPerProjectPerModel-FreeTier")。1日あたりの
    上限は数分待っても回復しないため、この場合はリトライしても無駄にAPIを
    消費するだけ(片桐からの指摘)。一方、1分あたり等の短期的なレート制限は
    リトライで解決する見込みがあるため区別する。判定できない場合は
    Falseを返し、従来通りのリトライ動作にフォールバックする。"""
    normalized = re.sub(r"[\s_-]", "", (error_detail_text or "")).lower()
    return "perday" in normalized


def _is_billing_error(error_detail_text: str) -> bool:
    """429のうち「課金・前払いクレジット切れ」によるものかを判定する
    (2026-07-28追加)。

    Gemini APIは前払いクレジットが尽きた場合も429 RESOURCE_EXHAUSTEDを返すが、
    短期のレート制限と違い待っても回復しない。以前はこれを「レート制限に
    達しました」と表示したうえリトライしており、原因が伝わらず無駄な呼び出しも
    発生していた(2026-07-28に片桐の環境で実際に発生:
    "Your prepayment credits are depleted.")。

    **単なる "billing" という語だけで判定してはいけない**(2026-08-06修正)。
    Googleが無料枠の上限超過で返す標準の文面にも
    "please check your plan and billing details" が含まれるため、以前の
    実装(`"billing" in normalized`)だと**ただの無料枠20回/日の超過まで
    「前払いクレジットが尽きている」と表示**していた。片桐が実際にこの
    誤ったメッセージ(「新しいプロジェクトでキーを作り直してください」)を
    受け取っており、そのとおりに操作しても解決しない案内になっていた。
    前払いクレジット切れの実際の文面は
    "Your prepayment credits are depleted." なので、prepayment または
    credit+deplet だけで十分に判定できる。"""
    normalized = re.sub(r"[\s_-]", "", (error_detail_text or "")).lower()
    return (
        "prepayment" in normalized
        or ("credit" in normalized and "deplet" in normalized)
    )


# ---------------------------------------------------------------------------
# 予備のモデル(2026-11-13)。docs/lib/gemini.js の setFallbackModel と同じ考え方:
# 選んだモデルが混雑(5xx)・時間切れ・文章用の1日の上限で使えないときは、
# 予備のモデルへ1回だけ切り替えて呼び直す。既定は空(=使わない)。呼び出し側
# (tts_gui)が config.json の gemini_fallback_model から設定する。
# 経緯は CLAUDE.md「選んだモデルが使えないときの予備のモデル」。
# ---------------------------------------------------------------------------
DEFAULT_FALLBACK_MODEL = "gemini-flash-lite-latest"
FALLBACK_MODEL = ""
# 予備へ切り替えたときに呼ばれる関数(from_model, to_model, reason)。
ON_MODEL_FALLBACK = None

_MODEL_IN_URL_RE = re.compile(r"/models/([^:/]+):")


def _switchable(message: str, reason: str) -> "GeminiClientError":
    err = GeminiCallError(message)
    err.can_switch_model = True
    err.switch_reason = reason
    return err


def _is_timeout(e: BaseException) -> bool:
    if isinstance(e, TimeoutError):
        return True
    reason = getattr(e, "reason", None)
    return isinstance(reason, TimeoutError) or "timed out" in str(e)


_TTS_MODEL_RE = re.compile(r"-tts(\b|-|$)", re.IGNORECASE)


def is_gemini_tts_model(name: str) -> bool:
    """音声合成用のモデルか(docs/lib/gemini.js の isGeminiTtsModel と同じ判定。
    gemini-3.1-flash-tts-preview のように -tts の後ろに続く名前も拾う)。"""
    return bool(_TTS_MODEL_RE.search(name or ""))


# 一度切り替えたら、しばらくは最初から予備を使う(2026-11-13の点検で追加)。
# 毎回まず混んだモデルを試すと、1日の上限ではその日のあいだ429を1回ずつむだに
# 投げ、時間切れでは呼ぶたびに待たされる。
# {選んだモデル: (予備, 期限の印)}。期限の印は ("day", 太平洋時間の日付) か
# ("until", 時刻)。docs/lib/gemini.js の stickyFallbacks と同じ考え方。
_STICKY_FALLBACK_SECONDS = 300
_sticky_fallbacks = {}


def _pacific_date() -> str:
    """無料枠の1日の区切り(太平洋時間)のおおよその日付。夏時間は無視する
    (ずれても予備を使う時間が1時間延びる・縮むだけ)。"""
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - 8 * 3600))


def _sticky_active(model: str, fallback: str) -> bool:
    entry = _sticky_fallbacks.get(model)
    if not entry or entry[0] != fallback:
        return False
    kind, value = entry[1]
    alive = (value == _pacific_date()) if kind == "day" else (time.time() < value)
    if not alive:
        _sticky_fallbacks.pop(model, None)
    return alive


def _remember_fallback(model: str, fallback: str, reason: str) -> None:
    mark = (("day", _pacific_date()) if reason == "daily_quota"
            else ("until", time.time() + _STICKY_FALLBACK_SECONDS))
    _sticky_fallbacks[model] = (fallback, mark)


def _post_gemini_request(url: str, body: dict, api_key: str, timeout: int,
                         max_retries: int = _MAX_RETRIES) -> dict:
    """予備のモデルへの切り替えを含めた入口。中身は _post_to_model。"""
    m = _MODEL_IN_URL_RE.search(url)
    model = urllib.parse.unquote(m.group(1)) if m else ""
    fallback = (FALLBACK_MODEL or "").strip()
    if (not fallback or not model or fallback == model
            or is_gemini_tts_model(model) or is_gemini_tts_model(fallback)):
        return _post_to_model(url, body, api_key, timeout, max_retries)
    fb_url = url.replace(f"/models/{m.group(1)}:", f"/models/{urllib.parse.quote(fallback)}:", 1)
    if _sticky_active(model, fallback):
        return _post_to_model(fb_url, body, api_key, timeout, max_retries)
    try:
        # PC版はもともと時間切れをやり直さない(すぐ予備へ回る)。
        return _post_to_model(url, body, api_key, timeout, max_retries)
    except GeminiClientError as e:
        if not getattr(e, "can_switch_model", False):
            raise
        reason = getattr(e, "switch_reason", "")
        _remember_fallback(model, fallback, reason)
        if ON_MODEL_FALLBACK:
            try:
                ON_MODEL_FALLBACK(model, fallback, reason)
            except Exception:  # noqa: BLE001  知らせの失敗で生成を止めない
                pass
        try:
            return _post_to_model(fb_url, body, api_key, timeout, max_retries)
        except GeminiClientError as e2:
            raise GeminiCallError(
                f"選んだモデル({model})が使えなかったため予備のモデル({fallback})でも"
                f"試しましたが、失敗しました。\n・{model}: {e}\n・{fallback}: {e2}"
            ) from e2


def _post_to_model(url: str, body: dict, api_key: str, timeout: int,
                   max_retries: int = _MAX_RETRIES) -> dict:
    """Gemini APIへのPOSTリクエストを行い、レスポンスのJSONをdictで返す共通処理。
    429(レート制限/無料枠上限)が返った場合は、Google側が示すretryDelay
    (無ければ既定値)だけ待って最大_MAX_RETRIES回リトライする。ただし
    1日あたりの上限超過と判定できる場合は、リトライしても短時間では
    回復しないため即座に打ち切る(_is_daily_quota_error)。"""
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Goog-Api-Key": api_key,
    }
    last_detail = None
    for attempt in range(max_retries):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            last_detail = detail
            if e.code == 429:
                if _is_billing_error(detail):
                    raise GeminiCallError(
                        "このAPIキーのプロジェクトは前払いクレジットが尽きているため"
                        "利用できません(レート制限ではないので、待っても回復しません)。"
                        "\n\n"
                        "対処: 課金は必須ではありません。"
                        "https://aistudio.google.com/apikey で「APIキーを作成」する際に、"
                        "既存のプロジェクトではなく「新しいプロジェクト」を選んで"
                        "キーを作り直し、⚙設定のキーを差し替えてください"
                        "(2026-07-28にこの方法で解決済み)。\n"
                        "有料のまま使い続ける場合は https://ai.studio/projects で"
                        f"クレジットを追加してください。\n\n詳細: {detail}"
                    ) from e
                if _is_daily_quota_error(detail):
                    raise _switchable(
                        "Gemini APIの1日あたりのリクエスト数上限に達しました。"
                        "時間を置いてもすぐには回復しないため、リトライは行わず"
                        "打ち切りました。翌日まで待つか、⚙設定でモデルを変更する、"
                        f"または有料プランへの切り替えをご検討ください。\n詳細: {detail}",
                        "daily_quota",
                    ) from e
                if attempt < max_retries - 1:
                    delay = _extract_retry_delay_seconds(detail) or _DEFAULT_RETRY_DELAY_SECONDS
                    time.sleep(min(delay, _MAX_RETRY_DELAY_SECONDS))
                    continue
                raise GeminiCallError(
                    "Gemini APIの利用上限(レート制限)に達しました。しばらく"
                    "時間をおくか、⚙設定でモデルを変更する、または有料プランへの"
                    f"切り替えをご検討ください。\n詳細: {detail}"
                ) from e
            if e.code >= 500:
                # Google側の一時的な過負荷(503 UNAVAILABLE「currently
                # experiencing high demand」等、2026-07-28に片桐の環境で発生)。
                # 429と違い長期の割り当て超過ではなく、数秒〜数十秒待てば
                # 解消することが多いため、429と同じ回数だけ短い間隔でリトライする。
                if attempt < max_retries - 1:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise _switchable(
                    "Gemini APIが一時的に混雑しています(モデルの需要が高い状態)。"
                    "しばらく時間をおくか、⚙設定で別のモデルを選んでください。"
                    f"\n詳細: {detail}",
                    "overloaded",
                ) from e
            key_problem = "api_key" in detail.lower() or "api key" in detail.lower()  # キーの誤りも 400 で返る
            if 400 <= e.code < 500 and e.code not in (401, 403, 404) and not key_problem:
                # 400 など = この頼みの中身が受け付けられなかった(キー・モデル名の誤りではない)。
                # 呼ぶ所の失敗にすると、夜の取り込みで後ろの行まで毎晩「待ち」になる(coach 見直し 30)
                raise GeminiClientError(f"Gemini API呼び出しに失敗しました: {detail}") from e
            raise GeminiCallError(f"Gemini API呼び出しに失敗しました: {detail}") from e
        except Exception as e:  # noqa: BLE001
            last_detail = str(e)
            if _is_timeout(e):
                # 2026-11-13: 応答が無いのはモデルの混雑のことが多い。予備へ回せるよう印を付ける。
                raise _switchable(
                    f"Gemini APIが応答しませんでした(モデルが混み合っている可能性があります)。"
                    f"⚙設定で別のモデルを選ぶか、時間をおいてもう一度お試しください。\n詳細: {e}",
                    "timeout",
                ) from e
            raise GeminiCallError(f"Gemini API呼び出しに失敗しました: {e}") from e

    raise GeminiCallError(f"Gemini API呼び出しに失敗しました: {last_detail}")


def call_gemini(prompt: str, api_key: str, model: str, timeout: int = 60,
                response_schema: dict = None) -> str:
    """Gemini APIにプロンプトを送り、生成されたテキストをそのまま返す。

    response_schema を渡すと構造化出力になり、応答がそのスキーマどおりの
    JSONに限定される(2026-10-07追加)。出力が長い呼び出しでは、JSONを
    「頼む」だけだと途中で壊れることがあった: 「AIに質問」に意味・本質問題を
    足したとき、gemini-3.5-flash-lite で指定なしだと2回中1回、
    responseMimeType だけ指定しても3回中1回壊れた。"""
    if not api_key:
        raise GeminiCallError("Gemini APIキーが設定されていません。")

    url = GEMINI_ENDPOINT_TMPL.format(model=model)
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if response_schema:
        body["generationConfig"] = {
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
        }
    result = _post_gemini_request(url, body, api_key, timeout)
    return text_from_result(result)


def text_from_result(result: dict) -> str:
    """応答から生成テキストを取り出す。**text を持つ部分(parts)を全部つなげる**(2026-12-08)。

    Gemini はときどき答えを 2 つ以上の parts に分けて返す(gemini-3.5-flash-lite で、単語カードの
    頼み 8 回のうち 1 回)。以前は parts[0] だけを読んでいたため、答えが途中で切れて
    「JSONとして解析できませんでした」になっていた。考えの途中(thought: true)の部分は除く。
    docs/lib/gemini.js の textFromResponse と同じ規則。"""
    try:
        parts = result["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError) as e:
        raise GeminiClientError(f"Gemini APIの応答形式が想定と異なります: {result}") from e
    texts = [p["text"] for p in parts or [] if isinstance(p.get("text"), str) and not p.get("thought")]
    if not texts:
        raise GeminiClientError(f"Gemini APIの応答形式が想定と異なります: {result}")
    return "".join(texts)


def translate_to_japanese(
    sentences: list, api_key: str, model: str, timeout: int = 120,
    batch_size: int = 30,
) -> list:
    """英文のリストを日本語訳のリストにして返す(入力と同じ長さ、同じ順序)。

    既存ノートの `AnswerJA`(「2. セルフチェック」の表に出す正解文の日本語訳)を
    後から埋めるための移行用ヘルパー。`tools/migrate_grammar_multi_answerja.py`
    が使う。**カード生成の経路では使わない**(新しいカードの answer_ja は
    Geminiが問題と一緒に返すもので、共有プロンプトのルール7が担当する)。

    訳せなかった要素はNone(呼び出し側がどれが落ちたかを表示できるように、
    詰めずに位置を保つ)。generate_vocab_cards_from_words等と同じ設計。

    `index`(1始まり)で対応付けるのは、モデルが1件飛ばす・順序を入れ替える
    ことがあり、配列の位置をそのまま信じると**別の英文の訳が付いたカードが
    静かに出来上がる**ため(字面だけでは気づきにくい)。

    batch_sizeが他のバッチ処理(BATCH_SIZE=10)より大きいのは、1件あたりの
    出力が1文の訳だけで短く、出力トークン上限に当たりにくいため。件数分の
    呼び出し回数を減らすほうが、無料枠の1日あたり上限に対して有利。
    """
    if not api_key:
        raise GeminiCallError("Gemini APIキーが設定されていません。")

    results: list = [None] * len(sentences)
    for chunk in _chunk_for_batch(list(enumerate(sentences)), batch_size):
        numbered = "\n".join(
            "[%d] %s" % (i + 1, text) for i, (_, text) in enumerate(chunk)
        )
        prompt = (
            "次の英文それぞれに、自然な日本語訳を付けてください。\n"
            "・文全体を訳すこと。語句だけを抜き出したり、文法の解説を"
            "書いたりしないこと。\n"
            "・HTMLタグ(<b>など)は訳文に含めないこと。入力に含まれて"
            "いても、訳文からは取り除くこと。\n"
            "・indexは入力の番号をそのまま返すこと。\n\n"
            + numbered
        )
        url = GEMINI_ENDPOINT_TMPL.format(model=model)
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "index": {"type": "INTEGER"},
                            "ja": {"type": "STRING"},
                        },
                        "required": ["index", "ja"],
                    },
                },
            },
        }
        result = _post_gemini_request(url, body, api_key, timeout)
        text = text_from_result(result)
        parsed = json.loads(text)
        aligned = _align_batch_results(parsed, len(chunk))
        for (orig_idx, _), entry in zip(chunk, aligned):
            if isinstance(entry, dict) and entry.get("ja"):
                results[orig_idx] = str(entry["ja"]).strip()
    return results


def list_gemini_models(api_key: str, timeout: int = 30) -> list:
    """generateContentに対応しているGeminiモデルの名前一覧を取得する
    (例: "gemini-flash-latest")。

    2026-10-05: ページ送り(nextPageToken)に対応した。以前は1ページ目しか
    読んでおらず、モデルが増えると後ろの方が一覧から黙って消えていた
    (Web版 docs/lib/gemini.js の listModels と同じ修正)。"""
    if not api_key:
        raise GeminiCallError("Gemini APIキーが設定されていません。")

    names = []
    page_token = ""
    for _ in range(20):  # ページ送りが止まらない応答で無限ループしないための上限
        url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
        if page_token:
            url += "&pageToken=" + urllib.parse.quote(page_token)
        req = urllib.request.Request(url, headers={"X-Goog-Api-Key": api_key})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            raise GeminiClientError(f"Geminiモデル一覧の取得に失敗しました: {detail}") from e
        except Exception as e:  # noqa: BLE001
            raise GeminiClientError(f"Geminiモデル一覧の取得に失敗しました: {e}") from e

        for m in result.get("models", []):
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            name = m.get("name", "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            # 音声合成・画像などのモデルは文章を作れないので候補に出さない
            # (2026-10-26。Web版の isNonTextModel と同じ規則。以前は出していたため、
            # 一覧の先頭に来た画像用モデルが既定に選ばれることがあった)。
            if name and not is_non_text_model(name):
                names.append(name)
        page_token = result.get("nextPageToken") or ""
        if not page_token:
            break
    return sorted(set(names))


#: 既定の文章生成モデル(最新のFlashを指す別名)。Web版の DEFAULT_TEXT_MODEL と同じ。
DEFAULT_TEXT_MODEL = "gemini-flash-latest"

_NON_TEXT_MODEL_RE = re.compile(
    r"tts|image|imagen|veo|lyria|embedding|aqa|robotics|computer-use|native-audio|live",
    re.IGNORECASE)


def is_non_text_model(name: str) -> bool:
    """文章生成に使えないモデル(音声合成・画像・埋め込み等)か。
    docs/lib/gemini.js の isNonTextModel と同じ規則。"""
    return bool(_NON_TEXT_MODEL_RE.search(name or ""))


# ---------------------------------------------------------------------------
# Gemini TTS(音声合成、2026-10-05追加)
#
# 2026年9月に公開された Gemini 3.8 Flash TTS / Flash-Lite TTS は、
# Cloud Text-to-Speech API ではなく Gemini API(このファイルが呼んでいる
# generateContent)から使う。Web版 docs/lib/gemini.js の generateSpeech と同じ。
# 応答は RIFF ヘッダー付きの WAV(24kHz・モノラル・16bit)。古いプレビュー版は
# ヘッダー無しの PCM('audio/L16;codec=pcm;rate=24000')を返すので WAV に包み直す。
# ---------------------------------------------------------------------------

GEMINI_TTS_MODELS = [
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-2.5-pro-preview-tts",
    "gemini-2.5-flash-preview-tts",
]


def gemini_tts_supports_style(model: str) -> bool:
    """読み方の指示(speechMetadata.style)に対応しているモデルか(3.8以降)。
    古いモデルにこのフィールドを送ると400になりうる。"""
    m = re.match(r"^gemini-(\d+)(?:\.(\d+))?", model or "")
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2) or 0)
    return major > 3 or (major == 3 and minor >= 8)


def _pcm_to_wav(pcm: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


def generate_speech_wav(text: str, api_key: str, model: str, voice_name: str,
                        style: str = "", timeout: int = 120) -> bytes:
    """Gemini TTS で text を読み上げ、WAV(16bit)のバイト列を返す。"""
    if not api_key:
        raise GeminiCallError("Gemini APIキーが設定されていません(Gemini TTSに必要です)。")
    part = {"text": text}
    if style and gemini_tts_supports_style(model):
        part["speechMetadata"] = {"style": style}
    body = {
        "contents": [{"role": "user", "parts": [part]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
        },
    }
    # 音声は1フィールド=1回呼ぶので、分あたりのレート制限に当たりやすい。
    # テキスト生成より多めにリトライする(Web版と同じ4回)。
    data = _post_gemini_request(GEMINI_ENDPOINT_TMPL.format(model=model), body, api_key,
                                timeout, max_retries=4)
    candidate = (data.get("candidates") or [{}])[0]
    for p in (candidate.get("content") or {}).get("parts") or []:
        inline = p.get("inlineData") or {}
        if inline.get("data"):
            raw = base64.b64decode(inline["data"])
            if raw[:4] == b"RIFF":
                return raw
            mime = inline.get("mimeType", "")
            rate = re.search(r"rate=(\d+)", mime)
            return _pcm_to_wav(raw, int(rate.group(1)) if rate else 24000)
    raise GeminiClientError(
        f"Gemini TTSから音声が返ってきませんでした(理由: {candidate.get('finishReason', '不明')})。"
        "TTS用のモデル(名前が -tts で終わるもの)を選んでいるか確認してください。"
    )


def _extract_json(text: str) -> dict:
    """Gemini応答からJSONオブジェクトを抜き出す(```json ... ``` で囲まれる場合に対応)。"""
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fence_match.group(1) if fence_match else text.strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as e:
        raise GeminiClientError(f"Gemini応答をJSONとして解析できませんでした: {text[:300]}") from e


def _item_from_parsed(parsed: dict, source_key: tuple, source_label) -> dict:
    """Geminiが返したJSON(dict)を、build_shuujuku_v1.build_deck()向けのitem形式に整形する。"""
    return {
        "pattern": parsed.get("pattern", ""),
        "meaning": parsed.get("meaning") or None,
        "examples": [tuple(ex) for ex in parsed.get("examples", [])],
        "expl": parsed.get("expl") or None,
        "source_key": source_key,
        "source_label": source_label,
    }


# プロンプトはWeb版と共有するため外部ファイルに切り出してある(2026-07-29、
# 他の共有プロンプトと同じ理由。以前はこのモジュール内のみのインライン
# 文字列だったが、Web版にDailyConversation→習熟用の連携を追加するにあたり
# 共有化した)。docs/shared/shuujuku_dailyconv_prompt.txt
ROW_TO_ITEM_PROMPT_PATH = os.path.join(SHARED_DIR, "shuujuku_dailyconv_prompt.txt")


# ---------------------------------------------------------------------------
# まとめて生成(バッチ、2026-08-06追加)
# ---------------------------------------------------------------------------
#
# 以前は「単語N件 → N回」「添削結果N行 → N回」と1件ずつ直列に呼んでいた。
# 無料枠の1日あたりの上限は**リクエスト数**で数えられるため(2026-08-06に
# gemini-3.5-flashで20回/日にぶつかった)、1件ずつ呼ぶ方式は上限に極端に
# 当たりやすい。上限値そのものはGoogleの都合でよく変わるので、「上限が
# いくつであれ消費を1/Nにする」こちらのほうが対策として本質的
# (片桐の指摘: 上限を追いかけるカウンタだけでは無意味になりやすい)。
#
# **プロンプトはWeb版と共有しているため、片方だけをバッチ化することは
# できない**(docs/shared/word_card_prompt.txt・shuujuku_dailyconv_prompt.txt
# は入力が複数件・出力がJSON配列という前提に書き換わっている)。Web版と
# 揃えるためにこちらも同じ形に変更してある。

#: 1回のリクエストに詰め込む件数の上限。全件を1回に詰めないのは、件数が
#: 増えると応答が出力トークン上限で途中で切れ、そのバッチが丸ごと失敗する
#: ため。Web版の gemini.js の BATCH_SIZE と同じ値に保つこと。
BATCH_SIZE = 10


def _chunk_for_batch(items: list, size: int = BATCH_SIZE) -> list:
    """itemsをsizeごとのリストに分割する。"""
    return [items[i:i + size] for i in range(0, len(items), size)]


def _align_batch_results(parsed, count: int) -> list:
    """バッチ応答(オブジェクトの配列)を、入力の並び順に対応付け直す。

    各要素の`index`(1始まり、プロンプトで必ず含めるよう指示している)を頼りに
    する。**配列の位置をそのまま信じない**のは、モデルが1件飛ばす・順序を
    入れ替えることがあり、そうなると別の単語の解説が付いたカードが静かに
    出来上がってしまうため(内容が入れ替わっても字面だけでは気づきにくい)。
    `index`が使えない要素だけ、埋まっていない位置へ順に詰める。

    2026-10-26に厳しくした(以前は index が使えない要素を空いている位置へ順に
    詰めていたため、index が [1, 2, 2] と重複すると2件目の内容が3件目に付き、
    0始まり [0, 1, 2] だと全件が1つずつずれていた)。
      - 0始まりで揃っている(0 を含み、最大が count-1)なら1つずらして読む。
      - index が1件でも使えれば index だけを信じ、使えない・重複した要素は捨てる。
      - どの要素にも index が無いときだけ、並び順をそのまま使う。

    戻り値は長さcountのリストで、生成されなかった位置はNone。
    Web版の gemini.js の alignBatchResults() と同じ挙動にすること。
    """
    out = [None] * count
    entries = [e for e in (parsed if isinstance(parsed, list) else []) if isinstance(e, dict)]
    indices = [_batch_index_of(e) for e in entries]
    valid = [v for v in indices if v is not None]

    if not valid:
        for i, entry in enumerate(entries[:count]):
            out[i] = entry
        return out

    zero_based = 0 in valid and max(valid) <= count - 1
    for entry, idx in zip(entries, indices):
        if idx is None:
            continue
        slot = idx if zero_based else idx - 1
        if 0 <= slot < count and out[slot] is None:
            out[slot] = entry
    return out


def _batch_index_of(entry: dict):
    """応答の index を整数として読む(数字の文字列も可。真偽値などは不可)。"""
    v = entry.get("index")
    if isinstance(v, bool):  # boolはintのサブクラスなので明示的に弾く
        return None
    if isinstance(v, (int, float)) and float(v).is_integer():
        return int(v)
    # isdigit() は「²」や全角数字も真になるので使わない(JS版の \d と揃える)
    if isinstance(v, str) and re.fullmatch(r"\s*[0-9]+\s*", v):
        return int(v)
    return None


class BatchResults(list):
    """まとめて生成の戻り値。途中のまとまりで止まった場合、その理由を
    `batch_error` に持つ(それまでに生成できた分はリストに入っている)。"""

    batch_error = ""


def _run_batches(items: list, handle_chunk) -> "BatchResults":
    """itemsをBATCH_SIZEごとにhandle_chunk(chunk)へ渡し、入力と同じ並びで返す。

    **途中のまとまりが失敗しても、それまでに成功したまとまりの結果は捨てない**
    (2026-10-26)。以前は例外がそのまま外へ抜け、15件中最初の10件が成功して
    いても2回目で上限(429)に当たると全件失敗扱いになっていた。失敗した
    まとまり以降は呼ばない。最初のまとまりから失敗したときは従来どおり例外。
    Web版の gemini.js の runBatches() と同じ挙動。
    """
    results = BatchResults([None] * len(items))
    done = 0
    for chunk in _chunk_for_batch(items):
        try:
            out = handle_chunk(chunk)
        except Exception as e:  # noqa: BLE001 — JS版と同じく、どの失敗でも成功分は残す
            if done == 0:
                raise
            results.batch_error = str(e)
            break
        for i, value in enumerate(out):
            results[done + i] = value
        done += len(chunk)
    return results


def generate_shuujuku_items_from_rows(rows: list, api_key: str, model: str) -> list:
    """DailyConversationのシート行(sheets_reader.fetch_pending_rowsの要素)から、
    build_shuujuku_v1.build_deck()に渡せるitem dictをまとめて生成する。

    rows: id, original, corrected, explanation などのキーを持つdictのリスト
    戻り値: rowsと同じ長さのリスト。生成できなかった件はNone(呼び出し側が
            どの行が失敗したかを利用者に伝えられるよう、詰めずに位置を保つ)。
    バッチ全体が失敗した場合はGeminiClientErrorを送出する。
    """
    def handle_chunk(chunk):
        lines = "\n\n".join(
            f"[{i + 1}]\n原文: {row.get('original', '')}\n"
            f"添削後: {row.get('corrected', '')}\n解説: {row.get('explanation', '')}"
            for i, row in enumerate(chunk)
        )
        prompt = _fill_placeholders(
            _load_shared_prompt(ROW_TO_ITEM_PROMPT_PATH),
            count=str(len(chunk)),
            items=lines,
        )
        parsed = _extract_json_array(call_gemini(prompt, api_key, model))
        return [
            None if entry is None else _item_from_parsed(
                entry,
                source_key=("dailyconv", chunk[i].get("id", "")),
                source_label="由来: DailyConversation",
            )
            for i, entry in enumerate(_align_batch_results(parsed, len(chunk)))
        ]

    return _run_batches(rows, handle_chunk)


# ---------------------------------------------------------------------------
# Grammar Multi (文法・複数出題形式) — 「AIに質問」タブの出力先(2026-07-27追加)
# ---------------------------------------------------------------------------
#
# 以前は「AIに質問」タブの回答も習熟用(ATSU方式・音読練習用)ストックへ
# 追加していたが、「習熟用タブに飛ぶ内容と同じでダブっている」との指摘を
# 受けた。習熟用は「音読による習熟」が目的、Grammar Multiは「知識を深める」
# ための出題形式であり、目的が異なるため出力先を分離した。
#
# 正典は`build_grammar_multi_v1_updated.py`(claude.aiプロジェクト側からの
# 2026-07-27時点のコピー、MODEL_ID 1907250010123)。CSS・テンプレートHTML・
# choice()/whynot_item()/example_en()/example_ja()ヘルパー関数は記憶から
# 再構築せずこのファイルの定義をそのままインポートして使う。

try:
    import build_grammar_multi_v1_updated as _grammar_multi_canon
    GRAMMAR_MULTI_CANON_AVAILABLE = True
except ImportError:
    GRAMMAR_MULTI_CANON_AVAILABLE = False


# プロンプトはWeb版と共有するため外部ファイルに切り出してある
# (2026-07-28、単語カードと同じ方式。docs/shared/grammar_multi_prompt.txt)。
GRAMMAR_MULTI_PROMPT_PATH = os.path.join(SHARED_DIR, "grammar_multi_prompt.txt")
# 応答の構造(2026-10-07追加)。Web版の docs/lib/gemini.js も同じファイルを使う。
GRAMMAR_MULTI_RESPONSE_SCHEMA_PATH = os.path.join(SHARED_DIR, "grammar_multi_response_schema.json")


def _extract_json_array(text: str) -> list:
    """Gemini応答からJSON配列を抜き出す(```json ... ``` で囲まれる場合に対応)。"""
    fence_match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
    candidate = fence_match.group(1) if fence_match else text.strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as e:
        raise GeminiClientError(f"Gemini応答をJSON配列として解析できませんでした: {text[:300]}") from e


# 日本語の指示文(「〜しなさい。」等)の直後に、改行なしで引用符付き英文が
# 続く箇所を検出する(2026-07-28追加)。Grammar MultiのQuestionフィールドは
# Geminiが「指示文+英文」を1つの文字列として返すため、そのままでは
# 「選びなさい。'She showed...'」のように改行なしで並んでしまい読みにくい
# (Ankiフィールドはmustacheで生HTML展開されるため、改行させるには明示的な
# <br>が必要)。
# 次の断片の先頭が引用符・英字に加えて「(1)」のような連番ラベルの場合も
# 境界とみなす(2026-07-29追加)。「記述式・書き換え問題」でGeminiが
# 「(1) Good lighting helps. (2) It makes the room look spacious.」のように
# 引用符を使わず連番ラベルだけで文を並べることがあり、そのままだと
# 改行が一切入らず1つの段落になってしまっていたための対応。
_SENTENCE_BOUNDARY_LOOKAHEAD = r"(?:[\"'“”‘’A-Za-z]|\(\d+\))"
_JA_EN_BOUNDARY_RE = re.compile(r"([。！？])\s*(?=" + _SENTENCE_BOUNDARY_LOOKAHEAD + r")")
# 英文側が複数文にわたる場合、文末(.!?)+空白+次の文の頭(引用符/大文字/
# 連番ラベル)の境目でも改行する。
_EN_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?])\s+(?=" + _SENTENCE_BOUNDARY_LOOKAHEAD + r")")


def _format_question_html(text: str) -> str:
    """日本語の指示文と、それに続く英文の間、および英文が複数文ある場合は
    文と文の間に<br>を挿入する。"""
    if not text:
        return text
    text = _JA_EN_BOUNDARY_RE.sub(r"\1<br><br>", text)
    # 既存の<br>を境に分割し、<br>以外の断片だけに文区切りの<br>を適用する
    # (挿入済みの<br><br>自体を誤って再分割しないため)。
    parts = re.split(r"(<br\s*/?>)", text)
    return "".join(
        p if re.match(r"<br\s*/?>", p) else _EN_SENTENCE_BREAK_RE.sub("<br>", p)
        for p in parts
    )


def _prefix_answer_with_correct_opt(answer: str, choices: list, correct_opt: str) -> str:
    """選択問題(choicesが空でない)の場合、Answerフィールドの先頭に正解の
    選択肢ラベル(例: "(B) ")を付ける(2026-07-28追加。選択肢のうちどれが
    正解かカード裏面を見ただけでは分からないという指摘への対応)。
    誤り訂正・記述式問題(choicesが空)の場合はanswerをそのまま返す。

    correct_opt(Geminiが返す正解のopt)がchoicesの実際のoptと一致しない・
    空文字などの場合は、answerとchoicesの各textを突き合わせて(前後空白・
    大小文字を無視)一致するものを探すフォールバックを行う。それでも
    特定できなければ記号無しのまま返す(誤った記号を付けるより安全)。"""
    if not choices or not answer:
        return answer
    valid_opts = {c.get("opt", "").strip().upper() for c in choices if c.get("opt")}
    opt = (correct_opt or "").strip().upper()
    if opt not in valid_opts:
        normalized_answer = answer.strip().casefold()
        opt = ""
        for c in choices:
            if (c.get("text") or "").strip().casefold() == normalized_answer:
                opt = c.get("opt", "").strip().upper()
                break
    if not opt:
        return answer
    return f"({opt}) {answer}"


# ---------------------------------------------------------------------------
# 意味・本質問題(2026-10-07追加)
# ---------------------------------------------------------------------------
#
# 「AIに質問」の3問に加えて、質問の核心にある語句が**本質的に何を意味するか**を
# 日本語の3択で問う問題を0〜3問作る。片桐の提案した形式:
#
#   「unless otherwise instructed（別段の指示がない限り）」における otherwise の
#   本質的な意味として最も適切なものはどれ？
#   (A) そうではない状況では（さもないと） (B) それとは別の方法で …
#
# それまでのカード3「3. 誤答理由の想起」は、表がカード1と同じ(Question+選択肢)
# で重複していたため廃止し、意味・本質問題は**独立したノート**として足す
# (1ノート=1カードの運用ルールどおり)。既存のフィールドにそのまま収まるので
# ノートタイプのフィールドは増えない。詳細はCLAUDE.mdの同名の節。
#
# 試作(gemini-3.5-flash-lite、4テーマ×2回)で見えた弱点は、プロンプトで
# 頼むだけでは守られなかったので、ここで機械的に確かめる:
#   - 正解の位置が(B)に偏る(9問中7問)        → 位置はこちらで並べ替える
#   - 正解の選択肢だけが長く詳しい             → 他の平均の1.4倍以上かつ5字以上長ければ捨てる
#   - 接頭辞・接尾辞や語源の説明は作り話になる → targetが「-」で始まる/終わるものは捨てる
#   - 問題文に英語の語句が入らない            → 「英語(和訳)」が無ければ捨てる
#   - 例文の英語が誤っている(unlessが抜けた)  → 問題文の英語を含まない例文は捨てる
#   - 誤答の理由のキー名が"text"になる         → "reason"が無ければ"text"を読む
#
# **docs/lib/gemini.js の同名の処理と結果が一致すること**
# (tools/verify_grammar_multi_parity.mjs で固定している)。

GRAMMAR_MULTI_MEANING_PATTERN = "意味・本質問題"
MAX_MEANING_ITEMS = 3

# docs/lib/tts.js の JAPANESE_CHAR_RE と同じ範囲
# (ひらがな/カタカナ/CJK統合漢字/半角カタカナ)。
_JA_CHAR_RE = re.compile(r"[぀-ゟ゠-ヿ一-鿿ｦ-ﾟ]")
_KAGI_RE = re.compile(r"「([^」]+)」")
_OPT_LETTERS = "ABCD"
# 正解の選択肢が、誤答の平均の何倍以上長ければ捨てるか。正解だけが長く
# 詳しいと、読まずに当てられる。プロンプトで「長さをそろえる」と頼んでも
# 守られないことがあった(2026-10-07、「時制の一致」の質問で said を問う
# 問題が 26字/34字/45字(正解) = 平均の1.5倍で出た)。試作で良いと判断した
# 問題はどれも1.3倍未満だった。
_MAX_CORRECT_LENGTH_RATIO = 1.4
# 比だけだと短い選択肢(正解7字・誤答5字)まで捨てるので、差の下限も見る
# (2026-12-10、相談役の23。両方を満たす時だけ捨てる)。
_MIN_CORRECT_LENGTH_DIFF = 5


def _english_phrase_in_question(question: str) -> str:
    """問題文の「英語の語句(和訳)」から英語の語句を取り出す。無ければ空文字。

    「」が複数あるときは、英字を含み日本語を含まない最初のものを使う
    (「動名詞(-ing)」のような日本語の用語を拾わないため)。"""
    for m in _KAGI_RE.finditer(question or ""):
        inner = re.split(r"[（(]", m.group(1), maxsplit=1)[0].strip()
        if re.search(r"[A-Za-z]", inner) and not _JA_CHAR_RE.search(inner):
            return inner
    return ""


def _normalize_for_match(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    text = text.replace("’", "'").replace("‘", "'")
    return " ".join(text.lower().split())


def _seeded_permutation(n: int, seed_text: str) -> list:
    """seed_textから決まる 0..n-1 の並べ替えを返す。

    **docs/lib/gemini.js の seededPermutation() と同じ並びになること**
    (Python版とWeb版で同じ入力から同じカードを作るため)。乱数ライブラリは
    言語ごとに系列が違うので使わず、文字列ハッシュ+MINSTD(乗数48271)の
    線形合同法で Fisher-Yates を回す。積は 2^31×48271 ≈ 1.0e14 で、
    JavaScriptの数値でも誤差なく計算できる範囲に収まる。"""
    h = 0
    for ch in seed_text:
        h = (h * 31 + ord(ch)) % 4294967296
    state = h % 2147483646 + 1
    order = list(range(n))
    for i in range(n - 1, 0, -1):
        state = state * 48271 % 2147483647
        j = state % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order


def _meaning_note_from_raw(raw, seed_text: str):
    """Geminiが返した意味・本質問題1件を、3問と同じ形の生ノートへ直す。
    使えないものはNone(呼び出し側で捨てる)。"""
    if not isinstance(raw, dict):
        return None
    target = str(raw.get("target") or "").strip()
    # 接頭辞・接尾辞(-ce / -ing など)は対象外。語源の説明がもっともらしい
    # 作り話になり、プロンプトで止めても止まらなかった(試作で2回とも)。
    if not target or target.startswith("-") or target.endswith("-"):
        return None
    question = str(raw.get("question") or "").strip()
    phrase = _english_phrase_in_question(question)
    if not phrase:
        return None

    choices = [c for c in (raw.get("choices") or [])
               if isinstance(c, dict) and str(c.get("text") or "").strip()]
    opts = [str(c.get("opt") or "").strip().upper() for c in choices]
    if not 2 <= len(choices) <= len(_OPT_LETTERS) or len(set(opts)) != len(opts):
        return None
    correct = str(raw.get("correct_opt") or "").strip().upper()
    if correct not in opts:
        return None
    texts = [str(c["text"]).strip() for c in choices]
    others = [len(t) for t, o in zip(texts, opts) if o != correct]
    correct_len = len(texts[opts.index(correct)])
    others_avg = sum(others) / len(others)
    if (correct_len >= _MAX_CORRECT_LENGTH_RATIO * others_avg
            and correct_len - others_avg >= _MIN_CORRECT_LENGTH_DIFF):
        return None

    order = _seeded_permutation(len(choices), seed_text)
    mapping = {}
    new_choices = []
    for new_i, old_i in enumerate(order):
        letter = _OPT_LETTERS[new_i]
        mapping[opts[old_i]] = letter
        new_choices.append({"opt": letter, "text": str(choices[old_i]["text"]).strip()})
    correct_text = str(choices[opts.index(correct)]["text"]).strip()

    whynot = []
    for w in raw.get("whynot") or []:
        if not isinstance(w, dict):
            continue
        old = str(w.get("opt") or "").strip().upper()
        reason = str(w.get("reason") or w.get("text") or "").strip()
        if old in mapping and old != correct and reason:
            whynot.append({"opt": mapping[old], "reason": reason})
    whynot.sort(key=lambda w: w["opt"])

    example_en = str(raw.get("example_en") or "").strip()
    example_ja = str(raw.get("example_ja") or "").strip()
    examples = []
    if example_en and _normalize_for_match(phrase) in _normalize_for_match(example_en):
        examples = [(example_en, example_ja)]

    return {
        "pattern": GRAMMAR_MULTI_MEANING_PATTERN,
        "question": question,
        "choices": new_choices,
        "answer": correct_text,
        # 解答がもともと日本語なので訳は無い。「2. セルフチェック」の表は
        # 問題文だけになり、「意味を自分の言葉で言えるか」を問うカードになる。
        "answer_ja": "",
        "correct_opt": mapping[correct],
        "examples": examples,
        "why": str(raw.get("core_image") or "").strip(),
        "whynot": whynot,
    }


def _meaning_notes(meaning: list, batch_key: str) -> list:
    notes = []
    for j, raw in enumerate(meaning or []):
        if len(notes) >= MAX_MEANING_ITEMS:
            break
        note = _meaning_note_from_raw(raw, f"{batch_key}:{j}")
        if note:
            notes.append(note)
    return notes


def is_meaning_item(item: dict) -> bool:
    """意味・本質問題のitemか(解答が日本語なので音声を付けない判定に使う)。"""
    return (item or {}).get("pattern") == GRAMMAR_MULTI_MEANING_PATTERN


def _parse_grammar_multi_response(text: str):
    """Geminiの応答から (3問の配列, 意味・本質問題の配列) を取り出す。

    2026-10-07から応答は {"problems": [...], "meaning": [...]} の形。以前の
    形(3問の配列だけ)が返ってきても、意味・本質問題が0問として扱う。"""
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    candidate = fence.group(1) if fence else text.strip()
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as e:
        raise GeminiClientError(f"Gemini応答をJSONとして解析できませんでした: {text[:300]}") from e
    if isinstance(parsed, list):
        return parsed, []
    if isinstance(parsed, dict):
        problems = parsed.get("problems")
        meaning = parsed.get("meaning")
        return (problems if isinstance(problems, list) else []), (meaning if isinstance(meaning, list) else [])
    return [], []


def _drop_correct_whynot(whynot: list, correct_opt: str) -> list:
    """誤答の理由(whynot)から、正解の記号の項目を外す(2026-12-09追加)。

    共有プロンプトの規則10は「各誤答について」と頼むが、見本の取り違え
    (正解Bなのに whynot が B と C)と同じ形で、正解の記号に「誤り」の理由が
    付いて返ることがあった。カードの裏に「(B) …だから誤り」と正解が誤りの
    ように並ぶのを防ぐ。**docs/lib/gemini.js の dropCorrectWhynot() と同じ
    動きにすること**(記号は前後の空白を除き大文字にそろえて比べる)。
    correct_opt が空(選択問題以外)なら何もしない。"""
    correct = str(correct_opt or "").strip().upper()
    if not correct:
        return list(whynot or [])
    return [w for w in (whynot or [])
            if str((w or {}).get("opt") or "").strip().upper() != correct]


def build_grammar_multi_items(problems: list, meaning: list, question: str, batch_key: str) -> list:
    """Geminiの応答(3問+意味・本質問題)を、grammar_multi_builder.build_deck()に
    そのまま渡せるitemのリストにする。通信を伴わない後処理だけを行う
    (tools/verify_grammar_multi_parity.mjs がWeb版と突き合わせるのはここ)。"""
    topic_key = " ".join(question.strip().casefold().split())
    notes = list(problems or []) + _meaning_notes(meaning, batch_key)
    items = []
    for i, note in enumerate(notes):
        choices = note.get("choices") or []
        whynot = _drop_correct_whynot(note.get("whynot") or [], note.get("correct_opt", ""))
        examples = [tuple(ex) for ex in note.get("examples", [])]
        items.append({
            "pattern": note.get("pattern", ""),
            "question": _format_question_html(note.get("question", "")),
            "choices": "".join(
                _grammar_multi_canon.choice(c.get("opt", ""), c.get("text", "")) for c in choices
            ),
            "answer": _prefix_answer_with_correct_opt(
                note.get("answer", ""), choices, note.get("correct_opt", "")
            ),
            # 選択肢ラベル「(A) 」を付けない正解文(2026-08-29追加)。TTS対象
            # からも外してあるので[sound:]タグも入らない(「AIに質問」タブの
            # TTS対象はAnswer+Exampleのみ)。どのテンプレートからも参照されて
            # いないが、フィールドの並びを崩さないため出力し続ける。
            "answer_plain": note.get("answer", ""),
            # 正解文の日本語訳(2026-09-08追加)。「2. セルフチェック」は
            # 選択肢を伏せるため、これが空所の候補を絞る唯一の手がかりになる。
            # Geminiが返してこなかった場合は空文字になり、そのカードの表は
            # 従来どおり日本語訳なしになる(カード自体は作られる)。
            "answer_ja": note.get("answer_ja", ""),
            "example": _grammar_multi_canon.example_en(examples) if examples else "",
            "example_ja": _grammar_multi_canon.example_ja(examples) if examples else "",
            # 穴あき版(2026-08-21追加)。Geminiが例文中の学習対象語を<b>で
            # 囲んでこなかった場合は空文字になり、穴埋めカードは作られない。
            "example_blank": _grammar_multi_canon.example_blank(examples) if examples else "",
            "why": note.get("why", ""),
            "whynot": "".join(
                _grammar_multi_canon.whynot_item(w.get("opt", ""), w.get("reason", "")) for w in whynot
            ),
            "topic_key": topic_key,
            "note_index": i,
            "batch_key": batch_key,
            "source_key": ("chat_grammar", f"{topic_key}::{i}::{batch_key}"),
            "source_label": "由来: AIに質問",
        })
    return items


def generate_grammar_multi_items_from_question(
    question: str, api_key: str, model: str, batch_key: str = None
) -> list:
    """「AIに質問」タブの質問文から、Grammar Multi(文法・複数出題形式)の
    独立ノート(3問+意味・本質問題0〜3問)のitem dictを生成する
    (grammar_multi_builder.build_deck()にそのまま渡せる形式)。

    戻り値の各dictは、build_grammar_multi_v1_updated.GRAMMAR_MODELの
    フィールド(pattern, question, choices, answer, example, example_ja,
    why, whynot, example_blank, answer_plain, answer_ja)に対応する値
    (choices/whynot/exampleはcanon側のヘルパー
    関数でHTML化済み)に加え、guid計算・重複検出用のtopic_key/note_index/
    batch_key/source_keyを持つ。

    batch_key(2026-08-29追加)は**この1回の生成を識別する値**で、guidの末尾に
    足される。同じ質問を投げ直すとGeminiは毎回違う問題を作るのに、以前は
    guidが「質問文+問題番号」だけで決まっていたため、後から生成した問題を
    別のapkgで取り込むと既存ノートと同じguidと判定されて**取り込まれず黙って
    捨てられていた**。省略すると新しい値を採番する(テストから固定値を渡せる
    ようにするための引数で、通常の呼び出しでは指定しない)。
    """
    if not GRAMMAR_MULTI_CANON_AVAILABLE:
        raise GeminiClientError(
            "build_grammar_multi_v1_updated.py が見つからないか、"
            "genankiがインストールされていません。"
        )
    prompt = _fill_placeholders(_load_shared_prompt(GRAMMAR_MULTI_PROMPT_PATH), question=question)
    text = call_gemini(
        prompt, api_key, model, timeout=120,
        response_schema=_load_shared_json(GRAMMAR_MULTI_RESPONSE_SCHEMA_PATH),
    )
    problems, meaning = _parse_grammar_multi_response(text)
    if not problems:
        raise GeminiClientError(f"Gemini応答に問題が含まれていません: {text[:300]}")

    # このバッチを識別する値。itemに保存され、以後変わらない(guidの安定性は
    # これに依存するので、あとから振り直さないこと)。意味・本質問題の
    # 選択肢の並べ替えもこの値から決まる。
    if not batch_key:
        batch_key = uuid.uuid4().hex[:12]
    return build_grammar_multi_items(problems, meaning, question, batch_key)


# ---------------------------------------------------------------------------
# 「AIに質問」タブ → 習熟用(音読)ストックへの4問目(2026-07-28再追加)
# ---------------------------------------------------------------------------
#
# 以前あったanswer_question_as_shuujuku_item()は、Grammar Multiとの内容
# 重複("習熟用タブに飛ぶ内容と同じでダブっている")を理由に2026-07-27に
# 削除したが、片桐から「AIに質問で出力される3問以外に、4問目として習熟用の
# カードを作って習熟用タブのストックに送ってほしい」との要望を受け、
# generate_grammar_multi_items_from_question()とは別枠の"4問目"として再度
# 追加した。生成される3件(選択問題/誤り訂正問題/記述式)とは出題形式が
# 根本的に異なる(パターン穴埋め+音読用例文)ため、Grammar Multi用の
# プロンプトを流用せず、generate_shuujuku_items_from_rows()と同じ構造の
# 専用プロンプト・専用のGemini呼び出しで生成する(1回の質問につき
# Gemini呼び出しが1回増える)。

SHUUJUKU_PROMPT_PATH = os.path.join(SHARED_DIR, "shuujuku_prompt.txt")


def generate_shuujuku_item_from_question(question: str, api_key: str, model: str) -> dict:
    """「AIに質問」タブの質問文から、build_shuujuku_v1.build_deck()に渡せる
    item dictを1つ生成する(「3問+習熟用4問目」のうちの4問目)。"""
    prompt = _fill_placeholders(_load_shared_prompt(SHUUJUKU_PROMPT_PATH), question=question)
    text = call_gemini(prompt, api_key, model)
    parsed = _extract_json(text)
    topic_key = " ".join(question.strip().casefold().split())
    return _item_from_parsed(
        parsed,
        source_key=("chat", topic_key),
        source_label="由来: AIに質問",
    )


# ---------------------------------------------------------------------------
# 習熟用 — 入力した英文・表現から(2026-12-08、Web版 gemini.js から移した)
# PC のコーチの取り込み(coach/capture.py)が使う。プロンプトは Web 版と共有。
# ---------------------------------------------------------------------------
SENTENCE_PROMPT_PATH = os.path.join(SHARED_DIR, "shuujuku_sentence_prompt.txt")
PHRASE_PROMPT_PATH = os.path.join(SHARED_DIR, "shuujuku_phrase_prompt.txt")
SHUUJUKU_MAX_EXAMPLES = 4  # 習熟用 v2 の例文の枠(build_shuujuku_v1.MAX_EXAMPLES と同じ)
BASE_PHRASE_EXAMPLES = 3


def _normalize_shuujuku_topic(text: str) -> str:
    """source_topic の正規化(Web版 normalizeShuujukuTopic と同じ)。"""
    return " ".join((text or "").strip().lower().split())


def normalize_shuujuku_examples(raw) -> list:
    """AIの examples を [(英文, 和訳), ...] にそろえ、4 つまでにする(Web版 normalizeShuujukuExamples と同じ)。"""
    out = []
    for ex in raw if isinstance(raw, list) else []:
        pair = None
        if isinstance(ex, (list, tuple)):
            pair = (ex[0] if len(ex) > 0 else "", ex[1] if len(ex) > 1 else "")
        elif isinstance(ex, dict):
            pair = (ex.get("en") or ex.get("english") or ex.get("sentence") or "",
                    ex.get("ja") or ex.get("jp") or ex.get("japanese") or ex.get("translation") or "")
        elif isinstance(ex, str):
            pair = (ex, "")
        if not pair or not isinstance(pair[0], str) or not pair[0].strip():
            continue
        out.append((pair[0], pair[1] if isinstance(pair[1], str) else ""))
    return out[:SHUUJUKU_MAX_EXAMPLES]


def phrase_example_count(total: int) -> int:
    """表現の数から例文の数を決める(1件→3 / 2件以上→4)。Web版 phraseExampleCount と同じ。"""
    n = max(1, total)
    return min(max(BASE_PHRASE_EXAMPLES, n + 2), SHUUJUKU_MAX_EXAMPLES)


def generate_shuujuku_items_from_sentences(sentences: list, api_key: str, model: str) -> list:
    """正しいと判定された英文から習熟用の item を 1 文 1 件で作る(Web版 generateShuujukuItemsFromSentences)。

    入力文は AI の出力からではなく、渡した文字列をそのまま 1 つ目の例文に置く。
    戻り値は sentences と同じ長さ(作れなかった件は None)。
    """
    def handle_chunk(chunk):
        lines = "\n".join(f"[{i + 1}] {s}" for i, s in enumerate(chunk))
        prompt = _fill_placeholders(_load_shared_prompt(SENTENCE_PROMPT_PATH),
                                    count=str(len(chunk)), items=lines)
        parsed = _extract_json_array(call_gemini(prompt, api_key, model))
        out = []
        for i, entry in enumerate(_align_batch_results(parsed, len(chunk))):
            if entry is None:
                out.append(None)
                continue
            sentence = chunk[i]
            extra = entry.get("examples") if isinstance(entry.get("examples"), list) else []
            out.append({
                "pattern": entry.get("pattern", ""),
                "meaning": entry.get("meaning") or None,
                "examples": normalize_shuujuku_examples([[sentence, entry.get("sentence_ja", "")]] + extra),
                "expl": entry.get("expl") or None,
                "source_key": ("sentence", _normalize_shuujuku_topic(sentence)),
                "source_label": "由来: 入力した英文",
            })
        return out

    return _run_batches(sentences, handle_chunk)


def generate_shuujuku_item_from_phrases(phrases: list, api_key: str, model: str) -> dict:
    """単語・句動詞など(完全な文ではない物)をまとめて 1 枚の習熟用 item にする
    (Web版 generateShuujukuItemFromPhrases)。source_topic は並べ替えてから連結する。"""
    prompt = _fill_placeholders(
        _load_shared_prompt(PHRASE_PROMPT_PATH),
        count=str(len(phrases)),
        items="\n".join(f"[{i + 1}] {p}" for i, p in enumerate(phrases)),
        example_count=str(phrase_example_count(len(phrases))),
    )
    parsed = _extract_json(call_gemini(prompt, api_key, model))
    return {
        "pattern": parsed.get("pattern", ""),
        "meaning": parsed.get("meaning") or None,
        "examples": normalize_shuujuku_examples(parsed.get("examples")),
        "expl": parsed.get("expl") or None,
        "source_key": ("phrase", " | ".join(sorted(_normalize_shuujuku_topic(p) for p in phrases))),
        "source_label": "由来: 入力した単語・表現",
    }


# 単語カード生成プロンプトも同じ方式で共有する。
WORD_PROMPT_PATH = os.path.join(SHARED_DIR, "word_card_prompt.txt")


def generate_vocab_cards_from_words(pairs: list, api_key: str, model: str) -> list:
    """「単語」タブの入力(未学習の単語+文脈文のペア)から、build_word_v1.build_deck()向けの
    item dict(word/reading/pos/meaning/example/example_ja/example_blank/note)を
    まとめて生成する。

    pairs: (word, context_sentence) のタプルのリスト
    戻り値: pairsと同じ長さのリスト。生成できなかった件はNone(呼び出し側が
            どの単語が失敗したかを利用者に伝えられるよう、詰めずに位置を保つ)。
    バッチ全体が失敗した場合はGeminiClientErrorを送出する。

    wordフィールドはAIに生成させず、入力された単語をそのまま使う(AIによる表記ゆれを防ぐため)。
    **注意: 「習熟用(音読)」ストックとは無関係。この関数の戻り値はword_stock.pyでのみ
    扱い、shuujuku_stock.pyには一切渡さないこと(2026-07-27、片桐の明示的な指示)。**
    """
    def handle_chunk(chunk):
        lines = "\n".join(
            f"[{i + 1}] 単語: {word}\n    文脈: {(context or '').strip() or '(なし)'}"
            for i, (word, context) in enumerate(chunk)
        )
        prompt = _fill_placeholders(
            _load_shared_prompt(WORD_PROMPT_PATH),
            count=str(len(chunk)),
            items=lines,
        )
        parsed = _extract_json_array(call_gemini(prompt, api_key, model))

        out = []
        for i, entry in enumerate(_align_batch_results(parsed, len(chunk))):
            if entry is None:
                out.append(None)
                continue
            word, context_sentence = chunk[i]
            out.append({
                "word": word.strip(),
                "reading": entry.get("reading", ""),
                "pos": entry.get("pos", ""),
                "meaning": entry.get("meaning", ""),
                "example": entry.get("example", ""),
                "example_ja": entry.get("example_ja", ""),
                "example_blank": entry.get("example_blank", ""),
                "note": entry.get("note", ""),
                "context_sentence": (context_sentence or "").strip(),
            })
        return out

    return _run_batches(pairs, handle_chunk)


# ---------------------------------------------------------------------------
# 英文添削(DailyConversationタブへの直接入力、2026-07-27追加)
# ---------------------------------------------------------------------------
#
# これまでDailyConversationの元データは、Googleフォーム→Apps Script
# (Gemini呼び出し)→「添削結果」シート、という別プロジェクトの工程でしか
# 作れなかった。片桐から実際のApps Scriptのコード(system_instruction・
# responseSchema)の提供を受けたため、その内容をそのままこちらへ移植し、
# アプリ内で直接英文添削→シート追記までできるようにした。
# **system_instructionとresponseSchemaはApps Script側の実装と意味的に
# 同一になるよう保つこと**(採点基準がズレると「添削結果」シート上でGoogle
# フォーム経由の行とこのアプリ経由の行の基準が食い違ってしまうため)。

# system_instruction・responseSchemaは、他のプロンプトと同じ理由(Web版と
# 片方だけ直して不一致になる事故を防ぐ)でdocs/shared/へ切り出してある
# (2026-07-29、Web版のDailyConversation対応時)。Web側は
# docs/lib/gemini.jsのcorrectEnglishText()が同じ2ファイルをfetchで読む。
CORRECTION_SYSTEM_INSTRUCTION_PATH = os.path.join(SHARED_DIR, "correction_system_instruction.txt")
CORRECTION_RESPONSE_SCHEMA_PATH = os.path.join(SHARED_DIR, "correction_response_schema.json")


def _load_shared_json(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise GeminiClientError(
            f"共有JSONファイルを読み込めませんでした: {path}\n{e}"
        ) from e


def correct_english_text(text: str, api_key: str, model: str, timeout: int = 60) -> list:
    """英文(複数文・段落もまとめて可)をGeminiに添削・採点させる。

    Googleフォーム経由のApps Script(callGeminiForCorrection)と同じ
    system_instruction・responseSchema(構造化出力/JSON Mode)を使うため、
    複数文をまとめて渡した場合はGemini側が文ごとに配列を自動分割して返す
    (Apps Script側の1フォーム送信=1englishTextと同じ挙動)。

    戻り値: dictのリスト。各dictのキーは sheets_reader.fetch_pending_rows()
    が返す行の元になった、Apps Script「添削結果」シートの列と対応する
    (original, corrected, explanation, category,
    similar_expressions: list[{"expression": str, "note": str}],
    grammar_score, naturalness_score, comprehensibility_score, score_comment)。
    シートへの書き込みは行わない(sheets_writer.append_correction_rowsの責務)。
    """
    if not api_key:
        raise GeminiCallError("Gemini APIキーが設定されていません。")
    if not text.strip():
        raise GeminiClientError("添削する英文が空です。")

    url = GEMINI_ENDPOINT_TMPL.format(model=model)
    body = {
        "system_instruction": {
            "parts": [{"text": _load_shared_prompt(CORRECTION_SYSTEM_INSTRUCTION_PATH)}]
        },
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _load_shared_json(CORRECTION_RESPONSE_SCHEMA_PATH),
        },
    }
    result = _post_gemini_request(url, body, api_key, timeout)
    text_result = text_from_result(result)

    try:
        corrections = json.loads(text_result)
    except json.JSONDecodeError as e:
        raise GeminiClientError(f"Gemini応答をJSONとして解析できませんでした: {text_result[:300]}") from e

    if not isinstance(corrections, list):
        raise GeminiClientError(f"Gemini応答が配列ではありません: {corrections}")

    return corrections


def consolidate_no_error_corrections(corrections: list) -> list:
    """correct_english_text()が返したcorrectionsのうち、category=="誤りなし"の
    ものが複数あっても、シートには1行だけ書き込むよう1件に要約する
    (2026-07-28追加。片桐から「誤りなしの文をわざわざ複数行に分ける必要は
    ない、誤りなしと分かった時点で1つだけシートに入るようにしたい」との
    要望)。誤りがある行(category!="誤りなし")は1文=1行のまま素通しする
    (それぞれ個別にカード化する必要があるため)。

    誤りなしが0件・1件の場合はそのまま返す(要約する意味が無いため)。
    複数ある場合、元のoriginalを改行で連結した1件に要約し、誤りなしの
    最初の出現位置に差し込む(誤りのある文と誤りなしの文が混在していた
    場合も、シート上の並び順が大きく崩れないようにするため)。要約行は
    scoreを持たない(複数文の点数を平均する等の意味付けが無いため空欄)。"""
    no_error = [c for c in corrections if c.get("category") == "誤りなし"]
    if len(no_error) <= 1:
        return corrections

    originals = [c.get("original", "") for c in no_error]
    merged = {
        "original": "\n".join(originals),
        "corrected": "\n".join(originals),
        "explanation": f"{len(no_error)}文とも誤りなしでした。",
        "category": "誤りなし",
        "similar_expressions": [],
        "grammar_score": "",
        "naturalness_score": "",
        "comprehensibility_score": "",
        "score_comment": "",
    }

    result = []
    inserted = False
    for c in corrections:
        if c.get("category") == "誤りなし":
            if not inserted:
                result.append(merged)
                inserted = True
        else:
            result.append(c)
    return result
