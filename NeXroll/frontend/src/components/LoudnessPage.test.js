import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import LoudnessPage from './LoudnessPage';

const apiUrl = path => `/${path}`;
const reply = (value, ok = true, status = 200) => Promise.resolve({ ok, status, json: async () => value });

const item = (id, fields) => ({
  preroll_id: id, status: 'ok', lufs: -24, difference: 0, leveled: false, can_level: true,
  cannot_level: null, original_lufs: null, leveled_target: null, limited: false, ...fields,
});

const summary = (items, fields = {}) => ({
  target: -24, default_target: -24, tolerance: 1, ffmpeg: true, excluded: 2,
  counts: {
    loud: items.filter(i => i.status === 'loud').length,
    quiet: items.filter(i => i.status === 'quiet').length,
    ok: items.filter(i => i.status === 'ok').length,
    unmeasured: items.filter(i => i.status === 'unmeasured').length,
    leveled: items.filter(i => i.leveled).length,
  },
  items, measuring: { running: false }, job: null, ...fields,
});

const prerolls = [
  { id: 1, display_name: 'Loud Studio', filename: 'loud.mp4', categories: [{ id: 7, name: 'Holidays' }] },
  { id: 2, display_name: 'Quiet Short', filename: 'quiet.mp4', categories: [] },
  { id: 3, display_name: 'Just Right', filename: 'right.mp4', categories: [] },
  { id: 4, display_name: 'Old Clip', filename: 'old.avi', categories: [] },
  { id: 5, display_name: 'Was Loud', filename: 'was.mp4', categories: [] },
];

const items = [
  item(1, { status: 'loud', lufs: -14.2, difference: 9.8 }),
  item(2, { status: 'quiet', lufs: -31, difference: -7 }),
  item(3, {}),
  item(4, { status: 'loud', lufs: -16, difference: 8, can_level: false, cannot_level: "AVI files can't be leveled yet (MP4, M4V, MOV, MKV and TS can)." }),
  item(5, { lufs: -24.1, difference: -0.1, leveled: true, original_lufs: -15, leveled_target: -24 }),
];

// jsdom has no canvas; the leveling animation draws nothing without one.
beforeAll(() => { HTMLCanvasElement.prototype.getContext = () => null; });
beforeEach(() => { global.fetch = jest.fn(); });

const rowFor = name => screen.getByText(name, { selector: 'strong' }).closest('article');

test('lists prerolls by how far off target they are, with counts and reasons', async () => {
  fetch.mockImplementation(() => reply(summary(items)));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} />);
  await screen.findByText('Loud Studio');
  expect(fetch.mock.calls[0][0]).toBe('/loudness');

  const names = screen.getAllByRole('article').map(row => row.querySelector('.nx-loudness-name strong').textContent);
  expect(names).toEqual(['Loud Studio', 'Old Clip', 'Quiet Short', 'Was Loud', 'Just Right']);

  const stats = screen.getByRole('region', { name: 'Loudness summary' });
  expect(within(stats).getByRole('button', { name: /Off target/ })).toHaveTextContent('3');
  expect(within(stats).getByRole('button', { name: /Leveled/ })).toHaveTextContent('1');

  expect(within(rowFor('Loud Studio')).getByText('9.8 dB too loud')).toBeInTheDocument();
  expect(within(rowFor('Loud Studio')).getByText('Holidays')).toBeInTheDocument();
  expect(within(rowFor('Was Loud')).getByText('Was -15.0 LUFS')).toBeInTheDocument();
  expect(within(rowFor('Old Clip')).getByText(/AVI files can't be leveled/)).toBeInTheDocument();
  expect(within(rowFor('Old Clip')).getByRole('checkbox')).toBeDisabled();
  expect(within(rowFor('Old Clip')).queryByRole('button', { name: 'Level' })).not.toBeInTheDocument();
  expect(within(rowFor('Just Right')).queryByRole('button', { name: 'Level' })).not.toBeInTheDocument();
  expect(within(rowFor('Was Loud')).getByRole('button', { name: 'Restore' })).toBeInTheDocument();
  expect(screen.getByText(/aren't listed \(2\)/)).toBeInTheDocument();
});

test('Select all off target picks only what leveling would change, and Level asks first', async () => {
  let current = summary(items);
  const showConfirm = jest.fn(() => Promise.resolve(true));
  fetch.mockImplementation((url, options) => {
    if (options?.method === 'POST') {
      current = summary(items, { job: { running: true, action: 'level', total: 2, done: 0, current: 'Loud Studio', results: [] } });
      return reply({ started: true, running: true });
    }
    return reply(current);
  });
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} showConfirm={showConfirm} />);
  await screen.findByText('Loud Studio');

  fireEvent.click(screen.getByRole('button', { name: 'Select all off target (2)' }));
  expect(within(rowFor('Loud Studio')).getByRole('checkbox')).toBeChecked();
  expect(within(rowFor('Quiet Short')).getByRole('checkbox')).toBeChecked();
  expect(within(rowFor('Old Clip')).getByRole('checkbox')).not.toBeChecked();

  fireEvent.click(screen.getByRole('button', { name: 'Level selected (2)' }));
  await waitFor(() => expect(showConfirm).toHaveBeenCalled());
  expect(showConfirm.mock.calls[0][1].title).toBe('Level 2 prerolls?');
  expect(showConfirm.mock.calls[0][1].details).toEqual([{ label: 'Prerolls', value: '2' }, { label: 'Target', value: '-24 LUFS' }]);

  await screen.findByText('Leveling 1 of 2');
  const post = fetch.mock.calls.find(([, o]) => o?.method === 'POST');
  expect(post[0]).toBe('/loudness/level');
  expect(JSON.parse(post[1].body)).toEqual({ preroll_ids: [1, 2] });
  expect(screen.getByRole('button', { name: 'Stop' })).toBeInTheDocument();
});

test('Select all ticks every row shown that can change, and clears them again', async () => {
  fetch.mockImplementation(() => reply(summary(items)));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} />);
  await screen.findByText('Loud Studio');
  const all = screen.getByRole('checkbox', { name: 'Select all' });
  fireEvent.click(all);
  // Everything but the AVI, which can't be leveled.
  expect(screen.getByText('4 selected')).toBeInTheDocument();
  expect(within(rowFor('Old Clip')).getByRole('checkbox')).not.toBeChecked();
  expect(all).toBeChecked();
  expect(screen.getByRole('button', { name: /Level selected \(3\)/ })).toBeEnabled();
  expect(screen.getByRole('button', { name: /Restore original \(1\)/ })).toBeEnabled();
  fireEvent.click(all);
  expect(screen.queryByText(/^\d+ selected/)).not.toBeInTheDocument();
  expect(all).not.toBeChecked();

  // One row ticked: Select all shows a dash; it follows the filter.
  fireEvent.click(within(rowFor('Quiet Short')).getByRole('checkbox'));
  expect(all.indeterminate).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: /Too loud/ }));
  fireEvent.click(all);
  expect(screen.getByText('2 selected')).toBeInTheDocument();
  expect(within(rowFor('Loud Studio')).getByRole('checkbox')).toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
  expect(screen.queryByText(/^\d+ selected/)).not.toBeInTheDocument();
});

test('nothing starts when the confirm is cancelled', async () => {
  fetch.mockImplementation(() => reply(summary(items)));
  const showConfirm = jest.fn(() => Promise.resolve(false));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} showConfirm={showConfirm} />);
  await screen.findByText('Was Loud');
  fireEvent.click(within(rowFor('Was Loud')).getByRole('button', { name: 'Restore' }));
  await waitFor(() => expect(showConfirm).toHaveBeenCalled());
  expect(showConfirm.mock.calls[0][1].title).toBe('Restore the original of 1 preroll?');
  expect(fetch.mock.calls.some(([, o]) => o?.method === 'POST')).toBe(false);
});

test('filters by status, category and search', async () => {
  fetch.mockImplementation(() => reply(summary(items)));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[{ id: 7, name: 'Holidays' }]} />);
  await screen.findByText('Loud Studio');

  fireEvent.click(screen.getByRole('button', { name: /Too quiet/ }));
  expect(screen.getAllByRole('article')).toHaveLength(1);
  expect(screen.getByText('Quiet Short')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Too quiet/ }));
  expect(screen.getAllByRole('article')).toHaveLength(5);

  fireEvent.change(screen.getByRole('combobox', { name: 'Filter by category' }), { target: { value: '7' } });
  expect(screen.getAllByRole('article')).toHaveLength(1);
  fireEvent.change(screen.getByRole('combobox', { name: 'Filter by category' }), { target: { value: '' } });

  fireEvent.change(screen.getByRole('textbox', { name: 'Search prerolls' }), { target: { value: 'nothing like this' } });
  expect(screen.getByText('Nothing matches')).toBeInTheDocument();
});

test('a new target is saved and ffmpeg missing is explained', async () => {
  fetch.mockImplementation((url, options) => (options?.method === 'PUT' ? reply({ target: -20 }) : reply(summary(items, { ffmpeg: false }))));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} />);
  await screen.findByText(/ffmpeg isn't installed/);
  fireEvent.change(screen.getByRole('combobox', { name: 'Target loudness' }), { target: { value: '-20' } });
  await waitFor(() => expect(fetch.mock.calls.some(([, o]) => o?.method === 'PUT')).toBe(true));
  const put = fetch.mock.calls.find(([, o]) => o?.method === 'PUT');
  expect(put[0]).toBe('/loudness/target');
  expect(JSON.parse(put[1].body)).toEqual({ target: -20 });
});

test('a finished job shows what went wrong and refreshes the Library', async () => {
  const onLibraryChanged = jest.fn();
  let current = summary(items, { job: { running: true, action: 'level', total: 2, done: 1, current: 'Quiet Short', results: [] } });
  fetch.mockImplementation(() => reply(current));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} onLibraryChanged={onLibraryChanged} />);
  await screen.findByText('Leveling 2 of 2');
  current = summary(items, {
    job: {
      running: false, action: 'level', total: 2, done: 2, finished_at: 1, counts: { leveled: 1, skipped: 1 },
      results: [
        { id: 1, name: 'Loud Studio', status: 'leveled', message: 'Leveled.' },
        { id: 2, name: 'Quiet Short', status: 'skipped', message: 'Its peaks leave no room to turn it up.' },
      ],
    },
  });
  await waitFor(() => expect(onLibraryChanged).toHaveBeenCalled(), { timeout: 4000 });
  expect(screen.getByText('Leveling finished')).toBeInTheDocument();
  expect(screen.getByText('1 leveled, 1 skipped')).toBeInTheDocument();
  expect(screen.getByText('Its peaks leave no room to turn it up.')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
  expect(screen.queryByText('Leveling finished')).not.toBeInTheDocument();
});

test('starting a job shows it at once, not the last job\'s results', async () => {
  const finished = {
    running: false, action: 'restore', total: 1, done: 1, finished_at: 1, counts: { restored: 1 },
    results: [{ id: 5, name: 'Was Loud', status: 'restored', message: 'Back to its original sound.' }],
  };
  let posted = false;
  fetch.mockImplementation((url, options) => {
    if (options?.method === 'POST') {
      posted = true;
      return reply({ started: true, running: true, action: 'level', total: 1, done: 0, current: 'Loud Studio', results: [], counts: {} });
    }
    // The read after the start never answers: only the start's reply can update the panel.
    return posted ? new Promise(() => {}) : reply(summary(items, { job: finished }));
  });
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} showConfirm={() => Promise.resolve(true)} />);
  await screen.findByText('Loud Studio');
  fireEvent.click(within(rowFor('Loud Studio')).getByRole('button', { name: 'Level' }));
  expect(await screen.findByText('Leveling 1 of 1')).toBeInTheDocument();
  expect(screen.queryByText('Restore finished')).not.toBeInTheDocument();
});

test('a quick level keeps the animation up for its minimum, then shows the results', async () => {
  const onLibraryChanged = jest.fn();
  let current = summary(items);
  fetch.mockImplementation((url, options) => {
    if (options?.method === 'POST') {
      // The file was done before the first read: that read already says finished.
      current = summary(items.map(i => (i.preroll_id === 1 ? { ...i, status: 'ok', lufs: -24, difference: 0, leveled: true, original_lufs: -14.2, leveled_target: -24 } : i)), {
        job: {
          running: false, action: 'level', target: -24, total: 1, done: 1, finished_at: 1, counts: { leveled: 1 },
          results: [{ id: 1, name: 'Loud Studio', status: 'leveled', message: 'Leveled.' }],
        },
      });
      return reply({ started: true, running: true, action: 'level', target: -24, total: 1, done: 0, current: '', results: [], counts: {} });
    }
    return reply(current);
  });
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} showConfirm={() => Promise.resolve(true)} onLibraryChanged={onLibraryChanged} minShowMs={700} />);
  await screen.findByText('Loud Studio');
  fireEvent.click(within(rowFor('Loud Studio')).getByRole('button', { name: 'Level' }));

  expect(await screen.findByText('Leveling 1 of 1')).toBeInTheDocument();
  await waitFor(() => expect(fetch.mock.calls.filter(([u]) => u === '/loudness?measure=false').length).toBeGreaterThan(0));
  // Held: still leveling, with the wave's levels, and the row not yet updated.
  expect(screen.getByText('Now -14.2 LUFS')).toBeInTheDocument();
  expect(screen.getByText('Target -24.0 LUFS')).toBeInTheDocument();
  expect(screen.queryByText('Leveling finished')).not.toBeInTheDocument();
  expect(within(rowFor('Loud Studio')).getByText('9.8 dB too loud')).toBeInTheDocument();
  expect(onLibraryChanged).not.toHaveBeenCalled();

  expect(await screen.findByText('Leveling finished', {}, { timeout: 2000 })).toBeInTheDocument();
  expect(within(rowFor('Loud Studio')).getByText('Was -14.2 LUFS')).toBeInTheDocument();
  expect(onLibraryChanged).toHaveBeenCalled();
  expect(screen.queryByText('Now -14.2 LUFS')).not.toBeInTheDocument();
});

test('a job that ended before the page opened is not shown', async () => {
  fetch.mockImplementation(() => reply(summary(items, {
    job: { running: false, action: 'level', total: 1, done: 1, finished_at: 1, counts: { leveled: 1 }, results: [{ id: 1, name: 'Loud Studio', status: 'leveled', message: 'Leveled.' }] },
  })));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} />);
  await screen.findByText('Loud Studio');
  expect(screen.queryByText('Leveling finished')).not.toBeInTheDocument();
});

test('an error from the server is shown', async () => {
  fetch.mockImplementation(() => reply({ detail: 'Database is locked' }, false, 500));
  render(<LoudnessPage apiUrl={apiUrl} prerolls={prerolls} categories={[]} />);
  expect(await screen.findByText('Database is locked')).toBeInTheDocument();
});
