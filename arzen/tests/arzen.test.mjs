import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

// Point DB to isolated temp dir BEFORE importing server modules
const TEST_TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'arzen-unit-'));
process.env.ARZEN_DB_PATH = path.join(TEST_TMP, 'test.db');

const { addMessage, closeDb, createConversation, deleteConversation, getMessages } = await import('../server/db.mjs');
const { doctorMemories, getAgent, getEccRuleDigest, listAgents, resolveTaskRouting } = await import('../server/ecc.mjs');
const { listWorkspaceFiles, readWorkspaceFile, resolveSafePath, searchWorkspaceCode, validateWorkspaceRootCandidate, writeWorkspaceFile } = await import('../server/files.mjs');
const { createThinkTagSplitter } = await import('../server/ollama.mjs');
const { analyzeHtml, auditLocalHtml, isPrivateIp, validatePublicUrl } = await import('../server/seo.mjs');
const { executeArzenTool } = await import('../server/tools.mjs');
const { fetchWebPage, parseDuckDuckGoHtml } = await import('../server/web.mjs');

test.after(() => {
  closeDb();
  try { fs.rmSync(TEST_TMP, { recursive: true, force: true }); } catch {}
});

test('files: enforces workspace boundaries, allows ..env, blocks .GIT and protected Arzen paths', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'arzen-files-'));
  try {
    assert.throws(() => resolveSafePath(tmp, '../outside.txt'), /outside workspace/i);
    const dotEnvRes = resolveSafePath(tmp, '..env');
    assert.equal(dotEnvRes.rel, '..env');

    assert.throws(() => writeWorkspaceFile(tmp, '.GIT/hooks/pre-commit', 'evil'), /refusing/i);
    assert.throws(() => validateWorkspaceRootCandidate('C:\\'), /drive root/i);

    const wr = writeWorkspaceFile(tmp, 'src/hello.ts', 'export const arzen = "ZENSTRO";\n');
    assert.equal(wr.created, true);

    const list = listWorkspaceFiles(tmp, '.');
    assert.ok(list.some((e) => e.name === 'src' && e.type === 'dir'));

    const read = readWorkspaceFile(tmp, 'src/hello.ts', 1, 10);
    assert.equal(read.truncated, false);
    assert.match(read.content, /ZENSTRO/);

    const truncRead = readWorkspaceFile(tmp, 'src/hello.ts', 1, 1);
    assert.equal(truncRead.truncated, true);

    const multi = Array.from({ length: 10 }, (_, i) => `line ${i + 1}`).join('\n');
    writeWorkspaceFile(tmp, 'src/lines.txt', multi);
    const partial = readWorkspaceFile(tmp, 'src/lines.txt', 1, 3);
    assert.equal(partial.truncated, true);

    const hits = await searchWorkspaceCode(tmp, 'ZENSTRO', '.');
    assert.equal(hits.length, 1);
    assert.equal(hits[0].path, 'src/hello.ts');
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test('seo: blocks IPv4, IPv4-mapped IPv6, private IPv6, and non-80/443 ports', async () => {
  assert.equal(isPrivateIp('::ffff:7f00:1'), true);
  assert.equal(isPrivateIp('::ffff:0:7f00:1'), true);
  assert.equal(isPrivateIp('::ffff:169.254.169.254'), true);
  assert.equal(isPrivateIp('64:ff9b:1::1'), true);
  assert.equal(isPrivateIp('fe80::1'), true);
  assert.equal(isPrivateIp('fc00::1'), true);
  assert.equal(isPrivateIp('8.8.8.8'), false);

  await assert.rejects(() => validatePublicUrl('file:///etc/passwd'), /Only http/i);
  await assert.rejects(() => validatePublicUrl('https://user:pass@example.com/'), /credentials/i);
  await assert.rejects(() => validatePublicUrl('http://127.0.0.1:4200'), /Blocked/i);
  await assert.rejects(() => validatePublicUrl('http://[::ffff:127.0.0.1]/'), /Blocked/i);
  await assert.rejects(() => validatePublicUrl('http://169.254.169.254/latest'), /Blocked/i);
  await assert.rejects(() => validatePublicUrl('https://example.com:8080/'), /Blocked/i);

  const parsedText = analyzeHtml(
    '<div hidden>secret</div><template>t</template><p style="display:none">hid</p><p>Visible</p>',
    'https://example.com/',
    200,
    1
  );
  assert.equal(parsedText.fullText, 'Visible');

  const html = `<!doctype html><html><head>
    <title>ZENSTRO Engineering</title>
    <meta name="description" content="Custom SaaS, AI automation workflows, and rapid MVP sprints by ZENSTRO." />
    <link rel="canonical" href="https://zenstro.in/" />
    <script type="application/ld+json">{"@type":"Organization"}</script>
  </head><body>
    <h1>Build Fast with ZENSTRO</h1>
    <img src="/logo.png" alt="ZENSTRO" /><img src="/hero.png" />
    <a href="/contact">Contact</a>
  </body></html>`;

  const parsed = analyzeHtml(html, 'https://zenstro.in/', 200, 42);
  assert.equal(parsed.title, 'ZENSTRO Engineering');
  assert.equal(parsed.h1s[0], 'Build Fast with ZENSTRO');
  assert.equal(parsed.hasStructuredData, true);
  assert.equal(parsed.imagesCount, 2);
  assert.equal(parsed.missingAltCount, 1);
  assert.equal(parsed.links.length, 1);
});

test('ollama: createThinkTagSplitter handles split <think> and </think> across chunks', () => {
  let out = '';
  let think = '';
  const splitter = createThinkTagSplitter((t) => (out += t), (t) => (think += t));
  splitter.push('Hi <thi');
  splitter.push('nk>plan');
  splitter.push(' step</th');
  splitter.push('ink>Answer');
  splitter.push(' x<y<thi');
  splitter.push('nk>h</think>!');
  splitter.flush();
  assert.equal(think, 'plan steph');
  assert.equal(out, 'Hi Answer x<y!');
});

test('ecc: routes coding prompts with URLs to coding and casual greetings to arzen-core', () => {
  const agents = listAgents();
  assert.ok(agents.length >= 10);
  assert.equal(getAgent('arzen-core').id, 'arzen-core');

  const doc = doctorMemories();
  assert.equal(doc.available, true);
  assert.equal(doc.ok, true);

  const casual = resolveTaskRouting({ requestedAgentId: 'ecc-auto', message: 'aur bhai' });
  assert.equal(casual.agent.id, 'arzen-core');
  assert.equal(casual.isTechnical, false);

  // Word-boundary checks: casual English & non-web CLI must NOT trigger web/SEO/code false positives
  const casualEng = resolveTaskRouting({ requestedAgentId: 'ecc-auto', message: 'quick question, what happened?' });
  assert.equal(casualEng.agent.id, 'arzen-core');
  assert.equal(casualEng.isTechnical, false);
  assert.equal(casualEng.seoPaired, false);

  const cliBuild = resolveTaskRouting({ requestedAgentId: 'ecc-auto', message: 'Build a Python CLI tool for CSV parsing' });
  assert.equal(cliBuild.agent.id, 'code-reviewer');
  assert.equal(cliBuild.seoPaired, false);

  const codingWithUrl = resolveTaskRouting({
    requestedAgentId: 'ecc-auto',
    message: 'Write a TypeScript fetch wrapper for https://api.example.com with tests',
  });
  assert.equal(codingWithUrl.isTechnical, true);
  assert.notEqual(codingWithUrl.agent.id, 'zenstro-seo');
  assert.ok(codingWithUrl.ruleCategories.includes('coding-style'));

  const seoTask = resolveTaskRouting({
    requestedAgentId: 'ecc-auto',
    message: 'Check meta description and sitemap SEO for https://zenstro.in',
  });
  assert.equal(seoTask.agent.id, 'zenstro-seo');
  assert.equal(seoTask.seoPaired, true);

  const hybridWebSeo = resolveTaskRouting({
    requestedAgentId: 'ecc-auto',
    message: 'Build a landing page website and optimize SEO and sitemap',
  });
  assert.equal(hybridWebSeo.agent.id, 'code-reviewer');
  assert.equal(hybridWebSeo.seoPaired, true);
  assert.ok(hybridWebSeo.ruleCategories.includes('coding-style'));
  assert.ok(hybridWebSeo.ruleCategories.includes('openseo'));

  const webBuild = resolveTaskRouting({
    requestedAgentId: 'ecc-auto',
    message: 'Create a landing page website for ZENSTRO',
  });
  assert.equal(webBuild.seoPaired, true);
  assert.ok(webBuild.ruleCategories.includes('openseo'));
  assert.ok(webBuild.ruleCategories.includes('coding-style'));

  // Ensure web-design digest strips YAML frontmatter globs and yields real rules
  const webDesignDigest = getEccRuleDigest(['web-design']);
  assert.ok(!webDesignDigest.includes('**/*.css'));
  assert.ok(webDesignDigest.length > 30);

  const localAudit = auditLocalHtml('<html><body><p>hi</p></body></html>', 'https://zenstro.in/');
  assert.ok(localAudit.score < 100);
  assert.ok(localAudit.issues.some((i) => i.code === 'missing-title'));

  // Bare CSR shell must still report <head> SEO errors (not 94/100)
  const bareShell = auditLocalHtml('<!doctype html><html><head></head><body><div id="root"></div><script type="module" src="/src/main.tsx"></script></body></html>');
  assert.ok(bareShell.issues.some((i) => i.code === 'missing-title'));
  assert.ok(bareShell.issues.some((i) => i.code === 'missing-meta-description'));
  assert.ok(bareShell.score < 80);

  assert.equal(fs.existsSync(path.resolve('public/zenstro-logo.png')), true);
  assert.equal(fs.existsSync(path.resolve('public/favicon.png')), true);
  assert.equal(fs.existsSync(path.resolve('public/arzen.ico')), true);
});

test('tools: rejects malformed arguments safely and runs seo_audit_html', async () => {
  await assert.rejects(() => executeArzenTool('write_file', 'null', { workspacePath: TEST_TMP }), /expected JSON object/i);
  await assert.rejects(() => executeArzenTool('write_file', { path: 'a.txt' }, { workspacePath: TEST_TMP }), /string content/i);
  await assert.rejects(() => executeArzenTool('read_file', {}, { workspacePath: TEST_TMP }), /non-empty path/i);
  await assert.rejects(() => executeArzenTool('web_search', {}, { workspacePath: TEST_TMP }), /requires a query/i);
  await assert.rejects(() => fetchWebPage('http://127.0.0.1:4200'), /Blocked/i);

  const ddgHtml = `<div class="result"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fzenstro.in%2F">ZENSTRO</a><a class="result__snippet">Digital engineering studio</a></div>`;
  const parsed = parseDuckDuckGoHtml(ddgHtml, 5);
  assert.equal(parsed.length, 1);
  assert.equal(parsed[0].url, 'https://zenstro.in/');
  assert.equal(parsed[0].title, 'ZENSTRO');

  const ddgSecurityHtml = `
    <div class="result"><a class="result__a" href="https://html.duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2F%2520">Ex</a></div>
    <div class="result"><a class="result__a" href="http://127.0.0.1:4200/">Local</a></div>
  `;
  const parsedSafe = parseDuckDuckGoHtml(ddgSecurityHtml, 5);
  assert.equal(parsedSafe.length, 1);
  assert.equal(parsedSafe[0].url, 'https://example.com/%20');

  writeWorkspaceFile(TEST_TMP, 'page.html', '<html>\r\n<head>\r\n<title>Old Long Title</title>\r\n</head>\r\n<body><h1>ZENSTRO</h1><p>hi</p><p>hi</p></body>\r\n</html>');
  await assert.rejects(() => executeArzenTool('edit_file', { path: 'page.html', target: '', replacement: 'x' }, { workspacePath: TEST_TMP }), /non-empty target/i);
  await assert.rejects(() => executeArzenTool('edit_file', { path: 'page.html', target: '<p>hi</p>', replacement: '<p>yo</p>' }, { workspacePath: TEST_TMP }), /matched 2 locations/i);
  const editRes = await executeArzenTool('edit_file', {
    path: 'page.html',
    target: '<title>Old Long Title</title>',
    replacement: '<title>ZENSTRO Cloud & AI $$1</title>',
  }, { workspacePath: TEST_TMP });
  assert.equal(editRes.replacements, 1);
  const editedRead = await executeArzenTool('read_file', { path: 'page.html', startLine: 1, endLine: 500 }, { workspacePath: TEST_TMP });
  assert.ok(editedRead.content.includes('<title>ZENSTRO Cloud & AI $$1</title>'));

  const res = await executeArzenTool('seo_audit_html', { path: 'page.html' }, { workspacePath: TEST_TMP });
  assert.equal(res.title, 'ZENSTRO Cloud & AI $$1');
  assert.equal(res.h1s[0], 'ZENSTRO');

  const manyLines = Array.from({ length: 150 }, (_, i) => `line-${i + 1}`).join('\n');
  writeWorkspaceFile(TEST_TMP, 'long.txt', manyLines);
  const boundedRead = await executeArzenTool('read_file', { path: 'long.txt', startLine: 1, endLine: 200 }, { workspacePath: TEST_TMP });
  assert.equal(boundedRead.endLine, 100);
  assert.equal(boundedRead.truncated, true);
});

test('git: supports git_status, git_commit, git_push on workspace repo while blocking secrets & arg injection', async () => {
  const bareDir = path.join(TEST_TMP, 'remote.git');
  const repoDir = path.join(TEST_TMP, 'repo');
  fs.mkdirSync(bareDir, { recursive: true });
  fs.mkdirSync(repoDir, { recursive: true });

  execFileSync('git', ['init', '--bare', bareDir], { windowsHide: true });
  execFileSync('git', ['init', '-b', 'main', repoDir], { windowsHide: true });
  execFileSync('git', ['-C', repoDir, 'config', 'user.name', 'Arzen Test'], { windowsHide: true });
  execFileSync('git', ['-C', repoDir, 'config', 'user.email', 'arzen@example.com'], { windowsHide: true });
  execFileSync('git', ['-C', repoDir, 'remote', 'add', 'origin', bareDir], { windowsHide: true });

  fs.writeFileSync(path.join(repoDir, 'services.html'), '<title>Old</title>', 'utf8');
  fs.writeFileSync(path.join(repoDir, '.env'), 'SECRET=123', 'utf8');

  const status1 = await executeArzenTool('git_status', {}, { workspacePath: repoDir });
  assert.equal(status1.branch, 'main');
  assert.equal(status1.clean, false);

  await assert.rejects(
    () => executeArzenTool('git_commit', { message: 'leak', paths: ['.env'] }, { workspacePath: repoDir }),
    /sensitive file/i
  );
  await assert.rejects(
    () => executeArzenTool('git_commit', { message: '-badflag' }, { workspacePath: repoDir }),
    /Invalid commit message/i
  );
  await assert.rejects(
    () => executeArzenTool('git_push', { remote: '-u' }, { workspacePath: repoDir }),
    /Invalid git remote/i
  );

  const commitRes = await executeArzenTool('git_commit', { message: 'Update services title' }, { workspacePath: repoDir });
  assert.equal(commitRes.committed, true);
  assert.deepEqual(commitRes.files, ['services.html']);
  assert.ok(commitRes.hash);

  // .env must still remain untracked (not staged or committed)
  const afterStatus = await executeArzenTool('git_status', {}, { workspacePath: repoDir });
  assert.ok(afterStatus.changes.some((line) => line.includes('.env')));

  const pushRes = await executeArzenTool('git_push', { remote: 'origin', branch: 'main' }, { workspacePath: repoDir });
  assert.equal(pushRes.pushed, true);

  // Also test tracked modification (" M services.html") so leading porcelain space is never stripped
  fs.writeFileSync(path.join(repoDir, 'services.html'), '<title>Updated</title>', 'utf8');
  const modCommit = await executeArzenTool('git_commit', { message: 'Update tracked title' }, { workspacePath: repoDir });
  assert.equal(modCommit.committed, true);
  assert.deepEqual(modCommit.files, ['services.html']);
  const push2 = await executeArzenTool('git_push', { remote: 'origin' }, { workspacePath: repoDir });
  assert.equal(push2.pushed, true);

  const remoteHead = execFileSync('git', ['--git-dir', bareDir, 'rev-parse', '--short', 'refs/heads/main'], { encoding: 'utf8', windowsHide: true }).trim();
  assert.equal(remoteHead, modCommit.hash);
});

test('db: creates conversation, stores and retrieves ordered messages, and deletes cleanly', () => {
  const conv = createConversation({ title: 'unit-test-conv', model: 'qwen3.5:4b' });
  try {
    addMessage({ conversationId: conv.id, role: 'user', content: 'first' });
    addMessage({ conversationId: conv.id, role: 'assistant', content: 'second' });
    const msgs = getMessages(conv.id, 10);
    assert.equal(msgs.length, 2);
    assert.equal(msgs[0].content, 'first');
    assert.equal(msgs[1].content, 'second');
  } finally {
    assert.equal(deleteConversation(conv.id), true);
  }
});

test('http server: enforces token/Origin/Host/Content-Type and auto-shuts down on exit', async () => {
  const port = 4298;
  const isoDb = path.join(TEST_TMP, 'http-test.db');
  const srv = spawn(process.execPath, ['server/index.mjs'], {
    cwd: process.cwd(),
    env: {
      ...process.env,
      ARZEN_PORT: String(port),
      ARZEN_DB_PATH: isoDb,
      ARZEN_SESSION_TOKEN: 'test-token-12345',
      ARZEN_SKIP_WARMUP: '1',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  let exited = false;
  let exitCode = null;
  srv.on('exit', (code) => { exited = true; exitCode = code; });

  try {
    for (let i = 0; i < 25; i++) {
      await new Promise((r) => setTimeout(r, 200));
      try {
        const h = await fetch(`http://127.0.0.1:${port}/api/health`);
        if (h.ok) break;
      } catch {}
    }

    const htmlRes = await fetch(`http://127.0.0.1:${port}/`);
    assert.equal(htmlRes.status, 200);
    assert.equal(htmlRes.headers.get('x-frame-options'), 'DENY');
    assert.equal(htmlRes.headers.get('x-content-type-options'), 'nosniff');
    const html = await htmlRes.text();
    assert.match(html, /meta name="arzen-token" content="test-token-12345"/);
    assert.match(html, /zenstro-logo\.png/);

    // Unauthenticated rejected
    const unauth = await fetch(`http://127.0.0.1:${port}/api/settings`);
    assert.equal(unauth.status, 401);

    // Cross-origin rejected
    const badOrigin = await fetch(`http://127.0.0.1:${port}/api/settings`, {
      method: 'POST',
      headers: {
        Origin: 'https://evil.example',
        'Content-Type': 'application/json',
        'X-Arzen-Token': 'test-token-12345',
      },
      body: '{}',
    });
    assert.equal(badOrigin.status, 403);

    // Non-JSON content type rejected
    const badCt = await fetch(`http://127.0.0.1:${port}/api/settings`, {
      method: 'POST',
      headers: {
        'Content-Type': 'text/plain',
        'X-Arzen-Token': 'test-token-12345',
      },
      body: '{}',
    });
    assert.equal(badCt.status, 415);

    // Authenticated request succeeds
    const okSettings = await fetch(`http://127.0.0.1:${port}/api/settings`, {
      headers: { 'X-Arzen-Token': 'test-token-12345' },
    });
    assert.equal(okSettings.status, 200);

    // Auto-shutdown lifecycle: ping -> bye (reload cancelled) -> bye (stops cleanly)
    await fetch(`http://127.0.0.1:${port}/api/client/ping`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Arzen-Token': 'test-token-12345' },
      body: JSON.stringify({ tabId: 'tab_a1' }),
    });
    await fetch(`http://127.0.0.1:${port}/api/client/bye?token=test-token-12345`, {
      method: 'POST',
      body: JSON.stringify({ tabId: 'tab_a1' }),
    });
    await new Promise((r) => setTimeout(r, 400));
    await fetch(`http://127.0.0.1:${port}/api/client/ping`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Arzen-Token': 'test-token-12345' },
      body: JSON.stringify({ tabId: 'tab_a2' }),
    });
    await new Promise((r) => setTimeout(r, 4300));
    assert.equal(exited, false);

    await fetch(`http://127.0.0.1:${port}/api/client/bye?token=test-token-12345`, {
      method: 'POST',
      body: JSON.stringify({ tabId: 'tab_a2' }),
    });
    for (let i = 0; i < 25; i++) {
      if (exited) break;
      await new Promise((r) => setTimeout(r, 250));
    }
    assert.equal(exited, true);
    assert.equal(exitCode, 0);
  } finally {
    if (!exited) srv.kill();
  }
});
