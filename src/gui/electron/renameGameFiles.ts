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

// Rename a game's on-disk artifacts to a cleaned title (issue #283), and/or
// organise a flat ROM into a per-game subfolder. Generalises the old
// move-to-subfolder migration: the ROM file (and an optional second copy, e.g.
// a network ROM's local copy) is renamed to `newBase`, and the save file +
// state folder are renamed to match. Save/state targets are recomputed from
// `newBase` under the same roots; the current paths (and legacy locations) are
// migrated into them. Renames are best-effort no-ops when a source is missing
// or already at the target, so calling with an unchanged name is safe.
export function renameGameFiles(
  { romPath, savePath, stateFolder, newBase, reorganize, secondaryRomPath }: RenameGameFilesParams,
): RenameGameFilesResult {
  let newSavePath = savePath;
  let newStateFolder = stateFolder;
  try {
    const oldBase = basename(romPath, extname(romPath));

    // ── ROM ───────────────────────────────────────────────────────────────────
    const newRomDir = reorganize ? join(dirname(romPath), newBase) : dirname(romPath);
    mkdirSync(newRomDir, { recursive: true });
    const newRomPath = join(newRomDir, newBase + extname(romPath));
    if (newRomPath !== romPath && existsSync(romPath)) renameSync(romPath, newRomPath);

    // ── Secondary ROM copy (e.g. a "both" network ROM's local copy) ───────────
    let newSecondaryRomPath: string | undefined;
    if (secondaryRomPath) {
      newSecondaryRomPath = join(dirname(secondaryRomPath), newBase + extname(secondaryRomPath));
      if (newSecondaryRomPath !== secondaryRomPath && existsSync(secondaryRomPath)) {
        renameSync(secondaryRomPath, newSecondaryRomPath);
      }
    }

    // ── Save file ─────────────────────────────────────────────────────────────
    // Target: savesRoot/newBase/newBase.ext. Migrate the current save if present,
    // else search common legacy locations (by the OLD base) and migrate.
    if (savePath && !isEmulatorOwnedSave(savePath)) {
      const saveExt   = extname(savePath);
      const savesRoot = dirname(dirname(savePath));   // …/OldName/old.ext → …/
      newSavePath     = join(savesRoot, newBase, newBase + saveExt);
      if (newSavePath !== savePath) {
        mkdirSync(dirname(newSavePath), { recursive: true });
        if (existsSync(savePath)) {
          renameSync(savePath, newSavePath);
        } else {
          const ext = saveExt.slice(1);
          const flatLegacy = join(savesRoot, `${oldBase}.${ext}`);
          if (existsSync(flatLegacy)) {
            renameSync(flatLegacy, newSavePath);
          } else {
            try {
              for (const e of readdirSync(savesRoot, { withFileTypes: true })) {
                if (!e.isDirectory()) continue;
                const candidate = join(savesRoot, e.name, `${oldBase}.${ext}`);
                if (existsSync(candidate)) { renameSync(candidate, newSavePath); break; }
              }
            } catch {}
          }
        }
      }
    }

    // ── State folder ──────────────────────────────────────────────────────────
    // Target: statesRoot/newBase/ (folder, not a file). Migrate state files from
    // the current folder and legacy locations (matched by the OLD base).
    if (stateFolder) {
      const statesRoot = dirname(stateFolder);
      newStateFolder   = join(statesRoot, newBase);
      mkdirSync(newStateFolder, { recursive: true });
      const stateExts  = ["state", "state.auto", "state1", "state2", "state3", "state4", "state5"];
      // From the current folder: statesRoot/OldName/oldBase.stateN → newBase.stateN
      for (const ext of stateExts) {
        const src = join(stateFolder, `${oldBase}.${ext}`);
        if (stateFolder !== newStateFolder && existsSync(src)) {
          renameSync(src, join(newStateFolder, `${newBase}.${ext}`));
        }
      }
      // Legacy flat root + core subfolders: statesRoot/[core/]oldBase.stateN
      for (const ext of stateExts) {
        const src = join(statesRoot, `${oldBase}.${ext}`);
        if (existsSync(src)) renameSync(src, join(newStateFolder, `${newBase}.${ext}`));
      }
      try {
        for (const e of readdirSync(statesRoot, { withFileTypes: true })) {
          if (!e.isDirectory() || e.name === newBase) continue;
          for (const ext of stateExts) {
            const src = join(statesRoot, e.name, `${oldBase}.${ext}`);
            if (existsSync(src)) renameSync(src, join(newStateFolder, `${newBase}.${ext}`));
          }
        }
      } catch {}
    }

    return { ok: true, newRomPath, newSavePath, newStateFolder, newSecondaryRomPath };
  } catch (e: any) {
    return { ok: false, newRomPath: romPath, newSavePath, newStateFolder, newSecondaryRomPath: secondaryRomPath, error: e.message };
  }
}
