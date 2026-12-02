import React, { useEffect, useMemo, useState } from 'react';
import { formatRunWindow } from '../utils/scheduleUtils';
import './ScheduleRunPreview.css';

const DELAY_MS = 350;

/**
 * "Runs next" on the schedule form's Timing step: the unsaved timing sent to
 * POST /schedules/preview, which asks the scheduler's own evaluator. `problem`
 * is the step's validation message; nothing is fetched until it is clear.
 */
export default function ScheduleRunPreview({ apiUrl, schedule, problem = null, paused = false, timezone = '' }) {
  const body = useMemo(() => JSON.stringify({
    type: schedule.type,
    start_date: schedule.start_date || null,
    end_date: schedule.end_date || null,
    recurrence_pattern: schedule.recurrence_pattern || null,
    holiday_name: schedule.holiday_name || null,
    holiday_country: schedule.holiday_country || null,
    count: 5
  }), [schedule.type, schedule.start_date, schedule.end_date, schedule.recurrence_pattern,
    schedule.holiday_name, schedule.holiday_country]);
  const [state, setState] = useState({ status: 'idle', windows: [], error: '' });

  useEffect(() => {
    if (problem) return undefined;
    const controller = new AbortController();
    setState(current => ({ ...current, status: 'loading' }));
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(apiUrl('schedules/preview'), {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body, signal: controller.signal
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const detail = typeof data.detail === 'string' ? data.detail : `The server answered ${res.status}.`;
          setState({ status: 'error', windows: [], error: detail });
          return;
        }
        setState({ status: 'ready', windows: Array.isArray(data.windows) ? data.windows : [], error: '' });
      } catch (error) {
        if (error.name !== 'AbortError') setState({ status: 'error', windows: [], error: 'Could not reach NeXroll to work out the dates.' });
      }
    }, DELAY_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [apiUrl, body, problem]);

  const { status, windows, error } = state;
  let content;
  if (problem) {
    content = <p className="nx-run-preview-muted">Finish the timing to see when it runs. {problem}</p>;
  } else if (status === 'error') {
    content = <p className="nx-run-preview-warn" role="alert">{error}</p>;
  } else if (status !== 'ready' && !windows.length) {
    content = <p className="nx-run-preview-muted">Working out the dates...</p>;
  } else if (!windows.length) {
    content = <p className="nx-run-preview-warn">With this timing it never runs again. Check the first and last dates.</p>;
  } else {
    content = <ol className={status === 'loading' ? 'is-updating' : ''}>
      {windows.map(window => <li key={`${window.start}-${window.end}`} className={window.running ? 'is-running' : ''}>
        {formatRunWindow(window)}
      </li>)}
    </ol>;
  }

  return <section className="nx-run-preview" aria-live="polite" aria-label="Runs next">
    <header>
      <strong>Runs next</strong>
      {timezone && <span>{timezone}</span>}
    </header>
    {content}
    {!problem && windows.length > 0 && status !== 'error' && <p className="nx-run-preview-muted">
      {paused ? 'This schedule is switched off, so it won\'t run until you switch it on. ' : ''}
      A higher-priority schedule can still take over during these times.
    </p>}
  </section>;
}
