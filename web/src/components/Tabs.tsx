"use client";

// Adapted from Watermelon UI "continuous-tabs"
// (https://ui.watermelon.sh, MIT License, Copyright (c) 2025-present Watermelon Contributors).
// Restyled for this app and given tab semantics; the sliding pill is theirs.

import { LayoutGroup, m } from "motion/react";

export interface TabItem {
  id: string;
  label: string;
}

interface Props {
  tabs: TabItem[];
  active: string;
  onChange: (id: string) => void;
  label: string;
}

export default function Tabs({ tabs, active, onChange, label }: Props) {
  return (
    <LayoutGroup>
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
