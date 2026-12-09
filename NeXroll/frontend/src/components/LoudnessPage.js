import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Loader2, RotateCcw, Search, Volume2, X } from 'lucide-react';
import { prerollCategoryIds, prerollCategoryLabels } from '../utils/prerollCategories';
import {
  DEFAULT_TARGET, FILTERS, METER_MAX, METER_MIN, canLevel, differenceText, formatLufs, jobSummary,
  matchesFilter, meterPercent, needsLeveling, statusLabel, targetChoices,
} from '../utils/loudness';
import SoundLevelWave, { waveScale } from './SoundLevelWave';
import './LoudnessPage.css';

const POLL_MS = 2000;
// Polls that may pass with prerolls waiting to be measured and nothing
// running before the page stops asking (the background pass starts at once).
const IDLE_POLLS = 6;
// A job started here stays on screen at least this long, even when the files
// were quick, so the leveling animation is seen before the results replace it.
const MIN_SHOW_MS = { level: 4000, restore: 2500 };

const SORTS = [
  { value: 'off', label: 'Most off target' },
  { value: 'loudest', label: 'Loudest first' },
  { value: 'quietest', label: 'Quietest first' },
  { value: 'name', label: 'Name' },
];

function prerollName(preroll, id) {
  return preroll?.display_name || preroll?.filename || `Preroll #${id}`;
}

async function readJson(res) {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : `The server answered ${res.status}.`;
    throw new Error(detail);
  }
  return body;
}

/**
 * Library > Sound Correction: every preroll's measured loudness against one target,
 * with Level and Restore original (backend/loudness.py does the work).
 */
export default function LoudnessPage({ apiUrl, prerolls = [], categories = [], showConfirm, onLibraryChanged, minShowMs }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('all');
  const [category, setCategory] = useState('');
  const [sort, setSort] = useState('off');
  const [selected, setSelected] = useState([]);
  const [savingTarget, setSavingTarget] = useState(false);
  const [starting, setStarting] = useState(false);
  const [showResults, setShowResults] = useState(false);
  const idlePolls = useRef(0);
  const wasRunning = useRef(false);
  // The hold: until revealAt, a finished job's reply waits in `held` and the
  // page keeps showing the job running (holdMs > 0 fills the bar meanwhile).
  const revealAt = useRef(0);
  const held = useRef(null);
  const holdTimer = useRef(null);
  const jobIds = useRef([]);
  const [holdMs, setHoldMs] = useState(0);

  const reveal = useCallback(() => {
    clearTimeout(holdTimer.current);
    holdTimer.current = null;
    revealAt.current = 0;
    const next = held.current;
    held.current = null;
    setHoldMs(0);
    if (next) setData(next);
  }, []);

  const apply = useCallback(body => {
    const wait = revealAt.current - Date.now();
    if (body?.job && !body.job.running && wait > 0) {
      held.current = body;
      if (!holdTimer.current) {
        holdTimer.current = setTimeout(reveal, wait);
        setHoldMs(wait);
      }
      return;
    }
    setData(body);
  }, [reveal]);

  useEffect(() => () => clearTimeout(holdTimer.current), []);

  const load = useCallback(async (measure = false) => {
    try {
      const body = await readJson(await fetch(apiUrl(measure ? 'loudness' : 'loudness?measure=false')));
      apply(body);
    } catch (e) {
      setError(e.message || String(e));
    }
  }, [apiUrl, apply]);

  useEffect(() => { load(true); }, [load]);

  const counts = data?.counts || {};
  const job = data?.job || null;
  const measuring = data?.measuring || {};
  const jobRunning = Boolean(job?.running);
  const waitingToMeasure = Boolean(data?.ffmpeg) && (counts.unmeasured || 0) > 0;
  const busy = jobRunning || Boolean(measuring.running);

  useEffect(() => {
    if (busy) idlePolls.current = 0;
    if (!busy && !(waitingToMeasure && idlePolls.current < IDLE_POLLS)) return undefined;
    const timer = setTimeout(() => {
      if (!busy) idlePolls.current += 1;
      load(false);
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [busy, waitingToMeasure, data, load]);

  // A finished level or restore changed files: the Library re-reads sizes.
  // Results show for any job this page saw running (also one started from
  // the edit dialog), not for one that ended before the page opened.
  useEffect(() => {
    if (wasRunning.current && !jobRunning && onLibraryChanged) onLibraryChanged();
    if (jobRunning) setShowResults(true);
    wasRunning.current = jobRunning;
  }, [jobRunning, onLibraryChanged]);

  const target = typeof data?.target === 'number' ? data.target : DEFAULT_TARGET;
  const prerollById = useMemo(() => new Map(prerolls.map(p => [p.id, p])), [prerolls]);

  const rows = useMemo(() => (data?.items || []).map(item => {
    const preroll = prerollById.get(item.preroll_id);
    return {
      item,
      preroll,
      name: prerollName(preroll, item.preroll_id),
      categoryNames: preroll ? prerollCategoryLabels(preroll, categories) : [],
    };
  }), [data, prerollById, categories]);

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    const list = rows.filter(row => {
      if (!matchesFilter(row.item, filter)) return false;
      if (category && !(row.preroll && prerollCategoryIds(row.preroll).includes(Number(category)))) return false;
      if (query && !`${row.name} ${row.preroll?.filename || ''}`.toLowerCase().includes(query)) return false;
      return true;
    });
    const value = row => (typeof row.item.lufs === 'number' ? row.item.lufs : null);
    return list.sort((a, b) => {
      if (sort === 'name') return a.name.localeCompare(b.name);
      const av = value(a);
      const bv = value(b);
      if (av === null || bv === null) return av === null ? (bv === null ? a.name.localeCompare(b.name) : 1) : -1;
      if (sort === 'loudest') return bv - av;
      if (sort === 'quietest') return av - bv;
      return Math.abs(b.item.difference || 0) - Math.abs(a.item.difference || 0) || a.name.localeCompare(b.name);
    });
  }, [rows, search, filter, category, sort]);

  const itemById = useMemo(() => new Map(rows.map(row => [row.item.preroll_id, row.item])), [rows]);
  const offTarget = visible.filter(row => needsLeveling(row.item, target)).map(row => row.item.preroll_id);
  const levelIds = selected.filter(id => canLevel(itemById.get(id), target));
  const restoreIds = selected.filter(id => itemById.get(id)?.leveled);

  const usedCategories = useMemo(() => {
    const ids = new Set();
    rows.forEach(row => row.preroll && prerollCategoryIds(row.preroll).forEach(id => ids.add(id)));
    return categories.filter(c => ids.has(Number(c.id))).sort((a, b) => String(a.name).localeCompare(String(b.name)));
  }, [rows, categories]);

  const toggle = id => setSelected(current => (current.includes(id) ? current.filter(x => x !== id) : [...current, id]));

  // Select all: every row shown (search and filters apply) that can be
  // leveled or restored. Some of them selected shows as a dash.
  const selectableVisible = visible
    .filter(row => canLevel(row.item, target) || row.item.leveled)
    .map(row => row.item.preroll_id);
  const visibleSelected = selectableVisible.filter(id => selected.includes(id)).length;
  const allSelected = selectableVisible.length > 0 && visibleSelected === selectableVisible.length;
  const selectAllRef = useRef(null);
  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = visibleSelected > 0 && !allSelected;
  });
  const toggleAll = () => setSelected(current => (allSelected
    ? current.filter(id => !selectableVisible.includes(id))
    : [...current, ...selectableVisible.filter(id => !current.includes(id))]));

  const changeTarget = async value => {
    setSavingTarget(true);
    try {
      await readJson(await fetch(apiUrl('loudness/target'), {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target: Number(value) }),
      }));
      await load(false);
    } catch (e) {
      setError(e.message || String(e));
    } finally {
      setSavingTarget(false);
    }
  };

  const startJob = async (action, ids) => {
    if (!ids.length) return;
    const count = `${ids.length} preroll${ids.length === 1 ? '' : 's'}`;
    const confirmed = showConfirm ? await showConfirm(
      action === 'level'
        ? 'Only the sound changes. NeXroll keeps each original in the hidden .nexroll-originals folder of your preroll folder, so this takes extra disk space, and Restore original puts it back.\n\nA file is swapped only while no movie is playing its prerolls.'
        : 'The original sound NeXroll kept replaces the leveled file.',
      {
        title: action === 'level' ? `Level ${count}?` : `Restore the original of ${count}?`,
        type: action === 'level' ? 'info' : 'warning',
        confirmText: action === 'level' ? 'Level' : 'Restore original',
        details: action === 'level' ? [{ label: 'Prerolls', value: String(ids.length) }, { label: 'Target', value: `${target} LUFS` }] : null,
      },
    ) : true;
    if (!confirmed) return;
    setStarting(true);
    try {
      const body = await readJson(await fetch(apiUrl(`loudness/${action}`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preroll_ids: ids }),
      }));
      if (body.started === false) {
        setError('Another level or restore is still running. Try again when it finishes.');
      } else {
        // Show the new job at once: until the next read, data.job is the
        // previous one, whose "finished" panel would flash up first.
        jobIds.current = ids;
        revealAt.current = Date.now() + (typeof minShowMs === 'number' ? minShowMs : MIN_SHOW_MS[action]);
        setData(current => (current ? { ...current, job: body } : current));
        setSelected(current => current.filter(id => !ids.includes(id)));
        setShowResults(true);
        setError('');
      }
      await load(false);
    } catch (e) {
      setError(e.message || String(e));
    } finally {
      setStarting(false);
    }
  };

  const cancel = async () => {
    reveal();
    try {
      await readJson(await fetch(apiUrl('loudness/job/cancel'), { method: 'POST' }));
    } catch (e) {
      setError(e.message || String(e));
    }
    load(false);
  };

  if (!data && !error) {
    return (
      <div className="card nx-loudness-loading" role="status">
        <Loader2 size={20} className="spin" /> Reading loudness...
      </div>
    );
  }

  const problems = (job?.results || []).filter(result => result.status === 'failed' || result.status === 'skipped');

  // During the hold the job shows its last preroll still going.
  const heldJob = holdMs > 0 ? held.current?.job : null;
  const lastResult = heldJob?.results?.length ? heldJob.results[heldJob.results.length - 1] : null;
  const shownJob = heldJob && job
    ? { ...job, total: heldJob.total, done: Math.max(0, heldJob.total - 1), current: lastResult?.name || job.current, waiting: null }
    : job;
  // The preroll being worked on: by name, else by its place in the ids this page sent.
  const currentRow = shownJob && (rows.find(row => row.name === shownJob.current)
    || (jobIds.current.length === shownJob.total ? rows.find(row => row.item.preroll_id === jobIds.current[shownJob.done]) : null));
  const currentItem = currentRow?.item || null;
  const restoring = shownJob?.action === 'restore';
  const jobTarget = typeof shownJob?.target === 'number' ? shownJob.target : target;
  const wave = restoring
    ? {
      inScale: waveScale(currentItem?.lufs, jobTarget),
      outScale: waveScale(currentItem?.original_lufs, jobTarget),
      rightLabel: typeof currentItem?.lufs === 'number' ? `Leveled ${formatLufs(currentItem.lufs)}` : 'Leveled',
      leftLabel: typeof currentItem?.original_lufs === 'number' ? `Original ${formatLufs(currentItem.original_lufs)}` : 'Original sound',
    }
    : {
      inScale: waveScale(currentItem?.lufs, jobTarget),
      outScale: 1,
      rightLabel: typeof currentItem?.lufs === 'number' ? `Now ${formatLufs(currentItem.lufs)}` : '',
      leftLabel: `Target ${formatLufs(jobTarget)}`,
    };
  const progressStyle = holdMs > 0
    ? { width: '100%', transition: `width ${holdMs}ms linear` }
    : { width: `${shownJob?.total ? (shownJob.done / shownJob.total) * 100 : 0}%` };
  // The meter runs from quiet (left) to loud (right); the band is "on target".
  const tolerance = data?.tolerance || 1;
  const bandLow = meterPercent(target - tolerance);
  const bandHigh = meterPercent(target + tolerance);
  const bandStyle = { left: `${bandLow}%`, width: `${Math.max(1, bandHigh - bandLow)}%` };
  const targetStyle = { left: `${meterPercent(target)}%` };

  return (
    <div className="nx-loudness">
      <section className="card nx-loudness-intro">
        <Volume2 size={20} className="nx-loudness-intro-icon" aria-hidden="true" />
        <div className="nx-loudness-intro-text">
          <strong>Even out preroll volume</strong>
          <p>Prerolls come from many sources, so some play much louder than others. Leveling turns each one up or down to the same loudness. Only the sound changes, and NeXroll keeps the original so you can put it back.</p>
        </div>
        <label className="nx-loudness-target">
          <span>Target loudness</span>
          <select value={target} disabled={savingTarget || jobRunning} onChange={event => changeTarget(event.target.value)}>
            {targetChoices(target).map(choice => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
          </select>
        </label>
      </section>

      {data && !data.ffmpeg && (
        <div className="card nx-loudness-alert is-warning" role="alert">
          <AlertTriangle size={18} aria-hidden="true" />
          <span>ffmpeg isn't installed, so NeXroll can't measure or level prerolls. On Windows, run <code>winget install Gyan.FFmpeg</code> (or rerun the installer with FFmpeg ticked), then restart NeXroll.</span>
        </div>
      )}
      {error && (
        <div className="card nx-loudness-alert is-error" role="alert">
          <AlertTriangle size={18} aria-hidden="true" />
          <span>{error}</span>
          <button type="button" className="nx-loudness-icon-button" onClick={() => setError('')} aria-label="Dismiss"><X size={16} /></button>
        </div>
      )}

      <section className="nx-loudness-stats" aria-label="Loudness summary">
        {[
          ['off', 'Off target', (counts.loud || 0) + (counts.quiet || 0)],
          ['loud', 'Too loud', counts.loud || 0],
          ['quiet', 'Too quiet', counts.quiet || 0],
          ['ok', 'On target', counts.ok || 0],
          ['leveled', 'Leveled', counts.leveled || 0],
        ].map(([value, label, count]) => (
          <button
            type="button"
            key={value}
            className={`nx-loudness-stat is-${value}${filter === value ? ' is-active' : ''}`}
            aria-pressed={filter === value}
            onClick={() => setFilter(filter === value ? 'all' : value)}
          >
            <strong>{count}</strong>
            <span>{label}</span>
          </button>
        ))}
      </section>

      {measuring.running ? (
        <div className="nx-loudness-measuring" role="status">
          <Loader2 size={14} className="spin" aria-hidden="true" />
          <span>Measuring {Math.min((measuring.done || 0) + 1, measuring.total || 1)} of {measuring.total}{measuring.current ? `: ${measuring.current}` : ''}</span>
        </div>
      ) : waitingToMeasure && !jobRunning ? (
        <div className="nx-loudness-measuring" role="status">
          <Loader2 size={14} className="spin" aria-hidden="true" />
          <span>{counts.unmeasured} preroll{counts.unmeasured === 1 ? '' : 's'} waiting to be measured</span>
        </div>
      ) : null}

      {job && (jobRunning || (showResults && job.finished_at && job.results?.length > 0)) && (
        <section className="card nx-loudness-job" role="status" aria-live="polite">
          {jobRunning ? (
            <>
              <div className="nx-loudness-job-head">
                <Loader2 size={18} className="spin" aria-hidden="true" />
                <strong>{restoring ? 'Restoring' : 'Leveling'} {Math.min((shownJob.done || 0) + 1, shownJob.total)} of {shownJob.total}</strong>
                <span className="nx-loudness-job-current">{shownJob.current}</span>
                <button type="button" className="button button-secondary nx-loudness-small" onClick={cancel} disabled={job.cancelling}>
                  {job.cancelling ? 'Stopping...' : 'Stop'}
                </button>
              </div>
              <SoundLevelWave {...wave} paused={Boolean(shownJob.waiting)} />
              <div className="nx-loudness-progress"><span style={progressStyle} /></div>
              {shownJob.waiting && <p className="nx-loudness-job-note">{shownJob.waiting} The file is swapped once the movie has started.</p>}
            </>
          ) : (
            <>
              <div className="nx-loudness-job-head">
                <strong>{job.action === 'restore' ? 'Restore finished' : 'Leveling finished'}</strong>
                <span className="nx-loudness-job-current">{jobSummary(job)}</span>
                <button type="button" className="button button-secondary nx-loudness-small" onClick={() => setShowResults(false)}>Dismiss</button>
              </div>
              {problems.length > 0 && (
                <ul className="nx-loudness-job-problems">
                  {problems.map(result => (
                    <li key={`${result.id}-${result.status}`} className={`is-${result.status}`}>
                      <strong>{result.name}</strong> {result.message}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>
      )}

      <div className="card nx-loudness-toolbar">
        <label className="nx-loudness-search">
          <Search size={14} aria-hidden="true" />
          <input value={search} onChange={event => setSearch(event.target.value)} placeholder="Search prerolls..." aria-label="Search prerolls" />
        </label>
        <select value={category} onChange={event => setCategory(event.target.value)} aria-label="Filter by category">
          <option value="">All categories</option>
          {usedCategories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <select value={filter} onChange={event => setFilter(event.target.value)} aria-label="Filter by loudness">
          {FILTERS.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
        </select>
        <select value={sort} onChange={event => setSort(event.target.value)} aria-label="Sort">
          {SORTS.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
        </select>
      </div>

      {rows.length > 0 && (
        <div className="card nx-loudness-bulk">
          <label className="nx-loudness-selectall">
            <input
              ref={selectAllRef}
              type="checkbox"
              checked={allSelected}
              disabled={!selectableVisible.length}
              onChange={toggleAll}
            />
            <span>Select all</span>
          </label>
          {selected.length > 0 && (
            <span className="nx-loudness-selected-count">
              {selected.length} selected
              <button type="button" className="nx-loudness-link" onClick={() => setSelected([])}>Clear</button>
            </span>
          )}
          <button type="button" className="button button-secondary" disabled={!offTarget.length} onClick={() => setSelected(offTarget)}>
            Select all off target ({offTarget.length})
          </button>
          <span className="nx-loudness-toolbar-spacer" />
          <button type="button" className="button button-secondary" disabled={!restoreIds.length || jobRunning || starting} onClick={() => startJob('restore', restoreIds)}>
            <RotateCcw size={15} aria-hidden="true" /> Restore original{restoreIds.length ? ` (${restoreIds.length})` : ''}
          </button>
          <button type="button" className="button" disabled={!levelIds.length || jobRunning || starting} onClick={() => startJob('level', levelIds)}>
            <Volume2 size={15} aria-hidden="true" /> Level selected{levelIds.length ? ` (${levelIds.length})` : ''}
          </button>
        </div>
      )}

      {rows.length === 0 ? (
        <div className="card nx-loudness-empty">
          <Volume2 size={36} aria-hidden="true" />
          <strong>No prerolls to level</strong>
          <p>Prerolls you add to the Library appear here.</p>
        </div>
      ) : visible.length === 0 ? (
        <div className="card nx-loudness-empty">
          <strong>Nothing matches</strong>
          <p>Change the search or filters to see more prerolls.</p>
        </div>
      ) : (
        <div className="nx-loudness-table">
          <div className="nx-loudness-head" aria-hidden="true">
            <span />
            <span>Preroll</span>
            <span title={`Quiet (${METER_MIN} LUFS) on the left, loud (${METER_MAX} LUFS) on the right`}>Compared with the target</span>
            <span>Loudness</span>
            <span>Status</span>
            <span />
          </div>
          {visible.map(({ item, name, categoryNames }) => {
            const id = item.preroll_id;
            const checked = selected.includes(id);
            const selectable = canLevel(item, target) || item.leveled;
            const dot = meterPercent(item.lufs);
            const was = item.leveled ? meterPercent(item.original_lufs) : null;
            const note = item.status === 'error' ? item.error
              : item.cannot_level && data?.ffmpeg && item.status !== 'missing' ? item.cannot_level
                : item.leveled && item.limited ? 'Its peaks kept it from reaching the target.'
                  : item.leveled && item.leveled_target !== target ? `Leveled to ${item.leveled_target} LUFS; Level sets it to ${target}.`
                    : '';
            return (
              <article key={id} className={`card nx-loudness-row${checked ? ' is-selected' : ''}`}>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!selectable}
                  onChange={() => toggle(id)}
                  aria-label={`Select ${name}`}
                />
                <div className="nx-loudness-name">
                  <strong title={name}>{name}</strong>
                  <span>{categoryNames.length ? categoryNames.join(', ') : 'No category'}</span>
                </div>
                <div className="nx-loudness-meter" aria-hidden="true">
                  <span className="nx-loudness-meter-band" style={bandStyle} />
                  <span className="nx-loudness-meter-target" style={targetStyle} />
                  {was !== null && <span className="nx-loudness-meter-was" style={{ left: `${was}%` }} />}
                  {dot !== null && <span className={`nx-loudness-meter-dot is-${item.status}`} style={{ left: `${dot}%` }} />}
                </div>
                <div className="nx-loudness-value">
                  <strong>{formatLufs(item.lufs) || 'Not measured'}</strong>
                  <span>{item.leveled && typeof item.original_lufs === 'number' ? `Was ${formatLufs(item.original_lufs)}` : differenceText(item)}</span>
                </div>
                <div className="nx-loudness-status">
                  <span className={`nx-loudness-chip is-${item.status}`}>{statusLabel(item)}</span>
                  {item.leveled && <span className="nx-loudness-chip is-leveled">Leveled</span>}
                </div>
                <div className="nx-loudness-actions">
                  {item.leveled && (
                    <button type="button" className="button button-secondary nx-loudness-small" disabled={jobRunning || starting} onClick={() => startJob('restore', [id])}>
                      Restore
                    </button>
                  )}
                  {needsLeveling(item, target) && (
                    <button type="button" className="button nx-loudness-small" disabled={jobRunning || starting} onClick={() => startJob('level', [id])}>
                      Level
                    </button>
                  )}
                </div>
                {note && <p className="nx-loudness-note">{note}</p>}
              </article>
            );
          })}
        </div>
      )}

      <p className="nx-loudness-footnote">
        NeX-Up trailers and videos NeXroll makes aren't listed{data?.excluded ? ` (${data.excluded})` : ''}.
        Removing a leveled preroll moves its kept original to the Trash.
      </p>
    </div>
  );
}
