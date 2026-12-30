import { fileIo as fs } from '@kit.CoreFileKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import {
  computeFileSha256Sync,
  ensureDirSync,
  isDirectoryPath,
  joinPath,
  parentDir,
  readTextFileSync,
  writeTextFileSync
} from './FileUtil';

const LOG_DOMAIN: number = 0xA11C;
const LOG_TAG: string = 'SaveSyncMerge';

export interface WebDavRemoteEntry {
  href: string;
  relativePath: string;
  isDirectory: boolean;
  contentLength: number;
  etag: string;
  lastModifiedMs: number;
}

export interface WebDavSyncSummary {
  pushed: number;
  pulled: number;
  conflicts: number;
  skipped: number;
}

export interface RemoteUploadResult {
  /** False if the remote file changed after it was listed; nothing was written then. */
  accepted: boolean;
  /** ETag of the uploaded file, or '' if the server did not report one. */
  etag: string;
}

/** The game's save folder on the server. Paths are relative to it. */
export interface RemoteSaveAccess {
  ensureDir: (relDir: string) => Promise<void>;
  download: (rel: string) => Promise<ArrayBuffer>;
  /** replaced is the entry that the file overwrites, or undefined if there is none yet. */
  upload: (rel: string, data: ArrayBuffer, replaced: WebDavRemoteEntry | undefined) => Promise<RemoteUploadResult>;
}

/** What both sides held after the last sync of a file. */
interface SyncBaseline {
  hash: string;
  tag: string;
}

interface SyncState {
  origin: string;
  files: Record<string, SyncBaseline>;
}

function errorMessage(err: Object): string {
  return err instanceof Error ? err.message : String(err);
}

/** Files that clients keep next to the saves but never sync (see hub_webdav_should_ignore_name). */
export function isIgnoredSaveName(name: string): boolean {
  const lower: string = name.toLowerCase();
  if (lower.length === 0 || lower.startsWith('.') || lower.includes('.conflict-') || lower.includes('.conflict.')) {
    return true;
  }
  if (lower === 'crash.log' || lower === 'crash_history.log' || lower === 'last_error.log') {
    return true;
  }
  const suffixes: string[] = ['.tmp', '.part', '.hub-tmp', '.hub-old', '.hub-edit.bak', '.webdav_tmp', '.sync_tmp'];
  for (let i = 0; i < suffixes.length; i++) {
    if (lower.endsWith(suffixes[i])) {
      return true;
    }
  }
  return false;
}

function isIgnoredSavePath(rel: string): boolean {
  const names: string[] = rel.split('/');
  for (let i = 0; i < names.length; i++) {
    if (isIgnoredSaveName(names[i])) {
      return true;
    }
  }
  return false;
}

function conflictCopyPath(rel: string): string {
  const stamp: string = new Date().toISOString().replace(/[-:]/g, '').replace('T', '-').substring(0, 15);
  const nameStart: number = rel.lastIndexOf('/') + 1;
  const dot: number = rel.lastIndexOf('.');
  const end: number = dot > nameStart ? dot : rel.length;
  return rel.substring(0, end) + '.conflict-' + stamp + rel.substring(end);
}

/** Identifies a version of a remote file; '' if the server tells nothing usable. */
function versionTag(entry: WebDavRemoteEntry): string {
  if (entry.etag.length > 0) {
    return entry.etag;
  }
  return entry.lastModifiedMs > 0 ? entry.lastModifiedMs.toString() + ':' + entry.contentLength.toString() : '';
}

/**
 * Two-way sync of one save folder. The baseline of the last sync tells a file that one side
 * changed from one that both changed. In the latter case the newer save wins, but the other
 * version is kept locally as "<name>.conflict-<time>.<ext>".
 */
export class SaveSyncMerge {
  private readonly saveDir: string;
  private readonly remote: RemoteSaveAccess;
  private readonly stateFile: string;
  private readonly origin: string;
  private readonly baselines: Map<string, SyncBaseline> = new Map<string, SyncBaseline>();
  private readonly summary: WebDavSyncSummary = { pushed: 0, pulled: 0, conflicts: 0, skipped: 0 };

  /** origin names the server folder: a baseline of another one says nothing about this one. */
  constructor(saveDir: string, remote: RemoteSaveAccess, stateFile: string, origin: string) {
    this.saveDir = saveDir;
    this.remote = remote;
    this.stateFile = stateFile;
    this.origin = origin;
  }

  /** onFile is called before each file and may throw to stop, for example when cancelled. */
  public async run(
    remoteList: WebDavRemoteEntry[],
    onFile: (rel: string, index: number, total: number) => void
  ): Promise<WebDavSyncSummary> {
    this.loadBaselines();
    const remoteFiles: Map<string, WebDavRemoteEntry> = new Map<string, WebDavRemoteEntry>();
    for (let i = 0; i < remoteList.length; i++) {
      if (!isIgnoredSavePath(remoteList[i].relativePath)) {
        remoteFiles.set(remoteList[i].relativePath, remoteList[i]);
      }
    }
    const localTimes: Map<string, number> = new Map<string, number>();
    this.collectLocal(this.saveDir, '', localTimes);

    const names: Set<string> = new Set<string>();
    remoteFiles.forEach((_entry: WebDavRemoteEntry, rel: string) => {
      names.add(rel);
    });
    localTimes.forEach((_time: number, rel: string) => {
      names.add(rel);
    });
    const ordered: string[] = Array.from(names);
    ordered.sort();

    try {
      for (let i = 0; i < ordered.length; i++) {
        onFile(ordered[i], i, ordered.length);
        await this.syncFile(ordered[i], localTimes.get(ordered[i]), remoteFiles.get(ordered[i]));
      }
    } finally {
      // Files synced before a failure stay on record.
      this.saveBaselines();
    }
    return this.summary;
  }

  private async syncFile(
    rel: string,
    localTimeMs: number | undefined,
    remote: WebDavRemoteEntry | undefined
  ): Promise<void> {
    if (localTimeMs === undefined) {
      if (remote !== undefined) {
        const temp: string = await this.downloadToTemp(remote);
        this.pull(rel, temp, computeFileSha256Sync(temp), remote);
      }
      return;
    }
    const localHash: string = computeFileSha256Sync(joinPath(this.saveDir, rel));
    if (remote === undefined) {
      const slash: number = rel.lastIndexOf('/');
      if (slash > 0) {
        await this.remote.ensureDir(rel.substring(0, slash));
      }
      await this.push(rel, localHash, undefined);
      return;
    }

    const base: SyncBaseline | undefined = this.baselines.get(rel);
    const localChanged: boolean = base === undefined || base.hash !== localHash;
    const tag: string = versionTag(remote);
    if (base !== undefined && tag.length > 0 && base.tag === tag) {
      if (localChanged) {
        await this.push(rel, localHash, remote);
      } else {
        this.summary.skipped += 1;
      }
      return;
    }

    const temp: string = await this.downloadToTemp(remote);
    const remoteHash: string = computeFileSha256Sync(temp);
    if (remoteHash === localHash) {
      fs.unlinkSync(temp);
      this.baselines.set(rel, { hash: localHash, tag: tag });
      this.summary.skipped += 1;
    } else if (!localChanged) {
      this.pull(rel, temp, remoteHash, remote);
    } else if (base !== undefined && base.hash === remoteHash) {
      fs.unlinkSync(temp);
      await this.push(rel, localHash, remote);
    } else {
      this.summary.conflicts += 1;
      const copy: string = joinPath(this.saveDir, conflictCopyPath(rel));
      if (remote.lastModifiedMs > localTimeMs + 2000) {
        fs.renameSync(joinPath(this.saveDir, rel), copy);
        this.pull(rel, temp, remoteHash, remote);
      } else {
        fs.renameSync(temp, copy);
        await this.push(rel, localHash, remote);
      }
    }
  }

  private async push(rel: string, hash: string, replaced: WebDavRemoteEntry | undefined): Promise<void> {
    const result: RemoteUploadResult =
      await this.remote.upload(rel, this.readFile(joinPath(this.saveDir, rel)), replaced);
    if (!result.accepted) {
      // Another device was faster. The next sync sees its version and merges it.
      hilog.warn(LOG_DOMAIN, LOG_TAG, 'Remote %{public}s changed during sync', rel);
      this.summary.conflicts += 1;
      return;
    }
    // Without a tag the next sync compares the contents once and fills it in.
    this.baselines.set(rel, { hash: hash, tag: result.etag });
    this.summary.pushed += 1;
  }

  private pull(rel: string, temp: string, hash: string, remote: WebDavRemoteEntry): void {
    fs.renameSync(temp, joinPath(this.saveDir, rel));
    this.baselines.set(rel, { hash: hash, tag: versionTag(remote) });
    this.summary.pulled += 1;
  }

  /** Never write into the save itself: a full disk or a crash would leave it truncated. */
  private async downloadToTemp(entry: WebDavRemoteEntry): Promise<string> {
    const data: ArrayBuffer = await this.remote.download(entry.relativePath);
    if (entry.contentLength > 0 && data.byteLength !== entry.contentLength) {
      throw new Error('下载存档不完整: ' + entry.relativePath);
    }
    const temp: string = joinPath(this.saveDir, entry.relativePath) + '.sync.tmp';
    ensureDirSync(parentDir(temp));
    const file: fs.File = fs.openSync(temp, fs.OpenMode.READ_WRITE | fs.OpenMode.CREATE | fs.OpenMode.TRUNC);
    try {
      if (data.byteLength > 0 && fs.writeSync(file.fd, data) !== data.byteLength) {
        throw new Error('写入存档失败: ' + entry.relativePath);
      }
    } finally {
      fs.closeSync(file.fd);
    }
    return temp;
  }

  private readFile(path: string): ArrayBuffer {
    const file: fs.File = fs.openSync(path, fs.OpenMode.READ_ONLY);
    try {
      const data: ArrayBuffer = new ArrayBuffer(fs.statSync(path).size);
      if (data.byteLength > 0 && fs.readSync(file.fd, data) !== data.byteLength) {
        throw new Error('读取存档失败: ' + path);
      }
      return data;
    } finally {
      fs.closeSync(file.fd);
    }
  }

  private collectLocal(dir: string, prefix: string, out: Map<string, number>): void {
    if (!isDirectoryPath(dir)) {
      return;
    }
    const names: string[] = fs.listFileSync(dir);
    for (let i = 0; i < names.length; i++) {
      if (isIgnoredSaveName(names[i])) {
        continue;
      }
      const path: string = joinPath(dir, names[i]);
      const stat: fs.Stat = fs.statSync(path);
      if (stat.isDirectory()) {
        this.collectLocal(path, prefix + names[i] + '/', out);
      } else if (stat.isFile()) {
        out.set(prefix + names[i], stat.mtime * 1000);
      }
    }
  }

  private loadBaselines(): void {
    const text: string | null = readTextFileSync(this.stateFile);
    if (text === null || text.length === 0) {
      return;
    }
    try {
      const state: SyncState = JSON.parse(text) as SyncState;
      if (state.origin !== this.origin) {
        return;
      }
      const names: string[] = Object.keys(state.files);
      for (let i = 0; i < names.length; i++) {
        const entry: SyncBaseline = state.files[names[i]];
        this.baselines.set(names[i], { hash: entry.hash, tag: entry.tag });
      }
    } catch (err) {
      // The next comparison of contents rebuilds it.
      hilog.warn(LOG_DOMAIN, LOG_TAG, 'Ignoring unreadable sync state: %{public}s', errorMessage(err as Object));
      this.baselines.clear();
    }
  }

  private saveBaselines(): void {
    const files: Record<string, SyncBaseline> = {};
    this.baselines.forEach((entry: SyncBaseline, rel: string) => {
      files[rel] = entry;
    });
    const state: SyncState = { origin: this.origin, files: files };
    try {
      writeTextFileSync(this.stateFile, JSON.stringify(state));
    } catch (err) {
      hilog.warn(LOG_DOMAIN, LOG_TAG, 'Could not save sync state: %{public}s', errorMessage(err as Object));
    }
  }
}
