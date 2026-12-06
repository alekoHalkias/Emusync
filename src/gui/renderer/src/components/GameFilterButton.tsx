// Filter popover for GameGrid's search row (issue #345): checkbox filters
// for artwork presence, save presence, and local-ROM availability. Checkboxes
// combine OR-within-group, AND-across-groups — an empty group applies no filter.
import React, { useEffect, useRef, useState } from "react";
import { FilterIcon } from "./icons";

export type ArtworkFilterValue = "with" | "without";
export type SavesFilterValue = "on" | "off";
export type LocalizedFilterValue = "yes" | "no";
export type SteamFilterValue = "in" | "out";
export type FavoriteFilterValue = "yes" | "no";

export type GameFilters = {
  artwork: Set<ArtworkFilterValue>;
  saves: Set<SavesFilterValue>;
  localized: Set<LocalizedFilterValue>;
  steam: Set<SteamFilterValue>;
  favorite: Set<FavoriteFilterValue>;
};

export const EMPTY_FILTERS: GameFilters = {
  artwork: new Set(),
  saves: new Set(),
  localized: new Set(),
  steam: new Set(),
  favorite: new Set(),
};

export function activeFilterCount(filters: GameFilters): number {
  return filters.artwork.size + filters.saves.size + filters.localized.size + filters.steam.size + filters.favorite.size;
}

type Props = {
  filters: GameFilters;
  onChange: (filters: GameFilters) => void;
};

function toggle<T>(set: Set<T>, value: T): Set<T> {
  const next = new Set(set);
  next.has(value) ? next.delete(value) : next.add(value);
  return next;
}

export default function GameFilterButton({ filters, onChange }: Props): React.ReactElement {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const count = activeFilterCount(filters);

  useEffect(() => {
    if (!open) return;
    function onClickOutside(e: MouseEvent): void {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    // Capture + stopImmediatePropagation so B/Escape closes only the popover.
    function onKey(e: KeyboardEvent): void {
      if (e.key !== "Escape") return;
      e.stopImmediatePropagation();
      setOpen(false);
      ref.current?.querySelector<HTMLElement>(".game-grid-filter-btn")?.focus();
    }
    ref.current?.querySelector<HTMLElement>("[data-pad-trap] input")?.focus();
    document.addEventListener("mousedown", onClickOutside);
    window.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onClickOutside);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  return (
    <div ref={ref} className="game-grid-filter">
      <button
        className="game-grid-filter-btn"
        onClick={() => setOpen((v) => !v)}
        title={count > 0 ? `Filters (${count} active)` : "Filter"}
        aria-label={count > 0 ? `Filter, ${count} active` : "Filter"}
        aria-expanded={open}
      >
        <FilterIcon />{count > 0 && <span className="game-grid-filter-count">{count}</span>}
      </button>
      {open && (
        <div
          data-pad-trap
          style={{
            position: "absolute", top: "calc(100% + 6px)", right: 0, zIndex: 20,
            background: "var(--surface, var(--bg))", border: "2px solid var(--border)",
            borderRadius: "var(--radius)", padding: 12, width: 220,
            boxShadow: "var(--shadow-card)",
          }}
        >
          <FilterGroup
            label="Favorites"
            options={[["yes", "Favorites"], ["no", "Not favorites"]]}
            selected={filters.favorite}
            onToggle={(v) => onChange({ ...filters, favorite: toggle(filters.favorite, v as FavoriteFilterValue) })}
          />
          <FilterGroup
            label="Artwork"
            options={[["with", "With artwork"], ["without", "Without artwork"]]}
            selected={filters.artwork}
            onToggle={(v) => onChange({ ...filters, artwork: toggle(filters.artwork, v as ArtworkFilterValue) })}
          />
          <FilterGroup
            label="Saves"
            options={[["on", "Saves on device"], ["off", "Saves not on device"]]}
            selected={filters.saves}
            onToggle={(v) => onChange({ ...filters, saves: toggle(filters.saves, v as SavesFilterValue) })}
          />
          <FilterGroup
            label="ROM availability"
            options={[["yes", "Localized (playable offline)"], ["no", "Not localized (network only)"]]}
            selected={filters.localized}
            onToggle={(v) => onChange({ ...filters, localized: toggle(filters.localized, v as LocalizedFilterValue) })}
          />
          <FilterGroup
            label="Steam"
            options={[["in", "In Steam"], ["out", "Not in Steam"]]}
            selected={filters.steam}
            onToggle={(v) => onChange({ ...filters, steam: toggle(filters.steam, v as SteamFilterValue) })}
          />
          {count > 0 && (
            <button className="btn btn-ghost" style={{ fontSize: 12, width: "100%", marginTop: 4 }} onClick={() => onChange(EMPTY_FILTERS)}>
              Clear filters
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function FilterGroup({ label, options, selected, onToggle }: {
  label: string;
  options: [string, string][];
  selected: Set<string>;
  onToggle: (value: string) => void;
}): React.ReactElement {
  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.5px", marginBottom: 6 }}>
        {label}
      </div>
      {options.map(([value, optLabel]) => (
        <label key={value} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, marginBottom: 4, cursor: "pointer" }}>
          <input type="checkbox" checked={selected.has(value)} onChange={() => onToggle(value)} />
          {optLabel}
        </label>
      ))}
    </div>
  );
}

/**
 * OR-within-group, AND-across-groups; an empty group applies no filter.
 * `isLocalized` = the ROM's bytes are actually on this device's disk right
 * now — true for a local-source game (trivially) or a network-source game
 * with a local copy (`hasLocalCopy`), false for a network game with no local
 * copy. This is deliberately not "romSource === network" — that only says
 * where the ROM originates, not whether it's playable offline right now.
 */
export function matchesFilters(
  filters: GameFilters,
  hasSave: boolean,
  isLocalized: boolean,
  hasArt: boolean | undefined,
  inSteam: boolean | undefined,
  isFavorite = false,
): boolean {
  if (filters.favorite.size > 0) {
    const matches = (filters.favorite.has("yes") && isFavorite) || (filters.favorite.has("no") && !isFavorite);
    if (!matches) return false;
  }
  if (filters.artwork.size > 0 && hasArt !== undefined) {
    const matches = (filters.artwork.has("with") && hasArt) || (filters.artwork.has("without") && !hasArt);
    if (!matches) return false;
  }
  if (filters.saves.size > 0) {
    const matches = (filters.saves.has("on") && hasSave) || (filters.saves.has("off") && !hasSave);
    if (!matches) return false;
  }
  if (filters.localized.size > 0) {
    const matches = (filters.localized.has("yes") && isLocalized) || (filters.localized.has("no") && !isLocalized);
    if (!matches) return false;
  }
  // `undefined` = Steam status not loaded yet — pass rather than hide rows
  // while loading, same policy as the artwork filter (issue #391).
  if (filters.steam.size > 0 && inSteam !== undefined) {
    const matches = (filters.steam.has("in") && inSteam) || (filters.steam.has("out") && !inSteam);
    if (!matches) return false;
  }
  return true;
}
