/**
 * Google Apps Script "Drive inbox" for the webhook report generator.
 * Create at https://script.new, paste this in, set TOKEN and ROOT_FOLDER_ID, then deploy as a
 * Web app (Execute as: Me, Who has access: Anyone). Requests must carry TOKEN.
 *
 *   POST { token, folder: ["sales_summary", "2026-12"], filename, mime_type, data_b64 }
 *     -> { ok, fileId, url, existed }
 *
 * A file that already exists with the same name in the target folder is returned instead of
 * duplicated, so a redelivered webhook never creates a second copy.
 */
const TOKEN = 'PASTE_TOKEN_HERE';
const ROOT_FOLDER_ID = 'PASTE_FOLDER_ID_HERE'; // the part after /folders/ in the Drive folder URL
const ALLOWED_MIME = ['application/pdf'];

function doGet(e) {
  if (!e || !e.parameter || e.parameter.token !== TOKEN) return json_({ ok: false, error: 'unauthorized' });
  return json_({ ok: true, root: DriveApp.getFolderById(ROOT_FOLDER_ID).getName() });
}

function doPost(e) {
  let body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return json_({ ok: false, error: 'bad json' });
  }
  if (body.token !== TOKEN) return json_({ ok: false, error: 'unauthorized' });

  const filename = String(body.filename || '');
  const mime = String(body.mime_type || '');
  const folders = Array.isArray(body.folder) ? body.folder.map(String) : [];
  if (!/^[A-Za-z0-9._-]{1,200}$/.test(filename)) return json_({ ok: false, error: 'bad filename' });
  if (ALLOWED_MIME.indexOf(mime) < 0) return json_({ ok: false, error: 'mime type not allowed' });
  if (!folders.every(f => /^[A-Za-z0-9._-]{1,64}$/.test(f))) return json_({ ok: false, error: 'bad folder' });

  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    let folder = DriveApp.getFolderById(ROOT_FOLDER_ID);
    folders.forEach(name => { folder = child_(folder, name); });

    const existing = folder.getFilesByName(filename);
    if (existing.hasNext()) {
      const f = existing.next();
      return json_({ ok: true, fileId: f.getId(), url: f.getUrl(), existed: true });
    }
    const blob = Utilities.newBlob(Utilities.base64Decode(body.data_b64), mime, filename);
    const file = folder.createFile(blob);
    return json_({ ok: true, fileId: file.getId(), url: file.getUrl(), existed: false });
  } finally {
    lock.releaseLock();
  }
}

function child_(parent, name) {
  const it = parent.getFoldersByName(name);
  return it.hasNext() ? it.next() : parent.createFolder(name);
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
