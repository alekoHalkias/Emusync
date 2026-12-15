// Rename a game's ROM, save and state files on disk (#283, #289).
// Only node:* imports so it can be tested on real files.
import { existsSync, mkdirSync, readdirSync, renameSync, statSync } from "node:fs";
import { basename, dirname, extname, join } from "node:path";

export type RenameGameFilesParams = {
  romPath: string;
  savePath: string;        // current canonical save: savesRoot/OldName/old.ext
  stateFolder: string;     // current canonical state folder: statesRoot/OldName/
  newBase: string;         // sanitized title (filesystem-safe)
  reorganize: boolean;     // true: nest ROM under <dir>/<newBase>/; false: rename in place
  secondaryRomPath?: string;
};
export type RenameGameFilesResult = { ok: boolean; newRomPath: string; newSavePath: string; newStateFolder: string; newSecondaryRomPath?: string; error?: string };

const STATE_EXTS = ["state", "state.auto", "state1", "state2", "state3", "state4", "state5"];

// Wii NAND titles, PS3 savedata and the Switch NAND save area.
const EMULATOR_SAVE_TREE = /[\\/](title[\\/]0001[0-9a-f]{4}|dev_hdd0|nand[\\/]user[\\/]save)[\\/]/i;

/** True when the emulator names this save itself (Switch, Wii and PS3 title folders),
 *  so moving it would hide the save from the emulator (#764). Decided from the path
 *  because callers don't pass the console: a per-game save is always a file with an
 *  extension, a title folder is a directory (or, before it exists, has no extension).
 *  The tree check covers a file picked by hand inside a title folder. */
function isEmulatorOwnedSave(savePath: string): boolean {
  if (EMULATOR_SAVE_TREE.test(savePath)) return true;
  const st = statSync(savePath, { throwIfNoEntry: false });
  return st ? st.isDirectory() : !extname(savePath);
}

/** True when moving `from` to `to` would replace a different file (#775). The same
 *  file under both names is a case-only rename on a case-insensitive disk. */
function isTaken(from: string, to: string): boolean {
  const b = statSync(to, { throwIfNoEntry: false, bigint: true });
  if (!b) return false;
  const a = statSync(from, { throwIfNoEntry: false, bigint: true });
  return !a || a.ino !== b.ino || a.dev !== b.dev;
}

const SAVES_DIR = /^(saves?|savefiles)$/i;

/** True when the save sits directly in the saves root (saves/Old.srm) instead of in a
 *  per-game or core folder below it. Going up two levels would leave the root (#775). */
function isFlatSave(savePath: string, gameFolders: string[]): boolean {
  const parent = basename(dirname(savePath));
  if (SAVES_DIR.test(parent)) return true;
  return !gameFolders.includes(parent) && !SAVES_DIR.test(basename(dirname(dirname(savePath))));
}

// Rename a game's on-disk artifacts to a cleaned title (issue #283), and/or
// organise a flat ROM into a per-game subfolder. Generalises the old
// move-to-subfolder migration: the ROM file (and an optional second copy, e.g.
// a network ROM's local copy) is renamed to `newBase`, and the save file +
// state folder are renamed to match. Save/state targets are recomputed from
// `newBase` under the same roots; the current paths (and legacy locations) are
// migrated into them. Renames are best-effort no-ops when a source is missing
// or already at the target, so calling with an unchanged name is safe.
// Nothing is moved when a current file would replace another one; files found in
// legacy locations are moved only into a free place (#775).
export function renameGameFiles(
  { romPath, savePath, stateFolder, newBase, reorganize, secondaryRomPath }: RenameGameFilesParams,
): RenameGameFilesResult {
  let newSavePath = savePath;
  let newStateFolder = stateFolder;
  try {
    const oldBase = basename(romPath, extname(romPath));

    // ── Targets, checked before anything moves ────────────────────────────────
    const newRomPath = join(reorganize ? join(dirname(romPath), newBase) : dirname(romPath), newBase + extname(romPath));
    const newSecondaryRomPath = secondaryRomPath
      ? join(dirname(secondaryRomPath), newBase + extname(secondaryRomPath)) : undefined;
    const moveSave = !!savePath && !isEmulatorOwnedSave(savePath);
    const flatSave = moveSave
      && isFlatSave(savePath, [oldBase, basename(savePath, extname(savePath)), basename(dirname(romPath))]);
    const savesRoot = dirname(dirname(savePath));   // …/OldName/old.ext → …/
    if (moveSave) {
      newSavePath = flatSave
        ? join(dirname(savePath), newBase + extname(savePath))
        : join(savesRoot, newBase, newBase + extname(savePath));
    }
    if (stateFolder) newStateFolder = join(dirname(stateFolder), newBase);

    const current: [string, string | undefined][] = [
      [romPath, newRomPath], [secondaryRomPath ?? "", newSecondaryRomPath], [savePath, newSavePath],
      ...STATE_EXTS.map((ext): [string, string] =>
        [stateFolder && join(stateFolder, `${oldBase}.${ext}`), join(newStateFolder, `${newBase}.${ext}`)]),
    ];
    for (const [from, to] of current) {
      if (from && to && from !== to && existsSync(from) && isTaken(from, to)) {
        throw new Error(`${to} already exists. Nothing was renamed.`);
      }
    }

    // ── ROM ───────────────────────────────────────────────────────────────────
    mkdirSync(dirname(newRomPath), { recursive: true });
    if (newRomPath !== romPath && existsSync(romPath)) renameSync(romPath, newRomPath);

    // ── Secondary ROM copy (e.g. a "both" network ROM's local copy) ───────────
    if (secondaryRomPath && newSecondaryRomPath && newSecondaryRomPath !== secondaryRomPath && existsSync(secondaryRomPath)) {
      renameSync(secondaryRomPath, newSecondaryRomPath);
    }

    // ── Save file ─────────────────────────────────────────────────────────────
    // Target: savesRoot/newBase/newBase.ext, or next to the old one for a flat save.
    // Migrate the current save if present, else search common legacy locations (by
    // the OLD base) and migrate.
    if (moveSave && newSavePath !== savePath) {
      mkdirSync(dirname(newSavePath), { recursive: true });
      if (existsSync(savePath)) {
        renameSync(savePath, newSavePath);
      } else if (!flatSave && !existsSync(newSavePath)) {
        const oldFile = oldBase + (extname(savePath) || ".");
        const flatLegacy = join(savesRoot, oldFile);
        if (existsSync(flatLegacy)) {
          renameSync(flatLegacy, newSavePath);
        } else {
          try {
            for (const e of readdirSync(savesRoot, { withFileTypes: true })) {
              if (!e.isDirectory()) continue;
              const candidate = join(savesRoot, e.name, oldFile);
              if (existsSync(candidate)) { renameSync(candidate, newSavePath); break; }
            }
          } catch {}
        }
      }
    }

    // ── State folder ──────────────────────────────────────────────────────────
    // Target: statesRoot/newBase/ (folder, not a file). Migrate state files from
    // the current folder and legacy locations (matched by the OLD base).
    if (stateFolder) {
      const statesRoot = dirname(stateFolder);
      mkdirSync(newStateFolder, { recursive: true });
      const moveLegacy = (src: string, ext: string): void => {
        const target = join(newStateFolder, `${newBase}.${ext}`);
        if (existsSync(src) && !existsSync(target)) renameSync(src, target);
      };
      // From the current folder: statesRoot/OldName/oldBase.stateN → newBase.stateN
      for (const ext of STATE_EXTS) {
        const src = join(stateFolder, `${oldBase}.${ext}`);
        if (stateFolder !== newStateFolder && existsSync(src)) {
          renameSync(src, join(newStateFolder, `${newBase}.${ext}`));
        }
      }
      // Legacy flat root + core subfolders: statesRoot/[core/]oldBase.stateN
      for (const ext of STATE_EXTS) {
        moveLegacy(join(statesRoot, `${oldBase}.${ext}`), ext);
      }
      try {
        for (const e of readdirSync(statesRoot, { withFileTypes: true })) {
          if (!e.isDirectory() || e.name === newBase) continue;
          for (const ext of STATE_EXTS) {
            moveLegacy(join(statesRoot, e.name, `${oldBase}.${ext}`), ext);
          }
        }
      } catch {}
    }

    return { ok: true, newRomPath, newSavePath, newStateFolder, newSecondaryRomPath };
  } catch (e: any) {
    return { ok: false, newRomPath: romPath, newSavePath: savePath, newStateFolder: stateFolder, newSecondaryRomPath: secondaryRomPath, error: e.message };
  }
}
