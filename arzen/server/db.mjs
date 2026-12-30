import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ARZEN_ROOT = path.resolve(__dirname, '..');
const DATA_DIR = path.join(ARZEN_ROOT, 'data');
fs.mkdirSync(DATA_DIR, { recursive: true });

const DB_PATH = process.env.ARZEN_DB_PATH
  ? path.resolve(process.env.ARZEN_DB_PATH)
  : path.join(DATA_DIR, 'arzen.db');
fs.mkdirSync(path.dirname(DB_PATH), { recursive: true });
const db = new DatabaseSync(DB_PATH);

db.exec(`
  PRAGMA journal_mode = WAL;
  PRAGMA synchronous = NORMAL;
  PRAGMA foreign_keys = ON;

  CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT 'qwen3.5:4b',
    agent_id TEXT NOT NULL DEFAULT 'ecc-auto',
    workspace_path TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
  );

  CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    thinking TEXT,
    tool_calls_json TEXT,
    metrics_json TEXT,
    created_at INTEGER NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
  );

  CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);

  CREATE TABLE IF NOT EXISTS seo_audits (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    score INTEGER NOT NULL,
    pages_count INTEGER NOT NULL DEFAULT 1,
    summary_json TEXT NOT NULL,
    created_at INTEGER NOT NULL
  );

  CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
  );
`);

try { db.exec('ALTER TABLE messages ADD COLUMN images_json TEXT'); } catch {}

const DEFAULT_WORKSPACE = path.resolve(ARZEN_ROOT, '..');

const DEFAULT_SETTINGS = Object.freeze({
  defaultModel: 'qwen3.5:4b',
  workspaceRoot: DEFAULT_WORKSPACE,
  thinkMode: 'false',
  toolsEnabled: 'true',
  numCtx: '8192',
  keepAlive: '30m',
});

for (const [k, v] of Object.entries(DEFAULT_SETTINGS)) {
  db.prepare('INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)').run(k, v);
}

export function getSettings() {
  const rows = db.prepare('SELECT key, value FROM settings').all();
  const out = { ...DEFAULT_SETTINGS };
  for (const r of rows) {
    if (Object.hasOwn(DEFAULT_SETTINGS, r.key)) {
      out[r.key] = r.value;
    }
  }
  return out;
}

export function updateSettings(patch) {
  if (!patch || typeof patch !== 'object') return getSettings();
  const stmt = db.prepare('INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value');
  for (const [k, v] of Object.entries(patch)) {
    if (Object.hasOwn(DEFAULT_SETTINGS, k) && v !== undefined && v !== null) {
      stmt.run(k, String(v));
    }
  }
  return getSettings();
}

export function listConversations(limit = 40) {
  const safeLimit = Math.min(Math.max(Number(limit) || 40, 1), 200);
  return db.prepare(`
    SELECT id, title, model, agent_id, workspace_path, created_at, updated_at
    FROM conversations
    ORDER BY updated_at DESC
    LIMIT ?
  `).all(safeLimit);
}

export function createConversation({ title = 'New Chat', model, agentId = 'ecc-auto', workspacePath } = {}) {
  const settings = getSettings();
  const id = crypto.randomUUID();
  const now = Date.now();
  db.prepare(`
    INSERT INTO conversations (id, title, model, agent_id, workspace_path, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?)
  `).run(
    id,
    String(title || 'New Chat').slice(0, 120),
    model || settings.defaultModel,
    agentId,
    workspacePath || settings.workspaceRoot,
    now,
    now,
  );
  return getConversation(id);
}

export function getConversation(id) {
  return db.prepare('SELECT * FROM conversations WHERE id = ?').get(id) || null;
}

export function updateConversation(id, patch) {
  const cur = getConversation(id);
  if (!cur) return null;
  const now = Date.now();
  db.prepare(`
    UPDATE conversations
    SET title = ?, model = ?, agent_id = ?, workspace_path = ?, updated_at = ?
    WHERE id = ?
  `).run(
    patch.title ?? cur.title,
    patch.model ?? cur.model,
    patch.agent_id ?? cur.agent_id,
    patch.workspace_path ?? cur.workspace_path,
    now,
    id,
  );
  return getConversation(id);
}

export function deleteConversation(id) {
  db.exec('BEGIN');
  try {
    db.prepare('DELETE FROM messages WHERE conversation_id = ?').run(id);
    const res = db.prepare('DELETE FROM conversations WHERE id = ?').run(id);
    db.exec('COMMIT');
    return res.changes > 0;
  } catch (err) {
    db.exec('ROLLBACK');
    throw err;
  }
}

export function getMessages(conversationId, limit = 100) {
  const safeLimit = Math.min(Math.max(Number(limit) || 100, 1), 500);
  return db.prepare(`
    SELECT id, conversation_id, role, content, thinking, tool_calls_json, metrics_json, images_json, created_at FROM (
      SELECT id, conversation_id, role, content, thinking, tool_calls_json, metrics_json, images_json, created_at, rowid
      FROM messages
      WHERE conversation_id = ?
      ORDER BY created_at DESC, rowid DESC
      LIMIT ?
    )
    ORDER BY created_at ASC, rowid ASC
  `).all(conversationId, safeLimit);
}

export function addMessage({ conversationId, role, content, thinking = null, toolCalls = null, metrics = null, images = null }) {
  if (!getConversation(conversationId)) return null;
  const id = crypto.randomUUID();
  const now = Date.now();
  db.prepare(`
    INSERT INTO messages (id, conversation_id, role, content, thinking, tool_calls_json, metrics_json, images_json, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).run(
    id,
    conversationId,
    role,
    content,
    thinking,
    toolCalls ? JSON.stringify(toolCalls) : null,
    metrics ? JSON.stringify(metrics) : null,
    images && images.length ? JSON.stringify(images) : null,
    now,
  );
  db.prepare('UPDATE conversations SET updated_at = ? WHERE id = ?').run(now, conversationId);
  return { id, conversationId, role, content, thinking, toolCalls, metrics, images, createdAt: now };
}

export function saveSeoAudit({ url, score, pagesCount, summary }) {
  const id = crypto.randomUUID();
  const now = Date.now();
  db.prepare(`
    INSERT INTO seo_audits (id, url, score, pages_count, summary_json, created_at)
    VALUES (?, ?, ?, ?, ?, ?)
  `).run(id, url, score, pagesCount, JSON.stringify(summary), now);
  return { id, url, score, pagesCount, createdAt: now };
}

export function listSeoAudits(limit = 20) {
  const safeLimit = Math.min(Math.max(Number(limit) || 20, 1), 100);
  return db.prepare(`
    SELECT id, url, score, pages_count, summary_json, created_at
    FROM seo_audits
    ORDER BY created_at DESC
    LIMIT ?
  `).all(safeLimit).map((r) => ({
    ...r,
    summary: JSON.parse(r.summary_json),
  }));
}

export function closeDb() {
  try { db.close(); } catch {}
}
