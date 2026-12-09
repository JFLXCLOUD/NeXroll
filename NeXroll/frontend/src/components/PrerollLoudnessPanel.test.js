import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PrerollLoudnessPanel from './PrerollLoudnessPanel';

const apiUrl = path => `/${path}`;
const reply = (value, ok = true, status = 200) => Promise.resolve({ ok, status, json: async () => value });

// jsdom has no canvas; the leveling animation draws nothing without one.
beforeAll(() => { HTMLCanvasElement.prototype.getContext = () => null; });
beforeEach(() => { global.fetch = jest.fn(); });

test('measures on open and offers Level when the preroll is off target', async () => {
  let current = { preroll_id: 9, status: 'loud', lufs: -15.5, difference: 8.5, can_level: true, leveled: false, target: -24 };
  const onChanged = jest.fn();
  fetch.mockImplementation((url, options) => {
    if (options?.method === 'POST') {
      current = { preroll_id: 9, status: 'ok', lufs: -24, difference: 0, can_level: true, leveled: true, original_lufs: -15.5, leveled_target: -24, target: -24 };
      return reply({ started: true, running: false, results: [{ id: 9, status: 'leveled', message: 'Leveled.' }] });
    }
    return reply(current);
  });
  render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={9} onChanged={onChanged} minShowMs={400} />);
  expect(await screen.findByText('-15.5 LUFS')).toBeInTheDocument();
  expect(fetch.mock.calls[0][0]).toBe('/loudness/prerolls/9?measure=true');
  expect(screen.getByText('8.5 dB too loud')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Level to -24 LUFS' }));
  // The job was instant, but the animation stays up for its minimum first.
  expect(await screen.findByText('Now -15.5 LUFS')).toBeInTheDocument();
  expect(screen.getByText('Target -24.0 LUFS')).toBeInTheDocument();
  expect(screen.queryByText('Leveled from -15.5 LUFS')).not.toBeInTheDocument();
  expect(await screen.findByText('Leveled from -15.5 LUFS')).toBeInTheDocument();
  expect(screen.queryByText('Now -15.5 LUFS')).not.toBeInTheDocument();
  const post = fetch.mock.calls.find(([, o]) => o?.method === 'POST');
  expect(post[0]).toBe('/loudness/level');
  expect(JSON.parse(post[1].body)).toEqual({ preroll_ids: [9] });
  expect(onChanged).toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: /Level to/ })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Restore original' })).toBeInTheDocument();
});

test('a skipped level says why', async () => {
  fetch.mockImplementation((url, options) => (options?.method === 'POST'
    ? reply({ started: true, running: false, results: [{ id: 9, status: 'skipped', message: 'Its peaks leave no room to turn it up.' }] })
    : reply({ preroll_id: 9, status: 'quiet', lufs: -32, difference: -8, can_level: true, leveled: false, target: -24 })));
  render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={9} minShowMs={0} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Level to -24 LUFS' }));
  expect(await screen.findByText('Its peaks leave no room to turn it up.')).toBeInTheDocument();
});

test('NeXroll-made prerolls and unsupported files explain themselves', async () => {
  fetch.mockImplementation(() => reply({ preroll_id: 3, status: 'excluded', excluded: "NeX-Up trailers and videos NeXroll makes aren't leveled.", can_level: false, leveled: false }));
  const { unmount } = render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={3} />);
  expect(await screen.findByText("NeX-Up trailers and videos NeXroll makes aren't leveled.")).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Level/ })).not.toBeInTheDocument();
  unmount();

  fetch.mockImplementation(() => reply({ preroll_id: 4, status: 'loud', lufs: -12, difference: 12, can_level: false, cannot_level: "AVI files can't be leveled yet (MP4, M4V, MOV, MKV and TS can).", leveled: false, target: -24 }));
  render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={4} />);
  expect(await screen.findByText(/AVI files can't be leveled yet/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Level/ })).not.toBeInTheDocument();
});

test('All prerolls opens the Sound Correction page', async () => {
  fetch.mockImplementation(() => reply({ preroll_id: 9, status: 'ok', lufs: -24, difference: 0, can_level: true, leveled: false, target: -24 }));
  const onOpenPage = jest.fn();
  render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={9} onOpenPage={onOpenPage} />);
  await screen.findByText('-24.0 LUFS');
  fireEvent.click(screen.getByRole('button', { name: 'All prerolls' }));
  expect(onOpenPage).toHaveBeenCalled();
});

test('a failed read is shown', async () => {
  fetch.mockImplementation(() => reply({ detail: 'Preroll not found' }, false, 404));
  render(<PrerollLoudnessPanel apiUrl={apiUrl} prerollId={99} />);
  await waitFor(() => expect(screen.getByText('Preroll not found')).toBeInTheDocument());
});
