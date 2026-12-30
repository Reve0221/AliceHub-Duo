// Run with node --test ohos/tests/file-safety.test.mjs (Node 22.13+).
// Runs FileUtil.ets and ModOverlay.ets on real temporary trees. Only the OS bindings are replaced;
// disk.free and disk.failRename simulate a full disk and a failing rename.
import assert from 'node:assert/strict';
import * as nodeFs from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';
import vm from 'node:vm';

const service = (name) => stripTypeScriptTypes(
  nodeFs.readFileSync(new URL(`../entry/src/main/ets/services/${name}.ets`, import.meta.url), 'utf8')
    .replace(/^import [^;]*;$/gm, '').replace(/^export /gm, ''));

const disk = { free: Infinity, failRename: null };
const statOf = (stat) => ({ size: stat.size, isFile: () => stat.isFile(), isDirectory: () => stat.isDirectory() });
const sync = {
  accessSync: nodeFs.existsSync,
  closeSync: nodeFs.closeSync,
  fsyncSync: nodeFs.fsyncSync,
  listFileSync: nodeFs.readdirSync,
  lstatSync: (path) => statOf(nodeFs.lstatSync(path)),
  mkdirSync: (path) => nodeFs.mkdirSync(path),
  openSync: (path, mode) => ({ fd: nodeFs.openSync(path, mode) }),
  readSync: (fd, buffer) => nodeFs.readSync(fd, new Uint8Array(buffer)),
  renameSync: (from, to) => {
    if (disk.failRename?.(from, to)) throw new Error('rename failed');
    nodeFs.renameSync(from, to);
  },
  rmdirSync: nodeFs.rmdirSync,
  statSync: (path) => statOf(nodeFs.statSync(path)),
  unlinkSync: nodeFs.unlinkSync,
  // Like write(2): takes what fits, and fails only when nothing does.
  writeSync: (fd, buffer) => {
    const count = Math.min(buffer.byteLength, disk.free);
    if (count === 0) throw new Error('No space left on device');
    disk.free -= count;
    return nodeFs.writeSync(fd, new Uint8Array(buffer, 0, count));
  },
};
const fs = {
  OpenMode: { READ_ONLY: nodeFs.constants.O_RDONLY, READ_WRITE: nodeFs.constants.O_RDWR,
    CREATE: nodeFs.constants.O_CREAT, TRUNC: nodeFs.constants.O_TRUNC },
  ...sync,
};
for (const [name, call] of Object.entries(sync)) fs[name.replace(/Sync$/, '')] = async (...args) => call(...args);

const context = vm.createContext({
  fs, fileUri: {}, cryptoFramework: {}, CancelToken: class {},
  util: {
    TextDecoder: { create: () => ({ decodeToString: (bytes) => new TextDecoder().decode(bytes) }) },
    TextEncoder: class { encodeInto(text) { return new TextEncoder().encode(text); } },
  },
});
vm.runInContext(`${service('FileUtil')}\n${service('ModOverlay')}
this.api = { ModOverlay, copyFileStreamAsync, moveDirectoryAsync, removeRecursiveAsync, removeRecursiveSync, replaceFileAsync, writeTextFileSync };`, context);
const { ModOverlay, ...files } = context.api;

function put(root, tree) {
  for (const [name, text] of Object.entries(tree)) {
    nodeFs.mkdirSync(dirname(join(root, name)), { recursive: true });
    nodeFs.writeFileSync(join(root, name), text);
  }
}

function tree(root) {
  return Object.fromEntries(nodeFs.readdirSync(root, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => join(entry.parentPath, entry.name))
    .map((path) => [path.slice(root.length + 1), nodeFs.readFileSync(path, 'utf8')])
    .sort());
}

function setup(t, trees) {
  Object.assign(disk, { free: Infinity, failRename: null });
  const root = nodeFs.mkdtempSync(join(tmpdir(), 'alicehub-files-'));
  t.after(() => nodeFs.rmSync(root, { recursive: true, force: true }));
  const dirs = {};
  for (const [name, content] of Object.entries(trees)) {
    dirs[name] = join(root, name);
    nodeFs.mkdirSync(dirs[name]);
    put(dirs[name], content);
  }
  return dirs;
}

/** The game folder without the hidden files that the overlay keeps there. */
const visible = (root) => Object.fromEntries(Object.entries(tree(root)).filter(([name]) => !name.startsWith('.')));

const GAME = { 'Game.ain': 'code', 'Data/CG.afa': 'original art', 'Data/BGM.afa': 'music' };

test('a full disk is an error, and leaves the file that was to be replaced alone', async (t) => {
  const { dir } = setup(t, { dir: { 'new.asd': 'new save', 'slot.asd': 'old', 'settings.json': '{"a":1}' } });
  for (const free of [0, 3]) {
    disk.free = free;
    await assert.rejects(files.copyFileStreamAsync(join(dir, 'new.asd'), join(dir, 'copy.asd')));
    disk.free = free;
    await assert.rejects(files.replaceFileAsync(join(dir, 'new.asd'), join(dir, 'slot.asd')));
    disk.free = free;
    assert.throws(() => files.writeTextFileSync(join(dir, 'settings.json'), '{"a":2,"b":3}'));
    nodeFs.rmSync(join(dir, 'copy.asd'));
    assert.deepEqual(tree(dir), { 'new.asd': 'new save', 'settings.json': '{"a":1}', 'slot.asd': 'old' });
  }
  disk.free = Infinity;
  await files.replaceFileAsync(join(dir, 'new.asd'), join(dir, 'slot.asd'));
  files.writeTextFileSync(join(dir, 'settings.json'), '{"名":2}');
  assert.deepEqual(tree(dir), { 'new.asd': 'new save', 'settings.json': '{"名":2}', 'slot.asd': 'new save' });
});

test('deleting a folder does not follow links out of it', async (t) => {
  for (const remove of [files.removeRecursiveSync, files.removeRecursiveAsync]) {
    const { dir, outside } = setup(t, { dir: { 'a.txt': 'a' }, outside: { 'keep.txt': 'keep' } });
    nodeFs.symlinkSync(outside, join(dir, 'link'));
    await remove(dir);
    assert.equal(nodeFs.existsSync(dir), false);
    assert.deepEqual(tree(outside), { 'keep.txt': 'keep' });
  }
});

test('a folder that could not be moved completely is not left behind', async (t) => {
  const { src } = setup(t, { src: { 'a.afa': 'aaaa', 'b.afa': 'bbbb' } });
  disk.failRename = () => true; // another file system
  disk.free = 6;
  await assert.rejects(files.moveDirectoryAsync(src, `${src}-new`));
  assert.equal(nodeFs.existsSync(`${src}-new`), false);
  disk.free = Infinity;
  await files.moveDirectoryAsync(src, `${src}-new`);
  assert.deepEqual(tree(`${src}-new`), { 'a.afa': 'aaaa', 'b.afa': 'bbbb' });
});

test('a MOD goes over the game and comes off again', async (t) => {
  const { game, mod, patch, other } = setup(t, {
    game: GAME,
    // Windows does not care about case; hidden files must not reach the bookkeeping of the overlay.
    mod: { 'data/cg.AFA': 'mod art', 'Mod/New.afa': 'extra', 'mod/new2.afa': 'extra 2', '.vanilla_backup/Game.ain': 'evil', '.xsys4rc': 'rc' },
    patch: { 'Data/CG.afa': 'patched art' },
    other: { 'Game.ain': 'other code' },
  });
  await new ModOverlay(game).apply(mod, true);
  assert.deepEqual(visible(game), { ...GAME, 'Data/CG.afa': 'mod art', 'Mod/New.afa': 'extra', 'Mod/new2.afa': 'extra 2' });
  assert.equal(tree(game)['.xsys4rc'], 'rc');
  await new ModOverlay(game).apply(patch, false);
  assert.deepEqual(visible(game), { ...GAME, 'Data/CG.afa': 'patched art', 'Mod/New.afa': 'extra', 'Mod/new2.afa': 'extra 2' });

  // Another complete MOD replaces the first instead of mixing with it.
  await new ModOverlay(game).apply(other, true);
  assert.deepEqual(visible(game), { ...GAME, 'Game.ain': 'other code' });
  assert.equal(new ModOverlay(game).canRestore(), true);
  await new ModOverlay(game).restore();
  assert.deepEqual(tree(game), GAME);
  assert.equal(nodeFs.existsSync(join(game, 'Mod')), false);
  assert.equal(new ModOverlay(game).canRestore(), false);
});

test('an installation interrupted at any point can be repeated and undone', async (t) => {
  const MOD = { 'Data/BGM.afa': 'mod music', 'Data/CG.afa': 'mod art', 'Data/Extra.afa': 'extra', 'Game.ain': 'mod code' };
  const steps = [
    ...Array.from({ length: 48 }, (_, bytes) => () => { disk.free = bytes; }),
    ...Array.from({ length: 9 }, (_, call) => () => { let n = 0; disk.failRename = () => n++ === call; }),
  ];
  let failures = 0;
  for (const breakIt of steps) {
    const { game, mod } = setup(t, { game: GAME, mod: MOD });
    breakIt();
    try {
      await new ModOverlay(game).apply(mod, true);
    } catch {
      failures++;
    }
    Object.assign(disk, { free: Infinity, failRename: null });
    // Whatever happened, no file is missing or cut short.
    for (const [name, text] of Object.entries(visible(game))) assert.ok([GAME[name], MOD[name]].includes(text), `${name}: ${text}`);
    for (const name of Object.keys(GAME)) assert.ok(nodeFs.existsSync(join(game, name)), name);

    await new ModOverlay(game).apply(mod, true);
    assert.deepEqual(visible(game), { ...GAME, ...MOD });
    await new ModOverlay(game).restore();
    assert.deepEqual(tree(game), GAME);
  }
  assert.ok(failures > 20, `${failures} interrupted runs`);
});

test('an interrupted removal can be continued', async (t) => {
  for (let call = 0; call < 3; call++) {
    const { game, mod } = setup(t, { game: GAME, mod: { 'Data/CG.afa': 'x', 'Data/BGM.afa': 'y', 'Game.ain': 'z', 'New.afa': 'n' } });
    await new ModOverlay(game).apply(mod, true);
    let n = 0;
    disk.failRename = () => n++ === call;
    await assert.rejects(new ModOverlay(game).restore());
    disk.failRename = null;
    await new ModOverlay(game).restore();
    assert.deepEqual(tree(game), GAME);
  }
});
