import { PLATFORM_LABELS, TEMPLATE_LABELS } from "@/lib/labels";
import type { CalendarEntry, Clip } from "@/lib/types";

const DAYS_PER_WEEK = 7;
const WEEKS = 2;

interface Props {
  calendar: CalendarEntry[];
  clips: Clip[];
}

// Two-week posting plan: one cell per day (1-14), each listing what to post,
// where and when.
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

  const weeks = Array.from({ length: WEEKS }, (_, w) =>
    Array.from({ length: DAYS_PER_WEEK }, (_, i) => w * DAYS_PER_WEEK + i + 1),
  );

  return (
    <section className="calendar-wrap" aria-label="Posting calendar">
      <div className="section-head calendar-head">
        <h2 className="section-title">Two-week posting plan</h2>
        <span>
          {calendar.length} post{calendar.length === 1 ? "" : "s"}
        </span>
      </div>
      {weeks.map((days, w) => (
        <div key={w} className="calendar-week">
          <h3>Week {w + 1}</h3>
          <ol className="calendar">
            {days.map((day) => {
              const entries = byDay.get(day) ?? [];
              return (
                <li key={day} className={`calendar-day${entries.length ? "" : " calendar-day-empty"}`}>
                  <span className="calendar-day-num">Day {day}</span>
                  {entries.length === 0 ? (
                    <span className="calendar-rest">Rest</span>
                  ) : (
                    <ul className="calendar-posts">
                      {entries.map((entry) => {
                        const clip = clipById.get(entry.clip_id);
                        return (
                          <li key={`${entry.clip_id}-${entry.platform}-${entry.best_time}`}>
                            <div className="calendar-post-meta">
                              <span className={`platform platform-${entry.platform}`}>
                                {PLATFORM_LABELS[entry.platform]}
                              </span>
                              <time>{entry.best_time}</time>
                            </div>
                            <span className="calendar-post-clip">
                              {clip ? TEMPLATE_LABELS[clip.template] : entry.clip_id}
                            </span>
                            {clip && <span className="calendar-post-caption">{clip.caption}</span>}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      ))}
    </section>
  );
}
