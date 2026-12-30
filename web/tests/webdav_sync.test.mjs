import test from 'node:test';
import assert from 'node:assert/strict';
import { parsePropfindXml, syncSaveFilesWithWebDav } from '../js/webdav.js';

const enc = (text) => new TextEncoder().encode(text);
const dec = (bytes) => new TextDecoder().decode(bytes);
const T0 = Date.parse('2026-10-20T10:00:00Z');
const MINUTE = 60_000;

/** A WebDAV server, a browser save slot and its localStorage. */
function setup() {
  const remote = new Map(); // name -> { text, modified }
  const local = new Map();
  const stored = new Map();
  const env = { remote, local, now: T0, failPutOf: null };
  const fetchFn = async (url, { method }) => {
    const name = decodeURIComponent(url.split('/rance10/')[1] || '');
    if (method === 'MKCOL') return { ok: true, status: 201 };
    if (method === 'PROPFIND') {
      const rows = [...remote].map(([file, { text, modified }]) =>
        `<d:response><d:href>/dav/Saves/rance10/${encodeURIComponent(file)}</d:href><d:propstat><d:prop>` +
        `<d:getcontentlength>${enc(text).length}</d:getcontentlength>` +
        `<d:getlastmodified>${new Date(modified).toUTCString()}</d:getlastmodified></d:prop></d:propstat></d:response>`);
      return { ok: true, status: 207, text: async () => `<d:multistatus xmlns:d="DAV:">${rows.join('')}</d:multistatus>` };
    }
    if (method === 'GET') return { ok: true, status: 200, arrayBuffer: async () => enc(remote.get(name).text).buffer };
    if (name === env.failPutOf) return { ok: false, status: 507 };
    return { ok: true, status: 201 };
  };
  env.sync = async (slot = { saveKey: 'xsystem4/rance10', files: local }) => {
    const puts = [];
    const summary = await syncSaveFilesWithWebDav({
      settings: { url: 'https://dav.example.com/dav', remotePath: '/Saves' },
      gameName: 'rance10',
      saveKey: slot.saveKey,
      localFiles: [...slot.files].map(([relPath, { text, modified }]) => ({ relPath, bytes: enc(text), timestampMs: modified })),
      onWriteLocal: async (rel, bytes, ts) => slot.files.set(rel, { text: dec(bytes), modified: ts }),
      fetchFn: async (url, init) => {
        const resp = await fetchFn(url, init);
        if (init.method === 'PUT' && resp.ok) {
          const name = decodeURIComponent(url.split('/rance10/')[1]);
          puts.push(name);
          remote.set(name, { text: dec(init.body), modified: env.now });
        }
        return resp;
      },
      storage: { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) },
    });
    return { ...summary, puts };
  };
  return env;
}

const texts = (files) => Object.fromEntries([...files].map(([name, { text }]) => [name, text]).sort());

test('a change on one side is synced whatever the clocks say', async () => {
  const env = setup();
  env.local.set('a.asd', { text: 'one', modified: T0 });
  assert.equal((await env.sync()).pushed, 1);
  assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, skipped: 1, conflicts: 0, puts: [] });

  // Changed in the browser, whose clock is an hour behind the server.
  env.local.set('a.asd', { text: 'two', modified: T0 - 60 * MINUTE });
  assert.deepEqual(await env.sync(), { pushed: 1, pulled: 0, skipped: 0, conflicts: 0, puts: ['a.asd'] });
  assert.equal(env.remote.get('a.asd').text, 'two');

  // Changed by another device, whose upload looks older than the local file.
  await env.sync();
  env.remote.set('a.asd', { text: 'three', modified: T0 - 90 * MINUTE });
  assert.equal((await env.sync()).pulled, 1);
  assert.deepEqual(texts(env.local), { 'a.asd': 'three' });
});

for (const [winner, localModified, remoteModified] of [['local', T0 + 9 * MINUTE, T0 + 5 * MINUTE], ['remote', T0 + 5 * MINUTE, T0 + 9 * MINUTE]]) {
  test(`changes on both sides keep both versions (${winner} is newer)`, async () => {
    const env = setup();
    env.local.set('a.asd', { text: 'base', modified: T0 });
    await env.sync();
    await env.sync();
    env.local.set('a.asd', { text: 'local', modified: localModified });
    env.remote.set('a.asd', { text: 'remote', modified: remoteModified });

    assert.equal((await env.sync()).conflicts, 1);
    assert.equal(env.local.get('a.asd').text, winner);
    assert.equal(env.remote.get('a.asd').text, winner);
    const copies = [...env.local.keys()].filter((name) => name !== 'a.asd');
    assert.equal(copies.length, 1);
    assert.match(copies[0], /^a\.conflict-\d{8}-\d{6}\.asd$/);
    assert.equal(env.local.get(copies[0]).text, winner === 'local' ? 'remote' : 'local');

    // The copy stays on this device and the conflict is not reported again.
    const next = await env.sync();
    assert.deepEqual([next.conflicts, next.puts], [0, []]);
    assert.deepEqual([...env.remote.keys()], ['a.asd']);
  });
}

test('the first sync of two different saves keeps both, of two equal ones transfers nothing', async () => {
  const env = setup();
  env.local.set('same.asd', { text: 'x', modified: T0 + MINUTE });
  env.remote.set('same.asd', { text: 'x', modified: T0 });
  env.local.set('other.asd', { text: 'local', modified: T0 + MINUTE });
  env.remote.set('other.asd', { text: 'remote', modified: T0 });
  assert.deepEqual(await env.sync(), { pushed: 1, pulled: 0, skipped: 1, conflicts: 1, puts: ['other.asd'] });
  assert.ok(Object.values(texts(env.local)).includes('remote'));
});

test('a second save slot of the same game does not overwrite the progress synced from the first', async () => {
  const env = setup();
  env.local.set('a.asd', { text: 'first slot', modified: T0 });
  await env.sync();
  const files = new Map([['a.asd', { text: 'older slot', modified: T0 - 60 * MINUTE }]]);
  const second = { saveKey: 'xsystem4/.launch-entries/rance10/0123', files };
  assert.equal((await env.sync(second)).conflicts, 1);
  assert.equal(env.remote.get('a.asd').text, 'first slot');
  assert.deepEqual(Object.values(texts(files)).sort(), ['first slot', 'older slot']);
  assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, skipped: 1, conflicts: 0, puts: [] });
});

test('files that other clients keep to themselves are not synced', async () => {
  const env = setup();
  for (const name of ['.alicehub-0123.part', '.alicehub-0123.bak', 'a.conflict-20260101-000000.asd', 'a.asd.webdav.tmp', 'crash.log']) {
    env.remote.set(name, { text: 'r', modified: T0 });
    env.local.set(`l-${name}`.replace('l-.', '.l'), { text: 'l', modified: T0 });
  }
  env.local.delete('l-crash.log');
  assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, skipped: 0, conflicts: 0, puts: [] });
});

test('a failed sync remembers the files it already synced', async () => {
  const env = setup();
  env.local.set('a.asd', { text: 'a', modified: T0 });
  env.local.set('b.asd', { text: 'b', modified: T0 });
  env.failPutOf = 'b.asd';
  await assert.rejects(env.sync(), /PUT failed \(507\): b\.asd/);
  env.failPutOf = null;
  env.local.set('a.asd', { text: 'a2', modified: T0 - MINUTE });
  assert.deepEqual(await env.sync(), { pushed: 2, pulled: 0, skipped: 0, conflicts: 0, puts: ['a.asd', 'b.asd'] });
});

test('XML entities in hrefs are decoded exactly once', () => {
  const xml = '<d:response><d:href>/dav/R&amp;amp;D &#x26; &#20848;.asd</d:href></d:response>';
  assert.equal(parsePropfindXml(xml, '/dav')[0].relativePath, 'R&amp;D & 兰.asd');
});
