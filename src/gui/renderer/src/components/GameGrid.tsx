import React, { useEffect, useState } from "react";
import { deleteGame } from "../gameDelete";
import { setFavorite } from "../api";
import type { GameRow } from "./game-list/types";
import type { GameModalTarget } from "./GameModal";
import GameCard from "./GameCard";
import GameFilterButton, { EMPTY_FILTERS, matchesFilters, type GameFilters } from "./GameFilterButton";
import GameModal from "./GameModal";
import NetworkPlaySetup from "./NetworkPlaySetup";
import ConsoleFoldersModal from "./ConsoleFoldersModal";
import SteamRestartModal from "./SteamRestartModal";
import { createSpeedMeter } from "./speedMeter";
import DownloadProgressModal, { type DownloadModalState } from "./DownloadProgressModal";
import Modal from "./Modal";
import { useDevices } from "../DeviceContext";
import LocationResolverModal from "./LocationResolverModal";
import LocalToNetworkModal from "./LocalToNetworkModal";
import ConsoleImport from "./ConsoleImport";
import { scanNewRoms, type NewRomScan } from "./console-import/scanNewRoms";
import type { LocalCandidate, MatchProposal } from "./game-list/useBrokenRoms";
import MatchConfirmModal from "./MatchConfirmModal";
import { isRomMissing, useBrokenRoms } from "./game-list/useBrokenRoms";
import { CheckSquareIcon, DownloadIcon, GamepadIcon, GearIcon, RefreshIcon, SquareIcon, TrashIcon, WarningIcon } from "./icons";

// Mirrors the ArtType union in src/gui/electron/art.ts (issue #324).
type ArtType = "grid" | "hero" | "logo" | "icon" | "wide_grid";
const ART_TYPE_LABELS: Record<ArtType, string> = {
  grid: "Grid", wide_grid: "Wide", hero: "Hero", logo: "Logo", icon: "Icon",
};

// Accent color per console key (mirrors ConsoleGrid)
const CONSOLE_ACCENT: Record<string, string> = {
  snes:      "#7c3aed",
  nes:       "#dc2626",
  n64:       "#2563eb",
  nds:       "#0891b2",
  "3ds":     "#0284c7",
  gba:       "#8b5cf6",
  gb:        "#6b7280",
  gbc:       "#059669",
  genesis:   "#1d4ed8",
  sms:       "#1e40af",
  pce:       "#b45309",
  psx:       "#4b5563",
  ps2:       "#1e3a8a",
  psp:       "#0f172a",
  saturn:    "#7f1d1d",
  gg:        "#064e3b",
  atari2600: "#78350f",
  lynx:      "#92400e",
};
const DEFAULT_ACCENT = "#374151";

/** Network-link proposals from rom:autoLinkNetworkGames in the shared MatchProposal shape (#731). */
const netProposals = (rows?: Array<{ slug: string; romPath: string; mountRoot: string }>): MatchProposal[] =>
  (rows ?? []).map((r) => ({ slug: r.slug, romPath: r.romPath, kind: "network" as const, mountRoot: r.mountRoot }));

type Props = {
  consoleKey: string;
  games: GameRow[];
  onPlay: (slug: string, name: string) => void;
  onChanged: () => void;
};

export default function GameGrid({ consoleKey, games: gamesIn, onPlay, onChanged }: Props): React.ReactElement {
  const { currentDeviceId } = useDevices();
  const { broken, refresh: refreshBroken, relink } = useBrokenRoms(gamesIn);
  const games = gamesIn.map((g) => (broken.has(g.slug) ? { ...g, isBrokenLocation: true } : g));
  const [resolveTarget, setResolveTarget] = useState<GameRow | null>(null);
  const [gameModal, setGameModal] = useState<GameModalTarget | null>(null);
  const [netPlayTarget, setNetPlayTarget] = useState<{ slug: string; name: string } | null>(null);
  const [search, setSearch] = useState("");
  const [selectedSlugs, setSelectedSlugs] = useState<Set<string>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  // Tier 2/3 bulk-delete options (issue #343), applied uniformly to every
  // selected game — mirrors GameConfig.tsx's single-game delete confirm.
  const [bulkDeleteLocalRom, setBulkDeleteLocalRom] = useState(false);
  const [bulkRemoveEverywhere, setBulkRemoveEverywhere] = useState(false);
  // Deleting the network master is independent of bulkRemoveEverywhere (#376)
  // and needs its own strong confirmation before it actually runs.
  const [bulkDeleteNetworkRom, setBulkDeleteNetworkRom] = useState(false);
  const [confirmBulkNetworkDelete, setConfirmBulkNetworkDelete] = useState(false);
  const [showFolders, setShowFolders] = useState(false);
  const [artType, setArtType] = useState<ArtType>("grid");
  // Bumped per-slug when the settings modal closes, so that game's GameCard
  // remounts and re-fetches art (it may have just been edited in the
  // Artwork tab) without refetching every other card on the screen.
  const [localCandidates, setLocalCandidates] = useState<LocalCandidate[]>([]);
  // Filename + size matches awaiting confirmation (#731); declined slugs stay hidden for this session.
  const [proposals, setProposals] = useState<MatchProposal[]>([]);
  const [declined, setDeclined] = useState<Set<string>>(new Set());
  const [showMatches, setShowMatches] = useState(false);
  const [matchNoticeHidden, setMatchNoticeHidden] = useState(false);
  // Proposals cover every console; only this grid's games are shown (#731).
  const gameName = new Map(gamesIn.map((g) => [g.slug, g.name]));
  const visibleMatches = proposals
    .filter((p) => !declined.has(p.slug) && gameName.has(p.slug))
    .map((p) => ({ ...p, name: gameName.get(p.slug)! }));
  // New ROMs found by Refresh (#650); the button in the message bar opens the wizard on them.
  const [newRoms, setNewRoms] = useState<NewRomScan | null>(null);
  const [reviewNew, setReviewNew] = useState(false);
  const [artRefresh, setArtRefresh] = useState<Record<string, number>>({});
  // Lifted from each GameCard's own art:get fetch (issue #345) rather than a
  // duplicate lookup — undefined until that card resolves, so the "with/
  // without artwork" filter doesn't hide everything while cards are loading.
  const [hasArt, setHasArt] = useState<Record<string, boolean>>({});
  const [filters, setFilters] = useState<GameFilters>(EMPTY_FILTERS);
  // Slugs with an EmuSync Steam shortcut (issue #391) — null until the batch
  // check resolves, so the Steam filter passes everything while loading.
  const [steamSlugs, setSteamSlugs] = useState<Set<string> | null>(null);
  const [steamBusy, setSteamBusy] = useState(false);
  // One shared dismissible result line under the header for every bulk action
  // (Add to Steam #391, Download #396) — they can't run concurrently anyway.
  const [bulkMsg, setBulkMsg] = useState<{ text: string; isError: boolean } | null>(null);
  // Steam-is-open confirm (issue #393): offer to close Steam, add, relaunch.
  const [showSteamRestart, setShowSteamRestart] = useState(false);
  // Bulk ROM download (issue #396): localize every selected network game.
  const [dlBusy, setDlBusy] = useState(false);
  const [dlModal, setDlModal] = useState<DownloadModalState | null>(null);
  const [dlCancelling, setDlCancelling] = useState(false);

  // hasArt is keyed only by slug, not by artType — a stale entry from the
  // previous type would otherwise keep a game wrongly filtered in/out of the
  // artwork filter forever, since a game the filter excludes never mounts
  // its GameCard to refresh the check for the new type (issue #345 follow-up).
  useEffect(() => { setHasArt({}); }, [artType]);

  useEffect(() => {
    window.emusync.steam.addedSlugs().then((slugs) => setSteamSlugs(new Set(slugs))).catch(() => {});
    // Link other devices' network games on a share this device also has (#729).
    window.emusync.rom.autoLinkNetworkGames().then((r) => {
      if (r.linked > 0) onChanged();
      setProposals(netProposals(r.proposals));
    }).catch(() => {});
  }, []);

  useEffect(() => {
    window.emusync.config.load().then((cfg) => {
      const byConsole = (cfg?.art_type_by_console as Record<string, string>) ?? {};
      const stored = byConsole[consoleKey];
      if (stored === "grid" || stored === "hero" || stored === "logo" || stored === "icon" || stored === "wide_grid") {
        setArtType(stored);
      } else {
        setArtType("grid");
      }
    });
  }, [consoleKey]);

  async function changeArtType(type: ArtType): Promise<void> {
    // Write the config BEFORE flipping local state — art.ts's getArtType()
    // reads the config file straight off disk on every art:get call, so if
    // the remount (triggered by setArtType below) fires before this save
    // lands, the newly-mounted GameCard would still read the old type and
    // return the previous type's already-cached file (issue #324 follow-up).
    const cfg = (await window.emusync.config.load()) ?? {};
    const byConsole = { ...((cfg.art_type_by_console as Record<string, string>) ?? {}), [consoleKey]: type };
    await window.emusync.config.save({ ...cfg, art_type_by_console: byConsole });
    setArtType(type);
  }

  // Awaits the server, then the normal silent reload (#755); no local override state.
  async function toggleFavorite(g: GameRow): Promise<void> {
    try {
      await setFavorite(g.slug, !g.favorite);
      onChanged();
    } catch (e) {
      setBulkMsg({ text: `Couldn't update favorite: ${e instanceof Error ? e.message : String(e)}`, isError: true });
    }
  }

  function toggleSelect(slug: string): void {
    setSelectedSlugs((prev) => {
      const next = new Set(prev);
      next.has(slug) ? next.delete(slug) : next.add(slug);
      return next;
    });
  }

  // Selects/deselects every currently-visible game — i.e. after search and
  // the GameFilterButton filters, not the console's full game list.
  function toggleSelectAll(): void {
    setSelectedSlugs(allFilteredSelected ? new Set() : new Set(filtered.map((g) => g.slug)));
  }

  async function handleBulkDelete(): Promise<void> {
    if (bulkDeleteNetworkRom && !confirmBulkNetworkDelete) {
      setConfirmBulkNetworkDelete(true);
      return;
    }
    setDeleting(true);
    for (const slug of Array.from(selectedSlugs)) {
      try {
        await deleteGame(slug, {
          deleteLocalRom: bulkDeleteLocalRom,
          removeEverywhere: bulkRemoveEverywhere,
          deleteNetworkRom: bulkDeleteNetworkRom,
        });
      } catch { /* skip */ }
    }
    setSelectedSlugs(new Set());
    setConfirmDelete(false);
    setBulkDeleteLocalRom(false);
    setBulkRemoveEverywhere(false);
    setBulkDeleteNetworkRom(false);
    setConfirmBulkNetworkDelete(false);
    setDeleting(false);
    onChanged();
  }

  // Bulk "Download" (issue #396): localize every selected network-sourced
  // game via the existing rom:localize flow (free-space-checked, atomic,
  // updates server config). Local-source and already-localized games are
  // silently skipped; the first game of a console with no local folder
  // configured prompts the folder picker once (rom:localize persists the
  // choice onto the console, so the rest of the loop won't re-prompt).
  async function handleBulkDownload(): Promise<void> {
    setDlBusy(true);
    setBulkMsg(null);
    const selected = Array.from(selectedSlugs)
      .map((slug) => games.find((g) => g.slug === slug))
      .filter((g): g is GameRow => !!g);
    const targets = selected.filter((g) => g.romSource === "network" && !g.hasLocalCopy);
    const skipped = selected.length - targets.length;
    if (targets.length === 0) {
      setBulkMsg({ text: `Nothing to download — ${skipped} already local.`, isError: false });
      setDlBusy(false);
      return;
    }

    // Batch byte total for the modal's overall bar; a game whose master can't
    // be statted contributes 0 up front and gets corrected from the copy's own
    // progress events (which carry the authoritative file size) once it starts.
    const sizes = await window.emusync.rom.localizeSizes(targets.map((g) => g.slug)).catch(() => ({} as Record<string, number>));
    let totalBytes = targets.reduce((sum, g) => sum + (sizes[g.slug] ?? 0), 0);

    // Overall progress = bytes of completed games + the current game's copied
    // bytes. Progress events are async IPC, so a late event from the PREVIOUS
    // game can arrive after the loop moved on — added to the new game's base
    // it overshoots wildly and the bar leaps around; every event is therefore
    // filtered to the slug currently downloading. Speed is a light EMA over
    // >=500ms windows so it reads steady instead of jittering per chunk.
    let completedBytes = 0;
    let currentBase = 0;
    let currentSlug = "";
    const meter = createSpeedMeter();
    const listener = window.emusync.rom.onLocalizeProgress(({ slug, copied, total }) => {
      if (slug !== currentSlug) return; // stale event from a finished game
      if ((sizes[slug] ?? 0) !== total) {
        // The upfront stat missed/undersized this game — adopt the copy's real
        // size so the bar's denominator stays honest.
        totalBytes += total - (sizes[slug] ?? 0);
        sizes[slug] = total;
      }
      const doneBytes = currentBase + copied;
      const speedBps = meter.update(doneBytes);
      setDlModal((prev) => (prev ? { ...prev, doneBytes, totalBytes, speedBps } : prev));
    });

    let done = 0;
    let error: string | null = null;
    let cancelled = false;
    let pickedFolder: string | undefined;
    try {
      for (let i = 0; i < targets.length; i++) {
        const g = targets[i];
        currentBase = completedBytes;
        currentSlug = g.slug;
        meter.reset(completedBytes);
        setDlModal({ index: i + 1, count: targets.length, gameName: g.name, doneBytes: completedBytes, totalBytes, speedBps: meter.update(completedBytes) });
        try {
          let res = await window.emusync.rom.localize(g.slug, pickedFolder);
          if (!res.ok && !res.cancelled && res.error?.includes("No local destination")) {
            const folder = await window.emusync.dialog.openFolder();
            if (!folder) { error = "Cancelled — no download folder chosen."; break; }
            pickedFolder = folder;
            res = await window.emusync.rom.localize(g.slug, pickedFolder);
          }
          currentSlug = ""; // game finished — drop any still-queued events for it
          if (res.cancelled) { cancelled = true; break; }
          if (!res.ok) { error = res.error ?? "Download failed."; break; }
          completedBytes += sizes[g.slug] ?? 0;
          done++;
        } catch (e: unknown) {
          error = e instanceof Error ? e.message : "Download failed.";
          break;
        }
      }
    } finally {
      window.emusync.rom.offLocalizeProgress(listener);
    }
    if (cancelled) {
      setBulkMsg({ text: `Download cancelled — ${done} of ${targets.length} completed.`, isError: false });
    } else if (error) {
      setBulkMsg({ text: done > 0 ? `Downloaded ${done}, then failed: ${error}` : error, isError: true });
    } else {
      setBulkMsg({
        text: `Downloaded ${done}${skipped > 0 ? `, skipped ${skipped} already local` : ""}.`,
        isError: false,
      });
      setSelectedSlugs(new Set());
    }
    setDlModal(null);
    setDlCancelling(false);
    setDlBusy(false);
    onChanged();
  }

  async function cancelBulkDownload(): Promise<void> {
    setDlCancelling(true);
    await window.emusync.rom.cancelLocalize().catch(() => {});
  }

  // Bulk "Add to Steam" (issue #391): adds every selected game, silently
  // skipping ones that already have a shortcut. Any error aborts the loop and
  // is surfaced once for the whole batch. If Steam is running, offer to
  // restart it around the adds instead of refusing (#393).
  async function handleBulkAddToSteam(): Promise<void> {
    if (await window.emusync.steam.isRunning().catch(() => false)) {
      setShowSteamRestart(true);
      return;
    }
    await doBulkAddToSteam(false);
  }

  // Selection with any not-yet-added game adds just those; only a selection of
  // purely imported games switches the button to removal.
  const steamRemoveMode = selectedSlugs.size > 0 && Array.from(selectedSlugs).every((s) => steamSlugs?.has(s));

  async function doBulkRemoveFromSteam(relaunching: boolean): Promise<void> {
    setSteamBusy(true);
    setBulkMsg(null);
    let removed = 0;
    let error: string | null = null;
    for (const slug of Array.from(selectedSlugs)) {
      const res = await window.emusync.steam.removeGame(slug).catch((e: unknown) => ({ ok: false, error: e instanceof Error ? e.message : "Failed to remove from Steam." }));
      if (!res.ok) { error = res.error ?? "Failed to remove from Steam."; break; }
      removed++;
    }
    const slugs = await window.emusync.steam.addedSlugs().catch(() => null);
    if (slugs) setSteamSlugs(new Set(slugs));
    if (error) {
      setBulkMsg({ text: removed > 0 ? `Removed ${removed}, then failed: ${error}` : error, isError: true });
    } else {
      setBulkMsg({ text: `Removed ${removed} from Steam. ${relaunching ? "Steam is restarting." : "Restart Steam to see the change."}`, isError: false });
      setSelectedSlugs(new Set());
    }
    setSteamBusy(false);
  }

  async function doBulkAddToSteam(relaunching: boolean): Promise<void> {
    if (steamRemoveMode) return doBulkRemoveFromSteam(relaunching);
    setSteamBusy(true);
    setBulkMsg(null);
    const consoles = (await window.emusync.emulator.consoles().catch(() => [])) ?? [];
    let added = 0;
    let skipped = 0;
    let error: string | null = null;
    for (const slug of Array.from(selectedSlugs)) {
      const g = games.find((x) => x.slug === slug);
      if (!g) continue;
      if (steamSlugs?.has(slug)) { skipped++; continue; }
      const def = consoles.find((c: { key: string; label: string; abbr: string }) => c.abbr === (g.console ?? ""));
      try {
        const res = await window.emusync.steam.addGame(slug, g.name, def?.label ?? g.console ?? "", def?.key ?? (g.console ?? "").toLowerCase());
        if (!res.ok) { error = res.error ?? "Failed to add to Steam."; break; }
        added++;
      } catch (e: unknown) {
        error = e instanceof Error ? e.message : "Failed to add to Steam.";
        break;
      }
    }
    // Refresh so the filter and future bulk runs see the new state.
    const slugs = await window.emusync.steam.addedSlugs().catch(() => null);
    if (slugs) setSteamSlugs(new Set(slugs));
    if (error) {
      setBulkMsg({ text: added > 0 ? `Added ${added}, then failed: ${error}` : error, isError: true });
    } else {
      const seeThem = relaunching ? "Steam is restarting." : `Restart Steam to see ${added === 1 ? "it" : "them"}.`;
      setBulkMsg({
        text: `Added ${added} to Steam${skipped > 0 ? `, skipped ${skipped} already added` : ""}. ${seeThem}`,
        isError: false,
      });
      setSelectedSlugs(new Set());
    }
    setSteamBusy(false);
  }

  async function restartSteamAndBulkAdd(): Promise<void> {
    setSteamBusy(true);
    const down = await window.emusync.steam.shutdown().catch(() => ({ ok: false, error: "Couldn't close Steam." }));
    if (!down.ok) {
      setBulkMsg({ text: down.error ?? "Couldn't close Steam.", isError: true });
      setSteamBusy(false);
      setShowSteamRestart(false);
      return;
    }
    await doBulkAddToSteam(true);
    const up = await window.emusync.steam.launch().catch(() => ({ ok: false, error: "Couldn't relaunch Steam." }));
    if (!up.ok) setBulkMsg({ text: `Added, but Steam didn't relaunch: ${up.error ?? "unknown error"}`, isError: false });
    setShowSteamRestart(false);
  }

  // "all" / "favorites" = pseudo-consoles (#720, #755): per-game console key, no per-console tools.
  const isAll = consoleKey === "all" || consoleKey === "favorites";
  const keyFor = (g: GameRow): string => (isAll ? (g.console ?? "").toLowerCase() : consoleKey);
  const accent = CONSOLE_ACCENT[consoleKey] ?? DEFAULT_ACCENT;

  const searched = search.trim()
    ? games.filter((g) => g.name.toLowerCase().includes(search.trim().toLowerCase()))
    : games;
  const filtered = searched.filter((g) =>
    matchesFilters(
      filters,
      !!g.lastSave,
      g.romSource !== "network" || !!g.hasLocalCopy,
      hasArt[g.slug],
      steamSlugs === null ? undefined : steamSlugs.has(g.slug),
      !!g.favorite,
    )
  );
  const allFilteredSelected = filtered.length > 0 && filtered.every((g) => selectedSlugs.has(g.slug));

  const local  = filtered.filter((g) => g.isLocal);
  const remote = filtered.filter((g) => !g.isLocal);

  function openSettings(g: GameRow): void {
    setGameModal({
      slug: g.slug,
      name: g.name,
      gameConsole: g.console ?? "",
      consoleKey: keyFor(g),
      gameIsLocal: g.isLocal,
      savePath: g.savePath,
      statePath: g.statePath,
      canPlay: g.isLocal && !g.locked,
      favorite: !!g.favorite,
    });
  }

  function closeGameModal(): void {
    if (gameModal) {
      const slug = gameModal.slug;
      setArtRefresh((prev) => ({ ...prev, [slug]: (prev[slug] ?? 0) + 1 }));
    }
    setGameModal(null);
  }

  function handleArtStatus(slug: string, found: boolean): void {
    setHasArt((prev) => (prev[slug] === found ? prev : { ...prev, [slug]: found }));
  }

  async function handlePlay(g: GameRow): Promise<void> {
    if (!g.isLocal) {
      setNetPlayTarget({ slug: g.slug, name: g.name });
    } else if (g.isBrokenLocation || (await isRomMissing(g))) {
      setResolveTarget(g);
    } else {
      onPlay(g.slug, g.name);
    }
  }

  async function handleRefreshLocations(): Promise<void> {
    const auto = await window.emusync.rom.autoLinkNetworkGames().catch(() => ({ linked: 0, proposals: [] }));
    const linked = auto.linked;
    const { missing: n, corrected, candidates, proposals: relinks } = await refreshBroken(currentDeviceId ?? undefined);
    const matches = [...netProposals(auto.proposals), ...relinks];
    const matchCount = matches.filter((p) => !declined.has(p.slug) && gameName.has(p.slug)).length;
    setProposals(matches);
    setMatchNoticeHidden(false);
    if (matchCount) setShowMatches(true);
    const parts = [
      n ? `${n} game${n !== 1 ? "s" : ""} with a missing ROM flagged.` : "All ROM locations are valid.",
      corrected ? `${corrected} ROM source${corrected !== 1 ? "s" : ""} corrected (local/network).` : "",
      linked ? `${linked} network game${linked !== 1 ? "s" : ""} linked.` : "",
      matchCount ? `${matchCount} possible game match${matchCount !== 1 ? "es" : ""} to review.` : "",
    ].filter(Boolean);
    setBulkMsg({ text: `${parts.join(" ")} Checking folders for new games...`, isError: n > 0 });
    if (corrected || linked) onChanged();
    setLocalCandidates(candidates);
    const scan = await scanNewRoms(consoleKey, currentDeviceId ?? "");
    const found = scan.status === "ok" && scan.count > 0;
    const note =
      scan.status === "ok" ? (found ? `${scan.count} new game${scan.count !== 1 ? "s" : ""} found.` : "No new games found.") :
      scan.status === "nofolders" ? "No folders configured to scan for new games." :
      scan.status === "noemulator" ? "No emulator detected, so folders were not scanned for new games." :
      "Couldn't scan for new games.";
    setNewRoms(found ? scan : null);
    setBulkMsg({ text: `${parts.join(" ")} ${note}`, isError: n > 0 });
  }

  async function handleLocated(newPath: string): Promise<void> {
    const g = resolveTarget!;
    const fixed = await relink(g, newPath);
    setResolveTarget(null);
    if (fixed) setBulkMsg({ text: `Found ${fixed} additional ROM${fixed !== 1 ? "s" : ""} in the scanned folder.`, isError: false });
    onChanged();
    onPlay(g.slug, g.name);
  }

  return (
    <>
      {showFolders && <ConsoleFoldersModal consoleKey={consoleKey} onClose={() => setShowFolders(false)} />}
      {/* Header */}
      <div className="game-grid-header" style={{ "--grid-accent": accent } as React.CSSProperties}>
        <div className="game-grid-search-wrap">
          <input
            className="game-grid-search"
            type="text"
            placeholder="Search…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <GameFilterButton filters={filters} onChange={setFilters} />
        </div>
        <div className="game-grid-select-wrap">
          <select
            className="game-grid-art-type"
            value={artType}
            onChange={(e) => changeArtType(e.target.value as ArtType)}
            title="Artwork type"
          >
            {(Object.keys(ART_TYPE_LABELS) as ArtType[]).map((t) => (
              <option key={t} value={t}>{ART_TYPE_LABELS[t]}</option>
            ))}
          </select>
        </div>
        {!isAll && (<>
        <button
          className="btn btn-ghost game-grid-header-btn"
          onClick={() => setShowFolders(true)}
          title="Console folders for this device"
        >
          <GearIcon />
        </button>
        <button
          className="btn btn-ghost game-grid-header-btn"
          onClick={handleRefreshLocations}
          aria-label="Refresh locations"
          title="Check that every game's ROM still exists at its saved location"
        >
          <RefreshIcon />
        </button>
        </>)}
        <div style={{ flex: 1 }} />
        <button
          className="btn btn-ghost game-grid-header-btn"
          disabled={filtered.length === 0}
          aria-label={allFilteredSelected ? "Deselect all" : "Select all"}
          onClick={toggleSelectAll}
          title={allFilteredSelected ? "Deselect all visible games" : "Select all visible games"}
        >
          {allFilteredSelected ? <CheckSquareIcon /> : <SquareIcon />} <span className="btn-label">{allFilteredSelected ? "Deselect All" : "Select All"}</span>
        </button>
        <button
          className="btn btn-ghost game-grid-header-btn"
          disabled={selectedSlugs.size === 0 || dlBusy}
          aria-label="Download selected"
          onClick={handleBulkDownload}
          title="Download the selected games' ROMs to this device (already-local games are skipped)"
        >
          {dlBusy
            ? <><span className="spinner" /> <span className="btn-label">Downloading…</span></>
            : <><DownloadIcon /> <span className="btn-label">Download</span>{selectedSlugs.size > 0 ? ` ${selectedSlugs.size}` : ""}</>}
        </button>
        <button
          className="btn btn-ghost game-grid-header-btn"
          disabled={selectedSlugs.size === 0 || steamBusy}
          aria-label={steamRemoveMode ? "Remove selected from Steam" : "Add selected to Steam"}
          onClick={handleBulkAddToSteam}
          title={steamRemoveMode
            ? "Remove the selected games from Steam"
            : "Add the selected games to Steam (already-added games are skipped)"}
        >
          {steamBusy
            ? <><span className="spinner" /> <span className="btn-label">{steamRemoveMode ? "Removing…" : "Adding…"}</span></>
            : <><GamepadIcon /> <span className="btn-label">{steamRemoveMode ? "Remove from Steam" : "Add to Steam"}</span>{selectedSlugs.size > 0 ? ` ${selectedSlugs.size}` : ""}</>}
        </button>
        <button
          className="btn btn-danger game-grid-header-btn"
          disabled={selectedSlugs.size === 0}
          aria-label="Delete selected"
          onClick={() => setConfirmDelete(true)}
        >
          <TrashIcon /> <span className="btn-label">Delete</span>{selectedSlugs.size > 0 ? ` ${selectedSlugs.size}` : ""}
        </button>
      </div>

      {(bulkMsg || (visibleMatches.length > 0 && !matchNoticeHidden)) && (
        <div
          style={{ fontSize: 12, padding: "4px 16px", color: bulkMsg?.isError ? "var(--color-danger, #e5484d)" : "var(--text-muted)", cursor: "pointer" }}
          onClick={() => { setBulkMsg(null); setMatchNoticeHidden(true); }}
          role={bulkMsg?.isError ? "alert" : "status"}
          title="Dismiss"
        >
          {bulkMsg?.text ?? `${visibleMatches.length} possible game match${visibleMatches.length !== 1 ? "es" : ""} found.`}
          {visibleMatches.length > 0 && !showMatches && (
            <button
              className="btn btn-ghost"
              style={{ fontSize: 12, padding: "1px 8px", marginLeft: 8 }}
              onClick={(e) => { e.stopPropagation(); setShowMatches(true); }}
            >
              Review matches
            </button>
          )}
          {newRoms && (
            <button
              className="btn btn-ghost"
              style={{ fontSize: 12, padding: "1px 8px", marginLeft: 8 }}
              onClick={(e) => { e.stopPropagation(); setReviewNew(true); }}
            >
              Review and import
            </button>
          )}
        </div>
      )}
      {reviewNew && newRoms && (
        <ConsoleImport
          initialConsole={consoleKey}
          initialRomDirs={newRoms.folders}
          initialNetworkRoot={newRoms.networkRoot}
          initialLocalRoot={newRoms.localRoot}
          title="Import new games"
          onClose={() => { setReviewNew(false); setNewRoms(null); }}
          onImported={onChanged}
        />
      )}

      {filtered.length === 0 ? (
        <div className="empty-state" style={{ padding: "40px 20px" }}>
          <p>{search.trim() ? `No games match "${search}".` : "No games match the active filters."}</p>
        </div>
      ) : (
        <div className="game-grid-body">
          {local.length > 0 && (
            <>
              {remote.length > 0 && (
                <div className="game-grid-section-label">On this device</div>
              )}
              <div className="game-grid-cards">
                {local.map((g) => (
                  <GameCard
                    key={`${g.slug}:${artType}:${artRefresh[g.slug] ?? 0}`}
                    game={g}
                    consoleKey={keyFor(g)}
                    consoleAccent={isAll ? (CONSOLE_ACCENT[keyFor(g)] ?? DEFAULT_ACCENT) : accent}
                    artType={artType}
                    selected={selectedSlugs.has(g.slug)}
                    inSteam={steamSlugs?.has(g.slug)}
                    onToggleSelect={() => toggleSelect(g.slug)}
                    onPlay={() => handlePlay(g)}
                    onSettings={() => openSettings(g)}
                    onArtStatus={handleArtStatus}
                    onToggleFavorite={toggleFavorite}
                  />
                ))}
              </div>
            </>
          )}

          {remote.length > 0 && (
            <>
              <div className="game-grid-section-label" style={{ marginTop: local.length > 0 ? 24 : 0 }}>
                On other devices
              </div>
              <div className="game-grid-cards">
                {remote.map((g) => (
                  <GameCard
                    key={`${g.slug}:${artType}:${artRefresh[g.slug] ?? 0}`}
                    game={g}
                    consoleKey={keyFor(g)}
                    consoleAccent={isAll ? (CONSOLE_ACCENT[keyFor(g)] ?? DEFAULT_ACCENT) : accent}
                    artType={artType}
                    selected={selectedSlugs.has(g.slug)}
                    inSteam={steamSlugs?.has(g.slug)}
                    onToggleSelect={() => toggleSelect(g.slug)}
                    onPlay={() => handlePlay(g)}
                    onSettings={() => openSettings(g)}
                    onArtStatus={handleArtStatus}
                    onToggleFavorite={toggleFavorite}
                  />
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {gameModal && (
        <GameModal
          target={gameModal}
          onClose={closeGameModal}
          onChanged={() => { closeGameModal(); onChanged(); }}
          onFavoriteChanged={onChanged}
          onLaunch={onPlay}
        />
      )}

      {dlModal && (
        <DownloadProgressModal
          state={dlModal}
          cancelling={dlCancelling}
          onCancel={cancelBulkDownload}
        />
      )}

      {showSteamRestart && (
        <SteamRestartModal
          remove={steamRemoveMode}
          count={selectedSlugs.size}
          busy={steamBusy}
          onYes={restartSteamAndBulkAdd}
          onNo={() => setShowSteamRestart(false)}
        />
      )}

      {resolveTarget && (
        <LocationResolverModal game={resolveTarget} onClose={() => setResolveTarget(null)} onLocated={handleLocated} />
      )}
      {localCandidates.length > 0 && (
        <LocalToNetworkModal candidates={localCandidates} onClose={(changed) => { setLocalCandidates([]); if (changed) onChanged(); }} />
      )}
      {showMatches && localCandidates.length === 0 && visibleMatches.length > 0 && (
        <MatchConfirmModal
          proposals={visibleMatches}
          onClose={(changed, nope) => {
            setShowMatches(false);
            setDeclined((prev) => new Set([...prev, ...nope]));
            const shown = new Set(visibleMatches.map((p) => p.slug));
            setProposals((prev) => prev.filter((p) => !shown.has(p.slug)));
            if (changed) onChanged();
          }}
        />
      )}

      {netPlayTarget && (
        <NetworkPlaySetup
          slug={netPlayTarget.slug}
          name={netPlayTarget.name}
          onClose={() => setNetPlayTarget(null)}
          onPlay={onPlay}
          onChanged={onChanged}
        />
      )}

      {confirmDelete && confirmBulkNetworkDelete && (
        <Modal busy={deleting} onClose={() => setConfirmBulkNetworkDelete(false)}>
            <h3 style={{ color: "var(--color-danger, #e5484d)" }}><WarningIcon /> Delete network ROM files?</h3>
            <p>
              This will permanently delete the network-drive ROM file for {selectedSlugs.size} selected
              game{selectedSlugs.size !== 1 ? "s" : ""} (any that are network-sourced). <strong>This cannot be undone.</strong>
            </p>
            <div className="modal-actions">
              <button
                className="btn btn-ghost"
                onClick={() => { setConfirmBulkNetworkDelete(false); setBulkDeleteNetworkRom(false); }}
                disabled={deleting}
              >
                Cancel
              </button>
              <button className="btn btn-danger" onClick={handleBulkDelete} disabled={deleting}>
                {deleting ? <><span className="spinner" /> Deleting…</> : "Yes, delete the network ROM"}
              </button>
            </div>
          </Modal>
      )}

      {confirmDelete && !confirmBulkNetworkDelete && (
        <Modal busy={deleting} onClose={() => setConfirmDelete(false)}>
            <h3>Remove {selectedSlugs.size} game{selectedSlugs.size !== 1 ? "s" : ""} from this device?</h3>
            <p>This unlinks the selected games from this device. Save files and other devices' configs are <strong>not</strong> touched unless selected below.</p>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, marginBottom: 8 }}>
              <input type="checkbox" checked={bulkDeleteLocalRom} onChange={(e) => setBulkDeleteLocalRom(e.target.checked)} disabled={deleting} />
              Also delete the ROM from local folders
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, marginBottom: 8 }}>
              <input type="checkbox" checked={bulkRemoveEverywhere} onChange={(e) => setBulkRemoveEverywhere(e.target.checked)} disabled={deleting} />
              Also remove from all devices
            </label>
            {bulkRemoveEverywhere && (
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, marginBottom: 8, marginLeft: 20 }}>
                <input type="checkbox" checked={bulkDeleteNetworkRom} onChange={(e) => setBulkDeleteNetworkRom(e.target.checked)} disabled={deleting} />
                Also delete the ROM from the network drive
              </label>
            )}
            <div className="modal-actions">
              <button
                className="btn btn-ghost"
                onClick={() => {
                  setConfirmDelete(false);
                  setBulkDeleteLocalRom(false);
                  setBulkRemoveEverywhere(false);
                  setBulkDeleteNetworkRom(false);
                }}
                disabled={deleting}
              >
                Cancel
              </button>
              <button className="btn btn-danger" onClick={handleBulkDelete} disabled={deleting}>
                {deleting ? <><span className="spinner" /> Deleting…</> : "Yes, delete"}
              </button>
            </div>
          </Modal>
      )}
    </>
  );
}
