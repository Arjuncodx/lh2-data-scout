/**
 * The only door between our app and the Google Sheet.
 *
 * Every request must be signed with SHEET_SCRIPT_SECRET. This is a standalone project,
 * so people who can edit the Sheet cannot open this code or its settings.
 *
 * Script properties: SPREADSHEET_ID, SHEET_SCRIPT_SECRET
 */
const SHEET_NAME = 'Companies';
const HEADERS = [
  'Company', 'Website', 'Status', 'Verdict', 'Confidence', 'Why', 'Evidence',
  'Follow-up question', 'Environment fit', 'Last checked', 'Dossier link', 'Row ID',
];
const AGENT_COLUMNS = HEADERS.slice(2, -1);
const MAX_AGE_SECONDS = 300;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function doPost(event) {
  let request;
  try {
    request = verify_(event.postData.contents);
  } catch (error) {
    return reply_({ ok: false, error: 'unauthorized' });
  }
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(30000);
    const table = openTable_();
    if (request.action === 'read') return reply_({ ok: true, rows: readRows_(table) });
    if (request.action === 'write') return reply_({ ok: true, ...writeRows_(table, request.updates) });
    return reply_({ ok: false, error: 'unknown action' });
  } catch (error) {
    return reply_({ ok: false, error: String(error.message) });
  } finally {
    lock.releaseLock();
  }
}

/** Run this once by hand: Google asks for permission, and the header row appears. */
function setup() {
  const { sheet } = openTable_();
  console.log('Ready: ' + sheet.getName());
}

function verify_(body) {
  const { timestamp, payload, signature } = JSON.parse(body);
  const age = Math.abs(Date.now() / 1000 - Number(timestamp));
  if (!(age <= MAX_AGE_SECONDS)) throw new Error(); // Also refuses a missing timestamp.
  const secret = PropertiesService.getScriptProperties().getProperty('SHEET_SCRIPT_SECRET');
  if (!secret) throw new Error();
  const expected = Utilities.computeHmacSha256Signature(
    timestamp + '.' + payload, secret, Utilities.Charset.UTF_8,
  ).map((byte) => ((byte + 256) % 256).toString(16).padStart(2, '0')).join('');
  if (typeof signature !== 'string' || signature.length !== expected.length) throw new Error();
  let difference = 0;
  for (let i = 0; i < expected.length; i++) {
    difference |= expected.charCodeAt(i) ^ signature.charCodeAt(i);
  }
  if (difference !== 0) throw new Error();
  return JSON.parse(payload);
}

function openTable_() {
  const id = PropertiesService.getScriptProperties().getProperty('SPREADSHEET_ID');
  const book = SpreadsheetApp.openById(id);
  let sheet = book.getSheetByName(SHEET_NAME);
  if (!sheet) {
    const first = book.getSheets()[0];
    sheet = first.getLastRow() === 0 ? first.setName(SHEET_NAME) : book.insertSheet(SHEET_NAME, 0);
  }
  if (sheet.getLastRow() === 0) {
    // Plain text stops Sheets from turning our text into dates, numbers or formulas.
    sheet.getRange(1, 1, sheet.getMaxRows(), HEADERS.length).setNumberFormat('@');
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  // Columns are found by name, so moving one does not break anything.
  const names = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getDisplayValues()[0];
  const column = {};
  HEADERS.forEach((header) => {
    column[header] = names.indexOf(header);
    if (column[header] < 0) throw new Error('missing column: ' + header);
  });
  return { sheet, column };
}

function values_({ sheet }) {
  const last = sheet.getLastRow();
  return last < 2 ? [] : sheet.getRange(2, 1, last - 1, sheet.getLastColumn()).getDisplayValues();
}

/** Gives new and copied rows their own ID, then returns every row that has a company. */
function readRows_(table) {
  const { sheet, column } = table;
  const seen = new Set();
  let changed = false;
  values_(table).forEach((row, index) => {
    if (!row[column['Company']].trim()) return;
    const id = row[column['Row ID']];
    if (UUID.test(id) && !seen.has(id)) {
      seen.add(id);
      return;
    }
    sheet.getRange(index + 2, column['Row ID'] + 1).setValue(Utilities.getUuid());
    changed = true;
  });
  if (changed) SpreadsheetApp.flush();
  // Read again, so the answer is right even if someone sorted the Sheet in between.
  const returned = new Set();
  return values_(table)
    .map((row) => Object.fromEntries(HEADERS.map((header) => [header, row[column[header]]])))
    .filter((row) => {
      const usable = row['Company'].trim() && UUID.test(row['Row ID']) && !returned.has(row['Row ID']);
      returned.add(row['Row ID']);
      return usable;
    });
}

/** Finds each row by its ID, never by its position, and confirms it did not move. */
function writeRows_(table, updates) {
  const { sheet, column } = table;
  const ids = () => values_(table).map((row) => row[column['Row ID']]);
  const before = ids();
  const placed = [];
  const missing = [];
  updates.forEach(({ id, values }) => {
    const index = before.indexOf(id);
    if (index < 0) {
      missing.push(id);
      return;
    }
    AGENT_COLUMNS.filter((header) => header in values).forEach((header) => {
      sheet.getRange(index + 2, column[header] + 1).setValue(asText_(values[header]));
    });
    placed.push({ id, index });
  });
  SpreadsheetApp.flush();
  const after = ids();
  return {
    written: placed.filter(({ id, index }) => after[index] === id).map(({ id }) => id),
    moved: placed.filter(({ id, index }) => after[index] !== id).map(({ id }) => id),
    missing,
  };
}

/** Text from a website must never run as a formula in the Sheet. */
function asText_(value) {
  const text = String(value);
  return /^[=+\-@']/.test(text) ? "'" + text : text;
}

function reply_(body) {
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(
    ContentService.MimeType.JSON,
  );
}
