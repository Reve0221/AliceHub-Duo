import { http } from '@kit.NetworkKit';
import { util } from '@kit.ArkTS';
import alicehub, {
  NativeSyncDownloadResult,
  NativeSyncListResult,
  NativeSyncOpenResult,
  NativeSyncResult,
  NativeSyncUploadResult
} from 'libalicehub_ohos.so';
import { CancelToken, GlobalSettings, SyncProtocol, TransferProgressCallback } from '../model/Types';
import { encodePathSegments, encodeUtf8, ensureDirSync, isSafeRelativePath, joinPath } from './FileUtil';
import { GameStorageService } from './GameStorageService';
import { RemoteSaveAccess, RemoteUploadResult, SaveSyncMerge, WebDavRemoteEntry, WebDavSyncSummary } from './SaveSyncMerge';
import { SettingsService } from './SettingsService';

const NATIVE_SYNC_CONFLICT: number = -4; // ALICE_SYNC_ERR_CONFLICT

interface RawWebDavResponse {
  statusCode: number;
  bodyText: string;
  bodyBytes: ArrayBuffer | null;
}

interface RawNativeSyncEntry {
  name?: string;
  relPath?: string;
  isDir?: boolean;
  size?: number;
  mtimeSec?: number;
  metaTag?: string;
}

export function syncProtocolLabel(protocol: SyncProtocol): string {
  switch (protocol) {
    case 'smb':
      return 'SMB';
    case 'sftp':
      return 'SFTP';
    case 'ftp':
      return 'FTP';
    case 'nfs':
      return 'NFS';
    default:
      return 'WebDAV';
  }
}

function encodeBasicAuth(user: string, pass: string): string {
  const raw: Uint8Array = encodeUtf8(user + ':' + pass);
  const helper: util.Base64Helper = new util.Base64Helper();
  return 'Basic ' + helper.encodeToStringSync(raw);
}

export function normalizeWebDavUrl(rawUrl: string): string {
  let clean: string = rawUrl.trim();
  while (clean.endsWith('/')) {
    clean = clean.substring(0, clean.length - 1);
  }
  return clean;
}

export function normalizeWebDavRemotePath(rawPath: string): string {
  let p: string = rawPath.trim().replace(/\\/g, '/');
  while (p.includes('//')) {
    p = p.replace(/\/\//g, '/');
  }
  while (p.startsWith('/')) {
    p = p.substring(1);
  }
  while (p.endsWith('/')) {
    p = p.substring(0, p.length - 1);
  }
  return p.length > 0 ? p : 'AliceHub/Saves';
}

function decodeXmlEntities(raw: string): string {
  // "&" last, so that an escaped "&amp;lt;" is not decoded twice.
  return raw
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&apos;/g, "'")
    .replace(/&amp;/g, '&');
}

function extractUrlPath(rawHref: string): string {
  let h: string = decodeXmlEntities(rawHref.trim());
  const schemeIdx: number = h.indexOf('://');
  if (schemeIdx >= 0) {
    const pathStart: number = h.indexOf('/', schemeIdx + 3);
    h = pathStart >= 0 ? h.substring(pathStart) : '/';
  }
  const qIdx: number = h.indexOf('?');
  if (qIdx >= 0) {
    h = h.substring(0, qIdx);
  }
  try {
    h = decodeURIComponent(h);
  } catch (_e) {
    // Keep raw path
  }
  return h;
}

function parsePropfindXml(xml: string, baseDirPath: string): WebDavRemoteEntry[] {
  const out: WebDavRemoteEntry[] = [];
  let normBase: string = baseDirPath;
  if (!normBase.startsWith('/')) {
    normBase = '/' + normBase;
  }
  while (normBase.length > 1 && normBase.endsWith('/')) {
    normBase = normBase.substring(0, normBase.length - 1);
  }

  const respRe: RegExp = /<(?:[a-zA-Z0-9_-]+:)?response\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?response>/gi;
  let match: RegExpExecArray | null = respRe.exec(xml);
  while (match !== null) {
    const block: string = match[1];
    const hrefMatch: RegExpExecArray | null = /<(?:[a-zA-Z0-9_-]+:)?href\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?href>/i.exec(block);
    if (hrefMatch !== null) {
      const fullPath: string = extractUrlPath(hrefMatch[1]);
      let cleanPath: string = fullPath;
      while (cleanPath.length > 1 && cleanPath.endsWith('/')) {
        cleanPath = cleanPath.substring(0, cleanPath.length - 1);
      }
      if (cleanPath !== normBase && cleanPath.startsWith(normBase + '/')) {
        const rel: string = cleanPath.substring(normBase.length + 1);
        const isDir: boolean = /<(?:[a-zA-Z0-9_-]+:)?collection\b[^>]*\/?>/i.test(block) || fullPath.endsWith('/');
        const lenMatch: RegExpExecArray | null = /<(?:[a-zA-Z0-9_-]+:)?getcontentlength\b[^>]*>(\d+)<\/(?:[a-zA-Z0-9_-]+:)?getcontentlength>/i.exec(block);
        const etagMatch: RegExpExecArray | null = /<(?:[a-zA-Z0-9_-]+:)?getetag\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?getetag>/i.exec(block);
        const modMatch: RegExpExecArray | null = /<(?:[a-zA-Z0-9_-]+:)?getlastmodified\b[^>]*>([\s\S]*?)<\/(?:[a-zA-Z0-9_-]+:)?getlastmodified>/i.exec(block);
        let modMs: number = 0;
        if (modMatch !== null) {
          const parsedDate: number = Date.parse(decodeXmlEntities(modMatch[1].trim()));
          if (!Number.isNaN(parsedDate)) {
            modMs = parsedDate;
          }
        }
        if (isSafeRelativePath(rel)) {
          out.push({
            href: fullPath,
            relativePath: rel,
            isDirectory: isDir,
            contentLength: lenMatch !== null ? parseInt(lenMatch[1], 10) : 0,
            etag: etagMatch !== null ? decodeXmlEntities(etagMatch[1].trim()) : '',
            lastModifiedMs: modMs
          });
        }
      }
    }
    match = respRe.exec(xml);
  }
  return out;
}

export class WebDavService {
  private static instance: WebDavService | null = null;

  public static getInstance(): WebDavService {
    if (WebDavService.instance === null) {
      WebDavService.instance = new WebDavService();
    }
    return WebDavService.instance;
  }

  public isConfigured(settings?: GlobalSettings): boolean {
    const s: GlobalSettings = settings !== undefined ? settings : SettingsService.getInstance().getGlobalSettings();
    return s.webDavUrl.trim().length > 0;
  }

  private buildUrl(baseUrl: string, relPath: string): string {
    const cleanBase: string = normalizeWebDavUrl(baseUrl);
    if (relPath.length === 0) {
      return cleanBase;
    }
    return cleanBase + '/' + encodePathSegments(relPath);
  }

  private buildAuthHeaders(settings: GlobalSettings, extra?: Record<string, string>): Record<string, string> {
    const headers: Record<string, string> = {
      'User-Agent': 'AliceHub'
    };
    if (settings.webDavUsername.trim().length > 0 || settings.webDavPassword.length > 0) {
      headers['Authorization'] = encodeBasicAuth(settings.webDavUsername.trim(), settings.webDavPassword);
    }
    if (extra !== undefined) {
      const keys: string[] = Object.keys(extra);
      for (let i = 0; i < keys.length; i++) {
        headers[keys[i]] = extra[keys[i]];
      }
    }
    return headers;
  }

  private async requestRaw(
    methodStr: string,
    url: string,
    headers: Record<string, string>,
    body: string | ArrayBuffer | undefined,
    expectBinary: boolean,
    cancelToken?: CancelToken
  ): Promise<RawWebDavResponse> {
    if (cancelToken !== undefined) {
      cancelToken.throwIfCancelled();
    }
    let req: http.HttpRequest | null = null;
    const abortFn = (): void => {
      if (req !== null) {
        try {
          req.destroy();
        } catch (_e) {
          // Ignore
        }
      }
    };
    try {
      req = http.createHttp();
      if (cancelToken !== undefined) {
        cancelToken.onCancel(abortFn);
      }
      const methodValue: http.RequestMethod = methodStr as http.RequestMethod;
      const options: http.HttpRequestOptions = {
        method: methodValue,
        header: headers,
        connectTimeout: 20000,
        readTimeout: 45000,
        expectDataType: expectBinary ? http.HttpDataType.ARRAY_BUFFER : http.HttpDataType.STRING
      };
      if (body !== undefined) {
        options.extraData = body;
      }
      const resp: http.HttpResponse = await req.request(url, options);
      if (expectBinary) {
        const buf: ArrayBuffer | null = resp.result instanceof ArrayBuffer ? resp.result : null;
        return { statusCode: resp.responseCode, bodyText: '', bodyBytes: buf };
      }
      const text: string = typeof resp.result === 'string' ? resp.result : String(resp.result);
      return { statusCode: resp.responseCode, bodyText: text, bodyBytes: null };
    } finally {
      if (cancelToken !== undefined) {
        cancelToken.removeOnCancel(abortFn);
      }
      if (req !== null) {
        try {
          req.destroy();
        } catch (_e) {
          // Ignore
        }
      }
    }
  }

  private async ensureRemoteDir(
    settings: GlobalSettings,
    relDir: string,
    cancelToken?: CancelToken
  ): Promise<void> {
    const clean: string = normalizeWebDavRemotePath(relDir);
    const segs: string[] = clean.split('/');
    let cur: string = '';
    for (let i = 0; i < segs.length; i++) {
      const seg: string = segs[i];
      if (seg.length === 0) {
        continue;
      }
      cur = cur.length > 0 ? cur + '/' + seg : seg;
      const url: string = this.buildUrl(settings.webDavUrl, cur) + '/';
      const resp: RawWebDavResponse = await this.requestRaw(
        'MKCOL',
        url,
        this.buildAuthHeaders(settings),
        undefined,
        false,
        cancelToken
      );
      if (
        resp.statusCode !== 200 &&
        resp.statusCode !== 201 &&
        resp.statusCode !== 204 &&
        resp.statusCode !== 301 &&
        resp.statusCode !== 405 &&
        resp.statusCode !== 409
      ) {
        throw new Error('创建远程目录失败 (HTTP ' + resp.statusCode.toString() + '): ' + cur);
      }
    }
  }

  private async listRemoteRecursive(
    settings: GlobalSettings,
    remoteGameRel: string,
    cancelToken?: CancelToken
  ): Promise<WebDavRemoteEntry[]> {
    const files: WebDavRemoteEntry[] = [];
    const queue: string[] = [remoteGameRel];
    const visited: Set<string> = new Set<string>();
    const rootUrlPath: string = extractUrlPath(this.buildUrl(settings.webDavUrl, remoteGameRel));
    let cleanRootPath: string = rootUrlPath;
    while (cleanRootPath.length > 1 && cleanRootPath.endsWith('/')) {
      cleanRootPath = cleanRootPath.substring(0, cleanRootPath.length - 1);
    }

    while (queue.length > 0) {
      const dirRel: string = queue.shift() as string;
      if (visited.has(dirRel)) {
        continue;
      }
      visited.add(dirRel);
      const dirUrl: string = this.buildUrl(settings.webDavUrl, dirRel) + '/';
      const basePath: string = extractUrlPath(dirUrl);
      const body: string =
        '<?xml version="1.0" encoding="utf-8"?>' +
        '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getcontentlength/><d:getetag/><d:getlastmodified/></d:prop></d:propfind>';
      const resp: RawWebDavResponse = await this.requestRaw(
        'PROPFIND',
        dirUrl,
        this.buildAuthHeaders(settings, {
          'Depth': '1',
          'Content-Type': 'application/xml; charset=utf-8'
        }),
        body,
        false,
        cancelToken
      );
      if (resp.statusCode === 404) {
        continue;
      }
      if (resp.statusCode !== 207 && (resp.statusCode < 200 || resp.statusCode >= 300)) {
        throw new Error('读取 WebDAV 目录失败 (HTTP ' + resp.statusCode.toString() + ')');
      }
      const entries: WebDavRemoteEntry[] = parsePropfindXml(resp.bodyText, basePath);
      for (let i = 0; i < entries.length; i++) {
        const e: WebDavRemoteEntry = entries[i];
        const childRelFromGame: string = dirRel === remoteGameRel
          ? e.relativePath
          : dirRel.substring(remoteGameRel.length + 1) + '/' + e.relativePath;
        if (e.isDirectory) {
          queue.push(dirRel + '/' + e.relativePath);
        } else {
          files.push({
            href: e.href,
            relativePath: childRelFromGame,
            isDirectory: false,
            contentLength: e.contentLength,
            etag: e.etag,
            lastModifiedMs: e.lastModifiedMs
          });
        }
      }
    }
    return files;
  }

  public async testConnection(settingsOverride?: GlobalSettings): Promise<string> {
    const settings: GlobalSettings = settingsOverride !== undefined
      ? settingsOverride
      : SettingsService.getInstance().getGlobalSettings();
    const baseUrl: string = normalizeWebDavUrl(settings.webDavUrl);
    const proto: SyncProtocol = settings.syncProtocol !== undefined ? settings.syncProtocol : 'webdav';
    if (proto !== 'webdav') {
      if (baseUrl.length === 0) {
        throw new Error('请填写有效的 ' + syncProtocolLabel(proto) + ' 服务器地址');
      }
      const remoteRoot: string = '/' + normalizeWebDavRemotePath(settings.webDavRemotePath);
      this.setKnownHostsFile();
      const res: NativeSyncResult = await alicehub.syncTestConnection(
        proto,
        baseUrl,
        settings.webDavUsername.trim(),
        settings.webDavPassword,
        remoteRoot,
        settings.syncSmbDomain.trim(),
        settings.syncSshPrivateKey,
        settings.syncTlsInsecure === true
      );
      if (!res.ok) {
        throw new Error(res.error.length > 0 ? res.error : syncProtocolLabel(proto) + ' 连接失败');
      }
      return syncProtocolLabel(proto) + ' 连接成功';
    }
    if (baseUrl.length === 0 || (!baseUrl.startsWith('http://') && !baseUrl.startsWith('https://'))) {
      throw new Error('请填写有效的 WebDAV 服务器地址 (http:// 或 https://)');
    }
    const remoteRoot: string = normalizeWebDavRemotePath(settings.webDavRemotePath);
    const rootUrl: string = this.buildUrl(baseUrl, remoteRoot) + '/';
    const resp: RawWebDavResponse = await this.requestRaw(
      'PROPFIND',
      rootUrl,
      this.buildAuthHeaders(settings, { 'Depth': '0' }),
      '<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>',
      false
    );
    if (resp.statusCode === 404) {
      await this.ensureRemoteDir(settings, remoteRoot);
      return '连接成功，已自动创建远程目录 /' + remoteRoot;
    }
    if (resp.statusCode === 207 || (resp.statusCode >= 200 && resp.statusCode < 300)) {
      return 'WebDAV 连接成功 (HTTP ' + resp.statusCode.toString() + ')';
    }
    throw new Error('WebDAV 验证失败 (HTTP ' + resp.statusCode.toString() + ')');
  }

  private async listNativeRemoteRecursive(
    sessionId: number,
    remoteGameRel: string,
    cancelToken?: CancelToken
  ): Promise<WebDavRemoteEntry[]> {
    const files: WebDavRemoteEntry[] = [];
    const queue: string[] = [remoteGameRel];
    const visited: Set<string> = new Set<string>();
    while (queue.length > 0) {
      if (cancelToken !== undefined) {
        cancelToken.throwIfCancelled();
      }
      const dirRel: string = queue.shift() as string;
      if (visited.has(dirRel)) {
        continue;
      }
      visited.add(dirRel);
      const relPrefix: string = dirRel === remoteGameRel ? '' : dirRel.substring(remoteGameRel.length + 1);
      const res: NativeSyncListResult = await alicehub.syncListDir(sessionId, dirRel, relPrefix);
      if (res.notFound) {
        continue;
      }
      if (!res.ok) {
        throw new Error(res.error.length > 0 ? res.error : '读取远程目录失败');
      }
      let parsed: RawNativeSyncEntry[] = [];
      try {
        parsed = JSON.parse(res.entriesJson) as RawNativeSyncEntry[];
      } catch (_e) {
        parsed = [];
      }
      for (let i = 0; i < parsed.length; i++) {
        const item: RawNativeSyncEntry = parsed[i];
        const name: string = item.name !== undefined ? item.name : '';
        const relPath: string = item.relPath !== undefined ? item.relPath : '';
        if (name.length === 0 || name.startsWith('.') || !isSafeRelativePath(relPath)) {
          continue;
        }
        if (item.isDir === true) {
          queue.push(dirRel + '/' + name);
        } else {
          files.push({
            href: dirRel + '/' + name,
            relativePath: relPath,
            isDirectory: false,
            contentLength: item.size !== undefined ? item.size : 0,
            etag: item.metaTag !== undefined ? item.metaTag : '',
            lastModifiedMs: item.mtimeSec !== undefined ? item.mtimeSec * 1000 : 0
          });
        }
      }
    }
    return files;
  }

  /** SFTP servers must keep the SSH host key they had the first time. */
  private setKnownHostsFile(): void {
    alicehub.syncSetKnownHostsFile(joinPath(GameStorageService.getInstance().getFilesDir(), 'sync_known_hosts'));
  }

  private async syncGameSavesNative(
    settings: GlobalSettings,
    safeKey: string,
    saveDir: string,
    onProgress?: TransferProgressCallback,
    cancelToken?: CancelToken
  ): Promise<WebDavSyncSummary> {
    const proto: SyncProtocol = settings.syncProtocol;
    const protoName: string = syncProtocolLabel(proto);
    const remoteRoot: string = normalizeWebDavRemotePath(settings.webDavRemotePath);
    const remoteGameRel: string = remoteRoot + '/' + safeKey;
    if (onProgress !== undefined) {
      onProgress({ message: '正在连接 ' + protoName + ' 并检查远程目录…', completedBytes: 0, totalBytes: 0, percent: 10 });
    }
    this.setKnownHostsFile();
    const opened: NativeSyncOpenResult = await alicehub.syncOpenSession(
      proto,
      normalizeWebDavUrl(settings.webDavUrl),
      settings.webDavUsername.trim(),
      settings.webDavPassword,
      '/' + remoteRoot,
      settings.syncSmbDomain.trim(),
      settings.syncSshPrivateKey,
      settings.syncTlsInsecure === true
    );
    if (!opened.ok || opened.sessionId <= 0) {
      throw new Error(opened.error.length > 0 ? opened.error : '连接 ' + protoName + ' 失败');
    }
    const sid: number = opened.sessionId;
    const abortFn = (): void => {
      alicehub.syncCancelSession(sid);
    };
    if (cancelToken !== undefined) {
      cancelToken.onCancel(abortFn);
    }
    try {
      const dirRes: NativeSyncResult = await alicehub.syncEnsureDir(sid, remoteGameRel);
      if (!dirRes.ok) {
        throw new Error(dirRes.error.length > 0 ? dirRes.error : '创建远程目录失败');
      }
      const remoteList: WebDavRemoteEntry[] = await this.listNativeRemoteRecursive(sid, remoteGameRel, cancelToken);
      const remote: RemoteSaveAccess = {
        ensureDir: async (relDir: string): Promise<void> => {
          const res: NativeSyncResult = await alicehub.syncEnsureDir(sid, remoteGameRel + '/' + relDir);
          if (!res.ok) {
            throw new Error(res.error.length > 0 ? res.error : '创建远程目录失败');
          }
        },
        download: async (rel: string): Promise<ArrayBuffer> => {
          const res: NativeSyncDownloadResult = await alicehub.syncDownload(sid, remoteGameRel + '/' + rel);
          if (!res.ok || res.data === null) {
            throw new Error('下载存档失败 (' + rel + '): ' + res.error);
          }
          return res.data;
        },
        upload: async (
          rel: string,
          data: ArrayBuffer,
          replaced: WebDavRemoteEntry | undefined
        ): Promise<RemoteUploadResult> => {
          const res: NativeSyncUploadResult = await alicehub.syncUpload(
            sid,
            remoteGameRel + '/' + rel,
            data,
            replaced !== undefined ? replaced.etag : '',
            replaced === undefined
          );
          if (!res.ok && res.code !== NATIVE_SYNC_CONFLICT) {
            throw new Error('上传存档失败 (' + rel + '): ' + res.error);
          }
          return { accepted: res.ok, etag: res.metaTag };
        }
      };
      return await this.mergeSaves(settings, safeKey, saveDir, remoteList, remote, onProgress, cancelToken);
    } finally {
      if (cancelToken !== undefined) {
        cancelToken.removeOnCancel(abortFn);
      }
      alicehub.syncCloseSession(sid);
    }
  }

  private async mergeSaves(
    settings: GlobalSettings,
    safeKey: string,
    saveDir: string,
    remoteList: WebDavRemoteEntry[],
    remote: RemoteSaveAccess,
    onProgress?: TransferProgressCallback,
    cancelToken?: CancelToken
  ): Promise<WebDavSyncSummary> {
    // Outside the save folder, so that restoring a save backup does not restore the state with it.
    const stateFile: string =
      joinPath(joinPath(GameStorageService.getInstance().getFilesDir(), 'save-sync-state'), safeKey + '.json');
    // The save folder is part of it: installations that share a key must not share what was synced.
    const origin: string = settings.syncProtocol + '|' + normalizeWebDavUrl(settings.webDavUrl) + '|' +
      settings.webDavUsername.trim() + '|' + normalizeWebDavRemotePath(settings.webDavRemotePath) + '|' + saveDir;
    const merge: SaveSyncMerge = new SaveSyncMerge(saveDir, remote, stateFile, origin);
    let total: number = 0;
    const summary: WebDavSyncSummary = await merge.run(remoteList, (rel: string, index: number, count: number) => {
      if (cancelToken !== undefined) {
        cancelToken.throwIfCancelled();
      }
      total = count;
      if (onProgress !== undefined) {
        onProgress({
          message: '正在同步: ' + rel,
          completedBytes: index,
          totalBytes: count,
          percent: Math.min(95, Math.round(15 + (index / count) * 80))
        });
      }
    });
    if (onProgress !== undefined) {
      onProgress({ message: '同步完成', completedBytes: total, totalBytes: total, percent: 100 });
    }
    return summary;
  }

  public async syncGameSaves(
    gameSaveKey: string,
    saveDir: string,
    onProgress?: TransferProgressCallback,
    cancelToken?: CancelToken
  ): Promise<WebDavSyncSummary> {
    const settings: GlobalSettings = SettingsService.getInstance().getGlobalSettings();
    if (!this.isConfigured(settings)) {
      throw new Error('请先在设置中配置存档同步服务器地址');
    }
    const safeKey: string = gameSaveKey.trim().replace(/[\\/:*?"<>|]/g, '_');
    if (safeKey.length === 0) {
      throw new Error('无效的游戏存档标识');
    }
    ensureDirSync(saveDir);

    if (settings.syncProtocol !== undefined && settings.syncProtocol !== 'webdav') {
      return this.syncGameSavesNative(settings, safeKey, saveDir, onProgress, cancelToken);
    }

    const remoteRoot: string = normalizeWebDavRemotePath(settings.webDavRemotePath);
    const remoteGameRel: string = remoteRoot + '/' + safeKey;
    if (onProgress !== undefined) {
      onProgress({ message: '正在连接 WebDAV 并检查远程目录…', completedBytes: 0, totalBytes: 0, percent: 10 });
    }
    await this.ensureRemoteDir(settings, remoteGameRel, cancelToken);

    const remoteList: WebDavRemoteEntry[] = await this.listRemoteRecursive(settings, remoteGameRel, cancelToken);
    const remote: RemoteSaveAccess = {
      ensureDir: async (relDir: string): Promise<void> => {
        await this.ensureRemoteDir(settings, remoteGameRel + '/' + relDir, cancelToken);
      },
      download: async (rel: string): Promise<ArrayBuffer> => {
        const resp: RawWebDavResponse = await this.requestRaw(
          'GET',
          this.buildUrl(settings.webDavUrl, remoteGameRel + '/' + rel),
          this.buildAuthHeaders(settings),
          undefined,
          true,
          cancelToken
        );
        if (resp.statusCode < 200 || resp.statusCode >= 300 || resp.bodyBytes === null) {
          throw new Error('下载存档失败 (' + rel + ', HTTP ' + resp.statusCode.toString() + ')');
        }
        return resp.bodyBytes;
      },
      upload: async (
        rel: string,
        data: ArrayBuffer,
        replaced: WebDavRemoteEntry | undefined
      ): Promise<RemoteUploadResult> => {
        const headers: Record<string, string> = { 'Content-Type': 'application/octet-stream' };
        if (replaced === undefined) {
          headers['If-None-Match'] = '*';
        } else if (replaced.etag.startsWith('"')) {
          headers['If-Match'] = replaced.etag; // Weak tags never match.
        }
        const resp: RawWebDavResponse = await this.requestRaw(
          'PUT',
          this.buildUrl(settings.webDavUrl, remoteGameRel + '/' + rel),
          this.buildAuthHeaders(settings, headers),
          data,
          false,
          cancelToken
        );
        if (resp.statusCode !== 412 && (resp.statusCode < 200 || resp.statusCode >= 300)) {
          throw new Error('上传存档失败 (' + rel + ', HTTP ' + resp.statusCode.toString() + ')');
        }
        return { accepted: resp.statusCode !== 412, etag: '' };
      }
    };
    return await this.mergeSaves(settings, safeKey, saveDir, remoteList, remote, onProgress, cancelToken);
  }
}
