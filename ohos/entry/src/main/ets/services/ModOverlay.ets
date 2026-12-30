import { fileIo as fs } from '@kit.CoreFileKit';
import {
  copyFileStreamAsync,
  ensureDirSync,
  isDirectoryPath,
  isFilePath,
  isSafeRelativePath,
  joinPath,
  parentDir,
  readTextFileSync,
  removeRecursiveAsync,
  removeRecursiveSync,
  shouldSkipImportedEntry,
  writeTextFileSync
} from './FileUtil';

const ADDED_FILE: string = '.mod_added_files.json';
const BACKUP_DIR: string = '.vanilla_backup';
const TEMP_PREFIX: string = '.mod_apply_';

interface OverlayFile {
  source: string;
  /** Path in the game folder, spelled like the entries that already exist there. */
  target: string;
}

/**
 * Puts MOD files over a game and takes them away again. Originals move to .vanilla_backup, and the
 * list of files that had no original is stored before the first change, so an installation that was
 * interrupted (full disk, killed app) can be repeated or undone. The game itself never reads a
 * half-written file.
 */
export class ModOverlay {
  private gameDir: string;
  private backupDir: string;
  /** Lower-case name -> name on disk, for each folder (relative path) looked at. */
  private listings: Map<string, Map<string, string>> = new Map<string, Map<string, string>>();

  public constructor(gameDir: string) {
    this.gameDir = gameDir;
    this.backupDir = joinPath(gameDir, BACKUP_DIR);
  }

  /** replace removes the MOD that is installed; otherwise the files go on top of it. */
  public async apply(overlayRoot: string, replace: boolean): Promise<void> {
    const sources: OverlayFile[] = [];
    await this.collect(overlayRoot, '', sources);
    if (sources.length === 0) {
      throw new Error('补丁包中没有可安装的文件');
    }
    if (replace) {
      await this.restore();
    }

    const added: Set<string> = new Set<string>(this.readAddedFiles());
    const files: OverlayFile[] = [];
    for (let i = 0; i < sources.length; i++) {
      const target: string = this.resolveTarget(sources[i].target);
      files.push({ source: sources[i].source, target: target });
      if (!isFilePath(joinPath(this.gameDir, target)) && !isFilePath(joinPath(this.backupDir, target))) {
        added.add(target);
      }
    }
    writeTextFileSync(joinPath(this.gameDir, ADDED_FILE), JSON.stringify(Array.from(added)));
    for (let i = 0; i < files.length; i++) {
      await this.applyFile(files[i], added.has(files[i].target));
    }
  }

  public canRestore(): boolean {
    return isDirectoryPath(this.backupDir) || isFilePath(joinPath(this.gameDir, ADDED_FILE));
  }

  /** Back to the original game. Can be repeated after a failure. */
  public async restore(): Promise<void> {
    const added: string[] = this.readAddedFiles();
    const parents: Set<string> = new Set<string>();
    for (let i = 0; i < added.length; i++) {
      if (isSafeRelativePath(added[i])) {
        removeRecursiveSync(joinPath(this.gameDir, added[i]));
        parents.add(parentDir('/' + added[i]).substring(1));
      }
    }
    if (isDirectoryPath(this.backupDir)) {
      await this.restoreBackups('');
      await removeRecursiveAsync(this.backupDir);
    }
    const dirs: string[] = Array.from(parents);
    for (let i = 0; i < dirs.length; i++) {
      this.removeEmptyDirs(dirs[i]);
    }
    removeRecursiveSync(joinPath(this.gameDir, ADDED_FILE));
    this.listings.clear();
  }

  private async collect(dir: string, prefix: string, out: OverlayFile[]): Promise<void> {
    const names: string[] = await fs.listFile(dir);
    for (let i = 0; i < names.length; i++) {
      const name: string = names[i];
      const lower: string = name.toLowerCase();
      // Hidden files are ours or a packer's, except the launch options of the engines.
      if (shouldSkipImportedEntry(name) ||
        (name.startsWith('.') && lower !== '.xsys35rc' && lower !== '.xsys4rc')) {
        continue;
      }
      const source: string = joinPath(dir, name);
      const target: string = prefix.length > 0 ? prefix + '/' + name : name;
      const stat: fs.Stat = await fs.lstat(source);
      if (stat.isDirectory()) {
        await this.collect(source, target, out);
      } else if (stat.isFile()) {
        out.push({ source: source, target: target });
      }
    }
  }

  private async applyFile(file: OverlayFile, isAdded: boolean): Promise<void> {
    const target: string = joinPath(this.gameDir, file.target);
    const folder: string = parentDir(target);
    ensureDirSync(folder);
    const staged: string = joinPath(folder, TEMP_PREFIX + target.substring(folder.length + 1));
    try {
      await copyFileStreamAsync(file.source, staged);
      const backup: string = joinPath(this.backupDir, file.target);
      if (!isAdded && isFilePath(target) && !isFilePath(backup)) {
        ensureDirSync(parentDir(backup));
        fs.renameSync(target, backup);
        try {
          fs.renameSync(staged, target);
        } catch (err) {
          fs.renameSync(backup, target);
          throw err instanceof Error ? err : new Error(String(err));
        }
      } else {
        fs.renameSync(staged, target);
      }
    } catch (err) {
      removeRecursiveSync(staged);
      throw err instanceof Error ? err : new Error(String(err));
    }
  }

  private async restoreBackups(prefix: string): Promise<void> {
    const names: string[] = await fs.listFile(joinPath(this.backupDir, prefix));
    for (let i = 0; i < names.length; i++) {
      const rel: string = prefix.length > 0 ? prefix + '/' + names[i] : names[i];
      const backup: string = joinPath(this.backupDir, rel);
      if (isDirectoryPath(backup)) {
        await this.restoreBackups(rel);
      } else {
        ensureDirSync(parentDir(joinPath(this.gameDir, rel)));
        fs.renameSync(backup, joinPath(this.gameDir, rel));
      }
    }
  }

  /** Windows ignores case in paths, so data/A.AFA replaces Data/a.afa. */
  private resolveTarget(rel: string): string {
    const parts: string[] = rel.split('/');
    let dir: string = '';
    for (let i = 0; i < parts.length; i++) {
      const names: Map<string, string> = this.listing(dir);
      const known: string | undefined = names.get(parts[i].toLowerCase());
      const name: string = known !== undefined ? known : parts[i];
      // Later files of the same archive must agree on the spelling of a new entry.
      names.set(parts[i].toLowerCase(), name);
      dir = dir.length > 0 ? dir + '/' + name : name;
    }
    return dir;
  }

  private listing(dir: string): Map<string, string> {
    const cached: Map<string, string> | undefined = this.listings.get(dir);
    if (cached !== undefined) {
      return cached;
    }
    const names: Map<string, string> = new Map<string, string>();
    const path: string = joinPath(this.gameDir, dir);
    if (isDirectoryPath(path)) {
      const entries: string[] = fs.listFileSync(path);
      for (let i = 0; i < entries.length; i++) {
        names.set(entries[i].toLowerCase(), entries[i]);
      }
    }
    this.listings.set(dir, names);
    return names;
  }

  private readAddedFiles(): string[] {
    const raw: string | null = readTextFileSync(joinPath(this.gameDir, ADDED_FILE));
    if (raw === null || raw.length === 0) {
      return [];
    }
    try {
      return JSON.parse(raw) as string[];
    } catch (_e) {
      return [];
    }
  }

  private removeEmptyDirs(dir: string): void {
    let cur: string = dir;
    while (cur.length > 0) {
      const path: string = joinPath(this.gameDir, cur);
      if (!isDirectoryPath(path) || fs.listFileSync(path).length > 0) {
        return;
      }
      fs.rmdirSync(path);
      cur = parentDir('/' + cur).substring(1);
    }
  }
}
