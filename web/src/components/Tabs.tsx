"use client";

// Adapted from Watermelon UI "continuous-tabs"
// (https://ui.watermelon.sh, MIT License, Copyright (c) 2025-present Watermelon Contributors).
// Restyled for this app and given tab semantics; the sliding pill is theirs.

import { LayoutGroup, m } from "motion/react";

export interface TabItem {
  id: string;
  label: string;
  // Keeps the sliding pill inside this tab list when a page has several.
  group?: string;
}

interface Props {
  tabs: TabItem[];
  active: string;
  onChange: (id: string) => void;
  label: string;
  // Keeps the sliding pill inside this tab list when a page has several.
  group?: string;
}

export default function Tabs({ tabs, active, onChange, label, group }: Props) {
  return (
    <LayoutGroup id={group}>
      <div className="tabs" role="tablist" aria-label={label}>
        {tabs.map((tab) => {
          const selected = tab.id === active;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`tab-${tab.id}`}
              aria-selected={selected}
              aria-controls={`panel-${tab.id}`}
              className={`tab${selected ? " tab-active" : ""}`}
              onClick={() => onChange(tab.id)}
            >
              {selected && (
                <m.span
                  layoutId="tab-pill"
                  className="tab-pill"
                  transition={{ type: "spring", stiffness: 380, damping: 30, mass: 0.9 }}
                />
              )}
              <span className="tab-label">{tab.label}</span>
            </button>
          );
        })}
      </div>
    </LayoutGroup>
  );
}
