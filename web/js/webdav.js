/**
 * AliceHub Web Player — WebDAV Cloud Save Sync Client
 * Uses Android-compatible remote layout: <remotePath>/<gameSaveName>/<relPath>.
 */

import { sha256Hex } from './online.js';
import { sanitizeZipPath } from './zip.js';

export const WEBDAV_STORAGE_KEY = 'alicehub.web.webdav.v1';
export const WEBDAV_BASELINE_KEY = 'alicehub.web.webdav.baseline.v1';

export const DEFAULT_WEBDAV_SETTINGS = Object.freeze({
  enabled: false,
  url: '',
  username: '',
  password: '',
  remotePath: '/AliceHub/Saves',
});

export function normalizeWebDavUrl(rawUrl) {
  return String(rawUrl || '').trim().replace(/\/+$/, '');
}

export function normalizeWebDavRemotePath(rawPath) {
  const clean = String(rawPath || '')
    .trim()
    .replace(/\\/g, '/')
    .replace(/\/+/g, '/')
    .replace(/^\/+|\/+$/g, '');
  return clean || 'AliceHub/Saves';
}

export function normalizeWebDavSettings(raw = {}) {
  return {
    enabled: Boolean(raw?.enabled),
    url: normalizeWebDavUrl(raw?.url || ''),
    username: String(raw?.username || '').trim(),
    password: String(raw?.password || ''),
    remotePath: '/' + normalizeWebDavRemotePath(raw?.remotePath || DEFAULT_WEBDAV_SETTINGS.remotePath),
  };
}

export function loadWebDavSettings(storage = globalThis.localStorage) {
  try {
    const raw = storage?.getItem?.(WEBDAV_STORAGE_KEY);
    if (!raw) return normalizeWebDavSettings();
    return normalizeWebDavSettings(JSON.parse(raw));
  } catch {
    return normalizeWebDavSettings();
  }
}

export function saveWebDavSettings(settings, storage = globalThis.localStorage) {
  const norm = normalizeWebDavSettings(settings);
  try {
    storage?.setItem?.(WEBDAV_STORAGE_KEY, JSON.stringify(norm));
  } catch {
    // ignore quota errors
  }
  return norm;
}

function encodeBase64Utf8(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  if (typeof btoa === 'function') return btoa(bin);
  return Buffer.from(bytes).toString('base64');
}

function buildAuthHeaders(settings, extra = {}) {
  const headers = { ...extra };
  if (settings.username || settings.password) {
    headers.Authorization = `Basic ${encodeBase64Utf8(`${settings.username}:${settings.password}`)}`;
  }
  return headers;
}

function encodeRelSegments(relPath) {
  return String(relPath || '')
    .split('/')
    .filter(Boolean)
    .map((s) => encodeURIComponent(s))
    .join('/');
}

function buildUrl(baseUrl, relPath) {
  const cleanBase = normalizeWebDavUrl(baseUrl);
  const enc = encodeRelSegments(relPath);
  return enc ? `${cleanBase}/${enc}` : cleanBase;
}

function decodeXmlEntities(raw) {
  // One pass, so that an escaped "&amp;lt;" is not decoded twice.
  const named = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
  return String(raw || '').replace(/&(?:#x([0-9a-f]{1,6})|#(\d{1,7})|(amp|lt|gt|quot|apos));/gi, (entity, hex, dec, name) => {
    if (name) return named[name.toLowerCase()];
    const code = hex ? parseInt(hex, 16) : Number(dec);
    return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : entity;
  });
}

function extractUrlPath(rawHref) {
  let h = decodeXmlEntities(String(rawHref || '').trim());
  const schemeIdx = h.indexOf('://');
  if (schemeIdx >= 0) {
    const slash = h.indexOf('/', schemeIdx + 3);
    h = slash >= 0 ? h.slice(slash) : '/';
  }
  const qIdx = h.indexOf('?');
  if (qIdx >= 0) h = h.slice(0, qIdx);
  try {
    h = decodeURIComponent(h);
  } catch {
    // keep raw
  }
  return h;
}

export function parsePropfindXml(xml, baseDirPath) {
  const out = [];
  let normBase = String(baseDirPath || '/');
  if (!normBase.startsWith('/')) normBase = '/' + normBase;
  normBase = normBase.replace(/\/+$/, '') || '/';

  const respRe = /<(?:[a-zA-Z0-9_-]+:)?response\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?response>/gi;
  let m;
  while ((m = respRe.exec(xml)) !== null) {
    const block = m[1];
    const hrefM = /<(?:[a-zA-Z0-9_-]+:)?href\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?href>/i.exec(block);
    if (!hrefM) continue;
    const fullPath = extractUrlPath(hrefM[1]);
    const cleanPath = fullPath.replace(/\/+$/, '') || '/';
    if (cleanPath === normBase || !cleanPath.startsWith(normBase === '/' ? '/' : `${normBase}/`)) continue;
    const rel = cleanPath.slice(normBase === '/' ? 1 : normBase.length + 1);
    const safeRel = sanitizeZipPath(rel);
    if (!safeRel) continue;
    const isDirectory = /<(?:[a-zA-Z0-9_-]+:)?collection\b[^>]*\/?>/i.test(block) || fullPath.endsWith('/');
    const lenM = /<(?:[a-zA-Z0-9_-]+:)?getcontentlength\b[^>]*>(\d+)<\/(?:[a-zA-Z0-9_-]+:)?getcontentlength>/i.exec(block);
    const modM = /<(?:[a-zA-Z0-9_-]+:)?getlastmodified\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?getlastmodified>/i.exec(block);
    const lastModifiedMs = modM ? Date.parse(decodeXmlEntities(modM[1].trim())) || 0 : 0;
    out.push({
      relativePath: safeRel,
      isDirectory,
      contentLength: lenM ? Number(lenM[1]) || 0 : 0,
      lastModifiedMs,
    });
  }
  return out;
}

async function ensureRemoteDir(settings, relDir, fetchFn) {
  const segs = normalizeWebDavRemotePath(relDir).split('/').filter(Boolean);
  let cur = '';
  for (const seg of segs) {
    cur = cur ? `${cur}/${seg}` : seg;
    const resp = await fetchFn(`${buildUrl(settings.url, cur)}/`, {
      method: 'MKCOL',
      headers: buildAuthHeaders(settings),
    });
    if (![200, 201, 204, 301, 405, 409].includes(resp.status)) {
      throw new Error(`WebDAV MKCOL failed (${resp.status}): ${cur}`);
    }
  }
}

export async function testWebDavConnection(rawSettings, { fetchFn = globalThis.fetch } = {}) {
  const settings = normalizeWebDavSettings(rawSettings);
  if (!settings.url || (!settings.url.startsWith('http://') && !settings.url.startsWith('https://'))) {
    throw new Error('Invalid WebDAV server URL');
  }
  const remoteRoot = normalizeWebDavRemotePath(settings.remotePath);
  const resp = await fetchFn(`${buildUrl(settings.url, remoteRoot)}/`, {
    method: 'PROPFIND',
    headers: buildAuthHeaders(settings, { Depth: '0', 'Content-Type': 'application/xml; charset=utf-8' }),
    body: '<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>',
  });
  if (resp.status === 404) {
    await ensureRemoteDir(settings, remoteRoot, fetchFn);
    return { ok: true, created: true };
  }
  if (resp.status === 207 || (resp.status >= 200 && resp.status < 300)) {
    return { ok: true, created: false };
  }
  throw new Error(`WebDAV HTTP ${resp.status}`);
}

async function listRemoteFilesRecursive(settings, remoteGameRel, fetchFn) {
  const files = [];
  const queue = [remoteGameRel];
  const visited = new Set();
  while (queue.length > 0) {
    const dirRel = queue.shift();
    if (visited.has(dirRel)) continue;
    visited.add(dirRel);
    const dirUrl = `${buildUrl(settings.url, dirRel)}/`;
    const basePath = extractUrlPath(dirUrl);
    const resp = await fetchFn(dirUrl, {
      method: 'PROPFIND',
      headers: buildAuthHeaders(settings, { Depth: '1', 'Content-Type': 'application/xml; charset=utf-8' }),
      body:
        '<?xml version="1.0" encoding="utf-8"?>' +
        '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getcontentlength/><d:getlastmodified/></d:prop></d:propfind>',
    });
    if (resp.status === 404) continue;
    if (resp.status !== 207 && !(resp.status >= 200 && resp.status < 300)) {
      throw new Error(`WebDAV PROPFIND failed (${resp.status})`);
    }
    const xml = await resp.text();
    const entries = parsePropfindXml(xml, basePath);
    for (const e of entries) {
      const subRel = dirRel === remoteGameRel
        ? e.relativePath
        : `${dirRel.slice(remoteGameRel.length + 1)}/${e.relativePath}`;
      if (e.isDirectory) {
        queue.push(`${dirRel}/${e.relativePath}`);
      } else {
        files.push({ ...e, relativePath: subRel });
      }
    }
  }
  return files;
}

/** Files that other clients keep next to the saves but never sync (see hub_webdav_should_ignore_name). */
function isIgnoredSavePath(relPath) {
  return relPath.split('/').some((name) =>
    name.startsWith('.') ||
    /\.conflict-/i.test(name) ||
    /\.(?:tmp|part|hub-tmp|hub-old|hub-edit\.bak)$/i.test(name) ||
    /^(?:crash|crash_history|last_error)\.log$/i.test(name));
}

function conflictCopyPath(relPath, now = new Date()) {
  const stamp = now.toISOString().replace(/[-:]/g, '').replace('T', '-').slice(0, 15);
  const nameStart = relPath.lastIndexOf('/') + 1;
  const dot = relPath.lastIndexOf('.');
  const end = dot > nameStart ? dot : relPath.length;
  return `${relPath.slice(0, end)}.conflict-${stamp}${relPath.slice(end)}`;
}

function loadBaselines(storage) {
  try {
    const all = JSON.parse(storage?.getItem?.(WEBDAV_BASELINE_KEY) || '{}');
    return all && typeof all === 'object' && !Array.isArray(all) ? all : {};
  } catch {
    return {};
  }
}

/**
 * Two-way sync. The baseline remembers what both sides held after the last sync, which tells
 * a save that one side changed from one that both changed. In the latter case the newer save
 * wins, but the other version is kept locally as "<name>.conflict-<time>.<ext>".
 */
export async function syncSaveFilesWithWebDav({
  settings: rawSettings,
  gameName,
  saveKey = '', // the local slot: several slots of one game share the remote folder
  localFiles, // Array<{ relPath, bytes: Uint8Array, timestampMs: number }>
  onWriteLocal, // async (relPath, bytes, timestampMs) => void
  fetchFn = globalThis.fetch,
  storage = globalThis.localStorage,
}) {
  const settings = normalizeWebDavSettings(rawSettings);
  if (!settings.url) throw new Error('WebDAV server URL is not configured');
  const safeGame = String(gameName || 'game').trim().replace(/[\\/:*?"<>|]/g, '_') || 'game';
  const remoteRoot = normalizeWebDavRemotePath(settings.remotePath);
  const remoteGameRel = `${remoteRoot}/${safeGame}`;

  await ensureRemoteDir(settings, remoteGameRel, fetchFn);
  const remoteList = await listRemoteFilesRecursive(settings, remoteGameRel, fetchFn);

  const remoteMap = new Map(remoteList.map((r) => [r.relativePath, r]));
  const localMap = new Map(localFiles.map((l) => [l.relPath, l]));
  const allPaths = Array.from(new Set([...remoteMap.keys(), ...localMap.keys()]))
    .filter((rel) => !isIgnoredSavePath(rel))
    .sort();

  const baselineKey = `${settings.url}|${settings.username}|${remoteGameRel}|${saveKey}`;
  const baselines = new Map(Object.entries(loadBaselines(storage)[baselineKey] || {}));
  const summary = { pushed: 0, pulled: 0, skipped: 0, conflicts: 0 };

  const remember = (rel, hash, size, modified) => baselines.set(rel, { hash, size, modified });

  async function push(rel, local, hash) {
    const parent = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
    if (parent && !remoteMap.has(rel)) await ensureRemoteDir(settings, `${remoteGameRel}/${parent}`, fetchFn);
    const resp = await fetchFn(buildUrl(settings.url, `${remoteGameRel}/${rel}`), {
      method: 'PUT',
      headers: buildAuthHeaders(settings, { 'Content-Type': 'application/octet-stream' }),
      body: local.bytes,
    });
    if (!resp.ok) throw new Error(`WebDAV PUT failed (${resp.status}): ${rel}`);
    // Without a date the next sync compares contents once and fills it in.
    remember(rel, hash, local.bytes.byteLength, Date.parse(resp.headers?.get?.('last-modified') || '') || 0);
    summary.pushed += 1;
  }

  async function download(rel) {
    const resp = await fetchFn(buildUrl(settings.url, `${remoteGameRel}/${rel}`), {
      method: 'GET',
      headers: buildAuthHeaders(settings),
    });
    if (!resp.ok) throw new Error(`WebDAV GET failed (${resp.status}): ${rel}`);
    return new Uint8Array(await resp.arrayBuffer());
  }

  async function pull(rel, bytes, hash, modified) {
    await onWriteLocal(rel, bytes, modified || Date.now());
    remember(rel, hash, bytes.byteLength, modified);
    summary.pulled += 1;
  }

  async function syncPath(rel) {
    const local = localMap.get(rel);
    const remote = remoteMap.get(rel);
    const localHash = local ? await sha256Hex(local.bytes) : '';
    if (!remote) {
      await push(rel, local, localHash);
      return;
    }
    const remoteModified = remote.lastModifiedMs || 0;
    if (!local) {
      const bytes = await download(rel);
      await pull(rel, bytes, await sha256Hex(bytes), remoteModified);
      return;
    }

    const base = baselines.get(rel);
    const localChanged = !base || base.hash !== localHash;
    const sameSize = local.bytes.byteLength === remote.contentLength;
    const remoteUntouched = base
      ? base.modified > 0 && base.modified === remoteModified && base.size === remote.contentLength
      // Synced before baselines existed: a pull gives the local file the remote date.
      : sameSize && Math.abs((local.timestampMs || 0) - remoteModified) < 3000;
    if (remoteUntouched) {
      if (base && localChanged) {
        await push(rel, local, localHash);
      } else {
        remember(rel, localHash, remote.contentLength, remoteModified);
        summary.skipped += 1;
      }
      return;
    }

    const remoteBytes = await download(rel);
    const remoteHash = await sha256Hex(remoteBytes);
    if (remoteHash === localHash) {
      remember(rel, localHash, remoteBytes.byteLength, remoteModified);
      summary.skipped += 1;
    } else if (!localChanged) {
      await pull(rel, remoteBytes, remoteHash, remoteModified);
    } else if (base && base.hash === remoteHash) {
      await push(rel, local, localHash);
    } else {
      const remoteWins = remoteModified > (local.timestampMs || 0) + 2000;
      const loser = remoteWins ? local.bytes : remoteBytes;
      await onWriteLocal(conflictCopyPath(rel), loser, (remoteWins ? local.timestampMs : remoteModified) || Date.now());
      if (remoteWins) await pull(rel, remoteBytes, remoteHash, remoteModified);
      else await push(rel, local, localHash);
      summary.conflicts += 1;
    }
  }

  try {
    for (const rel of allPaths) await syncPath(rel);
  } finally {
    // Keep what was synced before a failure on record. Another tab may have saved another game meanwhile.
    try {
      const all = loadBaselines(storage);
      all[baselineKey] = Object.fromEntries(baselines);
      storage?.setItem?.(WEBDAV_BASELINE_KEY, JSON.stringify(all));
    } catch {
      // Storage is full or blocked: the next sync compares contents again.
    }
  }
  return summary;
}
