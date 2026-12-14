/**
 * Real trigger: Google Form submission → signed webhook → PDF brief in Google Drive.
 *
 * Setup (in the Google Form): Extensions → Apps Script → paste this file → set the two constants →
 * Save → run `installTrigger` once (authorize when asked). Every new submission then fires the webhook.
 *
 * How answers are mapped into the `form_submission` payload:
 *   - Questions titled Name / Email / Company / Role (case-insensitive) → respondent
 *   - Linear-scale questions with a 1-5 answer → ratings (charted in the report)
 *   - Everything else → answers (question + answer)
 */
const REPORTER_URL = 'https://YOUR-APP.onrender.com';   // no trailing slash
const WEBHOOK_SECRET = 'PASTE_WEBHOOK_SECRET_HERE';     // same value as the server's WEBHOOK_SECRET

const RESPONDENT_FIELDS = { name: 'name', 'full name': 'name', 'your name': 'name', email: 'email',
  'email address': 'email', company: 'company', organization: 'company', role: 'role', 'job title': 'role' };

/** Run once by hand: makes onFormSubmit fire on every new response. */
function installTrigger() {
  const form = FormApp.getActiveForm();
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'onFormSubmit')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('onFormSubmit').forForm(form).onFormSubmit().create();
  Logger.log('Trigger installed for form: ' + form.getTitle());
}

/** Run by hand to re-send the most recent response (handy for testing). */
function resendLatest() {
  const responses = FormApp.getActiveForm().getResponses();
  if (!responses.length) throw new Error('The form has no responses yet.');
  send_(FormApp.getActiveForm(), responses[responses.length - 1]);
}

/** Installed trigger handler. */
function onFormSubmit(e) {
  send_(e.source, e.response);
}

function send_(form, response) {
  const payload = buildPayload_(form, response);
  const body = JSON.stringify(payload);
  const ts = String(Math.floor(Date.now() / 1000));
  const signature = 'sha256=' + hex_(Utilities.computeHmacSha256Signature(
    Utilities.newBlob(ts + '.' + body).getBytes(), Utilities.newBlob(WEBHOOK_SECRET).getBytes()));

  const options = {
    method: 'post',
    contentType: 'application/json',
    payload: Utilities.newBlob(body).getBytes(),   // exactly the bytes that were signed
    headers: { 'X-Timestamp': ts, 'X-Signature': signature },
    muteHttpExceptions: true,
  };
  // A sleeping free-tier server can take ~30-60s to wake: one retry covers it.
  for (let attempt = 1; attempt <= 2; attempt++) {
    try {
      const res = UrlFetchApp.fetch(REPORTER_URL + '/webhook', options);
      Logger.log('Attempt ' + attempt + ': HTTP ' + res.getResponseCode() + ' ' + res.getContentText());
      if (res.getResponseCode() < 500) return;
    } catch (err) {
      Logger.log('Attempt ' + attempt + ' failed: ' + err);
    }
  }
  throw new Error('Webhook delivery failed; see the execution log.');
}

function buildPayload_(form, response) {
  const respondent = { name: '' };
  const answers = [];
  const ratings = [];

  response.getItemResponses().forEach(ir => {
    const item = ir.getItem();
    const title = clip_(item.getTitle() || 'Untitled question', 300);
    const raw = ir.getResponse();
    const value = Array.isArray(raw) ? raw.map(v => Array.isArray(v) ? v.join(', ') : v).join('; ') : String(raw);

    const field = RESPONDENT_FIELDS[title.trim().toLowerCase()];
    if (field && value.trim()) {
      respondent[field] = clip_(value.trim(), field === 'email' ? 200 : 120);
      return;
    }
    const score = Number(value);
    if (item.getType() === FormApp.ItemType.SCALE && Number.isInteger(score) && score >= 1 && score <= 5) {
      ratings.push({ label: clip_(title, 120), score: score });
      return;
    }
    answers.push({ question: title, answer: clip_(value, 5000) });
  });

  if (!respondent.email && response.getRespondentEmail()) respondent.email = response.getRespondentEmail();
  if (!respondent.name) respondent.name = respondent.email || 'Anonymous';

  const who = respondent.name + (respondent.company ? ' (' + respondent.company + ')' : '');
  return {
    event_id: ('form-' + response.getId()).replace(/[^A-Za-z0-9._-]/g, '-').slice(0, 128),
    report_type: 'form_submission',
    title: clip_('New submission - ' + who, 200),
    prepared_for: 'Sales team',
    data: {
      form_name: clip_(form.getTitle() || 'Untitled form', 200),
      submitted_at: response.getTimestamp().toISOString(),
      respondent: respondent,
      answers: answers.slice(0, 200),
      ratings: ratings.slice(0, 50),
    },
  };
}

function hex_(bytes) {
  return bytes.map(b => ('0' + (b & 0xff).toString(16)).slice(-2)).join('');
}

function clip_(s, n) {
  s = String(s);
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}
