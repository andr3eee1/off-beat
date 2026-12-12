import { PLATFORM_LABELS, TEMPLATE_LABELS } from "@/lib/labels";
import type { CalendarEntry, Clip } from "@/lib/types";

const DAYS = 14;

interface Props {
  calendar: CalendarEntry[];
  clips: Clip[];
}

// Two-week posting plan: one cell per day (1-14) with what to post, where and when.
export default function PostingCalendar({ calendar, clips }: Props) {
  if (calendar.length === 0) return null;

  const clipById = new Map(clips.map((c) => [c.id, c]));
  const byDay = new Map<number, CalendarEntry[]>();
  for (const entry of calendar) {
    const list = byDay.get(entry.day) ?? [];
    list.push(entry);
    byDay.set(entry.day, list);
  }
  for (const list of byDay.values()) list.sort((a, b) => a.best_time.localeCompare(b.best_time));

  return (
    <div className="calendar-wrap">
      <p className="toolbar-note">{calendar.length} posts over two weeks.</p>
      <ol className="calendar">
        {Array.from({ length: DAYS }, (_, i) => i + 1).map((day) => {
          const entries = byDay.get(day) ?? [];
          return (
            <li key={day} className={`calendar-day${entries.length ? "" : " calendar-day-rest"}`}>
              <span className="calendar-day-num">Day {day}</span>
              {entries.length === 0 ? (
                <span className="calendar-rest">Rest</span>
              ) : (
                entries.map((entry) => {
                  const clip = clipById.get(entry.clip_id);
                  return (
                    <div key={`${entry.clip_id}-${entry.platform}-${entry.best_time}`} className="calendar-post">
                      <span className="calendar-post-clip">
                        {clip ? TEMPLATE_LABELS[clip.template] : entry.clip_id}
                      </span>
                      <span className="calendar-post-meta">
                        <span className={`platform platform-${entry.platform}`}>
                          {PLATFORM_LABELS[entry.platform]}
                        </span>
                        <time>{entry.best_time}</time>
                      </span>
                    </div>
                  );
                })
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
