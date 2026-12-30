/**
 * Local OpenSEO Engine (DNS-pinned SSRF-hardened fetcher, streaming HTML analyzer).
 */
import dns from 'node:dns/promises';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import { Parser } from 'htmlparser2';

const USER_AGENT = 'Arzen-OpenSEO/1.0 (+https://zenstro.in)';
const FETCH_TIMEOUT_MS = 10_000;
const MAX_RESPONSE_BYTES = 2_000_000;
const MAX_META_BYTES = 512_000;
const MAX_REDIRECTS = 3;
const MAX_EXTRACTED_LINKS = 500;
const MAX_EXTRACTED_IMAGES = 500;

let activeAudits = 0;
const MAX_CONCURRENT_AUDITS = 2;

const BLOCKED_HOSTS = new Set([
  'localhost',
  'metadata.google.internal',
  'metadata',
  '169.254.169.254',
  '100.100.100.200',
]);
const BLOCKED_HOST_SUFFIXES = ['.localhost', '.local', '.localdomain', '.internal', '.home.arpa'];

const TRACKING_PARAMS = new Set([
  '_pos', '_sid', '_ss', '_kx', 'srsltid', 'fbclid', 'gclid',
  'gbraid', 'wbraid', 'dclid', 'msclkid', 'mc_cid', 'mc_eid',
]);

const SKIPPED_LINK_PROTOCOLS = /^(javascript:|mailto:|tel:|#)/i;
const NON_CONTENT_TAGS = new Set(['script', 'style', 'noscript', 'svg', 'template']);
const HEADING_LEVELS = { h1: 1, h2: 2, h3: 3, h4: 4, h5: 5, h6: 6 };
const APP_ROOT_IDS = new Set(['root', 'app', '__next', '__nuxt']);
const BLOCK_TAGS = new Set([
  'address', 'article', 'aside', 'blockquote', 'br', 'caption', 'dd', 'details',
  'dialog', 'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer',
  'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr', 'li',
  'main', 'nav', 'ol', 'p', 'pre', 'section', 'summary', 'table', 'td', 'th', 'tr', 'ul',
]);

const SPACELESS_SCRIPT = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]/u;
const wordSegmenter = new Intl.Segmenter(undefined, { granularity: 'word' });

function normalizeHost(hostname) {
  let host = hostname.toLowerCase().trim();
  if (host.startsWith('[') && host.endsWith(']')) host = host.slice(1, -1);
  if (host.includes('%')) host = host.split('%', 1)[0];
  host = host.replace(/\.+$/, '');
  return host;
}

function isPrivateIpv4(ip) {
  const parts = ip.split('.').map(Number);
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return false;
  const [a, b] = parts;
  return (
    a === 10 || a === 127 || a === 0 ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 100 && b >= 64 && b <= 127) ||
    (a === 198 && (b === 18 || b === 19)) ||
    a >= 224
  );
}

function expandIpv6ToHextets(ip) {
  const host = normalizeHost(ip);
  let work = host;
  const lastColon = work.lastIndexOf(':');
  const tail = lastColon >= 0 ? work.slice(lastColon + 1) : '';
  if (tail.includes('.')) {
    const octets = tail.split('.').map(Number);
    if (octets.length !== 4 || octets.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return null;
    const h1 = ((octets[0] << 8) | octets[1]).toString(16);
    const h2 = ((octets[2] << 8) | octets[3]).toString(16);
    work = `${work.slice(0, lastColon + 1)}${h1}:${h2}`;
  }

  const halves = work.split('::');
  if (halves.length > 2) return null;
  const left = halves[0] ? halves[0].split(':').filter(Boolean) : [];
  const right = halves[1] ? halves[1].split(':').filter(Boolean) : [];
  const missing = halves.length === 2 ? 8 - (left.length + right.length) : 0;
  if (missing < 0) return null;
  const full = [...left, ...Array(missing).fill('0'), ...right];
  if (full.length !== 8) return null;
  const nums = full.map((h) => Number.parseInt(h, 16));
  if (nums.some((n) => !Number.isInteger(n) || n < 0 || n > 0xffff)) return null;
  return nums;
}

export function isPrivateIp(ip) {
  const host = normalizeHost(ip);
  if (net.isIPv4(host)) return isPrivateIpv4(host);
  if (net.isIPv6(host)) {
    const h = expandIpv6ToHextets(host);
    if (!h) return true;
    // ::/96 (unspecified ::, loopback ::1, IPv4-compatible)
    if (h[0] === 0 && h[1] === 0 && h[2] === 0 && h[3] === 0 && h[4] === 0 && h[5] === 0) return true;
    // ::ffff:0:0/96 IPv4-mapped IPv6 and ::ffff:0:0:0/96 IPv4-translated
    if (h[0] === 0 && h[1] === 0 && h[2] === 0 && h[3] === 0 && ((h[4] === 0 && h[5] === 0xffff) || (h[4] === 0xffff && h[5] === 0))) {
      const v4 = `${(h[6] >> 8) & 0xff}.${h[6] & 0xff}.${(h[7] >> 8) & 0xff}.${h[7] & 0xff}`;
      return isPrivateIpv4(v4);
    }
    // 64:ff9b::/96 & 64:ff9b:1::/48 NAT64
    if (h[0] === 0x0064 && h[1] === 0xff9b) return true;
    // fc00::/7 Unique local
    if ((h[0] & 0xfe00) === 0xfc00) return true;
    // fe80::/10 Link-local
    if ((h[0] & 0xffc0) === 0xfe80) return true;
    // ff00::/8 Multicast
    if ((h[0] & 0xff00) === 0xff00) return true;
    // 2001::/32 Teredo & 2002::/16 6to4
    if ((h[0] === 0x2001 && h[1] === 0x0000) || h[0] === 0x2002) return true;
    return false;
  }
  return false;
}

export async function validatePublicUrl(rawUrl, { resolveDns = true } = {}) {
  let urlStr = String(rawUrl || '').trim();
  if (!urlStr) throw new Error('URL is required');
  if (urlStr.length > 2048) throw new Error('URL exceeds maximum length');

  // Reject explicit non-HTTP(S) schemes before prepending https://
  if (/^[a-z][a-z0-9+.-]*:/i.test(urlStr) && !/^https?:\/\//i.test(urlStr)) {
    throw new Error('Only http:// and https:// URLs are supported');
  }
  if (!/^https?:\/\//i.test(urlStr)) urlStr = `https://${urlStr}`;

  const parsed = new URL(urlStr);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('Only http:// and https:// URLs are supported');
  }
  if (parsed.username || parsed.password) {
    throw new Error('Blocked URL containing embedded credentials');
  }
  if (parsed.port && parsed.port !== '80' && parsed.port !== '443') {
    throw new Error('Blocked non-standard port (only 80/443 allowed)');
  }
  const host = normalizeHost(parsed.hostname);
  if (!host || BLOCKED_HOSTS.has(host) || BLOCKED_HOST_SUFFIXES.some((s) => host.endsWith(s))) {
    throw new Error('Blocked internal/local host');
  }
  if (net.isIP(host)) {
    if (isPrivateIp(host)) throw new Error('Blocked private IP address');
    return parsed.toString();
  }
  if (!resolveDns) return parsed.toString();

  let records;
  try {
    records = await dns.lookup(host, { all: true });
  } catch {
    throw new Error(`Could not resolve public host: ${host}`);
  }
  if (!records || records.length === 0) {
    throw new Error(`No DNS records found for host: ${host}`);
  }
  for (const r of records) {
    if (isPrivateIp(r.address)) {
      throw new Error('Blocked host resolving to private network address');
    }
  }
  return parsed.toString();
}

async function resolvePinnedTarget(rawUrl) {
  const validUrl = await validatePublicUrl(rawUrl, { resolveDns: true });
  const parsed = new URL(validUrl);
  const host = normalizeHost(parsed.hostname);
  if (net.isIP(host)) {
    return { validUrl, address: host, family: net.isIP(host) };
  }
  const records = await dns.lookup(host, { all: true });
  if (!records?.length || records.some((r) => isPrivateIp(r.address))) {
    throw new Error('Blocked host resolving to private network address');
  }
  const picked = records.find((r) => r.family === 4) || records[0];
  return { validUrl, address: picked.address, family: picked.family };
}

export function normalizeUrl(url, base) {
  try {
    const parsed = new URL(url, base);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    parsed.hash = '';
    for (const key of Array.from(parsed.searchParams.keys())) {
      if (TRACKING_PARAMS.has(key) || key.startsWith('utm_')) {
        parsed.searchParams.delete(key);
      }
    }
    parsed.searchParams.sort();
    parsed.hostname = parsed.hostname.toLowerCase();
    return parsed.toString();
  } catch {
    return null;
  }
}

function isSameOrigin(a, b) {
  try {
    const ua = new URL(a);
    const ub = new URL(b);
    if (ua.protocol !== ub.protocol) return false;
    const pa = ua.port || (ua.protocol === 'https:' ? '443' : '80');
    const pb = ub.port || (ub.protocol === 'https:' ? '443' : '80');
    if (pa !== pb) return false;
    const ha = ua.hostname.toLowerCase().replace(/^www\./, '');
    const hb = ub.hostname.toLowerCase().replace(/^www\./, '');
    return ha === hb;
  } catch {
    return false;
  }
}

function countWords(text) {
  let count = 0;
  for (const token of text.split(/\s+/)) {
    if (!token) continue;
    if (!SPACELESS_SCRIPT.test(token)) {
      count += 1;
      continue;
    }
    for (const seg of wordSegmenter.segment(token)) {
      if (seg.isWordLike) count += 1;
    }
  }
  return count;
}

export function analyzeHtml(html, pageUrl, statusCode, responseTimeMs) {
  let title = null;
  let titleDepth = 0;
  let titleDone = false;
  let noscriptDepth = 0;
  let metaDescription = null;
  let canonical = null;
  let robotsMeta = null;
  let ogTitle = null;
  let ogDescription = null;
  let ogImage = null;
  let hasStructuredData = false;
  let hasAppRoot = false;
  let hasExecutableScript = false;
  const hreflangTags = [];
  const h1s = [];
  const headingOrder = [];
  let openH1 = null;
  const images = [];
  const linksByTarget = new Map();
  let openAnchor = null;

  let suppressDepth = 0;
  const hiddenTagStack = [];
  let bodyDepth = 0;
  let headDepth = 0;
  let sawBody = false;
  const bodyParts = [];
  const fallbackParts = [];

  const addVisibleText = (t) => {
    if (suppressDepth > 0) return;
    if (bodyDepth > 0) bodyParts.push(t);
    else if (headDepth === 0) fallbackParts.push(t);
  };

  const closeAnchor = () => {
    if (!openAnchor) return;
    const { href, rel, text } = openAnchor;
    openAnchor = null;
    if (linksByTarget.size >= MAX_EXTRACTED_LINKS) return;
    const resolved = normalizeUrl(href, pageUrl);
    if (!resolved || linksByTarget.has(resolved)) return;
    const anchor = text.join('').replace(/\s+/g, ' ').trim().slice(0, 180);
    linksByTarget.set(resolved, {
      targetUrl: resolved,
      anchor: anchor || null,
      isInternal: isSameOrigin(resolved, pageUrl),
      isNofollow: rel.split(/\s+/).includes('nofollow'),
    });
  };

  const parser = new Parser({
    onopentag(name, attribs) {
      const style = (attribs.style || '').toLowerCase().replace(/\s+/g, '');
      const isHidden =
        NON_CONTENT_TAGS.has(name) ||
        'hidden' in attribs ||
        style.includes('display:none') ||
        style.includes('visibility:hidden');
      hiddenTagStack.push(isHidden);
      if (isHidden) suppressDepth += 1;

      if (name === 'noscript') noscriptDepth += 1;
      if (noscriptDepth > 0) return;
      if (BLOCK_TAGS.has(name)) addVisibleText(' ');
      if (headDepth === 0 && suppressDepth === 0) {
        if (APP_ROOT_IDS.has(attribs.id) || name === 'app-root') hasAppRoot = true;
      }
      switch (name) {
        case 'title':
          if (!titleDone && suppressDepth === 0) {
            titleDepth += 1;
            if (title === null) title = '';
          }
          break;
        case 'head':
          headDepth += 1;
          break;
        case 'body':
          bodyDepth += 1;
          sawBody = true;
          break;
        case 'meta': {
          const content = attribs.content;
          const metaName = attribs.name?.toLowerCase();
          if (metaName === 'description') metaDescription ??= content?.trim() ?? '';
          else if (metaName === 'robots') robotsMeta ??= content ?? null;
          else if (attribs.property === 'og:title') ogTitle ??= content ?? null;
          else if (attribs.property === 'og:description') ogDescription ??= content ?? null;
          else if (attribs.property === 'og:image') ogImage ??= content ?? null;
          break;
        }
        case 'link':
          if (attribs.rel === 'canonical') canonical ??= attribs.href ?? null;
          else if (attribs.rel === 'alternate' && attribs.hreflang) hreflangTags.push(attribs.hreflang);
          break;
        case 'img':
          if (images.length < MAX_EXTRACTED_IMAGES) {
            images.push({ src: attribs.src ?? null, alt: 'alt' in attribs ? attribs.alt : null });
          }
          break;
        case 'script':
          if (['', 'module', 'text/javascript', 'application/javascript'].includes(attribs.type?.toLowerCase() ?? '')) {
            hasExecutableScript = true;
          }
          if (attribs.type === 'application/ld+json') hasStructuredData = true;
          break;
        case 'a': {
          closeAnchor();
          const href = attribs.href;
          if (href && !SKIPPED_LINK_PROTOCOLS.test(href)) {
            openAnchor = { href, rel: attribs.rel?.toLowerCase() ?? '', text: [] };
          }
          break;
        }
      }
      const hl = HEADING_LEVELS[name];
      if (hl !== undefined) {
        headingOrder.push(hl);
        if (hl === 1 && openH1 === null) openH1 = [];
      }
    },
    ontext(text) {
      if (suppressDepth > 0) return;
      if (titleDepth > 0) {
        if (title !== null) title += text;
        return;
      }
      if (openH1) openH1.push(text);
      if (openAnchor) openAnchor.text.push(text);
      addVisibleText(text);
    },
    onclosetag(name) {
      const wasHidden = hiddenTagStack.pop();
      if (wasHidden && suppressDepth > 0) suppressDepth -= 1;
      if (name === 'noscript' && noscriptDepth > 0) {
        noscriptDepth -= 1;
        return;
      }
      if (noscriptDepth > 0) return;
      if (BLOCK_TAGS.has(name)) addVisibleText(' ');
      if (name === 'title' && titleDepth > 0) {
        titleDepth -= 1;
        if (titleDepth === 0) titleDone = true;
      }
      if (name === 'head' && headDepth > 0) headDepth -= 1;
      if (name === 'body' && bodyDepth > 0) bodyDepth -= 1;
      if (name === 'a') closeAnchor();
      if (name === 'h1' && openH1) {
        h1s.push(openH1.join('').trim());
        openH1 = null;
      }
    },
  });

  parser.write(html);
  parser.end();

  const rawText = (sawBody ? bodyParts : fallbackParts).join('');
  const bodyText = rawText.replace(/\s+/g, ' ').trim();
  const wordCount = countWords(bodyText);

  return {
    url: pageUrl,
    statusCode,
    responseTimeMs,
    title: (title ?? '').trim(),
    metaDescription: metaDescription ?? '',
    canonical,
    robotsMeta,
    ogTitle,
    ogDescription,
    ogImage,
    h1s,
    headingOrder,
    wordCount,
    excerpt: bodyText.slice(0, 600),
    fullText: bodyText.slice(0, 8000),
    javascriptShell:
      hasAppRoot && hasExecutableScript && wordCount < 20 && headingOrder.length === 0 && linksByTarget.size === 0 && images.length === 0,
    imagesCount: images.length,
    missingAltCount: images.filter((i) => !i.alt || !i.alt.trim()).length,
    links: Array.from(linksByTarget.values()),
    hasStructuredData,
    hreflangTags,
  };
}

export function reportPageIssues(page) {
  const issues = [];
  const add = (severity, code, message) => issues.push({ severity, code, message, url: page.url });

  if (page.statusCode >= 500) { add('critical', 'server-error', `HTTP ${page.statusCode}`); return issues; }
  if (page.statusCode >= 400) { add('critical', 'broken-page', `HTTP ${page.statusCode}`); return issues; }
  if (page.responseTimeMs > 1500) add('warning', 'slow-response', `Slow response (${page.responseTimeMs} ms)`);
  if (page.robotsMeta && /noindex/i.test(page.robotsMeta)) add('critical', 'noindex', 'Page has noindex meta');

  if (page.javascriptShell) {
    add('warning', 'js-shell', 'Client-side JS shell with <20 SSR words');
  }

  if (!page.title) add('critical', 'missing-title', 'Missing <title> tag');
  else if (page.title.length > 60) add('warning', 'title-too-long', `Title too long (${page.title.length} chars > 60)`);
  else if (page.title.length < 15) add('warning', 'title-too-short', `Title short (${page.title.length} chars)`);

  if (!page.metaDescription) add('critical', 'missing-meta-description', 'Missing meta description');
  else if (page.metaDescription.length > 160) add('warning', 'meta-too-long', `Meta description long (${page.metaDescription.length} chars > 160)`);
  else if (page.metaDescription.length < 70) add('info', 'meta-too-short', `Meta description short (${page.metaDescription.length} chars)`);

  if (!page.canonical) add('warning', 'missing-canonical', 'Missing canonical link tag');
  if (!page.ogTitle || !page.ogDescription) add('info', 'incomplete-og', 'Missing og:title or og:description');
  if (!page.hasStructuredData) add('info', 'missing-schema', 'No JSON-LD structured data detected');

  if (page.javascriptShell) {
    return issues;
  }

  if (page.h1s.length === 0) add('critical', 'missing-h1', 'Missing H1 heading');
  else if (page.h1s.length > 1) add('warning', 'multiple-h1', `Multiple H1 tags (${page.h1s.length})`);

  for (let i = 1; i < page.headingOrder.length; i++) {
    if (page.headingOrder[i] > page.headingOrder[i - 1] + 1) {
      add('info', 'heading-skip', 'Heading hierarchy skips levels (e.g. H1 to H3)');
      break;
    }
  }

  if (page.wordCount < 150) add('warning', 'thin-content', `Thin content (${page.wordCount} words)`);
  if (page.missingAltCount > 0) add('warning', 'missing-alt', `${page.missingAltCount}/${page.imagesCount} images missing alt text`);

  return issues;
}

function pinnedHttpRequest(targetUrl, pinnedAddress, pinnedFamily, headers, timeoutMs, maxBytes) {
  return new Promise((resolve, reject) => {
    const parsed = new URL(targetUrl);
    const mod = parsed.protocol === 'https:' ? https : http;
    let settled = false;

    const req = mod.request(
      parsed,
      {
        method: 'GET',
        agent: false,
        headers,
        timeout: timeoutMs,
        servername: net.isIP(normalizeHost(parsed.hostname)) ? undefined : parsed.hostname,
        lookup: (_host, opts, cb) => {
          if (opts?.all) return cb(null, [{ address: pinnedAddress, family: pinnedFamily }]);
          return cb(null, pinnedAddress, pinnedFamily);
        },
      },
      (res) => {
        const status = res.statusCode || 0;
        const respHeaders = res.headers || {};
        if (status >= 300 && status < 400) {
          res.resume();
          if (!settled) {
            settled = true;
            resolve({ status, headers: respHeaders, text: '' });
          }
          return;
        }
        const chunks = [];
        let bytes = 0;
        res.on('data', (chunk) => {
          bytes += chunk.length;
          if (bytes <= maxBytes) {
            chunks.push(chunk);
          } else {
            res.destroy();
          }
        });
        res.on('end', () => {
          if (!settled) {
            settled = true;
            resolve({ status, headers: respHeaders, text: Buffer.concat(chunks).toString('utf8') });
          }
        });
        res.on('close', () => {
          if (!settled) {
            settled = true;
            resolve({ status, headers: respHeaders, text: Buffer.concat(chunks).toString('utf8') });
          }
        });
        res.on('error', (err) => {
          if (!settled) { settled = true; reject(err); }
        });
      },
    );

    req.on('timeout', () => {
      req.destroy(new Error('Request timed out'));
    });
    req.on('error', (err) => {
      if (!settled) { settled = true; reject(err); }
    });
    req.end();
  });
}

export async function safePublicFetch(
  initialUrl,
  acceptHeader,
  timeoutMs = FETCH_TIMEOUT_MS,
  {
    userAgent = USER_AGENT,
    maxBytes = MAX_RESPONSE_BYTES,
    allowedContentTypes = null,
    extraHeaders = {},
  } = {},
) {
  let current = initialUrl;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
    const { validUrl, address, family } = await resolvePinnedTarget(current);
    const resp = await pinnedHttpRequest(
      validUrl,
      address,
      family,
      { 'user-agent': userAgent, accept: acceptHeader, ...extraHeaders },
      timeoutMs,
      maxBytes,
    );
    if (resp.status >= 300 && resp.status < 400) {
      const loc = resp.headers.location;
      if (!loc) return { status: resp.status, ok: false, headers: resp.headers, text: '', finalUrl: validUrl };
      current = new URL(loc, validUrl).toString();
      continue;
    }
    const ct = String(resp.headers['content-type'] || '').toLowerCase();
    if (allowedContentTypes && ct && !allowedContentTypes.some((prefix) => ct.includes(prefix))) {
      return {
        status: resp.status,
        ok: resp.status >= 200 && resp.status < 300,
        headers: resp.headers,
        text: '',
        finalUrl: validUrl,
        unsupportedContentType: ct,
      };
    }
    return {
      status: resp.status,
      ok: resp.status >= 200 && resp.status < 300,
      headers: resp.headers,
      text: resp.text,
      finalUrl: validUrl,
    };
  }
  throw new Error('Too many redirects');
}

async function fetchPage(url) {
  const start = Date.now();
  const resp = await safePublicFetch(
    url,
    'text/html,application/xhtml+xml,*/*',
    FETCH_TIMEOUT_MS,
    { maxBytes: MAX_RESPONSE_BYTES },
  );
  const responseTimeMs = Date.now() - start;
  const contentType = String(resp.headers['content-type'] || '').toLowerCase();
  if (!contentType.includes('text/html') && !contentType.includes('application/xhtml')) {
    return {
      url: resp.finalUrl,
      statusCode: resp.status,
      responseTimeMs,
      isHtml: false,
      title: '',
      metaDescription: '',
      h1s: [],
      headingOrder: [],
      wordCount: 0,
      imagesCount: 0,
      missingAltCount: 0,
      links: [],
      hasStructuredData: false,
      hreflangTags: [],
    };
  }
  return { ...analyzeHtml(resp.text, resp.finalUrl, resp.status, responseTimeMs), isHtml: true };
}

async function checkSiteMeta(origin) {
  const result = { robotsTxt: false, sitemapXml: false };
  try {
    const r = await safePublicFetch(`${origin}/robots.txt`, 'text/plain,*/*', 4000, { maxBytes: MAX_META_BYTES });
    if (r.ok) result.robotsTxt = r.text.toLowerCase().includes('user-agent');
  } catch {}
  try {
    const s = await safePublicFetch(`${origin}/sitemap.xml`, 'application/xml,text/xml,*/*', 4000, { maxBytes: MAX_META_BYTES });
    if (s.ok) result.sitemapXml = s.text.includes('<urlset') || s.text.includes('<sitemapindex');
  } catch {}
  return result;
}

export function auditLocalHtml(html, pageUrl = 'https://example.com/') {
  const analyzed = analyzeHtml(String(html || ''), pageUrl, 200, 1);
  const issues = reportPageIssues(analyzed);
  let penalty = 0;
  for (const iss of issues) {
    if (iss.severity === 'critical') penalty += 14;
    else if (iss.severity === 'warning') penalty += 6;
    else penalty += 2;
  }
  const score = Math.max(0, Math.min(100, 100 - penalty));
  return {
    url: analyzed.url,
    score,
    title: analyzed.title,
    metaDescription: analyzed.metaDescription,
    h1s: analyzed.h1s,
    canonical: analyzed.canonical,
    wordCount: analyzed.wordCount,
    hasStructuredData: analyzed.hasStructuredData,
    ogComplete: Boolean(analyzed.ogTitle && analyzed.ogDescription),
    missingAltCount: analyzed.missingAltCount,
    issues,
  };
}

export async function runSeoAudit(rawUrl, maxPages = 5) {
  if (activeAudits >= MAX_CONCURRENT_AUDITS) {
    throw new Error('Too many concurrent SEO audits; wait a moment and retry');
  }
  activeAudits += 1;
  try {
    const startUrl = await validatePublicUrl(rawUrl);
    const limit = Math.min(Math.max(Math.trunc(Number(maxPages) || 1), 1), 12);
    const origin = new URL(startUrl).origin;

    const visited = new Set();
    const queue = [normalizeUrl(startUrl) || startUrl];
    const pages = [];
    const allIssues = [];

    const siteMetaPromise = checkSiteMeta(origin);

    while (queue.length > 0 && pages.length < limit) {
      const batch = [];
      while (queue.length > 0 && batch.length < 3 && pages.length + batch.length < limit) {
        const next = queue.shift();
        if (next && !visited.has(next)) {
          visited.add(next);
          batch.push(next);
        }
      }
      if (batch.length === 0) break;

      const results = await Promise.allSettled(batch.map((u) => fetchPage(u)));
      for (let i = 0; i < results.length; i++) {
        const target = batch[i];
        const res = results[i];
        if (res.status === 'rejected') {
          allIssues.push({ severity: 'critical', code: 'fetch-failed', message: res.reason?.message || 'Fetch failed', url: target });
          continue;
        }
        const page = res.value;
        const issues = reportPageIssues(page);
        allIssues.push(...issues);

        const internalLinks = page.links
          .filter((l) => l.isInternal && isSameOrigin(l.targetUrl, startUrl))
          .map((l) => l.targetUrl);
        for (const link of internalLinks) {
          if (!visited.has(link) && !queue.includes(link) && queue.length < limit * 3) {
            queue.push(link);
          }
        }

        pages.push({
          url: page.url,
          statusCode: page.statusCode,
          responseTimeMs: page.responseTimeMs,
          title: page.title,
          metaDescription: page.metaDescription,
          canonical: page.canonical,
          h1Count: page.h1s.length,
          h1: page.h1s[0] || '',
          wordCount: page.wordCount,
          imagesCount: page.imagesCount,
          missingAltCount: page.missingAltCount,
          internalLinksCount: internalLinks.length,
          externalLinksCount: page.links.length - internalLinks.length,
          hasStructuredData: page.hasStructuredData,
          ogComplete: Boolean(page.ogTitle && page.ogDescription),
          excerpt: page.excerpt,
          issuesCount: issues.length,
        });
      }
    }

    const siteMeta = await siteMetaPromise;
    if (!siteMeta.robotsTxt) allIssues.push({ severity: 'info', code: 'missing-robots', message: 'robots.txt not found', url: origin });
    if (!siteMeta.sitemapXml) allIssues.push({ severity: 'warning', code: 'missing-sitemap', message: 'sitemap.xml not found', url: origin });

    let penalty = 0;
    for (const iss of allIssues) {
      if (iss.severity === 'critical') penalty += 14;
      else if (iss.severity === 'warning') penalty += 6;
      else penalty += 2;
    }
    const normalizedPenalty = pages.length > 0 ? Math.round(penalty / Math.max(1, Math.sqrt(pages.length))) : penalty;
    const score = Math.max(0, Math.min(100, 100 - normalizedPenalty));

    return {
      targetUrl: startUrl,
      score,
      siteMeta,
      pagesAudited: pages.length,
      issues: allIssues,
      pages,
    };
  } finally {
    activeAudits = Math.max(0, activeAudits - 1);
  }
}
