/**
 * Safe Git operations for the active local workspace (shell: false, no force push, secret guard).
 */
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';
import { ARZEN_ROOT } from './db.mjs';
import { resolveSafePath } from './files.mjs';

const execFileAsync = promisify(execFile);

const RE_SENSITIVE_FILE = /(^|\/)(\.env(\..*)?|.*\.pem|.*\.key|id_rsa.*|credentials.*\.json)$/i;
const RE_VALID_REMOTE = /^[a-zA-Z0-9._-]+$/;
const RE_VALID_BRANCH = /^[a-zA-Z0-9._/-]+$/;

function redactSecrets(text) {
  return String(text || '').replace(/([a-z]+:\/\/)[^@\s]+@/gi, '$1***@');
}

function isSensitiveRelPath(relPath) {
  return RE_SENSITIVE_FILE.test(String(relPath || '').replace(/\\/g, '/'));
}

async function runGit(cwd, args, timeoutMs = 15_000) {
  try {
    const { stdout, stderr } = await execFileAsync('git', args, {
      cwd,
      shell: false,
      windowsHide: true,
      timeout: timeoutMs,
      maxBuffer: 1024 * 1024,
      env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never' },
    });
    return { stdout: redactSecrets(stdout).trimEnd(), stderr: redactSecrets(stderr).trimEnd() };
  } catch (err) {
    const detail = redactSecrets(err.stderr || err.stdout || err.message || 'Git command failed').trim();
    throw new Error(detail.slice(0, 400));
  }
}

export async function assertGitWorkspace(workspaceRoot) {
  const root = path.resolve(String(workspaceRoot || ''));
  if (!fs.existsSync(root) || !fs.statSync(root).isDirectory()) {
    throw new Error('Workspace directory does not exist');
  }
  const realRoot = fs.realpathSync(root);
  const realArzen = fs.realpathSync(ARZEN_ROOT);
  if (realRoot.toLowerCase() === realArzen.toLowerCase()) {
    throw new Error('Access denied: refusing to run git in Arzen install directory');
  }
  const { stdout: top } = await runGit(realRoot, ['rev-parse', '--show-toplevel']);
  const realTop = fs.realpathSync(path.resolve(top));
  if (realTop.toLowerCase() !== realRoot.toLowerCase()) {
    throw new Error('Active workspace is not the root of a git repository');
  }
  return realRoot;
}

async function getCurrentBranch(root) {
  try {
    const { stdout } = await runGit(root, ['symbolic-ref', '--short', 'HEAD']);
    if (stdout.trim()) return stdout.trim();
  } catch {}
  const { stdout } = await runGit(root, ['rev-parse', '--abbrev-ref', 'HEAD']);
  return stdout.trim();
}

export async function gitStatus(workspaceRoot) {
  const root = await assertGitWorkspace(workspaceRoot);
  const branchOut = await getCurrentBranch(root);
  const { stdout: statusOut } = await runGit(root, ['status', '--short']);
  let recentCommits = [];
  try {
    const { stdout: logOut } = await runGit(root, ['log', '-n', '3', '--oneline']);
    recentCommits = logOut ? logOut.split(/\r?\n/) : [];
  } catch {}
  const changes = statusOut ? statusOut.split(/\r?\n/).filter(Boolean).map((l) => l.trimEnd()) : [];
  return {
    branch: branchOut,
    clean: changes.length === 0,
    changes,
    recentCommits,
  };
}

export async function gitCommit(workspaceRoot, { message, paths = null } = {}) {
  const root = await assertGitWorkspace(workspaceRoot);
  const cleanMsg = String(message || '').replace(/[\r\n]+/g, ' ').trim().slice(0, 200);
  if (!cleanMsg) {
    throw new Error('git_commit requires a non-empty commit message');
  }
  if (cleanMsg.startsWith('-')) {
    throw new Error('Invalid commit message');
  }

  let filesToStage = [];
  if (Array.isArray(paths) && paths.length > 0) {
    for (const rawPath of paths) {
      const p = String(rawPath || '').trim();
      if (!p || p.startsWith('-')) throw new Error(`Invalid file path: ${p}`);
      const { rel } = resolveSafePath(root, p);
      const norm = rel.replace(/\\/g, '/');
      if (isSensitiveRelPath(norm)) {
        throw new Error(`Refusing to stage sensitive file: ${norm}`);
      }
      filesToStage.push(norm);
    }
  } else {
    const { stdout: porcelain } = await runGit(root, ['status', '--porcelain=v1', '-uall']);
    const lines = porcelain ? porcelain.split(/\r?\n/).filter(Boolean) : [];
    for (const line of lines) {
      // Porcelain v1: XY <path> (or XY <old> -> <new>)
      let rel = line.slice(3).trim();
      if (rel.includes(' -> ')) rel = rel.split(' -> ').pop().trim();
      if (rel.startsWith('"') && rel.endsWith('"')) rel = rel.slice(1, -1);
      if (!rel || rel.startsWith('-') || isSensitiveRelPath(rel)) continue;
      filesToStage.push(rel);
    }
  }

  if (filesToStage.length > 0) {
    await runGit(root, ['add', '--', ...filesToStage]);
  }

  const { stdout: stagedOut } = await runGit(root, ['diff', '--cached', '--name-only']);
  const stagedFiles = stagedOut ? stagedOut.split(/\r?\n/).filter(Boolean) : [];
  if (stagedFiles.length === 0) {
    return { committed: false, reason: 'Nothing to commit (no non-sensitive changes staged)' };
  }

  await runGit(root, ['commit', '-m', cleanMsg]);
  const { stdout: hash } = await runGit(root, ['rev-parse', '--short', 'HEAD']);
  const { stdout: branch } = await runGit(root, ['rev-parse', '--abbrev-ref', 'HEAD']);
  return {
    committed: true,
    branch,
    hash,
    message: cleanMsg,
    files: stagedFiles,
  };
}

export async function gitPush(workspaceRoot, { remote = 'origin', branch = '' } = {}) {
  const root = await assertGitWorkspace(workspaceRoot);
  const cleanRemote = String(remote || 'origin').trim();
  if (!cleanRemote || cleanRemote.startsWith('-') || !RE_VALID_REMOTE.test(cleanRemote)) {
    throw new Error('Invalid git remote name');
  }

  let targetBranch = String(branch || '').trim();
  if (!targetBranch) {
    targetBranch = await getCurrentBranch(root);
  }
  if (
    !targetBranch ||
    targetBranch === 'HEAD' ||
    targetBranch.startsWith('-') ||
    targetBranch.includes('..') ||
    !RE_VALID_BRANCH.test(targetBranch)
  ) {
    throw new Error('Invalid or detached git branch');
  }

  const { stdout, stderr } = await runGit(root, ['push', cleanRemote, targetBranch], 30_000);
  return {
    pushed: true,
    remote: cleanRemote,
    branch: targetBranch,
    output: stdout || stderr || 'Push completed',
  };
}
