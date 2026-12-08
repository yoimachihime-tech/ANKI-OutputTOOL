// lib/coach.js
// ---------------------------------------------------------------------------
// 「予定と判断」の画面(2026-12-08追加)の、通信も DOM も持たない部品。
//
// 受け渡しの場所はスプレッドシートの隠しタブ `_Coach`(A 列 = キー、B 列 = JSON)。
// 読み書きは lib/sheets.js の readCoachState / updateCoachRow が行う。
// 欄の持ち主は 1 つ(coach/DESIGN.md の「Web ツールを「予定と判断」の画面に」):
//   PC が書く  : today / decisions / roadmap / kinds / published_at
//   Web が書く : answers / calendar
// Web は自分の 2 つの行だけを、書く直前に読み直して合わせてから書く
// (別の端末が先に書いた答え・日付を消さないため)。合わせ方がここにある。
// ---------------------------------------------------------------------------

/** PC が書く行のキー。Web からは決して書かない。 */
export const COACH_PC_KEYS = ['today', 'decisions', 'roadmap', 'kinds', 'published_at'];
/** Web が書く行のキー。 */
export const COACH_WEB_KEYS = ['answers', 'calendar'];

/** published_at がこれより古いと「PC が止まっているかもしれません」を出す。 */
export const STALE_HOURS = 36;

/** Anki の 1 日の切れ目(朝 4 時)。PC の朝の回(4:30)もこれに合わせている。 */
const DAY_START_HOUR = 4;

/** B 列の中身(JSON の文字列)を読む。読めなければ null。 */
export function parseCoachValue(raw) {
  if (raw === undefined || raw === null || raw === '') return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/** answers の行の中身を、必ず配列にして返す。 */
export function parseAnswers(raw) {
  const v = parseCoachValue(raw);
  return Array.isArray(v) ? v.filter((a) => a && typeof a === 'object' && a.id) : [];
}

/** calendar の行の中身を、必ず {日付: 種類} にして返す。 */
export function parseCalendar(raw) {
  const v = parseCoachValue(raw);
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {};
  const out = {};
  for (const [k, kind] of Object.entries(v)) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(k) && typeof kind === 'string') out[k] = kind;
  }
  return out;
}

/**
 * readCoachState が返したキー → 文字列を、画面で使う形にする。
 * 形が崩れている所は空として扱う(画面を止めない)。
 */
export function parseCoachState(values) {
  const get = (k) => parseCoachValue(values?.[k]);
  const today = get('today');
  const arr = (v) => (Array.isArray(v) ? v : []);
  const published = get('published_at');
  return {
    today: today && typeof today === 'object' && !Array.isArray(today) ? today : null,
    decisions: arr(get('decisions')).filter((d) => d && typeof d === 'object' && d.id),
    roadmap: arr(get('roadmap')).filter((r) => r && typeof r === 'object'),
    kinds: arr(get('kinds')).filter((k) => k && typeof k === 'object' && k.name),
    publishedAt: typeof published === 'string' ? published : null,
    answers: parseAnswers(values?.answers),
    calendar: parseCalendar(values?.calendar),
  };
}

/** PC がまだ一度も書いていないか(today も published_at も無い)。 */
export function hasPcData(state) {
  return Boolean(state && (state.publishedAt || state.today));
}

function timeOf(s) {
  const t = Date.parse(s || '');
  return Number.isNaN(t) ? 0 : t;
}

/**
 * 答えを 1 つ足す(同じ id があれば、時刻の新しい方を残す)。
 * ほかの id の答えには触らない(別の端末が先に書いた答えを消さないため)。
 */
export function applyAnswer(answers, answer) {
  const out = [];
  let placed = false;
  for (const a of answers || []) {
    if (a && a.id === answer.id) {
      if (!placed) out.push(timeOf(answer.at) >= timeOf(a.at) ? answer : a);
      placed = true;
    } else {
      out.push(a);
    }
  }
  if (!placed) out.push(answer);
  return out;
}

/** その日の種類を変える。kindName が null なら、その日のキーを消す(元に戻す)。 */
export function applyCalendarChange(calendar, date, kindName) {
  const out = { ...(calendar || {}) };
  if (kindName) out[date] = kindName;
  else delete out[date];
  return out;
}

function pad(n) {
  return String(n).padStart(2, '0');
}

/** Date(端末の時刻)→ 'YYYY-MM-DD'。 */
export function dateKey(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * 「今日」の日付。Anki の 1 日は朝 4 時に切り替わるので、4 時より前はまだ前の日
 * (夜中の 2 時に開いても、次の朝の回で作られる日を変えられるようにするため)。
 */
export function coachToday(now = new Date()) {
  return dateKey(new Date(now.getTime() - DAY_START_HOUR * 3600 * 1000));
}

function parseKey(key) {
  const [y, m, d] = key.split('-').map(Number);
  return new Date(y, m - 1, d);
}

/** 'YYYY-MM-DD' → 'M/D'。 */
export function shortDate(key) {
  const [, m, d] = key.split('-').map(Number);
  return `${m}/${d}`;
}

/**
 * カレンダーに並べる日(今週の月曜から、今日から 3 週 = 21 日目を含む週の日曜まで)。
 * @returns {{date: string, inRange: boolean, isToday: boolean, past: boolean}[]}
 */
export function calendarDays(todayKey, weeks = 3) {
  const today = parseKey(todayKey);
  const mondayOffset = (today.getDay() + 6) % 7; // 月 = 0
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate() - mondayOffset);
  const last = new Date(today.getFullYear(), today.getMonth(), today.getDate() + weeks * 7 - 1);
  const lastOffset = (7 - ((last.getDay() + 6) % 7) - 1);
  const end = new Date(last.getFullYear(), last.getMonth(), last.getDate() + lastOffset);
  const out = [];
  for (let d = new Date(start); d <= end; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) {
    const key = dateKey(d);
    out.push({
      date: key,
      isToday: key === todayKey,
      past: d < today,
      inRange: d >= today && d <= last,
    });
  }
  return out;
}

/** 時刻の文字列 → 'M/D HH:MM'(読めなければそのまま)。 */
export function formatAt(iso) {
  const t = Date.parse(iso || '');
  if (Number.isNaN(t)) return String(iso || '');
  const d = new Date(t);
  return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** published_at が古いか(36 時間を超えた)。読めない時刻も古い扱い。 */
export function isStale(publishedAt, now = new Date(), hours = STALE_HOURS) {
  const t = Date.parse(publishedAt || '');
  if (Number.isNaN(t)) return true;
  return now.getTime() - t > hours * 3600 * 1000;
}

/** 種類のボタンの文字(例:「休 休み(0分)」「前 前倒し(目安のまま)」)。 */
export function kindLabel(kind) {
  const minutes = kind.minutes === null || kind.minutes === undefined
    ? '目安のまま' : `${kind.minutes}分`;
  return `${kind.mark ? `${kind.mark} ` : ''}${kind.name}(${minutes})`;
}
