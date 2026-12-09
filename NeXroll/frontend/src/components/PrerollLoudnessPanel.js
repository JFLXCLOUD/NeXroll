import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, RotateCcw, Volume2 } from 'lucide-react';
import { DEFAULT_TARGET, differenceText, formatLufs, needsLeveling, statusLabel } from '../utils/loudness';
import SoundLevelWave, { waveScale } from './SoundLevelWave';
import './LoudnessPage.css';

const POLL_MS = 1500;
// The animation stays up at least this long, even when the file was quick.
const MIN_SHOW_MS = { level: 3500, restore: 2500 };

/**
 * The edit dialog's Sound Correction box: this preroll's loudness, with Level and
 * Restore original. Opening it measures the preroll if it hasn't been.
 */
export default function PrerollLoudnessPanel({ apiUrl, prerollId, onChanged, onOpenPage, minShowMs }) {
  const [item, setItem] = useState(null);
  const [error, setError] = useState('');
  const [working, setWorking] = useState(null); // 'level' | 'restore'
  const [waiting, setWaiting] = useState('');
  const [message, setMessage] = useState('');
  const alive = useRef(true);

  useEffect(() => () => { alive.current = false; }, []);

  const load = useCallback(async (measure) => {
    try {
      const res = await fetch(apiUrl(`loudness/prerolls/${prerollId}${measure ? '?measure=true' : ''}`));
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `The server answered ${res.status}.`);
      if (alive.current) { setItem(body); setError(''); }
    } catch (e) {
      if (alive.current) setError(e.message || String(e));
    }
  }, [apiUrl, prerollId]);

  useEffect(() => {
    setItem(null);
    setMessage('');
    load(true);
  }, [load]);

  const run = async (action) => {
    setWorking(action);
    setMessage('');
    const showUntil = Date.now() + (typeof minShowMs === 'number' ? minShowMs : MIN_SHOW_MS[action]);
    try {
      const res = await fetch(apiUrl(`loudness/${action}`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preroll_ids: [prerollId] }),
      });
      const started = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof started.detail === 'string' ? started.detail : `The server answered ${res.status}.`);
      if (started.started === false) {
        setMessage('Another level or restore is running. Try again when it finishes.');
        return;
      }
      let job = started;
      while (alive.current && job.running) {
        await new Promise(resolve => setTimeout(resolve, POLL_MS));
        job = await (await fetch(apiUrl('loudness/job'))).json();
        if (alive.current) setWaiting(job.waiting || '');
      }
      const rest = showUntil - Date.now();
      if (alive.current && rest > 0) await new Promise(resolve => setTimeout(resolve, rest));
      const result = (job.results || []).find(r => r.id === prerollId);
      if (alive.current && result && result.status !== 'leveled' && result.status !== 'restored') setMessage(result.message);
      await load(false);
      if (onChanged) onChanged();
    } catch (e) {
      if (alive.current) setError(e.message || String(e));
    } finally {
      if (alive.current) { setWorking(null); setWaiting(''); }
    }
  };

  const target = typeof item?.target === 'number' ? item.target : DEFAULT_TARGET;
  let summary = null;
  if (!item) {
    summary = error ? null : <span className="nx-edit-loudness-muted"><Loader2 size={13} className="spin" aria-hidden="true" /> Measuring...</span>;
  } else if (item.status === 'excluded') {
    summary = <span className="nx-edit-loudness-muted">{item.excluded}</span>;
  } else {
    const detail = item.leveled && typeof item.original_lufs === 'number'
      ? `Leveled from ${formatLufs(item.original_lufs)}`
      : differenceText(item) || (item.status === 'unmeasured' ? '' : statusLabel(item));
    summary = (
      <>
        <strong>{formatLufs(item.lufs) || statusLabel(item)}</strong>
        {detail && <span className="nx-edit-loudness-muted">{detail}</span>}
      </>
    );
  }

  return (
    <div className="nx-edit-preroll-loudness">
      <div className="nx-edit-loudness-head">
        <Volume2 size={16} aria-hidden="true" />
        <strong>Sound Correction</strong>
        {onOpenPage && (
          <button type="button" className="nx-edit-loudness-link" onClick={onOpenPage}>All prerolls</button>
        )}
      </div>
      <div className="nx-edit-loudness-summary">{summary}</div>
      {item && item.status === 'error' && item.error && <p className="nx-edit-loudness-note">{item.error}</p>}
      {item && item.cannot_level && item.status !== 'excluded' && item.status !== 'missing' && (
        <p className="nx-edit-loudness-note">{item.cannot_level}</p>
      )}
      {item && item.leveled && item.limited && <p className="nx-edit-loudness-note">Its peaks kept it from reaching the target.</p>}
      {item && (needsLeveling(item, target) || item.leveled) && (
        <div className="nx-edit-loudness-actions">
          {needsLeveling(item, target) && (
            <button type="button" className="button nx-loudness-small" disabled={Boolean(working)} onClick={() => run('level')}>
              {working === 'level' ? <Loader2 size={13} className="spin" aria-hidden="true" /> : <Volume2 size={13} aria-hidden="true" />}
              {' '}Level to {target} LUFS
            </button>
          )}
          {item.leveled && (
            <button type="button" className="button button-secondary nx-loudness-small" disabled={Boolean(working)} onClick={() => run('restore')}>
              {working === 'restore' ? <Loader2 size={13} className="spin" aria-hidden="true" /> : <RotateCcw size={13} aria-hidden="true" />}
              {' '}Restore original
            </button>
          )}
        </div>
      )}
      {working && item && (
        <SoundLevelWave
          compact
          paused={Boolean(waiting)}
          inScale={waveScale(item.lufs, target)}
          outScale={working === 'restore' ? waveScale(item.original_lufs, target) : 1}
          leftLabel={working === 'restore'
            ? (typeof item.original_lufs === 'number' ? `Original ${formatLufs(item.original_lufs)}` : 'Original sound')
            : `Target ${formatLufs(target)}`}
          rightLabel={typeof item.lufs === 'number' ? `${working === 'restore' ? 'Leveled' : 'Now'} ${formatLufs(item.lufs)}` : ''}
        />
      )}
      {waiting && <p className="nx-edit-loudness-note">{waiting} The file is swapped once the movie has started.</p>}
      {message && <p className="nx-edit-loudness-note">{message}</p>}
      {error && <p className="nx-edit-loudness-note is-error">{error}</p>}
    </div>
  );
}
