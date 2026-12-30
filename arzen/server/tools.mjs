import { editWorkspaceFile, listWorkspaceFiles, readWorkspaceFile, searchWorkspaceCode, writeWorkspaceFile } from './files.mjs';
import { gitCommit, gitPush, gitStatus } from './git.mjs';
import { saveMemory, searchMemories } from './ecc.mjs';
import { auditLocalHtml, runSeoAudit } from './seo.mjs';
import { fetchWebPage, searchWeb } from './web.mjs';

export const ARZEN_TOOL_DEFINITIONS = [
  {
    type: 'function',
    function: {
      name: 'list_files',
      description: 'List files and directories in the active local workspace.',
      parameters: {
        type: 'object',
        properties: {
          dir: { type: 'string', description: 'Relative directory path (default ".")' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'read_file',
      description: 'Read lines from a local file inside the workspace.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Relative file path' },
          startLine: { type: 'integer', description: '1-based start line' },
          endLine: { type: 'integer', description: '1-based end line' },
        },
        required: ['path'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'search_code',
      description: 'Search text or code across files in the workspace.',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Text or symbol to search' },
          dir: { type: 'string', description: 'Relative directory (default ".")' },
        },
        required: ['query'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'write_file',
      description: 'Create or replace an entire file inside the workspace. Prefer edit_file for modifying existing files.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Relative file path' },
          content: { type: 'string', description: 'Full file content' },
        },
        required: ['path', 'content'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'edit_file',
      description: 'Edit an existing workspace file cleanly by replacing an exact target string with replacement text.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Relative file path' },
          target: { type: 'string', description: 'Exact existing text copied from read_file' },
          replacement: { type: 'string', description: 'New replacement text' },
          replaceAll: { type: 'boolean', description: 'Replace all occurrences (default false)' },
        },
        required: ['path', 'target', 'replacement'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'recall_memory',
      description: 'Search ECC Memory Vault for saved facts, preferences, or project notes.',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Keywords to recall' },
        },
        required: ['query'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'save_memory',
      description: 'Save an important fact, decision, or preference to ECC Memory Vault.',
      parameters: {
        type: 'object',
        properties: {
          title: { type: 'string', description: 'Short memory title' },
          body: { type: 'string', description: 'Concise memory content' },
          tags: { type: 'string', description: 'Comma-separated tags' },
        },
        required: ['title', 'body'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'seo_audit',
      description: 'Run a live OpenSEO technical audit on a website URL.',
      parameters: {
        type: 'object',
        properties: {
          url: { type: 'string', description: 'Website URL to audit' },
          maxPages: { type: 'integer', description: 'Pages to crawl (1-5, default 3)' },
        },
        required: ['url'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'seo_audit_html',
      description: 'Audit a local workspace HTML file using OpenSEO checks (title, meta, H1, schema, alt).',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Relative path to local HTML file' },
        },
        required: ['path'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'web_search',
      description: 'Search the live web (when internet is on) for current info, facts, news, or URLs.',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search query' },
          maxResults: { type: 'integer', description: 'Max results (1-6, default 5)' },
        },
        required: ['query'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'web_fetch',
      description: 'Fetch and read clean text from a public webpage URL.',
      parameters: {
        type: 'object',
        properties: {
          url: { type: 'string', description: 'Public http/https URL' },
        },
        required: ['url'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'git_status',
      description: 'Check git branch, changed files, and recent commits in the active workspace repository.',
      parameters: {
        type: 'object',
        properties: {},
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'git_commit',
      description: 'Stage workspace changes (excluding sensitive .env/key files) and create a git commit.',
      parameters: {
        type: 'object',
        properties: {
          message: { type: 'string', description: 'Short descriptive git commit message' },
          paths: {
            type: 'array',
            items: { type: 'string' },
            description: 'Optional relative file paths to stage (defaults to all non-sensitive changed files)',
          },
        },
        required: ['message'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'git_push',
      description: 'Push committed changes on the current branch to remote (default origin, never force-push).',
      parameters: {
        type: 'object',
        properties: {
          remote: { type: 'string', description: 'Remote name (default "origin")' },
          branch: { type: 'string', description: 'Optional branch name (defaults to active HEAD branch)' },
        },
      },
    },
  },
];

function parseToolArgs(rawArgs) {
  const parsed = typeof rawArgs === 'string' ? JSON.parse(rawArgs || '{}') : rawArgs;
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Invalid tool arguments: expected JSON object');
  }
  return parsed;
}

export async function executeArzenTool(name, rawArgs, context) {
  const args = parseToolArgs(rawArgs);
  const workspace = context.workspacePath;

  switch (name) {
    case 'list_files':
      return listWorkspaceFiles(workspace, typeof args.dir === 'string' ? args.dir : '.');
    case 'read_file': {
      if (typeof args.path !== 'string' || !args.path.trim()) {
        throw new Error('read_file requires a non-empty path');
      }
      const start = Number.isFinite(Number(args.startLine)) ? Math.max(1, Math.trunc(Number(args.startLine))) : 1;
      const reqEnd = Number.isFinite(Number(args.endLine)) ? Math.trunc(Number(args.endLine)) : start + 79;
      const clampedEnd = Math.min(Math.max(start, reqEnd), start + 99);
      const data = readWorkspaceFile(workspace, args.path, start, clampedEnd);
      const maxChars = 3200;
      if (data.content.length > maxChars) {
        return {
          ...data,
          content: `${data.content.slice(0, maxChars)}\n... [truncated at ${maxChars} chars; request narrower startLine/endLine if needed]`,
          truncated: true,
        };
      }
      return data;
    }
    case 'search_code':
      if (typeof args.query !== 'string' || !args.query.trim()) {
        throw new Error('search_code requires a non-empty query');
      }
      return await searchWorkspaceCode(workspace, args.query, typeof args.dir === 'string' ? args.dir : '.');
    case 'write_file':
      if (typeof args.path !== 'string' || !args.path.trim()) {
        throw new Error('write_file requires a non-empty path');
      }
      if (typeof args.content !== 'string') {
        throw new Error('write_file requires string content');
      }
      return writeWorkspaceFile(workspace, args.path, args.content);
    case 'edit_file':
      if (typeof args.path !== 'string' || !args.path.trim()) {
        throw new Error('edit_file requires a non-empty path');
      }
      if (typeof args.target !== 'string' || !args.target) {
        throw new Error('edit_file requires non-empty target text');
      }
      if (typeof args.replacement !== 'string') {
        throw new Error('edit_file requires string replacement');
      }
      return editWorkspaceFile(workspace, args.path, args.target, args.replacement, Boolean(args.replaceAll));
    case 'recall_memory':
      return searchMemories(typeof args.query === 'string' ? args.query : '', 8);
    case 'save_memory':
      if (typeof args.title !== 'string' || typeof args.body !== 'string') {
        throw new Error('save_memory requires title and body');
      }
      return saveMemory({
        title: args.title,
        body: args.body,
        tags: typeof args.tags === 'string' ? args.tags : 'arzen',
        scope: 'project',
        sourceHarness: 'arzen-tool',
      });
    case 'seo_audit': {
      if (typeof args.url !== 'string' || !args.url.trim() || args.url.length > 2048) {
        throw new Error('seo_audit requires a valid url (<= 2048 chars)');
      }
      const pages = Number.isFinite(Number(args.maxPages))
        ? Math.min(Math.max(Math.trunc(Number(args.maxPages)), 1), 5)
        : 3;
      return await runSeoAudit(args.url, pages);
    }
    case 'seo_audit_html': {
      if (typeof args.path !== 'string' || !args.path.trim()) {
        throw new Error('seo_audit_html requires a file path');
      }
      const fileData = readWorkspaceFile(workspace, args.path, 1, Number.MAX_SAFE_INTEGER);
      return {
        ...auditLocalHtml(fileData.content, `https://local.workspace/${fileData.path}`),
        truncated: fileData.truncated,
      };
    }
    case 'web_search': {
      if (typeof args.query !== 'string' || !args.query.trim()) {
        throw new Error('web_search requires a query');
      }
      const maxRes = Number.isFinite(Number(args.maxResults))
        ? Math.min(Math.max(Math.trunc(Number(args.maxResults)), 1), 6)
        : 5;
      return await searchWeb(args.query, maxRes);
    }
    case 'web_fetch':
      if (typeof args.url !== 'string' || !args.url.trim() || args.url.length > 2048) {
        throw new Error('web_fetch requires a valid url (<= 2048 chars)');
      }
      return await fetchWebPage(args.url, 3500);
    case 'git_status':
      return await gitStatus(workspace);
    case 'git_commit':
      if (typeof args.message !== 'string' || !args.message.trim()) {
        throw new Error('git_commit requires a non-empty message');
      }
      return await gitCommit(workspace, {
        message: args.message,
        paths: Array.isArray(args.paths) ? args.paths : null,
      });
    case 'git_push':
      return await gitPush(workspace, {
        remote: typeof args.remote === 'string' && args.remote.trim() ? args.remote.trim() : 'origin',
        branch: typeof args.branch === 'string' && args.branch.trim() ? args.branch.trim() : '',
      });
    default:
      throw new Error(`Unknown tool: ${name}`);
  }
}
