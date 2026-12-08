// tools/test_coach_ui.mjs
// ---------------------------------------------------------------------------
// 「予定と判断」の画面(2026-12-08追加)を jsdom 上で動かして確かめる。
// 決めは coach/DESIGN.md の「Web ツールを「予定と判断」の画面に」。完了の条件の 1:
//   - 開いた直後は予定の画面だけで、今のタブ 5 つが隠れている
//   - 「ツール ↗」は target=_blank で ?tools=1 を指す
//   - (?tools=1 で今のタブが出る = test_web_ui.mjs が ?tools=1 で開いて確かめる)
//   - 偽のシートの decisions からボタンができ、押すと answers の行だけが書かれる
//   - カレンダーで押すと calendar の行だけが書かれる
// ほかに: PC の行(today など)へ書くリクエストが 0 件・別の端末が先に足した
// answers / calendar が消えない・lines の <b> などが文字として出る・401 を 1 回
// 受けても取り直して読める・PC がまだ書いていない時とログインしていない時の文。
//
// 【実物のシート・Google・Worker には触らない】fetch を偽物に差し替える。
//
//   cd tools && node test_coach_ui.mjs

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';

const HERE = dirname(fileURLToPath(import.meta.url));
const DOCS = join(dirname(HERE), 'docs');

let failures = 0;
let passes = 0;
const ok = (m) => { console.log(`  ✅ ${m}`); passes += 1; };
const fail = (m) => { console.error(`  ❌ ${m}`); failures += 1; };
const check = (cond, m, detail = '') => (cond ? ok(m) : fail(detail ? `${m}(${detail})` : m));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(cond, ms = 3000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (cond()) return true;
    await sleep(20);
  }
  return cond();
}

const WORKER = 'https://anki-tool-oauth.anki-tool-oauth-worker.workers.dev';
const SHEET_ID = 'sheet-coach-test';

// --- 日付(画面と同じく、朝 4 時より前は前の日) ---
function keyOf(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
const base = new Date(Date.now() - 4 * 3600 * 1000);
const dayPlus = (n) => keyOf(new Date(base.getFullYear(), base.getMonth(), base.getDate() + n));
const TODAY = dayPlus(0);
const D2 = dayPlus(2);
const D5 = dayPlus(5);
const md = (key) => { const [, m, d] = key.split('-').map(Number); return `${m}/${d}`; };

// ---------------------------------------------------------------------------
// 偽のスプレッドシート(_Coach と _AppSync)
// ---------------------------------------------------------------------------
let coachExists = false;
let coachRows = []; // [[キー, JSON の文字列], ...]
const writes = []; // {method, range, keys:[...]}(節ごとに空にする)
const allWrites = []; // 全体の記録(空にしない)
let addSheetTitles = [];
let failNextCoachRead401 = false;
let refreshCalls = 0;

function freshPcRows({ publishedAt = new Date().toISOString() } = {}) {
  return [
    ['today', JSON.stringify({
      board: '00 12/9水 昨日80分○ 今週1/1日',
      title: '12/9(水) ふつうの日',
      lines: ['朝 01 聞く 10分', '<b>太字ではない</b> & <img src=x onerror="window.__xss=1">'],
      foot: ['昨日 80 分 ○ 今週 1/1 日', '<i>foot</i>'],
      at: publishedAt,
    })],
    ['decisions', JSON.stringify([
      { id: 'd1', asked_at: publishedAt, question: '朝の 01 を 10 分にしますか', detail: '<b>理由</b>:聞く時間が足りない', choices: ['はい', 'いいえ'], allow_note: true },
      { id: 'd2', asked_at: publishedAt, question: '04 の上限を下げますか', detail: '', choices: ['下げる', 'そのまま'], allow_note: false },
    ])],
    ['roadmap', JSON.stringify([
      { when: '12/12(土)朝', what: '看板と予定カード', you: '看板を見る' },
      { when: '12/25(金)', what: '全体の完了の点検', you: 'なし' },
    ])],
    ['kinds', JSON.stringify([
      { name: '休み', minutes: 0, mark: '休' },
      { name: '短い日', minutes: 30, mark: '短' },
      { name: '前倒し', minutes: null, mark: '前' },
    ])],
    ['published_at', JSON.stringify(publishedAt)],
    // 別の端末が先に答えた分(d2)
    ['answers', JSON.stringify([{ id: 'd2', choice: '下げる', note: '', at: '2026-12-08T10:00:00.000Z' }])],
  ];
}

const PC_KEYS = ['today', 'decisions', 'roadmap', 'kinds', 'published_at'];

function coachRaw(key) {
  const row = coachRows.find((r) => r[0] === key);
  return row ? row[1] : undefined;
}

function handleSheets(url, init) {
  const decoded = decodeURIComponent(String(url));
  const method = init.method || 'GET';
  if (method === 'GET' && decoded.includes('?fields=sheets.properties.title')) {
    return { sheets: [{ properties: { title: '添削結果' } }, { properties: { title: '_AppSync' } },
      ...(coachExists ? [{ properties: { title: '_Coach' } }] : [])] };
  }
  if (method === 'POST' && /:batchUpdate$/.test(decoded) && !decoded.includes('values:batchUpdate')) {
    const body = JSON.parse(init.body);
    for (const r of body.requests) {
      const props = r.addSheet?.properties;
      addSheetTitles.push({ title: props?.title, hidden: props?.hidden });
      if (props?.title === '_Coach') coachExists = true;
    }
    writes.push({ method, range: 'addSheet', keys: [] });
    return {};
  }
  if (decoded.includes('_AppSync!')) {
    if (method === 'GET') return { values: [] };
    throw new Error(`この試験で _AppSync へ書くことは無いはず: ${method} ${decoded}`);
  }
  if (decoded.includes('/values/_Coach!')) {
    const range = decoded.slice(decoded.indexOf('/values/') + 8).split('?')[0];
    if (method === 'GET') {
      if (!coachExists) throw new Error('無いタブを読もうとした');
      return { values: coachRows.map((r) => [...r]) };
    }
    const body = JSON.parse(init.body);
    const keys = body.values.map((v) => v[0]);
    const record = { method, range, keys, pcRowHit: false };
    if (method === 'PUT') {
      const m = /^_Coach!A(\d+):B(\d+)$/.exec(range);
      if (!m || m[1] !== m[2]) throw new Error(`想定外の PUT の範囲: ${range}`);
      const row = Number(m[1]);
      // 書く先の行が、書く前の時点で PC の行だったか
      record.pcRowHit = PC_KEYS.includes(coachRows[row - 1]?.[0]);
      writes.push(record);
      allWrites.push(record);
      coachRows[row - 1] = body.values[0];
      return {};
    }
    if (method === 'POST' && range.endsWith(':append')) {
      writes.push(record);
      allWrites.push(record);
      coachRows.push(...body.values);
      return { updates: { updatedRows: body.values.length } };
    }
  }
  throw new Error(`想定外の Sheets 呼び出し: ${method} ${decoded}`);
}

// ---------------------------------------------------------------------------
// ページの用意
// ---------------------------------------------------------------------------
console.log('予定と判断の画面の試験(jsdom / シート・Worker は偽物)\n');

const html = readFileSync(join(DOCS, 'index.html'), 'utf8');
const dom = new JSDOM(html, { url: 'http://localhost:8000/', runScripts: 'outside-only', pretendToBeVisual: true });
const { window } = dom;
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;
globalThis.sessionStorage = window.sessionStorage;
globalThis.HTMLElement = window.HTMLElement;
globalThis.confirm = () => true;
globalThis.alert = () => {};
window.confirm = globalThis.confirm;
window.alert = globalThis.alert;
Object.defineProperty(window, 'crypto', { value: globalThis.crypto, configurable: true });
window.HTMLDialogElement = window.HTMLElement;
const dlg = window.document.getElementById('preview-dialog');
dlg.showModal = () => {};
dlg.close = () => {};

globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  if (u.startsWith('./') || u.startsWith('http://localhost')) {
    const rel = u.replace('http://localhost:8000/', '').replace(/^\.\//, '').split('?')[0];
    const body = readFileSync(join(DOCS, rel), 'utf8');
    return { ok: true, status: 200, text: async () => body };
  }
  if (u.startsWith(WORKER)) {
    let data;
    if (u.endsWith('/refresh')) {
      refreshCalls += 1;
      data = { access_token: `ya29.coach-${refreshCalls}`, expires_in: 3600 };
    } else if (u.endsWith('/appconfig')) {
      data = { spreadsheet_id: SHEET_ID, sheet_name: null, gemini_api_key: null, tts_api_key: null };
    } else {
      throw new Error(`想定外の Worker 呼び出し: ${u}`);
    }
    const text = JSON.stringify(data);
    return { ok: true, status: 200, text: async () => text, json: async () => data };
  }
  if (u.includes('sheets.googleapis.com')) {
    const decoded = decodeURIComponent(u);
    if (failNextCoachRead401 && (init.method || 'GET') === 'GET' && decoded.includes('/values/_Coach!')) {
      failNextCoachRead401 = false;
      const t = '{"error":{"code":401,"message":"Request had invalid authentication credentials.","status":"UNAUTHENTICATED"}}';
      return { ok: false, status: 401, text: async () => t };
    }
    try {
      const data = handleSheets(u, init);
      return { ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data) };
    } catch (e) {
      fail(e.message);
      const t = JSON.stringify({ error: { message: e.message } });
      return { ok: false, status: 400, text: async () => t };
    }
  }
  if (u.includes('generativelanguage.googleapis.com')) {
    return { ok: true, status: 200, json: async () => ({ models: [] }) };
  }
  throw new Error(`想定外の fetch: ${u}`);
};
window.fetch = globalThis.fetch;

localStorage.clear();
// 最後に開いたタブの記録が残っていても、予定の画面ではタブを出さない。
localStorage.setItem('anki_tool_last_tab', 'daily');

const $ = (id) => window.document.getElementById(id);
const isShown = (el) => {
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) if (n.hidden) return false;
  return true;
};

// ---------------------------------------------------------------------------
console.log('[1] 開いた直後(ログインしていない)');
await import(new URL('../docs/app.js', import.meta.url));
await sleep(300);

check(isShown($('coach-view')), '予定の画面が出ている');
check(!isShown($('tools-view')), 'ツールの部分(タブ 5 つの入れ物)が隠れている');
const panels = ['word', 'ai_ask', 'shuujuku', 'daily', 'bulk'].map((k) => $(`tab-${k}`));
check(panels.every((p) => p && !isShown(p)), '今のタブ 5 つ(単語・AIに質問・習熟用・DailyConversation・一括出力)がどれも見えない');
check([...window.document.querySelectorAll('.tab-btn')].every((b) => !isShown(b)), 'タブのボタンも見えない');
const openTools = $('header-open-tools');
check(openTools && isShown(openTools), 'ヘッダーに「ツール ↗」がある');
check(openTools?.getAttribute('target') === '_blank', '「ツール ↗」は target=_blank', openTools?.getAttribute('target'));
check(openTools?.getAttribute('href') === '?tools=1', '「ツール ↗」は ?tools=1 を指す', openTools?.getAttribute('href'));
check((openTools?.getAttribute('rel') || '').includes('noopener'), '「ツール ↗」は rel=noopener');
check(!isShown($('header-open-plan')), '予定の画面では「予定 ↗」は隠れている');
check(['header-signin', 'header-sync-now', 'settings-toggle'].every((id) => $(id) && isShown($(id))), 'ヘッダーのログイン・同期・設定はそのまま');
check(isShown($('coach-signin-card')) && $('coach-signin-card').textContent.includes('ログインすると予定と判断が出ます'),
  'ログインしていない時は「ログインすると予定と判断が出ます」');
check(Boolean($('coach-signin')) && isShown($('coach-signin')), 'ログインのボタンがある');
check(!isShown($('coach-body')), 'ログインしていない時は中身を出さない');
check(localStorage.getItem('anki_tool_last_tab') === 'daily', '予定の画面は最後に開いたタブの記録を変えない');

// ---------------------------------------------------------------------------
console.log('\n[2] ログイン済み・PC がまだ書いていない(_Coach が無い)');
localStorage.setItem('anki_tool_google_refresh_token', 'refresh-fake');
$('coach-reload').click();
await waitFor(() => isShown($('coach-empty')));
check(isShown($('coach-empty')) && $('coach-empty').textContent.includes('PC がまだ書いていません(毎朝 4:30 と 12:00)'),
  'PC がまだ書いていない時は「PC がまだ書いていません(毎朝 4:30 と 12:00)」');
check(!isShown($('coach-signin-card')), 'ログイン済みならログインの案内は消える');
check(!coachExists && writes.length === 0, '読むだけではタブを作らない・何も書かない', JSON.stringify(writes));
check(localStorage.getItem('anki_tool_sheets_spreadsheet_id') === SHEET_ID, 'スプレッドシートIDは Worker から受け取った');

// ---------------------------------------------------------------------------
console.log('\n[3] PC が書いた中身を出す(401 を 1 回受けても取り直して読む)');
coachExists = true;
coachRows = freshPcRows();
failNextCoachRead401 = true;
const refreshBefore = refreshCalls;
$('coach-reload').click();
await waitFor(() => isShown($('coach-body')));
check(isShown($('coach-body')) && !isShown($('coach-empty')), '中身が出る');
check(refreshCalls === refreshBefore + 1, '401 を受けたらトークンを 1 回取り直して読み直した', `${refreshCalls - refreshBefore} 回`);

const todayBox = $('coach-today');
check(todayBox.textContent.includes('00 12/9水 昨日80分○ 今週1/1日'), '① 今日:看板が出る');
check(todayBox.textContent.includes('12/9(水) ふつうの日'), '① 今日:題が出る');
const lis = [...todayBox.querySelectorAll('li')].map((li) => li.textContent);
check(lis.length === 2 && lis[1].includes('<b>太字ではない</b>'), '① 今日:lines の <b> は文字のまま出る', JSON.stringify(lis));
check(!todayBox.querySelector('b') && !todayBox.querySelector('img') && !todayBox.querySelector('i'),
  '① 今日:lines・foot の中のタグは HTML として差し込まれない');
check(todayBox.textContent.includes('<i>foot</i>'), '① 今日:foot も文字のまま出る');
check(window.__xss === undefined, '差し込まれた onerror は動いていない');

const decisionEls = [...window.document.querySelectorAll('.coach-decision')];
check(decisionEls.length === 2, '② 判断:2 件出る', String(decisionEls.length));
const d1 = decisionEls.find((e) => e.dataset.decisionId === 'd1');
const d2 = decisionEls.find((e) => e.dataset.decisionId === 'd2');
const d1Buttons = [...(d1?.querySelectorAll('button[data-coach-choice]') || [])].map((b) => b.textContent);
check(JSON.stringify(d1Buttons) === JSON.stringify(['はい', 'いいえ']), '② 判断:choices からボタンができる', JSON.stringify(d1Buttons));
check(Boolean(d1?.querySelector('input[data-coach-note]')), '② 判断:allow_note なら一言の欄がある');
check(!d2?.querySelector('input[data-coach-note]'), '② 判断:allow_note でなければ一言の欄は無い');
check(!d1?.querySelector('b') && d1?.textContent.includes('<b>理由</b>'), '② 判断:detail も文字のまま出る');
check(d2?.textContent.includes('答え済み:下げる') && Boolean(d2?.querySelector('button[data-coach-change]')),
  '② 判断:answers に同じ id があれば「答え済み:○○(時刻)・変える」');

const roadmapRows = [...$('coach-roadmap').querySelectorAll('tbody tr')].map((tr) => [...tr.children].map((td) => td.textContent));
check(roadmapRows.length === 2 && roadmapRows[0].join('|') === '12/12(土)朝|看板と予定カード|看板を見る', '④ 完了までの予定:表が出る', JSON.stringify(roadmapRows));
check($('coach-published').textContent.includes('PC が最後に書いた時刻') && !$('coach-published').textContent.includes('止まっている'),
  '⑤ 新しい published_at なら「止まっている」は出ない');

// ---------------------------------------------------------------------------
console.log('\n[4] 判断に答える(answers の行だけを書く・別の端末の答えを消さない)');
// 画面を読んだ後に、別の端末が d9 の答えを足した(画面の手元の中身には無い)。
const others = JSON.parse(coachRaw('answers'));
others.push({ id: 'd9', choice: '別端末', note: '', at: '2026-12-08T11:00:00.000Z' });
coachRows[coachRows.findIndex((r) => r[0] === 'answers')] = ['answers', JSON.stringify(others)];
const pcBefore = JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0])));
writes.length = 0;
d1.querySelector('input[data-coach-note]').value = '朝は眠い';
[...d1.querySelectorAll('button[data-coach-choice]')].find((b) => b.textContent === 'はい').click();
await waitFor(() => window.document.querySelector('.coach-decision[data-decision-id="d1"]')?.textContent.includes('答え済み'));
const answers = JSON.parse(coachRaw('answers'));
const a1 = answers.find((a) => a.id === 'd1');
check(a1 && a1.choice === 'はい' && a1.note === '朝は眠い' && !Number.isNaN(Date.parse(a1.at)),
  '押すと answers に {id, choice, note, at} が書かれる', JSON.stringify(a1));
check(answers.some((a) => a.id === 'd2' && a.choice === '下げる') && answers.some((a) => a.id === 'd9'),
  '別の端末が先に足した答え(d2・d9)は消えない', JSON.stringify(answers.map((a) => a.id)));
check(writes.length === 1 && writes[0].method === 'PUT' && writes[0].keys.join() === 'answers',
  '書いたのは answers の行の 1 回だけ', JSON.stringify(writes));
const answersRow = coachRows.findIndex((r) => r[0] === 'answers') + 1;
check(writes[0]?.range === `_Coach!A${answersRow}:B${answersRow}`, 'その行だけを update した(範囲は 1 行)', writes[0]?.range);
check(JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0]))) === pcBefore, 'PC の行(today など)の中身は変わっていない');
const d1After = window.document.querySelector('.coach-decision[data-decision-id="d1"]');
check(d1After.textContent.includes('答え済み:はい'), '答えた後は「答え済み:はい」が出る');

// 変える → 選び直す
writes.length = 0;
d1After.querySelector('button[data-coach-change]').click();
await sleep(20);
const d1Edit = window.document.querySelector('.coach-decision[data-decision-id="d1"]');
check(Boolean(d1Edit.querySelector('button[data-coach-choice]')), '「変える」を押すと選択肢のボタンが戻る');
await sleep(5); // 時刻を進める(後から押した方が残ることを確かめるため)
[...d1Edit.querySelectorAll('button[data-coach-choice]')].find((b) => b.textContent === 'いいえ').click();
await waitFor(() => window.document.querySelector('.coach-decision[data-decision-id="d1"]')?.textContent.includes('答え済み:いいえ'));
const answers2 = JSON.parse(coachRaw('answers'));
check(answers2.filter((a) => a.id === 'd1').length === 1 && answers2.find((a) => a.id === 'd1').choice === 'いいえ',
  '選び直すと同じ id は 1 つのまま、後から押した方が残る', JSON.stringify(answers2));
check(writes.every((w) => w.keys.join() === 'answers'), '選び直しも answers の行だけ', JSON.stringify(writes));

// ---------------------------------------------------------------------------
console.log('\n[5] カレンダー(calendar の行だけを書く)');
const kindButtons = [...$('coach-kinds').querySelectorAll('button[data-coach-kind]')].map((b) => b.textContent);
check(kindButtons.length === 4 && kindButtons[0].includes('休み') && kindButtons[2].includes('目安のまま') && kindButtons[3] === '元に戻す',
  'kinds から種類のボタンができる(+「元に戻す」)', JSON.stringify(kindButtons));
const dayButtons = [...$('coach-calendar').querySelectorAll('button[data-coach-date]')];
check(dayButtons.some((b) => b.dataset.coachDate === dayPlus(20) && !b.disabled), '今日から 3 週(21 日目)まで押せる');
check(dayButtons.find((b) => b.dataset.coachDate === dayPlus(21))?.disabled !== false, '22 日目からは押せない');

// 種類を選ばずに日を押す → 何も書かない
writes.length = 0;
$('coach-calendar').querySelector(`button[data-coach-date="${D2}"]`).click();
await sleep(50);
check(writes.length === 0 && $('coach-calendar-status').textContent.includes('種類'), '種類を選ばずに日を押しても書かない');

// 今日を押す → 書かない
$('coach-kinds').querySelector('button[data-coach-kind="休み"]').click();
$('coach-calendar').querySelector(`button[data-coach-date="${TODAY}"]`).click();
await sleep(50);
check(writes.length === 0 && $('coach-calendar-status').textContent.includes('今日は変えられません'), '今日は変えられない(書かない)');

// 休みを押す(calendar の行がまだ無い → 末尾に足す)
const pcBefore2 = JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0])));
$('coach-calendar').querySelector(`button[data-coach-date="${D2}"]`).click();
await waitFor(() => $('coach-calendar-status').textContent.includes('にしました'));
check($('coach-calendar-status').textContent.includes(`${md(D2)} を休みにしました。予定カードに効くのは次の朝から`),
  '押した直後に「○/○ を休みにしました。予定カードに効くのは次の朝から」', $('coach-calendar-status').textContent);
check(JSON.parse(coachRaw('calendar') || '{}')[D2] === '休み', 'calendar に {日付: 休み} が書かれる', coachRaw('calendar'));
check(writes.length === 1 && writes[0].method === 'POST' && writes[0].range.endsWith(':append') && writes[0].keys.join() === 'calendar',
  'calendar の行が無ければ末尾に足す(書いたのはその 1 行だけ)', JSON.stringify(writes));
const markedBtn = $('coach-calendar').querySelector(`button[data-coach-date="${D2}"]`);
check(markedBtn.classList.contains('marked') && markedBtn.textContent.includes('休'), '押した日に印が付く');

// 別の端末が D5 を短い日にした後で、こちらが D2 を元に戻す → D5 は残る
const cal = JSON.parse(coachRaw('calendar'));
cal[D5] = '短い日';
coachRows[coachRows.findIndex((r) => r[0] === 'calendar')] = ['calendar', JSON.stringify(cal)];
writes.length = 0;
$('coach-kinds').querySelector('button[data-coach-kind="__undo__"]').click();
$('coach-calendar').querySelector(`button[data-coach-date="${D2}"]`).click();
await waitFor(() => $('coach-calendar-status').textContent.includes('元に戻しました'));
const cal2 = JSON.parse(coachRaw('calendar'));
check(!(D2 in cal2), '「元に戻す」でその日のキーが消える', JSON.stringify(cal2));
check(cal2[D5] === '短い日', '別の端末が先に押した日は消えない', JSON.stringify(cal2));
const calRow = coachRows.findIndex((r) => r[0] === 'calendar') + 1;
check(writes.length === 1 && writes[0].method === 'PUT' && writes[0].range === `_Coach!A${calRow}:B${calRow}` && writes[0].keys.join() === 'calendar',
  '2 回目からは calendar の行だけを update', JSON.stringify(writes));
check(JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0]))) === pcBefore2, 'PC の行の中身は変わっていない');

// ---------------------------------------------------------------------------
console.log('\n[6] PC の行へ書くリクエストが 0 件');
// [4][5] で書いた分は writes を途中で空にしているので、全体はここで数え直す。
const allKeys = coachRows.map((r) => r[0]);
check(PC_KEYS.every((k) => allKeys.filter((x) => x === k).length === 1), 'PC の行は 1 つずつのまま(増えていない)', JSON.stringify(allKeys));
// 書いた範囲の行の番号が PC の行に当たっていないか(全体の記録を別に取っている)
check(allWrites.length >= 4, '書き込みは記録できている', String(allWrites.length));
check(pcWriteCount() === 0, 'PC の行(today・decisions・roadmap・kinds・published_at)へ書いたリクエスト 0 件', String(pcWriteCount()));

// ---------------------------------------------------------------------------
console.log('\n[7] PC が止まっているかもしれない(published_at が 36 時間より前)');
coachRows = freshPcRows({ publishedAt: new Date(Date.now() - 40 * 3600 * 1000).toISOString() });
$('coach-reload').click();
await waitFor(() => $('coach-published').textContent.includes('止まっている'));
check($('coach-published').textContent.includes('PC が止まっているかもしれません'), '古い published_at なら「PC が止まっているかもしれません」');

// ---------------------------------------------------------------------------
console.log('\n[8] ログアウトすると案内に戻る');
$('header-signout').click();
await sleep(30);
check(isShown($('coach-signin-card')) && !isShown($('coach-body')), 'ログアウトで「ログインすると予定と判断が出ます」に戻る');

// 全体の書き込みの記録(writes は途中で空にするので、別に貯めた allWrites で数える)
function pcWriteCount() {
  return allWrites.filter((w) => w.keys.some((k) => PC_KEYS.includes(k)) || w.pcRowHit).length;
}

console.log(`\n${failures === 0 ? '✅ すべて通過' : `❌ ${failures} 件失敗`}(${passes} 件 OK)`);
process.exit(failures === 0 ? 0 : 1);
