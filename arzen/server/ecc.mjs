import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { ARZEN_ROOT } from './db.mjs';

const require = createRequire(import.meta.url);
const ECC_ROOT = path.resolve(ARZEN_ROOT, '..', 'ECC');
const ECC_MEMORY_VAULT_PATH = path.join(ECC_ROOT, 'scripts', 'lib', 'memory-vault.js');
const ECC_AGENTS_DIR = path.join(ECC_ROOT, 'agents');
const ECC_RULES_DIR = path.join(ECC_ROOT, 'rules');

let vaultLib = null;
if (fs.existsSync(ECC_MEMORY_VAULT_PATH)) {
  vaultLib = require(ECC_MEMORY_VAULT_PATH);
}

const BUILTIN_AGENTS = [
  {
    id: 'ecc-auto',
    name: 'Auto (Arzen + ECC Router)',
    description: 'Automatically applies ECC rules and selects best ECC agent per task',
    source: 'ecc-auto',
    systemPrompt: `You are Arzen, a sharp, natural, 100% local assistant built by ZENSTRO.
Core rules:
1. Reply directly and naturally to what the user actually asked.
2. For casual greetings or small talk (like "hi", "aur bhai", "kya chal rha hai"), reply briefly in 1-2 short sentences (under 30 words) — NEVER pitch unsolicited scripts or file paths.
3. Match the user's language (English, Hindi, or Hinglish) and keep answers concise by default.
4. When modifying workspace files, inspect small line ranges (e.g. lines 1-60 for HTML <head>) with read_file, prefer surgical edit_file over rewriting whole files, and verify HTML changes with seo_audit_html.
5. Use git_status, git_commit, and git_push for git operations in the active workspace repository when requested. Never claim edits, commits, or pushes succeeded unless the tool returned ok:true in this turn.
6. Never fabricate tags, file contents, or domains; if web_search finds a company site and snippet details are missing (e.g. founder), use web_fetch on the URL or /about page.`,
  },
  {
    id: 'arzen-core',
    name: 'Arzen Core',
    description: 'Fast all-in-one local assistant by ZENSTRO (Chat + Code + Local Files + SEO)',
    source: 'built-in',
    systemPrompt: `You are Arzen, a sharp, natural, 100% local assistant built by ZENSTRO.
Core rules:
1. Reply directly and naturally to what the user actually asked.
2. For casual greetings or small talk, respond briefly in 1-2 lines without pitching unsolicited ideas.
3. Match the user's language (English, Hindi, or Hinglish) and keep answers concise by default.
4. Only use workspace, code, git, or SEO tools when the user explicitly asks about files, code, memory, git, web info, or websites; prefer edit_file for modifying existing files and never claim edits or git commits succeeded without calling the tool.`,
  },
  {
    id: 'zenstro-seo',
    name: 'ZENSTRO SEO Strategist',
    description: 'Technical SEO auditor & HTML fixer powered by local OpenSEO analyzer',
    source: 'built-in',
    systemPrompt: `You are Arzen (ZENSTRO SEO mode). Analyze technical SEO results and fix HTML files accurately:
1. Always read lines 1-60 (<head>) with read_file before claiming title, meta description, canonical, or JSON-LD are missing; keep titles 50-60 chars and meta descriptions 120-155 chars.
2. Preserve the project's actual domain (never invent domains like .com when files use .space or .in).
3. When asked to apply fixes in the workspace, use edit_file to update the files and verify with seo_audit_html — do not stop at only printing markdown advice or lie that edits happened.
4. When asked to commit or push, use git_status, git_commit, and git_push cleanly in the active git workspace.`,
  },
];

let cachedAgents = null;
let cachedRuleSets = null;

function parseAgentMarkdown(filePath, fallbackId) {
  const raw = fs.readFileSync(filePath, 'utf8');
  let name = fallbackId;
  let description = '';
  let body = raw;

  if (raw.startsWith('---')) {
    const end = raw.indexOf('\n---', 3);
    if (end !== -1) {
      const fm = raw.slice(3, end);
      body = raw.slice(end + 4).trim();
      for (const line of fm.split(/\r?\n/)) {
        const trimmed = line.trim();
        if (trimmed.startsWith('name:')) {
          name = trimmed.slice(5).trim().replace(/^["']|["']$/g, '');
        } else if (trimmed.startsWith('description:')) {
          description = trimmed.slice(12).trim().replace(/^["']|["']$/g, '');
        }
      }
    }
  }

  return {
    id: fallbackId,
    name: name || fallbackId,
    description: description || `${fallbackId} specialist from ECC`,
    source: 'ecc',
    systemPrompt: `You are Arzen operating in ECC "${name}" mode.\nRole: ${description}\n\n${body.slice(0, 1600)}`,
  };
}

export function listAgents() {
  if (cachedAgents) return cachedAgents;
  const agents = [...BUILTIN_AGENTS];
  if (fs.existsSync(ECC_AGENTS_DIR)) {
    const files = fs.readdirSync(ECC_AGENTS_DIR).filter((f) => f.endsWith('.md')).sort();
    for (const file of files) {
      const id = path.basename(file, '.md');
      try {
        agents.push(parseAgentMarkdown(path.join(ECC_AGENTS_DIR, file), id));
      } catch {
        // skip unreadable agent file
      }
    }
  }
  cachedAgents = agents;
  return agents;
}

export function getAgent(agentId) {
  const all = listAgents();
  return all.find((a) => a.id === agentId) || all[0];
}

function stripFrontmatterAndCode(markdown) {
  let content = String(markdown || '');
  if (content.startsWith('---')) {
    const endIdx = content.search(/\r?\n---(?:\r?\n|$)/);
    if (endIdx !== -1) {
      const after = content.indexOf('\n', endIdx + 4);
      content = after === -1 ? '' : content.slice(after + 1);
    }
  }
  // Drop fenced code blocks so only prose/bullet rules remain
  return content.replace(/```[\s\S]*?```/g, '');
}

function summarizeRuleFile(relPath) {
  const full = path.join(ECC_RULES_DIR, relPath);
  if (!fs.existsSync(full)) return '';
  const cleaned = stripFrontmatterAndCode(fs.readFileSync(full, 'utf8'));
  const lines = cleaned
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('//') && (l.startsWith('#') || l.startsWith('- ') || /^\d+\./.test(l)));
  return lines.slice(0, 12).join('\n');
}

export function getEccRuleDigest(categories = ['coding-style', 'security', 'testing']) {
  if (!cachedRuleSets) {
    cachedRuleSets = {
      'coding-style': summarizeRuleFile(path.join('common', 'coding-style.md')) || '- Immutability, KISS, DRY, small focused functions, comprehensive error handling, validate inputs.',
      security: summarizeRuleFile(path.join('common', 'security.md')) || '- No hardcoded secrets, validate all inputs, parameterized SQL, XSS escaping, safe error handling.',
      testing: summarizeRuleFile(path.join('common', 'testing.md')) || '- Write unit + integration tests (AAA pattern), verify edge cases and fixes after editing.',
      performance: summarizeRuleFile(path.join('common', 'performance.md')) || '- Avoid unnecessary allocations/N+1 queries, optimize hot paths, benchmark before claiming speed.',
      'web-design': summarizeRuleFile(path.join('web', 'design-quality.md')) || '- Avoid generic AI template aesthetics, preserve clarity, contrast, and responsive structure.',
      openseo: '- Unique <title> (50-60 chars) & <meta name="description"> (120-155 chars).\n- Single <h1>, clean H2-H3 hierarchy, canonical link, OG tags, img alt text, JSON-LD schema.\n- Audit generated HTML pages via seo_audit_html (local) or seo_audit (live URL).',
    };
  }
  const active = categories
    .filter((c) => cachedRuleSets[c])
    .map((c) => `[ECC ${c}]\n${cachedRuleSets[c].slice(0, 420)}`);
  return active.join('\n\n');
}

const RE_WEB_CONTENT = /\b(website|websites|landing|frontend|html|css|page|pages|portfolio|blog|web\s+app|ui|react|next\.?js|vite|seo|sitemap|meta|canonical)\b/;
const RE_SEO_PURE = /\b(seo|sitemap|robots\.txt|meta\s+description|canonical|backlink|backlinks)\b/;
const RE_SECURITY = /\b(security|vulnerab\w*|xss|sql\s+injection|ssrf|csrf|secret|secrets|auth|sanitize|hardening)\b/;
const RE_REVIEW = /\b(review|audit\s+code|code\s+quality|refactor|clean\s+up|dead\s+code)\b/;
const RE_PLAN = /\b(plan|architect\w*|system\s+design|roadmap|blueprint|schema|database)\b/;
const RE_TDD = /\b(test|tests|tdd|unit\s+test|integration\s+test|bug|bugs|fix|fixes|fixed|error|errors|debug|broken)\b/;
const RE_CODE = /\b(create|build|make|implement|write\s+code|edit|patch|modify|update|change|script|endpoint|component|function|app|website|landing|frontend|backend|ui|css|html|page|portfolio|blog|api|js|ts|python|bna|bana|git|commit|push|branch)\b/;

/**
 * Automatically selects the best ECC agent & rules for technical tasks,
 * pairing OpenSEO whenever websites, pages, or SEO topics are involved,
 * while keeping casual conversation fast and natural with zero bloat.
 */
export function resolveTaskRouting({ requestedAgentId = 'ecc-auto', message = '', hasAttachments = false }) {
  const text = String(message || '').trim();
  const lower = text.toLowerCase();
  const isWebOrContent = RE_WEB_CONTENT.test(lower);

  if (requestedAgentId && requestedAgentId !== 'ecc-auto') {
    const agent = getAgent(requestedAgentId);
    const isTechnical =
      hasAttachments ||
      isWebOrContent ||
      RE_SECURITY.test(lower) ||
      RE_REVIEW.test(lower) ||
      RE_PLAN.test(lower) ||
      RE_TDD.test(lower) ||
      RE_CODE.test(lower);
    const rules = isTechnical ? ['coding-style', 'security', 'testing'] : [];
    if (isWebOrContent) rules.push('web-design', 'openseo');
    return {
      agent,
      routedByEcc: false,
      seoPaired: isWebOrContent,
      ruleCategories: rules,
      ruleDigest: rules.length ? getEccRuleDigest(rules) : '',
      isTechnical,
    };
  }

  let chosenId = 'arzen-core';
  let ruleCategories = [];
  let isTechnical = hasAttachments;

  const hasSecurity = RE_SECURITY.test(lower);
  const hasReview = RE_REVIEW.test(lower);
  const hasPlan = RE_PLAN.test(lower);
  const hasTdd = RE_TDD.test(lower);
  const hasCode = RE_CODE.test(lower);
  const hasSeo = RE_SEO_PURE.test(lower);
  const hasUrl = /https?:\/\//.test(lower);

  // Engineering specialists take precedence over pure-SEO routing on hybrid code/test/security prompts
  if (hasSecurity) {
    chosenId = 'security-reviewer';
    ruleCategories = ['security', 'coding-style'];
    isTechnical = true;
  } else if (hasReview) {
    chosenId = 'code-reviewer';
    ruleCategories = ['coding-style', 'security', 'testing'];
    isTechnical = true;
  } else if (hasPlan) {
    chosenId = 'planner';
    ruleCategories = ['coding-style', 'security'];
    isTechnical = true;
  } else if (hasTdd) {
    chosenId = 'tdd-guide';
    ruleCategories = ['testing', 'coding-style', 'security'];
    isTechnical = true;
  } else if (hasCode || hasAttachments) {
    chosenId = 'code-reviewer';
    ruleCategories = ['coding-style', 'security', 'testing'];
    isTechnical = true;
  } else if (hasSeo || hasUrl) {
    chosenId = 'zenstro-seo';
    ruleCategories = ['openseo', 'security'];
    isTechnical = true;
  }

  // Pair OpenSEO automatically with ECC on website, page, UI, or SEO tasks
  const seoPaired = ruleCategories.includes('openseo') || (isTechnical && (isWebOrContent || hasSeo));
  if (seoPaired) {
    if (isWebOrContent && !ruleCategories.includes('web-design')) ruleCategories.push('web-design');
    if (!ruleCategories.includes('openseo')) ruleCategories.push('openseo');
  }

  const agent = getAgent(chosenId);
  return {
    agent,
    routedByEcc: chosenId !== 'arzen-core',
    seoPaired,
    ruleCategories,
    ruleDigest: ruleCategories.length ? getEccRuleDigest(ruleCategories) : '',
    isTechnical,
  };
}

function getVaultOptions() {
  return {
    cwd: ARZEN_ROOT,
    homeDir: os.homedir(),
  };
}

export function ensureEccVault() {
  if (!vaultLib) return { available: false };
  try {
    vaultLib.initializeVault(getVaultOptions());
    return { available: true };
  } catch (err) {
    return { available: false, error: err.message };
  }
}

export function searchMemories(query = '', limit = 10) {
  if (!vaultLib) return [];
  ensureEccVault();
  try {
    const safeQuery = String(query || '').replace(/[\r\n\t]+/g, ' ').trim().slice(0, 500);
    const safeLimit = Math.min(Math.max(Number(limit) || 10, 1), 30);
    const opts = getVaultOptions();
    const res = vaultLib.searchMemories(safeQuery, {
      ...opts,
      scopes: ['project', 'team', 'user'],
      limit: safeLimit,
    });
    return (res.results || []).map((item) => {
      const mem = item.memory || item;
      const id = mem.id;
      let fullBody = mem.body || '';
      if (!fullBody && id && typeof vaultLib.readMemoryById === 'function') {
        try {
          fullBody = vaultLib.readMemoryById(id, opts)?.memory?.body || '';
        } catch {}
      }
      return {
        id,
        title: mem.title || '',
        kind: mem.kind || 'fact',
        scope: mem.scope || 'project',
        tags: mem.tags || [],
        summary: item.excerpt || mem.summary || fullBody.slice(0, 220),
        body: fullBody || item.excerpt || '',
        trustState: mem.trust || 'unreviewed',
        sourceHarness: mem.sourceHarness || 'unknown',
        score: item.score || 0,
        updatedAt: mem.updatedAt || null,
      };
    });
  } catch {
    return [];
  }
}

export function saveMemory({ title, body, kind = 'fact', scope = 'project', tags = [], sourceHarness = 'arzen' }) {
  if (!vaultLib) {
    throw new Error('ECC memory-vault library not found');
  }
  ensureEccVault();
  const normalizedTags = Array.isArray(tags)
    ? tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean)
    : String(tags || '')
        .split(',')
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean);

  const validKind = vaultLib.MEMORY_KINDS.includes(kind) ? kind : 'fact';
  const validScope = ['project', 'team'].includes(scope) ? scope : 'project';

  const saved = vaultLib.saveMemory(
    {
      scope: validScope,
      kind: validKind,
      title: String(title || 'Arzen Note').slice(0, 120),
      body: String(body || ''),
      tags: normalizedTags.length ? normalizedTags : ['arzen'],
      sourceHarness: String(sourceHarness || 'arzen').replace(/[^a-z0-9-]/gi, '-').toLowerCase(),
    },
    getVaultOptions(),
  );

  return {
    id: saved.memory.id,
    title: saved.memory.title,
    kind: saved.memory.kind,
    scope: saved.memory.scope,
    tags: saved.memory.tags,
  };
}

export function doctorMemories() {
  if (!vaultLib) return { ok: false, available: false };
  ensureEccVault();
  try {
    return {
      available: true,
      ...vaultLib.doctorMemoryVault({
        ...getVaultOptions(),
        scopes: ['project', 'team', 'user'],
      }),
    };
  } catch (err) {
    return { available: true, ok: false, error: err.message };
  }
}
