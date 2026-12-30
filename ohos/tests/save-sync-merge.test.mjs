// Run with node --test ohos/tests/save-sync-merge.test.mjs (Node 22.13+).
// Exercise the ArkTS implementation on real temporary trees, substituting only OS bindings.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import * as nodeFs from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';
import vm from 'node:vm';

const source = nodeFs.readFileSync(new URL('../entry/src/main/ets/services/SaveSyncMerge.ets', import.meta.url), 'utf8');
const script = new vm.Script(stripTypeScriptTypes(
  source.replace(/^import [^;]*;$/gm, '').replace(/^export /gm, '')) + '\nthis.SaveSyncMerge = SaveSyncMerge;');
const T0 = Date.parse('2026-10-20T10:00:00Z');
const MINUTE = 60_000;

const fs = {
  OpenMode: { READ_ONLY: nodeFs.constants.O_RDONLY, READ_WRITE: nodeFs.constants.O_RDWR,
    CREATE: nodeFs.constants.O_CREAT, TRUNC: nodeFs.constants.O_TRUNC },
  openSync: (path, mode) => ({ fd: nodeFs.openSync(path, mode) }),
  closeSync: nodeFs.closeSync,
  readSync: (fd, buffer) => nodeFs.readSync(fd, new Uint8Array(buffer)),
  writeSync: (fd, buffer) => nodeFs.writeSync(fd, new Uint8Array(buffer)),
  renameSync: nodeFs.renameSync,
  unlinkSync: nodeFs.unlinkSync,
  listFileSync: nodeFs.readdirSync,
  statSync: (path) => {
    const stat = nodeFs.statSync(path);
    return { size: stat.size, mtime: Math.floor(stat.mtimeMs / 1000), isFile: () => stat.isFile(), isDirectory: () => stat.isDirectory() };
  },
};
const context = vm.createContext({
  fs, hilog: { warn() {} }, joinPath: join, parentDir: dirname,
  computeFileSha256Sync: (path) => createHash('sha256').update(nodeFs.readFileSync(path)).digest('hex'),
  ensureDirSync: (path) => nodeFs.mkdirSync(path, { recursive: true }),
  isDirectoryPath: (path) => nodeFs.existsSync(path) && nodeFs.statSync(path).isDirectory(),
  readTextFileSync: (path) => (nodeFs.existsSync(path) ? nodeFs.readFileSync(path, 'utf8') : null),
  writeTextFileSync: (path, text) => {
    nodeFs.mkdirSync(dirname(path), { recursive: true });
    nodeFs.writeFileSync(path, text);
  },
});
script.runInContext(context);

/** A save folder and a server; etags are optional, as with FTP right after an upload. */
function setup(t, { etags = true } = {}) {
  const root = nodeFs.mkdtempSync(join(tmpdir(), 'alicehub-sync-'));
  t.after(() => nodeFs.rmSync(root, { recursive: true, force: true }));
  const dir = join(root, 'saves');
  nodeFs.mkdirSync(dir);
  const remote = new Map(); // name -> { text, modified, version }
  const env = { dir, remote, downloads: [], uploads: [], failUpload: null, beforeUpload: null, truncate: false, origin: 'webdav|a' };
  let version = 0;
  const etagOf = (file) => (etags ? `"${file.version}"` : '');
  env.putRemote = (name, text, modified = T0) => remote.set(name, { text, modified, version: ++version });
  env.putLocal = (name, text, modified = T0) => {
    nodeFs.mkdirSync(dirname(join(dir, name)), { recursive: true });
    nodeFs.writeFileSync(join(dir, name), text);
    nodeFs.utimesSync(join(dir, name), modified / 1000, modified / 1000);
  };
  env.local = () => Object.fromEntries(nodeFs.readdirSync(dir).sort().map((name) => [name, nodeFs.readFileSync(join(dir, name), 'utf8')]));
  env.sync = async () => {
    env.downloads = [];
    env.uploads = [];
    const list = [...remote].map(([relativePath, file]) => ({
      href: '', relativePath, isDirectory: false, contentLength: file.text.length, etag: etagOf(file), lastModifiedMs: file.modified,
    }));
    const access = {
      ensureDir: async () => {},
      download: async (rel) => {
        env.downloads.push(rel);
        const bytes = new TextEncoder().encode(remote.get(rel).text);
        return (env.truncate ? bytes.slice(1) : bytes).buffer;
      },
      upload: async (rel, data, replaced) => {
        env.beforeUpload?.(rel);
        if (rel === env.failUpload) throw new Error('disk full');
        const current = remote.get(rel);
        if (etags && (current ? etagOf(current) : undefined) !== replaced?.etag) return { accepted: false, etag: '' };
        env.uploads.push(rel);
        env.putRemote(rel, new TextDecoder().decode(data), T0 + 30 * MINUTE);
        return { accepted: true, etag: etagOf(remote.get(rel)) };
      },
    };
    const merge = new context.SaveSyncMerge(dir, access, join(root, 'state/rance10.json'), env.origin);
    return { ...(await merge.run(list, () => {})) };
  };
  return env;
}

for (const etags of [true, false]) {
  test(`one-sided changes are synced whatever the clocks say (etags: ${etags})`, async (t) => {
    const env = setup(t, { etags });
    env.putLocal('a.asd', 'one');
    assert.equal((await env.sync()).pushed, 1);
    await env.sync();
    assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, conflicts: 0, skipped: 1 });
    assert.deepEqual(env.downloads, []); // Nothing changed: nothing is transferred.

    env.putLocal('a.asd', 'two', T0 - 60 * MINUTE);
    assert.deepEqual(await env.sync(), { pushed: 1, pulled: 0, conflicts: 0, skipped: 0 });
    assert.equal(env.remote.get('a.asd').text, 'two');
    await env.sync();

    env.putRemote('a.asd', 'three', T0 - 90 * MINUTE);
    assert.deepEqual(await env.sync(), { pushed: 0, pulled: 1, conflicts: 0, skipped: 0 });
    assert.deepEqual(env.local(), { 'a.asd': 'three' });
  });
}

for (const [winner, localTime, remoteTime] of [['local', T0 + 9 * MINUTE, T0 + 5 * MINUTE], ['remote', T0 + 5 * MINUTE, T0 + 9 * MINUTE]]) {
  test(`changes on both sides keep both versions (${winner} is newer)`, async (t) => {
    const env = setup(t);
    env.putLocal('a.asd', 'base');
    await env.sync();
    env.putLocal('a.asd', 'local', localTime);
    env.putRemote('a.asd', 'remote', remoteTime);
    assert.equal((await env.sync()).conflicts, 1);
    const files = env.local();
    const [copy] = Object.keys(files).filter((name) => name !== 'a.asd');
    assert.match(copy, /^a\.conflict-\d{8}-\d{6}\.asd$/);
    assert.deepEqual([files['a.asd'], env.remote.get('a.asd').text], [winner, winner]);
    assert.equal(files[copy], winner === 'local' ? 'remote' : 'local');

    assert.equal((await env.sync()).conflicts, 0);
    assert.deepEqual([...env.remote.keys()], ['a.asd']);
  });
}

test('an upload that another device overtook is merged by the next sync', async (t) => {
  const env = setup(t);
  env.putLocal('a.asd', 'base');
  await env.sync();
  env.putLocal('a.asd', 'local', T0 + MINUTE);
  env.beforeUpload = () => {
    env.putRemote('a.asd', 'overtook', T0 + 2 * MINUTE);
    env.beforeUpload = null;
  };
  assert.equal((await env.sync()).pushed, 0);
  assert.equal(env.remote.get('a.asd').text, 'overtook');
  assert.equal((await env.sync()).conflicts, 1);
  assert.deepEqual(Object.values(env.local()).sort(), ['local', 'overtook']);
});

test('a short download never replaces a save', async (t) => {
  const env = setup(t);
  env.putLocal('a.asd', 'base');
  await env.sync();
  env.putRemote('a.asd', 'remote', T0 + MINUTE);
  env.truncate = true;
  await assert.rejects(env.sync(), /不完整/);
  assert.deepEqual(env.local(), { 'a.asd': 'base' });
});

test('a failure keeps the state of finished files, another server starts afresh', async (t) => {
  const env = setup(t);
  env.putLocal('a.asd', 'a');
  env.putLocal('b.asd', 'b');
  env.failUpload = 'b.asd';
  await assert.rejects(env.sync(), /disk full/);
  env.failUpload = null;
  assert.deepEqual(await env.sync(), { pushed: 1, pulled: 0, conflicts: 0, skipped: 1 });
  assert.deepEqual(env.downloads, []);

  env.origin = 'webdav|b';
  assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, conflicts: 0, skipped: 2 });
  assert.deepEqual(env.downloads, ['a.asd', 'b.asd']);
});

test('internal files of any client stay where they are', async (t) => {
  const env = setup(t);
  for (const name of ['.alicehub-01.part', '.hidden/a.asd', 'a.conflict-20260101-000000.asd', 'a.asd.tmp', 'crash.log']) env.putRemote(name, 'r');
  for (const name of ['a.asd.conflict.1700000000000', 'a.asd.sync.tmp', 'b.asd.webdav_tmp', 'last_error.log']) env.putLocal(name, 'l');
  assert.deepEqual(await env.sync(), { pushed: 0, pulled: 0, conflicts: 0, skipped: 0 });
});
