// gemini.js
// ---------------------------------------------------------------------------
// Gemini API(Generative Language API)をブラウザから直接呼ぶ。
// デスクトップ版の gemini_client.py に対応する Web 版。
//
// 【APIキーについて】
// 利用者がページ上で入力し localStorage に保存する方式(2026-07-28、片桐が選択)。
// **リポジトリにもこのソースにも API キーを絶対に書かないこと。**
// リポジトリ自体は非公開だが、GitHub Pages で公開したページの JavaScript は
// 誰でも閲覧できるため、ハードコードは鍵の流出・不正課金に直結する。
//
// 【CORS】
// generativelanguage.googleapis.com は x-goog-api-key ヘッダを含む
// クロスオリジン要求を許可しているため、プロキシ無しで直接呼べる
// (2026-07-28 に実測して確認済み)。

import {
  recordRequest, learnDailyQuotaLimit, usageSummary, quotaDateString,
} from './quota.js?v=20261210b';

const ENDPOINT_TMPL =
  'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent';

// 429(レート制限)時のリトライ。gemini_client.py と同じ考え方で、
// 1日あたりの上限と判定できる場合は待っても回復しないので即座に諦める。
const MAX_RETRIES = 2;
const DEFAULT_RETRY_DELAY_MS = 5000;
const MAX_RETRY_DELAY_MS = 60000;

export class GeminiError extends Error {}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * 1回の呼び出しを待つ上限。長い出力(AIに質問の問題+意味・本質問題)でも
 * ふつうは1分以内に返るので、十分に余裕を見た値にしてある。
 */
const GEMINI_REQUEST_TIMEOUT_MS = 180000;

/**
 * 予備のモデルがあるとき、選んだモデルを待つ上限(2026-11-13)。混雑時の実測で
 * gemini-flash-latest は「AIに質問」に145秒かかり、予備の Flash-Lite は同じ生成を
 * 4〜10秒で返した。混んだモデルを180秒待つより、ここで切り上げて予備へ回す。
 */
const PRIMARY_TIMEOUT_WITH_FALLBACK_MS = 90000;

function timeoutSignal(ms) {
  return typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function'
    ? AbortSignal.timeout(ms)
    : undefined;
}

/** エラー本文から Google が示す retryDelay("17s")をミリ秒で取り出す。 */
function extractRetryDelayMs(detail) {
  try {
    const parsed = JSON.parse(detail);
    for (const d of parsed?.error?.details || []) {
      if (typeof d.retryDelay === 'string' && d.retryDelay.endsWith('s')) {
        const sec = parseFloat(d.retryDelay.slice(0, -1));
        if (!Number.isNaN(sec)) return sec * 1000;
      }
    }
  } catch { /* JSON でなければ既定値を使う */ }
  return null;
}

/**
 * 1日あたりの上限(RPD)超過かを判定する。
 * gemini_client._is_daily_quota_error() と同じ判定
 * (quotaId に "PerDay" が含まれるか)。
 */
function isDailyQuotaError(detail) {
  return (detail || '').replace(/[\s_-]/g, '').toLowerCase().includes('perday');
}

/**
 * 429 のうち「課金・クレジット切れ」によるものかを判定する(2026-07-28追加)。
 *
 * Gemini API は前払いクレジットが尽きた場合も 429 RESOURCE_EXHAUSTED を返すが、
 * これは短期のレート制限とは違い待っても回復しない。以前はこれを
 * 「レート制限に達しました」と表示したうえリトライしており、原因が伝わらず
 * 無駄な呼び出しも発生していた(実際に片桐の環境で発生)。
 *
 * **単なる "billing" という語だけで判定してはいけない**(2026-08-06修正)。
 * Googleが無料枠の上限超過で返す標準の文面にも
 * "please check your plan and billing details" が含まれるため、以前の実装
 * (`n.includes('billing')`)だと**ただの無料枠20回/日の超過まで「前払い
 * クレジットが尽きている」と表示**していた。片桐が実際にこの誤った
 * メッセージ(「新しいプロジェクトでキーを作り直してください」)を受け取って
 * おり、そのとおりに操作しても解決しない案内になっていた。前払いクレジット
 * 切れの実際の文面は "Your prepayment credits are depleted." なので、
 * prepayment または credit+deplet だけで十分に判定できる。
 */
function isBillingError(detail) {
  const n = (detail || '').replace(/[\s_-]/g, '').toLowerCase();
  return n.includes('prepayment')
    || (n.includes('credit') && n.includes('deplet'));
}

/**
 * 403 などの失敗理由を、利用者が対処できる日本語の説明にする。
 * 判定できない場合は null を返す(その場合は生のレスポンスをそのまま見せる)。
 *
 * 特に「本番用キー(ウェブサイト制限あり)を localhost で使ってしまった」は
 * この構成では起こりやすいため、原因と対処が分かるようにしている。
 */
function describeError(status, detail) {
  const n = (detail || '').replace(/[\s_-]/g, '').toLowerCase();

  if (n.includes('referer') || n.includes('referrer')) {
    return 'このAPIキーには「ウェブサイト(HTTPリファラー)」制限がかかっており、'
      + '今開いているアドレスからは使えません。\n'
      + 'localhost で動作確認する場合は、アプリケーションの制限が「なし」の'
      + '開発用キーを使ってください(localhost はウェブサイト制限に登録できません)。';
  }
  if (n.includes('apikeyserviceblocked')) {
    return 'このAPIキーの「APIの制限」で Gemini API が許可されていません。\n'
      + 'キーの設定で対象APIに Gemini API を含めてください。';
  }
  if (n.includes('apikeyinvalid') || status === 401) {
    return 'APIキーが無効です。⚙設定のキーを確認してください。';
  }
  if (n.includes('servicedisabled') || n.includes('hasnotbeenused')) {
    return 'このプロジェクトで Gemini API が有効化されていません。\n'
      + 'Google Cloud Console の「APIとサービス → ライブラリ」で有効にしてください。';
  }
  if (status === 403) {
    return 'Gemini API へのアクセスが拒否されました(403)。APIキーの制限設定を確認してください。';
  }
  return null;
}

/**
 * Gemini の generateContent にリクエストを投げ、応答 JSON をそのまま返す共通処理
 * (gemini_client._post_gemini_request() に対応)。429/5xx のリトライ判定と
 * エラーメッセージの日本語化はすべてここに集約する。
 *
 * @param {object} requestBody generateContent のリクエストボディ
 * @param {string} apiKey
 * @param {string} model 例: "gemini-flash-latest"
 * @param {{maxRetries?: number}} [options] maxRetries はTTS用(下の generateSpeech)。
 *   音声は1フィールド=1回呼ぶため、.apkg 出力中に分あたりのレート制限へ
 *   ぶつかりやすい。そこで止めずに retryDelay だけ待って続けられるよう、
 *   テキスト生成より多めに試す。
 */
async function postGeminiRequest(requestBody, apiKey, model, { maxRetries = MAX_RETRIES } = {}) {
  if (!apiKey) throw new GeminiError('Gemini APIキーが設定されていません。');

  const fallback = fallbackModelFor(model);
  if (!fallback) return postToModel(requestBody, apiKey, model, { maxRetries });
  if (stickyActive(model, fallback)) return postToModel(requestBody, apiKey, fallback, { maxRetries });

  try {
    // 予備があるときは、混んだモデルで長く待たない(時間切れはやり直さない)。
    return await postToModel(requestBody, apiKey, model, {
      maxRetries, retryOnTimeout: false, timeoutMs: PRIMARY_TIMEOUT_WITH_FALLBACK_MS,
    });
  } catch (e) {
    if (!e?.canSwitchModel) throw e;
    rememberFallback(model, fallback, e.switchReason || '');
    try {
      modelFallbackListener?.({ from: model, to: fallback, reason: e.switchReason || '' });
    } catch { /* 知らせの失敗で生成を止めない */ }
    try {
      return await postToModel(requestBody, apiKey, fallback, { maxRetries });
    } catch (e2) {
      throw new GeminiError(
        `選んだモデル(${model})が使えなかったため予備のモデル(${fallback})でも試しましたが、失敗しました。\n`
        + `・${model}: ${e.message}\n・${fallback}: ${e2.message}`,
      );
    }
  }
}

// ---------------------------------------------------------------------------
// 予備のモデル(2026-11-13)
//
// 選んだモデルが「いまは使えない」とき(混雑の5xx・時間切れ・文章用の1日の
// 上限)は、予備のモデルへ1回だけ切り替えて呼び直す。同じ種類の件
// (2026-07-28の503、2026-08-06の1日の上限、2026-10-26の時間切れ)は、
// どれも「⚙設定でモデルを切り替えて」と案内するだけで毎回手で直していた。
// 予備のモデル名は画面(app.js)が設定から渡す。ここでは既定を持たない
// (=使わない)ので、設定を読まない呼び出し元・試験の動きは変わらない。
// 切り替えない場合(前払い切れ・設定の誤り・TTS)の理由は CLAUDE.md を参照。
// ---------------------------------------------------------------------------

let fallbackModel = '';
let modelFallbackListener = null;

// 一度切り替えたら、しばらくは最初から予備を使う(2026-11-13の点検で追加)。
// 毎回まず混んだモデルを試すと、1日の上限ではその日のあいだ429を1回ずつむだに
// 投げ(回数にも数えられる)、時間切れでは呼ぶたびに90秒待たされ、知らせも
// 何度も出る。{選んだモデル: {to, day} または {to, until}}。ページを開き直すと
// 消える(混雑が直っていれば、選んだモデルへ戻れるように)。
const STICKY_FALLBACK_MS = 5 * 60 * 1000;
const stickyFallbacks = new Map();

function stickyActive(model, fallback) {
  const s = stickyFallbacks.get(model);
  if (!s || s.to !== fallback) return false;
  const alive = s.day ? s.day === quotaDateString() : Date.now() < s.until;
  if (!alive) stickyFallbacks.delete(model);
  return alive;
}

function rememberFallback(model, fallback, reason) {
  stickyFallbacks.set(model, reason === 'daily_quota'
    ? { to: fallback, day: quotaDateString() }
    : { to: fallback, until: Date.now() + STICKY_FALLBACK_MS });
}

/** 予備のモデル名を決める(空文字なら使わない)。 */
export function setFallbackModel(name) {
  fallbackModel = String(name || '').trim();
}

/** 予備を続けて使う記録を消す(試験・設定を変えたとき用)。 */
export function clearStickyFallbacks() {
  stickyFallbacks.clear();
}

/** いまの予備のモデル名(使わないなら空文字)。 */
export function getFallbackModel() {
  return fallbackModel;
}

/** 予備へ切り替えたときに呼ばれる関数 ({from, to, reason}) を決める。 */
export function setModelFallbackListener(fn) {
  modelFallbackListener = typeof fn === 'function' ? fn : null;
}

function fallbackModelFor(model) {
  if (!fallbackModel || fallbackModel === model) return '';
  // 音声合成のモデルを文章用の予備に替えると音声が返らない。
  if (isGeminiTtsModel(model) || isGeminiTtsModel(fallbackModel)) return '';
  return fallbackModel;
}

/** 予備へ切り替えれば直りうるエラー(選んだモデルの問題)の印を付ける。 */
function switchableError(message, reason) {
  return Object.assign(new GeminiError(message), { canSwitchModel: true, switchReason: reason });
}

async function postToModel(requestBody, apiKey, model, {
  maxRetries = MAX_RETRIES, retryOnTimeout = true, timeoutMs = GEMINI_REQUEST_TIMEOUT_MS,
} = {}) {
  const url = ENDPOINT_TMPL.replace('{model}', encodeURIComponent(model));
  const body = JSON.stringify(requestBody);

  let lastDetail = '';
  for (let attempt = 0; attempt < maxRetries; attempt += 1) {
    // 失敗したリクエストもGoogle側の割り当てを消費するため、成功時だけでなく
    // **fetchのたびに**数える(リトライも1回として数える)。
    recordRequest(model);

    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'x-goog-api-key': apiKey },
        body,
        signal: timeoutSignal(timeoutMs),
      });
    } catch (e) {
      // 通信の失敗・応答待ちの打ち切り(2026-10-26)。以前は応答が返ってこないと
      // 「生成中...」のまま止まり続け、1回の通信エラーでも即座に失敗していた。
      const timedOut = e?.name === 'TimeoutError';
      lastDetail = timedOut
        ? `${timeoutMs / 1000}秒待っても応答がありませんでした。`
        : String(e?.message || e);
      if (timedOut && !retryOnTimeout) {
        // 混んだモデルに同じ長さだけ待ち直さず、予備へ回す(2026-11-13)。
        throw switchableError(`${model} が応答しませんでした(${lastDetail})`, 'timeout');
      }
      if (attempt < maxRetries - 1) {
        await sleep(2000 * (attempt + 1));
        continue;
      }
      if (timedOut) {
        throw switchableError(
          `Gemini APIが応答しませんでした(モデルが混み合っている可能性があります)。\n`
          + `⚙設定で別のモデルを選ぶか、時間をおいてもう一度お試しください。\n詳細: ${lastDetail}`,
          'timeout',
        );
      }
      throw new GeminiError(`Gemini APIに接続できませんでした。通信状態を確認して、もう一度お試しください。\n詳細: ${lastDetail}`);
    }

    if (res.ok) return res.json();

    lastDetail = await res.text();

    if (res.status === 429) {
      // 上限値はソースに書かず、Googleが429で返してくる quotaValue を学習する
      // (上限は変わることがあるため。詳細は lib/quota.js の冒頭コメント)。
      learnDailyQuotaLimit(model, lastDetail);
      if (isBillingError(lastDetail)) {
        throw new GeminiError(
          'このAPIキーのプロジェクトは前払いクレジットが尽きているため利用できません'
          + '(レート制限ではないので、待っても回復しません)。\n\n'
          + '対処: 課金は必須ではありません。'
          + 'https://aistudio.google.com/apikey で「APIキーを作成」する際に、'
          + '既存のプロジェクトではなく「新しいプロジェクト」を選んでキーを作り直し、'
          + '⚙設定のキーを差し替えてください(2026-07-28にこの方法で解決済み)。\n'
          + '有料のまま使い続ける場合は https://ai.studio/projects で'
          + `クレジットを追加してください。\n\n詳細: ${lastDetail}`,
        );
      }
      if (isDailyQuotaError(lastDetail) && isGeminiTtsModel(model)) {
        // 音声合成(TTS)のモデルは、カードの文章を作るモデルとは別の設定・別の上限
        // (2026-10-26)。以前は文章用と同じ文言で「⚙設定でより上限の大きいモデルに」
        // とだけ案内していたため、文章用のモデルを切り替えても直らなかった。
        throw new GeminiError(
          `Gemini TTS(音声合成)の1日あたりの上限に達しました(${model}: ${usageSummary(model)})。\n`
          + 'これはカードの文章を作るモデルとは別の上限です(文章用のモデルを切り替えても直りません)。\n'
          + '対処: ⚙設定 → TTS音声 で、音声エンジンを「Cloud TTS」に切り替えるか、'
          + 'TTSの「モデル」を別のもの(上限はモデルごと)に変えてください。'
          + '上限は太平洋時間の深夜(日本時間おおよそ午後4〜5時)にリセットされます。\n'
          + `詳細: ${lastDetail}`,
        );
      }
      if (isDailyQuotaError(lastDetail)) {
        throw switchableError(
          `Gemini APIの1日あたりのリクエスト数上限に達しました(${model}: ${usageSummary(model)})。`
          + '時間を置いてもすぐには回復しないため、リトライは行わず打ち切りました。\n'
          + '上限は太平洋時間の深夜にリセットされます。それまで待つか、⚙設定 → Gemini の'
          + '「モデル(カードの文章を作るAI)」を別のものに切り替えてください(上限はモデルごと。'
          + `使用状況は⚙設定の「Gemini APIの使用状況」で確認できます)。\n詳細: ${lastDetail}`,
          'daily_quota',
        );
      }
      if (attempt < maxRetries - 1) {
        const delay = extractRetryDelayMs(lastDetail) ?? DEFAULT_RETRY_DELAY_MS;
        await sleep(Math.min(delay, MAX_RETRY_DELAY_MS));
        continue;
      }
      throw new GeminiError(`Gemini APIの利用上限(レート制限)に達しました。\n詳細: ${lastDetail}`);
    }

    if (res.status >= 500) {
      // Google側の一時的な過負荷(503 UNAVAILABLE「currently experiencing high
      // demand」等、2026-07-28に片桐の環境で発生)。429と違い長期の割り当て
      // 超過ではなく数秒〜数十秒待てば解消することが多いため、429と同じ回数
      // だけ短い間隔でリトライする(gemini_client._post_gemini_requestと同じ考え方)。
      if (attempt < maxRetries - 1) {
        await sleep(2000 * (attempt + 1));
        continue;
      }
      throw switchableError(
        'Gemini APIが一時的に混雑しています(モデルの需要が高い状態)。'
        + `しばらく時間をおくか、⚙設定で別のモデルを選んでください。\n詳細: ${lastDetail}`,
        'overloaded',
      );
    }

    const described = describeError(res.status, lastDetail);
    throw new GeminiError(
      described
        ? `${described}\n\n詳細: ${lastDetail}`
        : `Gemini API呼び出しに失敗しました(HTTP ${res.status}): ${lastDetail}`,
    );
  }
  throw new GeminiError(`Gemini API呼び出しに失敗しました: ${lastDetail}`);
}

/**
 * 応答 JSON から生成テキストを取り出す。**text を持つ部分(parts)を全部つなげる**(2026-12-08)。
 * Gemini はときどき答えを 2 つ以上の parts に分けて返す(gemini-3.5-flash-lite で 8 回に 1 回)。
 * 以前は parts[0] だけを読んでいたため、答えが途中で切れて JSON の読み取りに失敗していた。
 * 考えの途中(thought: true)の部分は除く。gemini_client.text_from_result と同じ規則。
 */
export function textFromResponse(data) {
  const parts = data?.candidates?.[0]?.content?.parts;
  const texts = Array.isArray(parts)
    ? parts.filter((p) => typeof p?.text === 'string' && !p.thought).map((p) => p.text)
    : [];
  if (!texts.length) {
    throw new GeminiError(`Gemini APIの応答形式が想定と異なります: ${JSON.stringify(data).slice(0, 300)}`);
  }
  return texts.join('');
}

/**
 * Gemini にプロンプトを投げ、応答テキストを返す。
 * @param {string} prompt
 * @param {string} apiKey
 * @param {string} model 例: "gemini-2.0-flash"
 * @param {{responseSchema?: object}} [options] responseSchema を渡すと構造化
 *   出力になり、応答がそのスキーマどおりのJSONに限定される(2026-10-07追加)。
 *   JSONを「頼む」だけだと、出力が長い呼び出しで途中で壊れることがあった
 *   (gemini_client.call_gemini() の response_schema と同じ。経緯もそちら)。
 */
export async function callGemini(prompt, apiKey, model, { responseSchema = null } = {}) {
  const body = { contents: [{ parts: [{ text: prompt }] }] };
  if (responseSchema) {
    body.generationConfig = { responseMimeType: 'application/json', responseSchema };
  }
  return textFromResponse(await postGeminiRequest(body, apiKey, model));
}

/** 応答から JSON オブジェクトを取り出す(```json フェンス付きにも対応)。 */
export function extractJson(text) {
  const fence = text.match(/```(?:json)?\s*(\{[\s\S]*?\})\s*```/);
  const candidate = fence ? fence[1] : text.trim();
  try {
    return JSON.parse(candidate);
  } catch (e) {
    throw new GeminiError(`Gemini応答をJSONとして解析できませんでした: ${text.slice(0, 300)}`);
  }
}

/** 応答から JSON 配列を取り出す(gemini_client._extract_json_array と同じ)。 */
export function extractJsonArray(text) {
  const fence = text.match(/```(?:json)?\s*(\[[\s\S]*?\])\s*```/);
  const candidate = fence ? fence[1] : text.trim();
  try {
    return JSON.parse(candidate);
  } catch (e) {
    throw new GeminiError(`Gemini応答をJSON配列として解析できませんでした: ${text.slice(0, 300)}`);
  }
}

/** `{{name}}` 形式のプレースホルダを置換する(gemini_client._fill_placeholders と同じ)。 */
export function fillPlaceholders(template, values) {
  let out = template;
  for (const [name, value] of Object.entries(values)) {
    out = out.split(`{{${name}}}`).join(String(value));
  }
  return out;
}

// ---------------------------------------------------------------------------
// まとめて生成(バッチ、2026-08-06追加)
//
// 以前は「単語N件 → N回」「添削結果N行 → N回」と1件ずつ直列に呼んでいた。
// 無料枠の1日あたりの上限は**リクエスト数**で数えられるため(2026-08-06に
// gemini-3.5-flash で 20回/日にぶつかった)、1件ずつ呼ぶ方式は上限に
// 極端に当たりやすい。上限値そのものは Google の都合でよく変わるので、
// 「上限がいくつであれ消費を1/N にする」こちらのほうが対策として本質的
// (片桐の指摘: 上限を追いかけるカウンタだけでは無意味になりやすい)。
//
// 添削(correctEnglishText)が既に「複数文を1回で投げ、配列で受け取る」形
// なので、それと同じ考え方を単語・習熟用にも広げたもの。
// ---------------------------------------------------------------------------

/**
 * 1回のリクエストに詰め込む件数の上限。
 *
 * 全件を1回に詰めないのは、件数が増えると応答が出力トークン上限で途中で
 * 切れ、**そのバッチが丸ごと失敗する**ため。10件ずつなら、失敗しても
 * 被害がそのバッチに限定される。
 */
export const BATCH_SIZE = 10;

/** items を BATCH_SIZE ごとの配列に分割する。 */
export function chunkForBatch(items, size = BATCH_SIZE) {
  const out = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

/** 応答の index を整数として読む(数字の文字列も可。真偽値などは不可)。 */
function batchIndexOf(entry) {
  const v = entry.index;
  if (typeof v === 'number' && Number.isInteger(v)) return v;
  if (typeof v === 'string' && /^\s*\d+\s*$/.test(v)) return Number(v);
  return null;
}

/**
 * バッチ応答(オブジェクトの配列)を、入力の並び順に対応付け直す。
 *
 * 各要素の `index`(1始まり、プロンプトで必ず含めるよう指示している)を
 * 頼りにする。**配列の位置をそのまま信じない**のは、モデルが1件飛ばす・
 * 順序を入れ替えることがあり、そうなると別の単語の解説が付いたカードが
 * 静かに出来上がってしまうため(内容が入れ替わっても字面だけでは
 * 気づきにくい)。
 *
 * 2026-10-26に厳しくした。以前は「index が使えない要素を空いている位置へ
 * 順に詰める」処理を常に行っていたため、index が [1, 2, 2] と重複すると
 * 2件目の内容が3件目に付き、0始まり [0, 1, 2] だと全件が1つずつずれる
 * ——まさにこの関数が防ぎたい入れ替わりが起きていた。
 *   - 0始まりで揃っている(0 を含み、最大が count-1)なら1つずらして読む。
 *   - index が1件でも使えれば index だけを信じ、使えない・重複した要素は捨てる
 *     (その位置は null = 生成できなかった件になり、利用者に伝わる)。
 *   - どの要素にも index が無いときだけ、並び順をそのまま使う。
 * gemini_client._align_batch_results と同じ規則にしてある。
 *
 * @returns {Array<object|null>} 長さ count。生成されなかった位置は null。
 */
export function alignBatchResults(parsed, count) {
  const out = new Array(count).fill(null);
  const entries = (Array.isArray(parsed) ? parsed : [])
    .filter((entry) => entry && typeof entry === 'object');
  const indices = entries.map(batchIndexOf);
  const valid = indices.filter((v) => v !== null);

  if (valid.length === 0) {
    entries.slice(0, count).forEach((entry, i) => { out[i] = entry; });
    return out;
  }

  const zeroBased = valid.includes(0) && Math.max(...valid) <= count - 1;
  entries.forEach((entry, i) => {
    if (indices[i] === null) return;
    const slot = zeroBased ? indices[i] : indices[i] - 1;
    if (slot < 0 || slot >= count || out[slot] !== null) return;
    out[slot] = entry;
  });
  return out;
}

/**
 * items を BATCH_SIZE ごとに handleChunk(chunk) へ渡し、結果を入力と同じ並びで返す。
 *
 * **途中のバッチが失敗しても、それまでに成功したバッチの結果は捨てない**
 * (2026-10-26)。以前は例外がそのまま関数の外へ抜けていたため、15件中
 * 最初の10件が成功していても2回目で上限(429)に当たると全件失敗扱いになり、
 * 既に払った1回目の分のカードも失われていた。失敗したバッチ以降は呼ばない
 * (上限到達ならどうせ失敗するうえ、リトライの待ち時間だけがかかるため)。
 * すべてのバッチが失敗したときだけ、従来どおり例外を投げる。
 *
 * @returns {Promise<Array<object|null>>} 長さ items.length。生成できなかった件は
 *   null。途中で止まった場合は `batchError` にその理由(文字列)が入る。
 */
async function runBatches(items, onProgress, handleChunk) {
  const results = new Array(items.length).fill(null);
  let done = 0;
  for (const chunk of chunkForBatch(items)) {
    if (onProgress) onProgress(done, items.length);
    let out;
    try {
      out = await handleChunk(chunk);
    } catch (e) {
      if (done === 0) throw e;
      results.batchError = e.message;
      break;
    }
    out.forEach((v, i) => { results[done + i] = v; });
    done += chunk.length;
  }
  if (onProgress) onProgress(done, items.length);
  return results;
}

/**
 * 単語と文脈から単語カードの item をまとめて生成する。
 * gemini_client.generate_vocab_cards_from_words() に対応。
 * word はAIに生成させず入力値をそのまま使う(表記ゆれ防止)。
 *
 * @param {Array<{word: string, context: string}>} pairs
 * @returns {Promise<Array<object|null>>} pairs と同じ長さ。生成できなかった
 *   件は null(呼び出し側がどの単語が失敗したかを利用者に伝えられるよう、
 *   詰めずに位置を保つ)。
 */
export async function generateVocabCards({ pairs, apiKey, model, promptTemplate, onProgress }) {
  return runBatches(pairs, onProgress, async (chunk) => {
    const lines = chunk.map((p, i) => {
      const context = (p.context || '').trim();
      return `[${i + 1}] 単語: ${p.word}\n    文脈: ${context || '(なし)'}`;
    }).join('\n');

    const prompt = fillPlaceholders(promptTemplate, {
      count: String(chunk.length),
      items: lines,
    });
    const parsed = extractJsonArray(await callGemini(prompt, apiKey, model));

    return alignBatchResults(parsed, chunk.length).map((entry, i) => {
      if (!entry) return null;
      const { word, context } = chunk[i];
      return {
        word: word.trim(),
        reading: entry.reading || '',
        pos: entry.pos || '',
        meaning: entry.meaning || '',
        example: entry.example || '',
        example_ja: entry.example_ja || '',
        example_blank: entry.example_blank || '',
        note: entry.note || '',
        context_sentence: (context || '').trim(),
      };
    });
  });
}

// ---------------------------------------------------------------------------
// Grammar Multi (文法・複数出題形式) — 「AIに質問」タブ
// gemini_client.py の同名関数群(_format_question_html /
// _prefix_answer_with_correct_opt / generate_grammar_multi_items_from_question)
// と処理内容を一致させてある。HTMLヘルパー(choice/whynotItem/exampleEn/
// exampleJa)は build_grammar_multi_v1_updated.py の choice()/whynot_item()/
// example_en()/example_ja() と同一の出力になるようにしている。
// ---------------------------------------------------------------------------

function gmChoice(opt, text) {
  return `<div class="choice">(${opt}) ${text}</div>`;
}

function gmWhynotItem(opt, reason) {
  return `<div class="whynot-item"><span class="opt">(${opt})</span> ${reason}</div>`;
}

function gmExampleEn(pairs) {
  return pairs.map(([en], i) => `<span class="ex-num">Ex${i + 1}.</span> ${en}`).join('<br>');
}

function gmExampleJa(pairs) {
  return pairs.map(([, ja]) => `└ ${ja}`).join('<br>');
}

// build_grammar_multi_v1_updated.py の _BOLD_RE / blank_out() / example_blank()
// と同一。例文中の学習対象語(プロンプトでGeminiに<b>で囲ませている)を空所に
// 置き換えた「穴あき版」を作る。**音声タグは付かない**(音声は完全版の
// Exampleにだけ入れる。同じフィールドに同居させると、Ankiが[sound:]をCSSより
// 先に処理する仕様のせいで、隠した語が音声で読み上げられてしまう)。
const GM_BOLD_RE = /<b>([\s\S]*?)<\/b>/gi;

function gmBlankOut(en) {
  return String(en).replace(GM_BOLD_RE, '<span class="blank">____</span>');
}

function gmExampleBlank(pairs) {
  // <b>で囲まれた語が1つも無ければ空文字。穴が開かないのに「Fill in the
  // blank」を出すと表に答えがそのまま見えてしまうため、カード自体を作らせない。
  const hasBold = pairs.some(([en]) => /<b>[\s\S]*?<\/b>/i.test(String(en)));
  if (!hasBold) return '';
  return pairs
    .map(([en], i) => `<span class="ex-num">Ex${i + 1}.</span> ${gmBlankOut(en)}`)
    .join('<br>');
}

/**
 * 生成1回ぶんを識別する値を作る。Python側 gemini_client の
 * `uuid.uuid4().hex[:12]` に対応する(値そのものは両者で一致する必要は無い。
 * それぞれの実行環境で独立に採番され、itemに保存されて以後変わらない)。
 * crypto.randomUUID が無い環境でも動くようフォールバックを持つ。
 */
function newBatchKey() {
  const uuid = globalThis.crypto?.randomUUID?.();
  if (uuid) return uuid.replace(/-/g, '').slice(0, 12);
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`.slice(0, 12);
}

// 日本語の指示文(「〜しなさい。」等)の直後に、改行なしで引用符付き英文が
// 続く箇所を検出する。Grammar MultiのQuestionフィールドはGeminiが
// 「指示文+英文」を1つの文字列として返すため、そのままでは
// 「選びなさい。'She showed...'」のように改行なしで並んでしまい読みにくい
// (Ankiフィールドはmustacheで生HTML展開されるため、改行させるには明示的な
// <br>が必要)。
// 次の断片の先頭が引用符・英字に加えて「(1)」のような連番ラベルの場合も
// 境界とみなす(2026-07-29追加)。「記述式・書き換え問題」でGeminiが
// 「(1) Good lighting helps. (2) It makes the room look spacious.」のように
// 引用符を使わず連番ラベルだけで文を並べることがあり、そのままだと
// 改行が一切入らず1つの段落になってしまっていたための対応。
const SENTENCE_BOUNDARY_LOOKAHEAD = '(?:["\'“”‘’A-Za-z]|\\(\\d+\\))';
const JA_EN_BOUNDARY_RE = new RegExp(`([。！？])\\s*(?=${SENTENCE_BOUNDARY_LOOKAHEAD})`, 'g');
// 英文側が複数文にわたる場合、文末(.!?)+空白+次の文の頭(引用符/大文字/
// 連番ラベル)の境目でも改行する。
const EN_SENTENCE_BREAK_RE = new RegExp(`(?<=[.!?])\\s+(?=${SENTENCE_BOUNDARY_LOOKAHEAD})`, 'g');

/** 日本語の指示文と英文の間、英文が複数文ある場合は文と文の間に<br>を挿入する。 */
function formatQuestionHtml(text) {
  if (!text) return text;
  let out = text.replace(JA_EN_BOUNDARY_RE, '$1<br><br>');
  // 既存の<br>を境に分割し、<br>以外の断片だけに文区切りの<br>を適用する
  // (挿入済みの<br><br>自体を誤って再分割しないため)。
  return out
    .split(/(<br\s*\/?>)/i)
    .map((part) => (/^<br\s*\/?>$/i.test(part) ? part : part.replace(EN_SENTENCE_BREAK_RE, '<br>')))
    .join('');
}

/**
 * 選択問題(choicesが空でない)の場合、Answerフィールドの先頭に正解の
 * 選択肢ラベル(例: "(B) ")を付ける。誤り訂正・記述式問題(choicesが空)の
 * 場合はanswerをそのまま返す。
 *
 * correctOpt(Geminiが返す正解のopt)がchoicesの実際のoptと一致しない・
 * 空文字などの場合は、answerとchoicesの各textを突き合わせて(前後空白・
 * 大小文字を無視)一致するものを探すフォールバックを行う。それでも
 * 特定できなければ記号無しのまま返す(誤った記号を付けるより安全)。
 */
function prefixAnswerWithCorrectOpt(answer, choices, correctOpt) {
  if (!choices || choices.length === 0 || !answer) return answer;
  const validOpts = new Set(
    choices.filter((c) => c.opt).map((c) => String(c.opt).trim().toUpperCase()),
  );
  let opt = String(correctOpt || '').trim().toUpperCase();
  if (!validOpts.has(opt)) {
    const normalizedAnswer = answer.trim().toLowerCase();
    opt = '';
    for (const c of choices) {
      if (String(c.text || '').trim().toLowerCase() === normalizedAnswer) {
        opt = String(c.opt || '').trim().toUpperCase();
        break;
      }
    }
  }
  return opt ? `(${opt}) ${answer}` : answer;
}

// ---------------------------------------------------------------------------
// 意味・本質問題(2026-10-07追加)
//
// 「AIに質問」の3問に加えて、質問の核心にある語句が**本質的に何を意味するか**を
// 日本語の3択で問う問題を0〜3問作る。それまでのカード3「3. 誤答理由の想起」は、
// 表がカード1と同じで重複していたため廃止し、意味・本質問題は独立したノートと
// して足す。gemini_client.py の同名の処理と**結果が一致すること**
// (tools/verify_grammar_multi_parity.mjs で固定している)。
//
// 試作で見えた弱点はプロンプトで頼むだけでは守られなかったので、ここで
// 機械的に確かめる(正解位置の偏り/接辞・語源の作り話/英語の語句が無い問題/
// 誤った例文/誤答の理由のキー名の取り違え)。詳細は gemini_client.py の
// 同じ節のコメント。
// ---------------------------------------------------------------------------

export const GRAMMAR_MULTI_MEANING_PATTERN = '意味・本質問題';
const MAX_MEANING_ITEMS = 3;
// gemini_client._JA_CHAR_RE と同じ範囲(ひらがな/カタカナ/CJK統合漢字/半角カタカナ)。
const GM_JA_CHAR_RE = /[぀-ゟ゠-ヿ一-鿿ｦ-ﾟ]/;
const OPT_LETTERS = 'ABCD';
// 正解の選択肢が誤答の平均の何倍以上長ければ捨てるか
// (gemini_client._MAX_CORRECT_LENGTH_RATIO と同じ。経緯もそちら)。
const MAX_CORRECT_LENGTH_RATIO = 1.4;
// 差の下限(gemini_client._MIN_CORRECT_LENGTH_DIFF と同じ)。比と差の両方を満たす時だけ捨てる。
const MIN_CORRECT_LENGTH_DIFF = 5;

/** 意味・本質問題のitemか(解答が日本語なので音声を付けない判定に使う)。 */
export function isMeaningItem(item) {
  return (item && item.pattern) === GRAMMAR_MULTI_MEANING_PATTERN;
}

/** gemini_client._english_phrase_in_question() と同一。 */
function englishPhraseInQuestion(question) {
  for (const m of String(question || '').matchAll(/「([^」]+)」/g)) {
    const inner = m[1].split(/[（(]/)[0].trim();
    if (/[A-Za-z]/.test(inner) && !GM_JA_CHAR_RE.test(inner)) return inner;
  }
  return '';
}

/** gemini_client._normalize_for_match() と同一。 */
function normalizeForMatch(text) {
  return String(text || '')
    .replace(/<[^>]+>/g, '')
    .replace(/[‘’]/g, "'")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');
}

/**
 * gemini_client._seeded_permutation() と同一。seedText から決まる 0..n-1 の
 * 並べ替え。乱数ライブラリは言語ごとに系列が違うので使わず、文字列ハッシュ+
 * MINSTD(乗数48271)で Fisher-Yates を回す。積は最大でも約1.0e14で、
 * Number の整数精度(2^53)に収まる。
 */
function seededPermutation(n, seedText) {
  let h = 0;
  for (const ch of String(seedText)) h = (h * 31 + ch.codePointAt(0)) % 4294967296;
  let state = (h % 2147483646) + 1;
  const order = Array.from({ length: n }, (_, i) => i);
  for (let i = n - 1; i > 0; i -= 1) {
    state = (state * 48271) % 2147483647;
    const j = state % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

/** gemini_client._meaning_note_from_raw() と同一。使えないものは null。 */
function meaningNoteFromRaw(raw, seedText) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const target = String(raw.target || '').trim();
  // 接頭辞・接尾辞(-ce / -ing など)は対象外(語源の説明が作り話になるため)。
  if (!target || target.startsWith('-') || target.endsWith('-')) return null;
  const question = String(raw.question || '').trim();
  const phrase = englishPhraseInQuestion(question);
  if (!phrase) return null;

  const choices = (Array.isArray(raw.choices) ? raw.choices : [])
    .filter((c) => c && typeof c === 'object' && String(c.text || '').trim());
  const opts = choices.map((c) => String(c.opt || '').trim().toUpperCase());
  if (choices.length < 2 || choices.length > OPT_LETTERS.length || new Set(opts).size !== opts.length) {
    return null;
  }
  const correct = String(raw.correct_opt || '').trim().toUpperCase();
  if (!opts.includes(correct)) return null;
  // 文字数は Python の len() と同じくコードポイント単位で数える。
  const lengths = choices.map((c) => [...String(c.text).trim()].length);
  const others = lengths.filter((_, i) => opts[i] !== correct);
  const othersAvg = others.reduce((a, b) => a + b, 0) / others.length;
  const correctLen = lengths[opts.indexOf(correct)];
  if (correctLen >= MAX_CORRECT_LENGTH_RATIO * othersAvg
      && correctLen - othersAvg >= MIN_CORRECT_LENGTH_DIFF) return null;

  const order = seededPermutation(choices.length, seedText);
  const mapping = {};
  const newChoices = order.map((oldI, newI) => {
    mapping[opts[oldI]] = OPT_LETTERS[newI];
    return { opt: OPT_LETTERS[newI], text: String(choices[oldI].text).trim() };
  });
  const correctText = String(choices[opts.indexOf(correct)].text).trim();

  const whynot = [];
  for (const w of (Array.isArray(raw.whynot) ? raw.whynot : [])) {
    if (!w || typeof w !== 'object') continue;
    const old = String(w.opt || '').trim().toUpperCase();
    const reason = String(w.reason || w.text || '').trim();
    if (Object.hasOwn(mapping, old) && old !== correct && reason) whynot.push({ opt: mapping[old], reason });
  }
  whynot.sort((a, b) => (a.opt < b.opt ? -1 : a.opt > b.opt ? 1 : 0));

  const exampleEn = String(raw.example_en || '').trim();
  const exampleJa = String(raw.example_ja || '').trim();
  const examples = exampleEn && normalizeForMatch(exampleEn).includes(normalizeForMatch(phrase))
    ? [[exampleEn, exampleJa]]
    : [];

  return {
    pattern: GRAMMAR_MULTI_MEANING_PATTERN,
    question,
    choices: newChoices,
    answer: correctText,
    // 解答がもともと日本語なので訳は無い(gemini_client.py と同じ)。
    answer_ja: '',
    correct_opt: mapping[correct],
    examples,
    why: String(raw.core_image || '').trim(),
    whynot,
  };
}

function meaningNotes(meaning, batchKey) {
  const notes = [];
  (Array.isArray(meaning) ? meaning : []).forEach((raw, j) => {
    if (notes.length >= MAX_MEANING_ITEMS) return;
    const note = meaningNoteFromRaw(raw, `${batchKey}:${j}`);
    if (note) notes.push(note);
  });
  return notes;
}

/**
 * gemini_client._parse_grammar_multi_response() と同一。応答から
 * [3問の配列, 意味・本質問題の配列] を取り出す。以前の形(3問の配列だけ)が
 * 返ってきても、意味・本質問題が0問として扱う。
 */
function parseGrammarMultiResponse(text) {
  const fence = text.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
  const candidate = fence ? fence[1] : text.trim();
  let parsed;
  try {
    parsed = JSON.parse(candidate);
  } catch (e) {
    throw new GeminiError(`Gemini応答をJSONとして解析できませんでした: ${text.slice(0, 300)}`);
  }
  if (Array.isArray(parsed)) return [parsed, []];
  if (parsed && typeof parsed === 'object') {
    return [
      Array.isArray(parsed.problems) ? parsed.problems : [],
      Array.isArray(parsed.meaning) ? parsed.meaning : [],
    ];
  }
  return [[], []];
}

/**
 * gemini_client._drop_correct_whynot() と同一(2026-12-09追加)。誤答の理由から
 * 正解の記号の項目を外す(正解が「誤り」のようにカードの裏へ並ぶのを防ぐ)。
 * 記号は前後の空白を除き大文字にそろえて比べる。correct_opt が空
 * (選択問題以外)なら何もしない。
 */
function dropCorrectWhynot(whynot, correctOpt) {
  const correct = String(correctOpt || '').trim().toUpperCase();
  const list = Array.isArray(whynot) ? whynot : [];
  if (!correct) return [...list];
  return list.filter((w) => String((w || {}).opt || '').trim().toUpperCase() !== correct);
}

/**
 * gemini_client.build_grammar_multi_items() と同一。Geminiの応答(3問+
 * 意味・本質問題)を item のリストにする(通信を伴わない後処理だけ)。
 */
export function buildGrammarMultiItems({ problems, meaning, question, batchKey }) {
  const topicKey = question.trim().toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  const notes = [...(problems || []), ...meaningNotes(meaning, batchKey)];
  return notes.map((note, i) => {
    const choices = note.choices || [];
    const whynot = dropCorrectWhynot(note.whynot || [], note.correct_opt || '');
    const examples = (note.examples || []).map((ex) => [ex[0], ex[1]]);
    return {
      pattern: note.pattern || '',
      question: formatQuestionHtml(note.question || ''),
      choices: choices.map((c) => gmChoice(c.opt || '', c.text || '')).join(''),
      answer: prefixAnswerWithCorrectOpt(note.answer || '', choices, note.correct_opt || ''),
      // 選択肢ラベル「(A) 」を付けない正解文(2026-08-29追加)。TTS対象
      // (TTS_FIELD_KEYS.ai_ask = ['answer', 'example'])にも入れていないので
      // [sound:] タグも付かない。どのテンプレートからも参照されていないが、
      // フィールドの並びを崩さないため出力し続ける。
      answer_plain: note.answer || '',
      // 正解文の日本語訳(2026-09-08追加)。「2. セルフチェック」は選択肢を
      // 伏せるため、これが空所の候補を絞る唯一の手がかりになる。Geminiが
      // 返してこなかった場合は空文字になり、そのカードの表は従来どおり
      // 日本語訳なしになる(カード自体は作られる)。
      answer_ja: note.answer_ja || '',
      example: examples.length ? gmExampleEn(examples) : '',
      example_ja: examples.length ? gmExampleJa(examples) : '',
      example_blank: examples.length ? gmExampleBlank(examples) : '',
      why: note.why || '',
      whynot: whynot.map((w) => gmWhynotItem(w.opt || '', w.reason || '')).join(''),
      topic_key: topicKey,
      note_index: i,
      batch_key: batchKey,
    };
  });
}

/**
 * 質問文から、Grammar Multi(文法・複数出題形式)の独立ノート(3問+
 * 意味・本質問題0〜3問)の item を生成する
 * (gemini_client.generate_grammar_multi_items_from_question に対応)。
 * 戻り値の各itemはdocs/shared/card_defs.jsonの"grammar_multi"定義の
 * fields(pattern/question/choices/answer/example/example_ja/why/whynot/
 * example_blank/answer_plain/answer_ja)に加え、guid計算・重複検出用の
 * topic_key/note_index/batch_keyを持つ。
 *
 * batch_key(2026-08-29追加)は**この1回の生成を識別する値**で、guidの末尾に
 * 足される。同じ質問を投げ直すとGeminiは毎回違う問題を作るのに、以前は
 * guidが「質問文+問題番号」だけで決まっていたため、後から生成した問題を
 * 別のapkgで取り込むと既存ノートと同じguidと判定されて**取り込まれず黙って
 * 捨てられていた**。省略すると新しい値を採番する(テストから固定値を渡せる
 * ようにするための引数で、通常の呼び出しでは指定しない)。
 *
 * responseSchema は docs/shared/grammar_multi_response_schema.json の中身
 * (Python版も同じファイルを使う)。
 */
export async function generateGrammarMultiItems({
  question, apiKey, model, promptTemplate, responseSchema, batchKey,
}) {
  const prompt = fillPlaceholders(promptTemplate, { question });
  const text = await callGemini(prompt, apiKey, model, { responseSchema });
  const [problems, meaning] = parseGrammarMultiResponse(text);
  if (problems.length === 0) {
    throw new GeminiError(`Gemini応答に問題が含まれていません: ${text.slice(0, 300)}`);
  }
  // このバッチを識別する値。itemに保存され、以後変わらない(guidの安定性は
  // これに依存するので、あとから振り直さないこと)。意味・本質問題の
  // 選択肢の並べ替えもこの値から決まる。
  const batch = batchKey || newBatchKey();
  return buildGrammarMultiItems({ problems, meaning, question, batchKey: batch });
}

// ---------------------------------------------------------------------------
// 習熟用(音読) — 「AIに質問」タブからの4問目
// gemini_client.py の _item_from_parsed() / generate_shuujuku_item_from_question()
// と処理内容を一致させてある。
// ---------------------------------------------------------------------------

/**
 * 質問文から、習熟用(音読)ストックに追加する item を1件生成する
 * (gemini_client.generate_shuujuku_item_from_question() に対応)。
 *
 * 戻り値は docs/lib/shuujuku.js の buildFieldsReadyItems() にそのまま渡せる
 * 形式(pattern/meaning/examples/expl/source_label)に加え、guid計算に使う
 * source_kind/source_topic を持つ(build_shuujuku_v1.build_guid()の
 * `kind, key = item['source_key']` に対応する2値を、Web側では
 * guid_scheme.item_keysが参照できるようフラットなフィールドとして持たせている。
 * docs/shared/card_defs.jsonのshuujuku.guid_scheme.item_keys = ["source_kind",
 * "source_topic"] と対応関係にあることに注意)。
 */
/** 習熟用カード1枚に載る例文の最大数(shuujuku.js の MAX_EXAMPLES と同じ値)。 */
const SHUUJUKU_MAX_EXAMPLES = 4;

/**
 * AIが返した習熟用の examples を `[[英文, 和訳], ...]` の形に揃え、
 * カードに載る数(4つ)までに切り詰める(2026-10-26)。
 *
 * 習熟用のプロンプトは構造化出力を使っていないため、`{en, ja}` のような
 * オブジェクトや文字列だけの要素が返ることがある。そのままストックに入れると、
 * 出力のたびに shuujuku.js の `const [en, jp] = examples[i]` が例外になり、
 * その項目を消すまで**習熟用タブ全体が出力できなくなる**。また5つ目以降は
 * カードに載らない(I1Ex1〜I1Ex4 の4枠しか無い)のに、音声だけは作って
 * 料金を払っていた。
 */
function normalizeShuujukuExamples(raw) {
  const out = [];
  for (const ex of Array.isArray(raw) ? raw : []) {
    let pair = null;
    if (Array.isArray(ex)) {
      pair = [ex[0], ex[1], ex[2]];
    } else if (ex && typeof ex === 'object') {
      pair = [ex.en ?? ex.english ?? ex.sentence ?? '', ex.ja ?? ex.jp ?? ex.japanese ?? ex.translation ?? ''];
    } else if (typeof ex === 'string') {
      pair = [ex, ''];
    }
    if (!pair || typeof pair[0] !== 'string' || !pair[0].trim()) continue;
    const item = [pair[0], typeof pair[1] === 'string' ? pair[1] : ''];
    if (Array.isArray(pair[2])) item.push(pair[2]);
    out.push(item);
  }
  return out.slice(0, SHUUJUKU_MAX_EXAMPLES);
}

export async function generateShuujukuItem({ question, apiKey, model, promptTemplate }) {
  const prompt = fillPlaceholders(promptTemplate, { question });
  const text = await callGemini(prompt, apiKey, model);
  const parsed = extractJson(text);
  const topicKey = question.trim().toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  return {
    pattern: parsed.pattern || '',
    meaning: parsed.meaning || null,
    examples: normalizeShuujukuExamples(parsed.examples),
    expl: parsed.expl || null,
    source_kind: 'chat',
    source_topic: topicKey,
    source_label: '由来: AIに質問',
  };
}

// ---------------------------------------------------------------------------
// 習熟用(音読) — DailyConversationタブからの自動生成(2026-07-29追加)
// gemini_client.generate_shuujuku_items_from_rows() と処理内容を一致させて
// ある。デスクトップ版は「①シートから読み込む」でデッキに採用された行を
// まとめてこれに渡す(_generate_shuujuku_candidates_from_rows)。Web版は
// ①「AIに添削させてシートに追加」の成功直後に、追記した行(「誤りなし」を
// 除く)をまとめて渡す(app.jsのgenerateShuujukuCandidatesFromRows()参照)。
// ---------------------------------------------------------------------------

/**
 * DailyConversationのシート行(fetchPendingRows()の要素と同じ形式)から、
 * 習熟用(音読)ストックに追加する item をまとめて生成する
 * (gemini_client.generate_shuujuku_items_from_rows() に対応)。
 * 各要素の形はgenerateShuujukuItem()と同じ(source_kind/source_topicは
 * それぞれ'dailyconv'/シートのID列の値)。
 *
 * @returns {Promise<Array<object|null>>} rows と同じ長さ。生成できなかった
 *   件は null(呼び出し側がどの行が失敗したかを伝えられるよう位置を保つ)。
 */
export async function generateShuujukuItemsFromRows({ rows, apiKey, model, promptTemplate, onProgress }) {
  return runBatches(rows, onProgress, async (chunk) => {
    const lines = chunk.map((row, i) => (
      `[${i + 1}]\n原文: ${row.original || ''}\n`
      + `添削後: ${row.corrected || ''}\n解説: ${row.explanation || ''}`
    )).join('\n\n');

    const prompt = fillPlaceholders(promptTemplate, {
      count: String(chunk.length),
      items: lines,
    });
    const parsed = extractJsonArray(await callGemini(prompt, apiKey, model));

    return alignBatchResults(parsed, chunk.length).map((entry, i) => (entry ? {
      pattern: entry.pattern || '',
      meaning: entry.meaning || null,
      examples: normalizeShuujukuExamples(entry.examples),
      expl: entry.expl || null,
      source_kind: 'dailyconv',
      source_topic: chunk[i].id || '',
      source_label: '由来: DailyConversation',
    } : null));
  });
}

// ---------------------------------------------------------------------------
// 習熟用(音読) — 入力した英文からの生成(2026-08-06追加、Web版のみ)
//
// 習熟用タブに初めて直接の入力欄を設けたもの。**正しさの判定はこの関数では
// 行わない**——呼び出し側(app.jsのonShuujukuGenerate)が先に
// correctEnglishText()で判定し、「誤りなし」の文だけをここへ渡す。
// 判定を独自に持たせると、DailyConversation(=Googleフォーム経路と同じ
// system_instruction)とは別の3つ目の採点基準が生まれ、同じ文でも入口に
// よって評価が食い違うため(CLAUDE.md参照)。
// ---------------------------------------------------------------------------

/**
 * 文法的に正しい英文1文から、習熟用(音読)ストックに追加する item を1件生成する。
 *
 * examples は「入力された英文そのもの + 生成された別の例文2つ」の3つになる
 * (片桐の指示で、元の文脈もカードに残す)。**入力文はAIの出力から取らず、
 * 渡された文字列をそのまま先頭に置く**——AIに「入力文もそのまま返して」と
 * 頼むと、勝手に言い換えたり大文字小文字を変えたりする余地が残るため。
 * 日本語訳(sentence_ja)だけをAIから受け取って組み合わせる。
 */
/** source_topic の正規化(重複検出・guidのキーになるので両経路で揃えること)。 */
function normalizeShuujukuTopic(text) {
  return (text || '').trim().toLowerCase().split(/\s+/).filter(Boolean).join(' ');
}

export async function generateShuujukuItemsFromSentences({
  sentences, apiKey, model, promptTemplate, onProgress,
}) {
  return runBatches(sentences, onProgress, async (chunk) => {
    const lines = chunk.map((s, i) => `[${i + 1}] ${s}`).join('\n');
    const prompt = fillPlaceholders(promptTemplate, {
      count: String(chunk.length),
      items: lines,
    });
    const parsed = extractJsonArray(await callGemini(prompt, apiKey, model));

    return alignBatchResults(parsed, chunk.length).map((entry, i) => {
      if (!entry) return null;
      const sentence = chunk[i];
      return {
        pattern: entry.pattern || '',
        meaning: entry.meaning || null,
        // 入力文はAIの出力からではなく、渡した文字列をそのまま先頭に置く
        // (AIに返させると言い換え・大文字小文字の変更の余地が残るため)。
        examples: normalizeShuujukuExamples(
          [[sentence, entry.sentence_ja || ''], ...(Array.isArray(entry.examples) ? entry.examples : [])],
        ),
        expl: entry.expl || null,
        source_kind: 'sentence',
        source_topic: normalizeShuujukuTopic(sentence),
        source_label: '由来: 入力した英文',
      };
    });
  });
}

// ---------------------------------------------------------------------------
// 習熟用(音読) — 単語・句動詞など「完全な文ではない表現」からの生成
// (2026-08-06追加、Web版のみ)
//
// 片桐から「習熟タブで単語や句動詞など、完全な文ではないものが入力された
// ときも、その表現を使った同じ文法構成のサンプル英文を作ってほしい。ただし
// 文法構造が同じでも内容は別のものにしてほしい」との要望への対応。
//
// **正誤判定(correctEnglishText)は通さない**。単語・句動詞はそもそも文では
// ないため、添削にかけると必ず「誤り」と判定され、カードにならずに
// DailyConversationタブへ転記されてしまう(この機能を入れる前の挙動)。
// 呼び出し側(app.jsのonShuujukuGenerate)が入力行を「文」と「表現」に振り分け、
// 「表現」だけをここへ渡す。
//
// 入力文をそのまま1つ目の例文にする generateShuujukuItemsFromSentences() と
// 違い、こちらは**入力が文ではないので例文にできない**。代わりに、その表現を
// 含む例文を3つ生成させる(内容がそれぞれ別になるようプロンプトで指示する)。
// ---------------------------------------------------------------------------

/** 表現が1件だけのときの例文数。 */
export const BASE_PHRASE_EXAMPLES = 3;

/**
 * 1枚あたりの例文数の上限。
 *
 * 2026-08-06に片桐は当初5を選んだが、それは「表現ごとに1枚のカードを作り、
 * それぞれに最大5例文」という設計での話だった。その後「1枚のカードにまとめ、
 * 例文数が語句の数で変わる」のが本来の想定だったと判明し、10へ引き上げた。
 *
 * **2026-10-26に4へ戻した**。習熟用のノートタイプは2026-08-20のv2化で
 * 例文が I1Ex1〜I1Ex4 の**4枠**になっており、5つ目以降はカードに載らずに
 * 黙って捨てられていた(しかも音声だけは作って料金を払っていた)。
 * 例文4つで表現が全部登場するよう、余った表現は1つの例文に複数入れて
 * もらう(プロンプトの「複数の表現を1文に自然に含めて」の指示)。
 * 1文に2つまでが自然に作れる目安なので、8件を超えると警告する。
 */
export const MAX_PHRASE_EXAMPLES = SHUUJUKU_MAX_EXAMPLES;

/**
 * 入力した表現の数から、1枚に載せる例文の数を決める。
 * 1件→3 / 2件以上→4(上限)。
 */
export function phraseExampleCount(totalPhrases) {
  const n = Math.max(1, totalPhrases);
  return Math.min(Math.max(BASE_PHRASE_EXAMPLES, n + 2), MAX_PHRASE_EXAMPLES);
}

/** 1枚の例文に収まりきらず、全語句が例文に登場しない恐れがあるか(1文に2つまでが目安)。 */
export function phraseExamplesMayOmit(totalPhrases) {
  return totalPhrases > MAX_PHRASE_EXAMPLES * 2;
}

/**
 * 入力した単語・句動詞を**まとめて1枚**の習熟用カードにする
 * (2026-08-06、片桐の想定に合わせて「1件=1枚」から変更)。
 *
 * 例文の数は入力した語句の数で変わり(`phraseExampleCount`)、入力した表現は
 * 全体を通して必ず1回以上登場するようプロンプトで指示している。
 *
 * @returns {Promise<object>} 習熟用ストックに追加できる item(1件)
 */
export async function generateShuujukuItemFromPhrases({
  phrases, apiKey, model, promptTemplate,
}) {
  const exampleCount = phraseExampleCount(phrases.length);
  const prompt = fillPlaceholders(promptTemplate, {
    count: String(phrases.length),
    items: phrases.map((p, i) => `[${i + 1}] ${p}`).join('\n'),
    example_count: String(exampleCount),
  });
  const parsed = extractJson(await callGemini(prompt, apiKey, model));

  return {
    pattern: parsed.pattern || '',
    meaning: parsed.meaning || null,
    examples: normalizeShuujukuExamples(parsed.examples),
    expl: parsed.expl || null,
    source_kind: 'phrase',
    // guidと重複検出のキー。**並び順で別カード扱いにならないよう並べ替える**
    // (同じ語句を順番だけ変えて入れ直したときに、二重にカードができないため)。
    source_topic: phrases.map(normalizeShuujukuTopic).sort().join(' | '),
    source_label: '由来: 入力した単語・表現',
  };
}

// ---------------------------------------------------------------------------
// 英文添削 — 「DailyConversation」タブ
// gemini_client.correct_english_text() / consolidate_no_error_corrections()
// と処理内容を一致させてある。
// ---------------------------------------------------------------------------

/**
 * 英文(複数文・段落もまとめて可)を Gemini に添削・採点させる。
 *
 * 他の生成関数と違い、プロンプトで JSON 出力を「指示」するのではなく、
 * Gemini の構造化出力(responseMimeType + responseSchema / JSON Mode)を使う。
 * responseSchema が ARRAY なので、複数文をまとめて渡しても Gemini 側が
 * 文ごとに分割して配列で返す(Googleフォーム経由の Apps Script と同じ挙動)。
 *
 * **systemInstruction / responseSchema は Apps Script 側の実装と意味的に同一に
 * 保つこと**(採点基準がズレると、「添削結果」シート上でフォーム経由の行と
 * このアプリ経由の行で評価基準が食い違ってしまうため)。両者は
 * docs/shared/correction_system_instruction.txt と
 * docs/shared/correction_response_schema.json に切り出してあり、
 * デスクトップ版(gemini_client.py)も同じファイルを読む。
 *
 * @returns {Promise<object[]>} original/corrected/explanation/category/
 *   similar_expressions/各スコア/score_comment を持つ dict の配列
 */
export async function correctEnglishText({
  text, apiKey, model, systemInstruction, responseSchema,
}) {
  if (!text || !text.trim()) throw new GeminiError('添削する英文が空です。');

  const data = await postGeminiRequest({
    system_instruction: { parts: [{ text: systemInstruction }] },
    contents: [{ parts: [{ text }] }],
    generationConfig: {
      responseMimeType: 'application/json',
      responseSchema,
    },
  }, apiKey, model);

  const resultText = textFromResponse(data);
  let corrections;
  try {
    corrections = JSON.parse(resultText);
  } catch {
    throw new GeminiError(`Gemini応答をJSONとして解析できませんでした: ${resultText.slice(0, 300)}`);
  }
  if (!Array.isArray(corrections)) {
    throw new GeminiError(`Gemini応答が配列ではありません: ${resultText.slice(0, 300)}`);
  }
  return corrections;
}

/**
 * category=="誤りなし" の結果が複数あっても、シートには1行だけ書き込むよう
 * 1件に要約する(gemini_client.consolidate_no_error_corrections() と同一)。
 *
 * 誤りのある行は 1文=1行のまま素通しする(それぞれ個別にカード化するため)。
 * 要約行は複数文の点数を平均する意味付けが無いのでスコアを持たない。
 */
export function consolidateNoErrorCorrections(corrections) {
  const noError = corrections.filter((c) => c.category === '誤りなし');
  if (noError.length <= 1) return corrections;

  const originals = noError.map((c) => c.original || '');
  const merged = {
    original: originals.join('\n'),
    corrected: originals.join('\n'),
    explanation: `${noError.length}文とも誤りなしでした。`,
    category: '誤りなし',
    similar_expressions: [],
    grammar_score: '',
    naturalness_score: '',
    comprehensibility_score: '',
    score_comment: '',
  };

  const result = [];
  let inserted = false;
  for (const c of corrections) {
    if (c.category === '誤りなし') {
      // 誤りのある文と混在していても並び順が大きく崩れないよう、
      // 「誤りなし」の最初の出現位置に要約行を差し込む。
      if (!inserted) {
        result.push(merged);
        inserted = true;
      }
    } else {
      result.push(c);
    }
  }
  return result;
}

/**
 * generateContent に対応しているモデル名の一覧を取得する。
 *
 * 2026-10-05: ページ送り(nextPageToken)に対応した。以前は1ページ目しか
 * 読んでおらず、モデルが増えると後ろの方(新しいモデルほど辞書順で後ろに
 * 来やすい)が一覧から黙って消えていた。
 */
export async function listModels(apiKey) {
  if (!apiKey) throw new GeminiError('Gemini APIキーが設定されていません。');
  const names = [];
  let pageToken = '';
  // 念のための上限(ページ送りが止まらない応答で無限ループしないように)。
  for (let page = 0; page < 20; page += 1) {
    const url = new URL('https://generativelanguage.googleapis.com/v1beta/models');
    url.searchParams.set('pageSize', '1000');
    if (pageToken) url.searchParams.set('pageToken', pageToken);
    const res = await fetch(url.toString(), { headers: { 'x-goog-api-key': apiKey } });
    if (!res.ok) {
      const detail = await res.text();
      const described = describeError(res.status, detail);
      throw new GeminiError(
        described
          ? `${described}\n\n詳細: ${detail}`
          : `Geminiモデル一覧の取得に失敗しました: ${detail}`,
      );
    }
    const data = await res.json();
    for (const m of data.models || []) {
      if (!(m.supportedGenerationMethods || []).includes('generateContent')) continue;
      const name = (m.name || '').replace(/^models\//, '');
      if (name) names.push(name);
    }
    pageToken = data.nextPageToken || '';
    if (!pageToken) break;
  }
  return [...new Set(names)].sort();
}

/**
 * 文章生成(カード作り)に使えないモデルかどうか(2026-10-05追加)。
 *
 * 「一覧を取得」の結果には音声合成(TTS)・画像生成・音楽生成などの専用モデルも
 * 混ざっている。これをモデル欄で選ぶと、カード生成が分かりにくいエラー
 * (応答にテキストが無い等)で失敗するため、文章生成用の一覧からは外す。
 * TTSモデルは⚙設定の「TTS音声」側の一覧に回す(isGeminiTtsModel)。
 */
export function isNonTextModel(name) {
  return /tts|image|imagen|veo|lyria|embedding|aqa|robotics|computer-use|native-audio|live/i.test(name || '');
}

/** 音声合成(TTS)専用モデルか。 */
export function isGeminiTtsModel(name) {
  return /-tts(\b|-|$)/i.test(name || '');
}

// ---------------------------------------------------------------------------
// Gemini TTS(音声合成、2026-10-05追加)
//
// 2026年9月に Gemini 3.8 Flash TTS / Flash-Lite TTS が公開された。これらは
// Cloud Text-to-Speech API ではなく **Gemini API(このファイルが呼んでいる
// generateContent)** から使う。そのため APIキーも Gemini 用のもの(カード生成と
// 同じキー)を使い、呼び出し回数も同じ「Gemini APIの使用状況」に数えられる。
//
// 実際の応答(2026-10-05に gemini-3.8-flash-lite-tts で確認):
//   candidates[0].content.parts[0].inlineData = { mimeType: 'audio/wav', data: <base64> }
//   = RIFFヘッダー付きのWAV(24kHz・モノラル・16bit)。
// 古いプレビュー版(gemini-2.5-*-preview-tts)はヘッダー無しの生PCM
// ('audio/L16;codec=pcm;rate=24000')を返すため、WAVへの包み直しは
// tts.js 側(toWavBytes)で吸収する。
// ---------------------------------------------------------------------------

/**
 * 読み方の指示(speechMetadata.style)に対応しているモデルか。
 *
 * Gemini 3.8 から、話し方の指示を本文と分けて渡せるようになった
 * (本文に指示を混ぜると、指示文まで読み上げられることがある)。古いモデルに
 * このフィールドを送ると 400 になりうるので、対応モデルにだけ付ける。
 */
export function geminiTtsSupportsStyle(model) {
  const m = /^gemini-(\d+)(?:\.(\d+))?/.exec(model || '');
  if (!m) return false;
  const major = Number(m[1]);
  const minor = Number(m[2] || 0);
  return major > 3 || (major === 3 && minor >= 8);
}

function base64ToBytes(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/**
 * Gemini TTS で text を読み上げた音声を返す。
 *
 * @param {object} p
 * @param {string} p.text 読み上げる本文(HTMLを除いた平文)
 * @param {string} p.apiKey Gemini APIキー
 * @param {string} p.model 例: "gemini-3.8-flash-tts"
 * @param {string} p.voiceName 例: "Kore"(30種のプリセット音声)
 * @param {string} [p.style] 読み方の指示(3.8以降のみ。空なら付けない)
 * @returns {Promise<{bytes: Uint8Array, mimeType: string}>}
 */
export async function generateSpeech({ text, apiKey, model, voiceName, style = '' }) {
  const part = { text };
  if (style && geminiTtsSupportsStyle(model)) part.speechMetadata = { style };
  const data = await postGeminiRequest({
    contents: [{ role: 'user', parts: [part] }],
    generationConfig: {
      responseModalities: ['AUDIO'],
      speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName } } },
    },
  }, apiKey, model, { maxRetries: 4 });

  const parts = data?.candidates?.[0]?.content?.parts || [];
  const audio = parts.find((p) => p?.inlineData?.data);
  if (!audio) {
    const reason = data?.candidates?.[0]?.finishReason || data?.promptFeedback?.blockReason || '不明';
    throw new GeminiError(
      `Gemini TTSから音声が返ってきませんでした(理由: ${reason})。`
      + 'TTS用のモデル(名前が -tts で終わるもの)を選んでいるか確認してください。\n'
      + `詳細: ${JSON.stringify(data).slice(0, 300)}`,
    );
  }
  return { bytes: base64ToBytes(audio.inlineData.data), mimeType: audio.inlineData.mimeType || '' };
}
