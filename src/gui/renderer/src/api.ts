/** Thin wrapper around the EmuSync Python REST API. */
import protocol from "../../../shared/protocol.json";

export type GameDeviceConfig = {
  rom_path: string;
  save_path: string;
  launch_command: string;
  state_path?: string;
  rom_folder_path?: string;
  // Network-ROM source fields (issue #255).
  rom_source?: string;        // 'local' | 'network'
  rom_rel_path?: string;
  local_rom_path?: string;
  rom_sha256?: string;
  rom_size?: number;          // ROM file size on this device; omitted = server keeps stored value (#731)
  // Transient hints (not stored on the game) used to populate the console row's
  // per-console network/local folders during a network import.
  device_network_folder?: string;
  device_local_folder?: string;
};

export type Game = { slug: string; name: string; console?: string; sgdb_game_id?: number | null; switch_title_id?: string; favorite?: boolean; save_owner?: string };
export type Device = { id: string; name: string; last_ip?: string | null; last_seen_at?: string | null };
export type LockInfo = { locked: boolean; device_id?: string; acquired_at?: string };
export type SaveMeta = { hash: string; pushed_at: string; device_id: string } | null;

let _base = "http://localhost:8765";
let _pin = "";
let _deviceId = "";
let _deviceName = "";

export function configure(host: string, port: number, pin: string): void {
  _base = `http://${host || "localhost"}:${port || 8765}`;
  _pin = pin;
}

export const getDeviceId = (): string => _deviceId;

export function configureDevice(deviceId: string, deviceName: string): void {
  _deviceId = deviceId;
  _deviceName = deviceName;
}

const _headers = (): Record<string, string> => ({
  "Authorization": `Bearer ${_pin}`,
  "X-Device-ID": _deviceId,
  "X-Device-Name": _deviceName,
  "X-EmuSync-Protocol": String(protocol.version),
});

async function _fetch<T>(method: string, path: string, body?: unknown, timeoutMs = 5000): Promise<T> {
  const res = await fetch(`${_base}${path}`, {
    method,
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ..._headers(),
    },
    body: body != null ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!res.ok) {
    const msg = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(msg.detail ?? res.statusText);
  }
  return res.json();
}

/** False when the server can't be reached; throws when it speaks another protocol version (#770). */
export async function health(): Promise<boolean> {
  let server = 1;  // a server that reports no version
  try {
    const res = await fetch(`${_base}/health`, { signal: AbortSignal.timeout(4000) });
    if (!res.ok) return false;
    server = (await res.json()).protocol ?? server;
  } catch {
    return false;
  }
  if (server !== protocol.version) {  // same text as server/protocol.py
    throw new Error(`EmuSync versions do not match (server protocol ${server}, this device ${protocol.version}). ` +
      `Update EmuSync on ${server < protocol.version ? "the server" : "this device"}. Nothing is synced until then.`);
  }
  return true;
}


export type GameOverview = {
  slug: string;
  name: string;
  console: string;
  locked: boolean;
  lock_device_id: string | null;
  last_push: string | null;
  is_local: boolean;
  rom_path: string;
  save_path: string;
  state_path: string;
  launch_command: string;
  rom_folder_path: string;
  rom_source: string;        // 'local' | 'network' (issue #255)
  rom_rel_path: string;
  local_rom_path: string;
  rom_size: number;          // 0 = unknown (#731)
  favorite?: boolean;        // shared by every device (#755); absent on older servers
  save_owner?: string;       // shared save group root (#756); '' = own timeline
};

/** One call returning lock + last save + this device's config for every game. */
export const gamesOverview = (): Promise<GameOverview[]> => _fetch("GET", "/games/overview");

export const listGames = (): Promise<Game[]> => _fetch("GET", "/games");
export const getGame = (slug: string): Promise<Game> => _fetch("GET", `/games/${slug}`);
/** Create a game; with `rom`, the server returns an existing game holding the same ROM instead (`matched`, #731). */
export const addGame = (name: string, console?: string, rom?: { filename: string; size: number }): Promise<Game & { matched?: boolean }> =>
  _fetch("POST", "/games", { name, console, ...(rom ? { rom_filename: rom.filename, rom_size: rom.size } : {}) });
export const updateGame = (slug: string, name: string): Promise<Game> =>
  _fetch("PUT", `/games/${slug}`, { name });
/** Star/unstar a game for every device (#755). */
export const setFavorite = (slug: string, favorite: boolean): Promise<Game> =>
  _fetch("PUT", `/games/${slug}/favorite`, { favorite });
/** Share a game's save with `target`'s group (#756); `keep` picks the surviving save when both have one. */
export const linkSave = (slug: string, target: string, keep: "self" | "target"): Promise<Game> =>
  _fetch("PUT", `/games/${slug}/save-link`, { target, keep }, 120_000);  // server copies save/state blobs
export const unlinkSave = (slug: string): Promise<Game> =>
  _fetch("DELETE", `/games/${slug}/save-link`, undefined, 120_000);
export const removeGame = (slug: string): Promise<void> => _fetch("DELETE", `/games/${slug}`);
// Unlinks the game from this device only — the game, its saves/states, and
// every other device's config are untouched (issue #343, tier 1 of delete).
export const removeGameDevice = (slug: string): Promise<void> => _fetch("DELETE", `/games/${slug}/device`);

// Persists a manually-picked SteamGridDB game match (issue #325), shared
// across every device via this same server-side row. The PUT route requires
// `name`, so fetch the game's current name first rather than widen the route
// to allow a partial update.
export const setGameSgdbId = async (slug: string, sgdbGameId: number): Promise<Game> => {
  const game = await getGame(slug);
  return _fetch("PUT", `/games/${slug}`, { name: game.name, sgdb_game_id: sgdbGameId });
};

// Persists a title ID discovered by name lookup (issue #448) — same shape as
// setGameSgdbId above, the PUT route requires `name` so fetch it first.
export const setGameSwitchTitleId = async (slug: string, switchTitleId: string): Promise<Game> => {
  const game = await getGame(slug);
  return _fetch("PUT", `/games/${slug}`, { name: game.name, switch_title_id: switchTitleId });
};

export const getGameDevice = (slug: string): Promise<GameDeviceConfig> =>
  _fetch("GET", `/games/${slug}/device`);

// A network-drive config for this game on any device (issue #270) — lets a
// device without the game join the rel-path to its own mount root.
export type GameNetworkSource = {
  console: string;
  device_id: string;
  device_name: string;
  rom_path: string;
  rom_rel_path: string;
  launch_command: string;
  save_path: string;
  state_path: string;
  rom_folder_path: string;
  share_id: string;           // source console's network share ID (#644); '' when unregistered
};
export const getGameNetworkSource = (slug: string): Promise<GameNetworkSource> =>
  _fetch("GET", `/games/${slug}/network-source`);
export const setGameDevice = (slug: string, cfg: GameDeviceConfig): Promise<void> =>
  _fetch("PUT", `/games/${slug}/device`, cfg);

export const getLock = (slug: string): Promise<LockInfo> => _fetch("GET", `/games/${slug}/lock`);
export const releaseLock = (slug: string): Promise<void> => _fetch("DELETE", `/games/${slug}/lock`);
export const getSaveMeta = async (slug: string): Promise<SaveMeta> => {
  const res = await fetch(`${_base}/games/${slug}/save/meta`, {
    headers: _headers(),
    signal: AbortSignal.timeout(5000),
  });
  if (res.status === 204 || !res.ok) return null;
  return res.json();
};

export const getStateMeta = async (slug: string): Promise<SaveMeta> => {
  const res = await fetch(`${_base}/games/${slug}/state/meta`, {
    headers: _headers(),
    signal: AbortSignal.timeout(5000),
  });
  if (res.status === 204 || !res.ok) return null;
  return res.json();
};

export const getConsoleMemcardMeta = async (consoleKey: string): Promise<SaveMeta> => {
  const res = await fetch(`${_base}/consoles/${consoleKey}/memcard/meta`, {
    headers: _headers(),
    signal: AbortSignal.timeout(5000),
  });
  if (res.status === 204 || !res.ok) return null;
  return res.json();
};

export const listDevices = (): Promise<Device[]> => _fetch("GET", "/devices");
// Authenticated no-op. Also double-duty as a presence heartbeat — polled
// every 5s by ServerStatusButton alongside health() so an idle-but-open GUI
// keeps this device's last_seen_at fresh instead of "going offline" (#450).
export const whoami = (): Promise<{ device_id: string }> => _fetch("GET", "/whoami");
export const removeDevice = (deviceId: string): Promise<void> => _fetch("DELETE", `/devices/${deviceId}`);

export type ActivityEvent = {
  type: string;
  game_slug: string | null;
  device_id: string | null;
  device_name: string | null;
  rom_path: string | null;
  occurred_at: string;
};

export const listEvents = (): Promise<ActivityEvent[]> => _fetch("GET", "/events");


// Devices that have this game configured, with their ROM/save paths (the
// `/games/{slug}/devices` payload carries more than a bare Device).
export type DeviceForGame = Device & {
  rom_path?: string; save_path?: string; state_path?: string; rom_folder_path?: string;
};
export const listGameDevices = (slug: string): Promise<DeviceForGame[]> => _fetch("GET", `/games/${slug}/devices`);

export type SaveVersion = { id: string; device_id: string; hash: string; pushed_at: string; size: number };

/** Retained save generations for a game, newest first (issue #7). */
export const listSaveHistory = (slug: string): Promise<SaveVersion[]> =>
  _fetch("GET", `/games/${slug}/save/history`);
/** Make a past save version current on the server. */
export const restoreSave = (slug: string, versionId: string): Promise<{ hash: string; pushed_at: string }> =>
  _fetch("POST", `/games/${slug}/save/restore`, { version_id: versionId });

/** Retained state generations for a game, newest first (issue #7/#285). */
export const listStateHistory = (slug: string): Promise<SaveVersion[]> =>
  _fetch("GET", `/games/${slug}/state/history`);
/** Make a past state version current on the server. */
export const restoreState = (slug: string, versionId: string): Promise<{ hash: string; pushed_at: string }> =>
  _fetch("POST", `/games/${slug}/state/restore`, { version_id: versionId });

/** Retained generations of a shared console memcard, newest first (issue #480). */
export const listConsoleSaveHistory = (consoleKey: string): Promise<SaveVersion[]> =>
  _fetch("GET", `/consoles/${consoleKey}/memcard/history`);
/** Make a past shared-memcard version current on the server. */
export const restoreConsoleSave = (consoleKey: string, versionId: string): Promise<{ hash: string; pushed_at: string }> =>
  _fetch("POST", `/consoles/${consoleKey}/memcard/restore`, { version_id: versionId });

// ── integrity / recovery (issue #285) ───────────────────────────────────────────

export type IntegrityReason = "zero_byte" | "shrank" | "hash_mismatch" | "file_missing";
export type BlobIntegrity = {
  status: "ok" | "damaged" | "missing";
  reasons: IntegrityReason[];
  size: number | null;
  hash: string | null;
  pushed_at: string | null;
  prior_size: number | null;
  last_good_version_id: string | null;
};
export type GameIntegrity = { save: BlobIntegrity; state: BlobIntegrity };

/** Integrity verdicts for a game's current save + state blobs (recomputed). */
export const getGameIntegrity = (slug: string): Promise<GameIntegrity> =>
  _fetch("GET", `/games/${slug}/integrity`);
/** Re-run the library-wide integrity sweep and return the damaged blobs. */
export const rescanIntegrity = (): Promise<{ scanned: number; damaged: Array<{ slug: string; name: string; kind: string; reasons: IntegrityReason[]; last_good_version_id: string | null }> }> =>
  _fetch("POST", "/integrity/rescan");

export type DeviceConsole = { id?: string; console_name: string; device_game_folder: string; device_save_folder: string; device_state_folder?: string; device_emulator: string; device_network_folder?: string; device_local_folder?: string; device_extra_folders?: string[]; network_share_id?: string };
export type DeviceGameDevice = { slug: string; name: string; console?: string; rom_path: string; save_path: string };

/** Replace all six folder fields on one of this device's console rows (#539); `device_extra_folders` (#629) is kept when omitted. */
export const updateDeviceConsole = (deviceId: string, consoleId: string, c: Omit<DeviceConsole, "id" | "console_name">): Promise<{ ok: boolean }> =>
  _fetch("PUT", `/devices/${deviceId}/consoles/${consoleId}`, c);
/** Share IDs other devices registered for a console (#644); compare against this device's marker-file ID. */
export type ConsoleShare = { device_id: string; device_name: string; share_id: string };
export const getConsoleShares = (consoleName: string): Promise<ConsoleShare[]> =>
  _fetch("GET", `/consoles/${encodeURIComponent(consoleName)}/shares`);
export const getDeviceConsoles = (deviceId: string): Promise<DeviceConsole[]> =>
  _fetch("GET", `/devices/${deviceId}/consoles`);
export const getDeviceGameDevices = (deviceId: string): Promise<DeviceGameDevice[]> =>
  _fetch("GET", `/devices/${deviceId}/game-devices`);
export const createPullRequest = (slug: string, fromDeviceId: string, destinationPath: string, kind?: string): Promise<{ pull_request_id: string; status: string; source_online: boolean }> =>
  _fetch("POST", `/games/${slug}/rom-pull-request`, { from_device_id: fromDeviceId, destination_path: destinationPath, ...(kind ? { kind } : {}) });

/** A cross-device ROM request (#660). Pending = this device is the source; outgoing = this device asked. */
export type PullRequestRow = {
  id: string; slug: string; game_name: string; kind: string;
  to_device_id?: string; from_device_id?: string; status?: string; requested_at: string;
};
export const listPendingPullRequests = (): Promise<PullRequestRow[]> =>
  _fetch("GET", "/rom-pull-requests/pending");
export const listOutgoingPullRequests = (): Promise<PullRequestRow[]> =>
  _fetch("GET", "/rom-pull-requests/outgoing");

// ── save conflicts (issue #243) ────────────────────────────────────────────────

export type SaveConflict = {
  id: string;
  // Exactly one of (game_slug, game_name) / console_key is set — a shared-
  // memcard console's card conflict has no game row to key it by (#482).
  game_slug: string | null;
  game_name: string | null;
  console_key: string | null;
  winner_device_id: string;
  loser_device_id: string;
  winner_hash: string;
  loser_hash: string;
  resolved_at: string;
  winner_device_name: string | null;
  loser_device_name: string | null;
};

/** Open (un-dismissed) save conflicts across all games AND shared-memcard
 * consoles, newest first (#482). */
export const listConflicts = (): Promise<SaveConflict[]> => _fetch("GET", "/conflicts");
/** Dismiss a conflict so it no longer shows in the panel. */
export const dismissConflict = (id: string): Promise<{ ok: boolean }> =>
  _fetch("POST", `/conflicts/${id}/dismiss`);

// ── conflict check (issue #579) ────────────────────────────────────────────────

export type ConflictCheck = {
  diverged: boolean;
  local_hash?: string;
  server_hash?: string;
  server_pushed_at?: string;
  baseline_hash?: string;
  baseline_synced_at?: string;
};

/** Check whether the local save hash diverges from the server (issue #579). */
export const checkSaveConflict = (slug: string, localHash: string): Promise<ConflictCheck> =>
  _fetch("GET", `/games/${slug}/conflicts/check?local_hash=${encodeURIComponent(localHash)}`);

/** Check whether the local state hash diverges from the server (issue #579). */
export const checkStateConflict = (slug: string, localHash: string): Promise<ConflictCheck> =>
  _fetch("GET", `/games/${slug}/state/conflicts/check?local_hash=${encodeURIComponent(localHash)}`);

/** This device's own configured games (slug/name/console/paths) — used to find
 * a shared-memcard console's local card path when recovering a console-level
 * conflict, since any game on that console has the same save_path (#482). */
export type MyGameDevice = { slug: string; name: string; console: string; save_path?: string };
export const listMyGameDevices = (): Promise<MyGameDevice[]> => _fetch("GET", "/game-devices");

// ── communal Switch mod pool (issue #444) ───────────────────────────────────────

export type SwitchModPoolEntry = { title_id: string; mod_name: string; size: number; pushed_by: string; pushed_at: string };

/** Every mod in the communal pool for a title ID (Eden's load/<title-id>/). */
export const listSwitchMods = (titleId: string): Promise<SwitchModPoolEntry[]> =>
  _fetch("GET", `/switch/${encodeURIComponent(titleId)}/mods`);
