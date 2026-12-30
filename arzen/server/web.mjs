/**
 * SSRF-safe Live Web Search & Page Reader (DNS-pinned, CAPTCHA-aware, offline-resilient).
 */
import { Parser } from 'htmlparser2';
import { analyzeHtml, isPrivateIp, safePublicFetch, validatePublicUrl } from './seo.mjs';

const BROWSER_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36';
const SEARCH_TIMEOUT_MS = 6000;
const MAX_SEARCH_BYTES = 512_000;
const MAX_PAGE_BYTES = 1_000_000;
const MAX_CONCURRENT_WEB = 3;
let activeWebOps = 0;

const ALLOWED_TEXT_MIMES = [
  'text/html',
  'application/xhtml+xml',
  'text/plain',
  'text/markdown',
  'application/json',
  'application/xml',
  'text/xml',
  'application/rss+xml',
  'application/atom+xml',
];

const RE_CAPTCHA_MARKERS = /(cf-turnstile|g-recaptcha|hcaptcha|verify you are human|are you a robot|just a moment\.\.\.|attention required!\s*\|\s*cloudflare|captcha-form|anomaly detected)/i;
const RE_INVISIBLE_CONTROLS = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]/g;

function sanitizeExtractedText(text) {
  return String(text || '').replace(RE_INVISIBLE_CONTROLS, '').replace(/\s+/g, ' ').trim();
}

function clampInt(val, min, max, fallback) {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(Math.max(Math.trunc(n), min), max);
}

function unwrapDuckUrl(rawHref) {
  if (!rawHref) return null;
  try {
    const parsed = new URL(rawHref, 'https://html.duckduckgo.com');
    const uddg = parsed.searchParams.get('uddg');
    // searchParams.get() already percent-decodes once; do not decodeURIComponent again
    const target = uddg || parsed.toString();
    if (!/^https?:\/\//i.test(target)) return null;
    const targetUrl = new URL(target);
    const host = targetUrl.hostname.toLowerCase();
    if ((host === 'duckduckgo.com' || host.endsWith('.duckduckgo.com')) && targetUrl.pathname.startsWith('/y.js')) {
      return null;
    }
    if (host === 'localhost' || host.endsWith('.localhost') || host.endsWith('.local') || isPrivateIp(host)) {
      return null;
    }
    return targetUrl.toString();
  } catch {
    return null;
  }
}

export function parseDuckDuckGoHtml(html, maxResults = 5) {
  const limit = clampInt(maxResults, 1, 8, 5);
  const results = [];
  let inTitle = false;
  let inSnippet = false;
  let curTitle = [];
  let curHref = null;
  let curSnippet = [];

  const parser = new Parser({
    onopentag(name, attribs) {
      const cls = attribs.class || '';
      if (name === 'a' && (cls.includes('result__a') || cls.includes('result-link'))) {
        inTitle = true;
        curTitle = [];
        curHref = attribs.href || null;
      } else if ((name === 'a' || name === 'div' || name === 'td' || name === 'span') && (cls.includes('result__snippet') || cls.includes('result-snippet'))) {
        inSnippet = true;
        curSnippet = [];
      }
    },
    ontext(text) {
      if (inTitle) curTitle.push(text);
      if (inSnippet) curSnippet.push(text);
    },
    onclosetag(name) {
      if (inTitle && name === 'a') {
        inTitle = false;
        const cleanUrl = unwrapDuckUrl(curHref);
        const title = sanitizeExtractedText(curTitle.join(''));
        if (cleanUrl && title && results.length < limit) {
          results.push({ title: title.slice(0, 140), url: cleanUrl, snippet: '' });
        }
        curHref = null;
      } else if (inSnippet && (name === 'a' || name === 'div' || name === 'td' || name === 'span')) {
        inSnippet = false;
        const snippet = sanitizeExtractedText(curSnippet.join(''));
        if (snippet && results.length > 0 && !results[results.length - 1].snippet) {
          results[results.length - 1].snippet = snippet.slice(0, 260);
        }
      }
    },
  });

  parser.write(String(html || ''));
  parser.end();
  return results;
}

export async function searchWeb(rawQuery, maxResults = 5) {
  const query = String(rawQuery || '').trim().slice(0, 300);
  if (!query) throw new Error('Search query is required');
  if (activeWebOps >= MAX_CONCURRENT_WEB) {
    throw new Error('Too many concurrent web requests; retry shortly');
  }

  const limit = clampInt(maxResults, 1, 8, 5);
  const endpoints = [
    `https://html.duckduckgo.com/html/?q=${encodeURIComponent(query)}`,
    `https://lite.duckduckgo.com/lite/?q=${encodeURIComponent(query)}`,
  ];

  activeWebOps += 1;
  try {
    for (const endpoint of endpoints) {
      try {
        const resp = await safePublicFetch(endpoint, 'text/html,application/xhtml+xml,*/*', SEARCH_TIMEOUT_MS, {
          userAgent: BROWSER_UA,
          maxBytes: MAX_SEARCH_BYTES,
          allowedContentTypes: ['text/html', 'application/xhtml+xml'],
          extraHeaders: { 'accept-language': 'en-US,en;q=0.9' },
        });
        if (!resp.ok) continue;
        const results = parseDuckDuckGoHtml(resp.text, limit);
        if (results.length > 0) {
          return { online: true, query, count: results.length, results };
        }
        if (RE_CAPTCHA_MARKERS.test(resp.text)) {
          return {
            online: true,
            blocked: true,
            query,
            count: 0,
            results: [],
            error: 'Search blocked by anti-bot/CAPTCHA challenge',
          };
        }
      } catch {
        // try next endpoint
      }
    }

    return {
      online: false,
      query,
      count: 0,
      results: [],
      error: 'Web search unavailable (offline, blocked, or no results)',
    };
  } finally {
    activeWebOps = Math.max(0, activeWebOps - 1);
  }
}

export async function fetchWebPage(rawUrl, maxChars = 3500) {
  if (activeWebOps >= MAX_CONCURRENT_WEB) {
    throw new Error('Too many concurrent web requests; retry shortly');
  }
  await validatePublicUrl(rawUrl, { resolveDns: false });
  const bound = clampInt(maxChars, 300, 6000, 3500);

  activeWebOps += 1;
  try {
    const resp = await safePublicFetch(
      rawUrl,
      'text/html,application/xhtml+xml,text/plain;q=0.9,application/json;q=0.8',
      8000,
      {
        userAgent: BROWSER_UA,
        maxBytes: MAX_PAGE_BYTES,
        allowedContentTypes: ALLOWED_TEXT_MIMES,
      },
    );

    if (resp.unsupportedContentType) {
      throw new Error(`Unsupported binary or non-text content-type: ${resp.unsupportedContentType}`);
    }

    if ([403, 429, 503].includes(resp.status) || RE_CAPTCHA_MARKERS.test(resp.text)) {
      return {
        url: resp.finalUrl,
        status: resp.status,
        blocked: true,
        reason: 'Page returned anti-bot/CAPTCHA challenge or access block',
        title: '',
        text: '',
      };
    }

    if (!resp.ok) {
      return {
        url: resp.finalUrl,
        status: resp.status,
        blocked: false,
        title: '',
        text: `HTTP ${resp.status}`,
      };
    }

    const contentType = String(resp.headers['content-type'] || '').toLowerCase();
    if (contentType.includes('text/html') || contentType.includes('application/xhtml')) {
      const analyzed = analyzeHtml(resp.text, resp.finalUrl, resp.status, 0);
      const cleanText = sanitizeExtractedText(analyzed.fullText || analyzed.excerpt || '');
      return {
        url: resp.finalUrl,
        status: resp.status,
        blocked: false,
        title: sanitizeExtractedText(analyzed.title || ''),
        text: cleanText.slice(0, bound),
        truncated: cleanText.length > bound,
      };
    }

    const cleanPlain = sanitizeExtractedText(resp.text);
    return {
      url: resp.finalUrl,
      status: resp.status,
      blocked: false,
      title: '',
      text: cleanPlain.slice(0, bound),
      truncated: cleanPlain.length > bound,
    };
  } finally {
    activeWebOps = Math.max(0, activeWebOps - 1);
  }
}
