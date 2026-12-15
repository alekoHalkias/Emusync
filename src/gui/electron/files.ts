// Filesystem IPC: dialogs, save-file helpers, the rename-game-files migration,
// and a TCP reachability probe.
import { ipcMain, dialog } from "electron";
import { existsSync, writeFileSync, readFileSync, mkdirSync, readdirSync, statSync } from "fs";
import { homedir } from "os";
import { randomUUID } from "crypto";
import { spawn } from "child_process";
import { dataDir } from "./paths";
import { join, dirname } from "path";
import { renameGameFiles, type RenameGameFilesParams } from "./renameGameFiles";
import { rt } from "./runtime";

/** Newest file in a directory, or null if the dir is empty/missing. */
export function findLatestFileInDir(dirPath: string): { path: string; time: string } | null {
  try {
    if (!existsSync(dirPath)) return null;
    let latestMs = 0;
    let latest: { path: string; time: string } | null = null;
    for (const e of readdirSync(dirPath, { withFileTypes: true })) {
      if (!e.isFile()) continue;
      try {
        const fullPath = join(dirPath, e.name);
        const ms = statSync(fullPath).mtimeMs;
        if (ms > latestMs) {
          latestMs = ms;
          latest = { path: fullPath, time: new Date(ms).toISOString().slice(0, 19) };
        }
      } catch {}
    }
    return latest;
  } catch { return null; }
}

export function registerFilesIpc(): void {
  ipcMain.handle("dialog:openFile", async (_event, options: Electron.OpenDialogOptions) => {
    const result = await dialog.showOpenDialog(rt.mainWindow!, options);
    return result.canceled ? null : result.filePaths[0];
  });

  ipcMain.handle("dialog:openFolder", async () => {
    const result = await dialog.showOpenDialog(rt.mainWindow!, { properties: ["openDirectory"] });
    return result.canceled ? null : result.filePaths[0];
  });

  // Create an empty save file (+ parent dirs) if it doesn't already exist
  ipcMain.handle("files:ensure-save", (_event, savePath: string): { created: boolean } => {
    try {
      if (existsSync(savePath)) return { created: false };
      mkdirSync(dirname(savePath), { recursive: true });
      writeFileSync(savePath, Buffer.alloc(0));
      return { created: true };
    } catch { return { created: false }; }
  });

  // Get the last modified time of a save file
  ipcMain.handle("files:get-save-time", (_event, savePath: string): string | null => {
    try {
      if (!existsSync(savePath)) return null;
      const stats = statSync(savePath);
      return stats.mtime.toISOString().slice(0, 19);
    } catch { return null; }
  });

  // Bare existence check, used by the Refresh locations scan (issue #616).
  ipcMain.handle("files:exists", (_event, p: string): boolean => existsSync(p));

  // Regular-file size, 0 for a folder/missing path: half of the ROM identity key (#731).
  ipcMain.handle("files:size", (_event, p: string): number => {
    try { const st = statSync(p); return st.isFile() ? st.size : 0; } catch { return 0; }
  });

  // Network-share identity (issue #644): read the folder's .emusync-share-id marker,
  // creating one when absent. id is null when there is no marker and it is not writable.
  ipcMain.handle("files:ensure-share-marker", (_event, folder: string): { id: string | null; created: boolean } => {
    const marker = join(folder, ".emusync-share-id");
    try {
      const existing = readFileSync(marker, "utf-8").trim();
      if (existing) return { id: existing, created: false };
    } catch { /* absent or unreadable - try to create */ }
    try {
      const id = randomUUID();
      writeFileSync(marker, id + "\n");
      return { id, created: true };
    } catch { return { id: null, created: false }; }
  });

  // Compute the SHA-256 hex digest of a file (issue #579).
  ipcMain.handle("files:get-file-hash", (_event, filePath: string): Promise<string> => {
    return new Promise((resolve, reject) => {
      const proc = spawn(rt.PYTHON, ["-c",
        "import hashlib,sys\nh=hashlib.sha256()\nf=open(sys.argv[1],'rb')\nfor b in iter(lambda:f.read(1<<20),b''): h.update(b)\nprint(h.hexdigest())",
        filePath,
      ]);
      let output = "";
      proc.stdout.on("data", (d: Buffer) => (output += d.toString()));
      proc.stderr.on("data", (d: Buffer) => { /* ignore */ });
      proc.on("close", (code) => {
        if (code === 0) resolve(output.trim());
        else reject(new Error(`hash failed (code ${code})`));
      });
      proc.on("error", (e: Error) => reject(e));
    });
  });

  ipcMain.handle("files:get-latest-in-folder", (_event, dirPath: string) =>
    findLatestFileInDir(dirPath)
  );

  // PS2 per-game last-played from PCSX2's playtime.dat (issue #301). `emusync run`
  // learns each game's disc serial into <data dir>/ps2_serials.json; here we join
  // that with the live playtime.dat (serial → last-played) so the game list can
  // show a real per-game date despite the shared memory card. Returns {slug: ISO}.
  ipcMain.handle("files:get-ps2-last-played", (): Record<string, string> => {
    const out: Record<string, string> = {};
    try {
      const home = homedir();
      const mapPath = join(dataDir(), "ps2_serials.json");
      if (!existsSync(mapPath)) return out;
      const map = JSON.parse(readFileSync(mapPath, "utf-8")) as Record<string, string>;

      const ptFile = [
        join(home, ".config/PCSX2/inis/playtime.dat"),
        join(home, ".var/app/net.pcsx2.PCSX2/config/PCSX2/inis/playtime.dat"),
      ].find(p => existsSync(p));
      if (!ptFile) return out;

      const lastPlayed: Record<string, number> = {};
      for (const line of readFileSync(ptFile, "utf-8").split("\n")) {
        const parts = line.trim().split(/\s+/);
        if (parts.length >= 3) {
          const lp = parseInt(parts[2], 10);
          if (!isNaN(lp)) lastPlayed[parts[0]] = lp;
        }
      }
      for (const [slug, serial] of Object.entries(map)) {
        const lp = lastPlayed[serial];
        if (lp) out[slug] = new Date(lp * 1000).toISOString();
      }
    } catch { /* best effort — no PS2 activity shown */ }
    return out;
  });

  // TCP probe — resolves true if a TCP connection to ip:port succeeds within 2 s
  ipcMain.handle("device:probe", (_event, ip: string, port: number): Promise<boolean> => {
    return new Promise((resolve) => {
      const net = require("net");
      const socket = new net.Socket();
      let settled = false;
      const finish = (result: boolean) => {
        if (settled) return;
        settled = true;
        socket.destroy();
        resolve(result);
      };
      socket.setTimeout(2000);
      socket.connect(port, ip, () => finish(true));
      socket.on("error", () => finish(false));
      socket.on("timeout", () => finish(false));
    });
  });

  ipcMain.handle("files:rename-game-files", (_event, params: RenameGameFilesParams) => renameGameFiles(params));
}
