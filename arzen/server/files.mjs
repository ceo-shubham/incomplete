import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import { ARZEN_ROOT } from './db.mjs';

const IGNORED_DIRS = new Set([
  'node_modules',
  '.git',
  '.venv',
  'venv',
  '__pycache__',
  '.next',
  '.next-build',
  'dist',
  'build',
  '.wrangler',
  '.cache',
  '.uv-cache',
  '.tmp',
  'coverage',
]);

const TEXT_EXTENSIONS = new Set([
  '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.json', '.jsonc',
  '.md', '.txt', '.py', '.html', '.css', '.scss', '.yml', '.yaml',
  '.toml', '.env', '.example', '.bat', '.ps1', '.sh', '.sql', '.xml',
  '.svg', '.csv', '.ini', '.conf',
]);

function isInsideDir(parentDir, childPath) {
  const rel = path.relative(parentDir, childPath);
  return rel === '' || (!rel.startsWith('..' + path.sep) && rel !== '..' && !path.isAbsolute(rel));
}

function realpathNearestExisting(targetPath) {
  let current = path.resolve(targetPath);
  while (!fs.existsSync(current)) {
    const parent = path.dirname(current);
    if (parent === current) break;
    current = parent;
  }
  return fs.realpathSync(current);
}

export function resolveSafePath(workspaceRoot, targetPath = '.') {
  const root = path.resolve(workspaceRoot);
  const candidate = path.isAbsolute(targetPath)
    ? path.resolve(targetPath)
    : path.resolve(root, targetPath || '.');

  if (!isInsideDir(root, candidate)) {
    throw new Error('Access denied: path is outside workspace');
  }

  const realRoot = fs.realpathSync(root);
  const realNearest = realpathNearestExisting(candidate);
  if (!isInsideDir(realRoot, realNearest)) {
    throw new Error('Access denied: path resolves outside workspace');
  }

  const rel = path.relative(root, candidate);
  return { root, abs: candidate, rel: rel || '.' };
}

export function isProtectedWorkspaceTarget(absPath) {
  const realArzenPublic = path.resolve(ARZEN_ROOT, 'public');
  const realArzenServer = path.resolve(ARZEN_ROOT, 'server');
  const resolved = path.resolve(absPath);
  return isInsideDir(realArzenPublic, resolved) || isInsideDir(realArzenServer, resolved);
}

export function validateWorkspaceRootCandidate(candidatePath) {
  const resolved = path.resolve(String(candidatePath || ''));
  if (!fs.existsSync(resolved) || !fs.statSync(resolved).isDirectory()) {
    throw new Error('Workspace directory does not exist');
  }
  const parsed = path.parse(resolved);
  if (resolved.toLowerCase() === parsed.root.toLowerCase()) {
    throw new Error('Access denied: drive root cannot be used as workspace');
  }
  const winDir = path.resolve(process.env.SystemRoot || 'C:\\Windows');
  if (isInsideDir(winDir, resolved)) {
    throw new Error('Access denied: system directory cannot be used as workspace');
  }
  const realResolved = fs.realpathSync(resolved);
  const realArzen = fs.realpathSync(ARZEN_ROOT);
  if (realResolved.toLowerCase() === realArzen.toLowerCase()) {
    throw new Error('Access denied: Arzen install directory cannot be selected directly');
  }
  return resolved;
}

export function listWorkspaceFiles(workspaceRoot, relDir = '.', maxEntries = 200) {
  const { root, abs } = resolveSafePath(workspaceRoot, relDir);
  if (!fs.existsSync(abs)) throw new Error('Directory not found');
  const stat = fs.statSync(abs);
  if (!stat.isDirectory()) throw new Error('Not a directory');

  const entries = fs.readdirSync(abs, { withFileTypes: true })
    .filter((d) => !d.isSymbolicLink() && !IGNORED_DIRS.has(d.name))
    .sort((a, b) => {
      if (a.isDirectory() !== b.isDirectory()) return a.isDirectory() ? -1 : 1;
      return a.name.localeCompare(b.name);
    })
    .slice(0, maxEntries);

  return entries.map((d) => {
    const full = path.join(abs, d.name);
    const rel = path.relative(root, full).replace(/\\/g, '/');
    let size = null;
    if (d.isFile()) {
      try { size = fs.statSync(full).size; } catch {}
    }
    return {
      name: d.name,
      path: rel,
      type: d.isDirectory() ? 'dir' : 'file',
      size,
    };
  });
}

export function readWorkspaceFile(workspaceRoot, relPath, startLine = 1, endLine = 2500) {
  const { rel, abs } = resolveSafePath(workspaceRoot, relPath);
  if (!fs.existsSync(abs)) throw new Error('File not found');
  const stat = fs.statSync(abs);
  if (!stat.isFile()) throw new Error('Not a file');
  if (stat.size > 512 * 1024) {
    throw new Error(`File too large (${(stat.size / 1024).toFixed(0)} KB > 512 KB limit)`);
  }

  const raw = fs.readFileSync(abs, 'utf8');
  if (raw.includes('\u0000')) {
    throw new Error('Binary file cannot be displayed as text');
  }

  const lines = raw.split(/\r?\n/);
  const start = Math.max(1, Number(startLine) || 1);
  const requestedEnd = Number(endLine) || 2500;
  const end = Math.min(lines.length, Math.max(start, requestedEnd));
  const slice = lines.slice(start - 1, end);

  return {
    path: rel.replace(/\\/g, '/'),
    totalLines: lines.length,
    startLine: start,
    endLine: end,
    truncated: start > 1 || end < lines.length,
    content: slice.join('\n'),
  };
}

export function writeWorkspaceFile(workspaceRoot, relPath, content) {
  if (typeof relPath !== 'string' || !relPath.trim()) {
    throw new Error('Invalid file path');
  }
  const { rel, abs } = resolveSafePath(workspaceRoot, relPath);
  const normalizedRel = rel.replace(/\\/g, '/');
  if (normalizedRel === '.' || normalizedRel === '') {
    throw new Error('Invalid file path');
  }
  const segs = normalizedRel.split('/').map((s) => s.toLowerCase());
  if (segs.some((seg) => seg === '.git' || seg === 'node_modules')) {
    throw new Error('Access denied: refusing to write inside .git or node_modules');
  }
  if (isProtectedWorkspaceTarget(abs)) {
    throw new Error('Access denied: Arzen application runtime files are protected');
  }

  fs.mkdirSync(path.dirname(abs), { recursive: true });
  const existed = fs.existsSync(abs);
  fs.writeFileSync(abs, String(content), 'utf8');
  return {
    path: normalizedRel,
    created: !existed,
    bytes: Buffer.byteLength(String(content), 'utf8'),
  };
}

export function editWorkspaceFile(workspaceRoot, relPath, target, replacement, replaceAll = false) {
  if (typeof relPath !== 'string' || !relPath.trim()) {
    throw new Error('Invalid file path');
  }
  if (typeof target !== 'string' || !target) {
    throw new Error('edit_file requires non-empty target text');
  }
  if (typeof replacement !== 'string') {
    throw new Error('edit_file requires string replacement');
  }

  const { rel, abs } = resolveSafePath(workspaceRoot, relPath);
  const normalizedRel = rel.replace(/\\/g, '/');
  if (normalizedRel === '.' || normalizedRel === '') {
    throw new Error('Invalid file path');
  }
  const segs = normalizedRel.split('/').map((s) => s.toLowerCase());
  if (segs.some((seg) => seg === '.git' || seg === 'node_modules')) {
    throw new Error('Access denied: refusing to edit inside .git or node_modules');
  }
  if (isProtectedWorkspaceTarget(abs)) {
    throw new Error('Access denied: Arzen application runtime files are protected');
  }
  if (!fs.existsSync(abs)) throw new Error('File not found');
  const stat = fs.statSync(abs);
  if (!stat.isFile()) throw new Error('Not a file');
  if (stat.size > 512 * 1024) {
    throw new Error(`File too large (${(stat.size / 1024).toFixed(0)} KB > 512 KB limit)`);
  }

  const raw = fs.readFileSync(abs, 'utf8');
  if (raw.includes('\u0000')) {
    throw new Error('Binary file cannot be edited as text');
  }

  let matchedTarget = target;
  let effectiveRepl = replacement;
  if (!raw.includes(matchedTarget) && raw.includes('\r\n') && !target.includes('\r\n')) {
    const crTarget = target.replace(/\n/g, '\r\n');
    if (raw.includes(crTarget)) {
      matchedTarget = crTarget;
      effectiveRepl = replacement.replace(/\n/g, '\r\n');
    }
  }

  const parts = raw.split(matchedTarget);
  const occurrences = parts.length - 1;
  if (occurrences === 0) {
    throw new Error(`Target text not found in ${normalizedRel}; read the exact lines with read_file first`);
  }
  if (occurrences > 1 && !replaceAll) {
    throw new Error(`Target matched ${occurrences} locations in ${normalizedRel}; include more surrounding context or pass replaceAll=true`);
  }

  const updated = parts.join(effectiveRepl);
  fs.writeFileSync(abs, updated, 'utf8');
  return {
    path: normalizedRel,
    replacements: occurrences,
    bytes: Buffer.byteLength(updated, 'utf8'),
  };
}

export async function searchWorkspaceCode(workspaceRoot, query, relDir = '.', maxMatches = 40) {
  const needle = String(query || '').trim();
  if (!needle) return [];
  const needleLower = needle.toLowerCase();
  const { root, abs } = resolveSafePath(workspaceRoot, relDir);
  const matches = [];
  let filesScanned = 0;

  async function walk(dir) {
    if (matches.length >= maxMatches || filesScanned >= 1200) return;
    let items;
    try {
      items = await fsp.readdir(dir, { withFileTypes: true });
    } catch {
      return;
    }

    for (const item of items) {
      if (matches.length >= maxMatches || filesScanned >= 1200) break;
      if (item.isSymbolicLink() || IGNORED_DIRS.has(item.name)) continue;
      const full = path.join(dir, item.name);
      if (item.isDirectory()) {
        await walk(full);
        continue;
      }
      if (!item.isFile()) continue;

      const ext = path.extname(item.name).toLowerCase();
      if (ext && !TEXT_EXTENSIONS.has(ext)) continue;

      let stat;
      try {
        stat = await fsp.stat(full);
      } catch {
        continue;
      }
      if (stat.size > 512 * 1024) continue;

      filesScanned += 1;
      let text;
      try {
        text = await fsp.readFile(full, 'utf8');
      } catch {
        continue;
      }
      if (text.includes('\u0000')) continue;

      const lines = text.split(/\r?\n/);
      const rel = path.relative(root, full).replace(/\\/g, '/');
      for (let i = 0; i < lines.length; i++) {
        if (lines[i].toLowerCase().includes(needleLower)) {
          matches.push({
            path: rel,
            line: i + 1,
            text: lines[i].trim().slice(0, 180),
          });
          if (matches.length >= maxMatches) break;
        }
      }
    }
  }

  await walk(abs);
  return matches;
}
