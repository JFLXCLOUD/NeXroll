import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import ScheduleRunPreview from './ScheduleRunPreview';

const apiUrl = p => '/' + p;
const reply = (value, ok = true, status = 200) => Promise.resolve({ ok, status, json: async () => value });
const mothersDay = { type: 'yearly', start_date: '2000-01-01T00:00', end_date: '',
  recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}' };

beforeEach(() => { global.fetch = jest.fn(); });

test('asks the server for the unsaved timing and lists the dates', async () => {
  fetch.mockImplementation(() => reply({ windows: [
    { start: '2027-05-09T00:00', end: '2027-05-09T23:59', running: false },
    { start: '2028-05-14T00:00', end: '2028-05-14T23:59', running: false }] }));
  render(<ScheduleRunPreview apiUrl={apiUrl} schedule={mothersDay} timezone="US/Eastern" />);
  expect(await screen.findByText('Sun, May 9, 2027, all day')).toBeTruthy();
  expect(screen.getByText('Sun, May 14, 2028, all day')).toBeTruthy();
  expect(screen.getByText('US/Eastern')).toBeTruthy();
  expect(screen.getByText(/higher-priority schedule can still take over/)).toBeTruthy();
  const [url, options] = fetch.mock.calls[0];
  expect(url).toBe('/schedules/preview');
  expect(JSON.parse(options.body)).toEqual({ type: 'yearly', start_date: '2000-01-01T00:00', end_date: null,
    recurrence_pattern: mothersDay.recurrence_pattern, holiday_name: null, holiday_country: null, count: 5 });
});

test('waits for a finished timing step instead of guessing', () => {
  render(<ScheduleRunPreview apiUrl={apiUrl} schedule={mothersDay} problem="Pick at least one month." />);
  expect(screen.getByText('Finish the timing to see when it runs. Pick at least one month.')).toBeTruthy();
  expect(fetch).not.toHaveBeenCalled();
});

test('says so when the timing never runs again, and shows server errors', async () => {
  fetch.mockImplementationOnce(() => reply({ windows: [] }));
  const { rerender } = render(<ScheduleRunPreview apiUrl={apiUrl} schedule={{ type: 'daily', start_date: '2020-01-01T00:00', end_date: '2020-01-02T23:59' }} />);
  expect(await screen.findByText(/never runs again/)).toBeTruthy();
  fetch.mockImplementationOnce(() => reply({ detail: 'Times must use HH:MM.' }, false, 422));
  rerender(<ScheduleRunPreview apiUrl={apiUrl} schedule={{ type: 'daily', start_date: '2020-01-01T00:00', recurrence_pattern: '{"timeRange":{"start":"7"}}' }} />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Times must use HH:MM.');
});

test('a paused schedule says it will not run until switched on', async () => {
  fetch.mockImplementation(() => reply({ windows: [{ start: '2026-12-01T12:00', end: null, running: true }] }));
  render(<ScheduleRunPreview apiUrl={apiUrl} schedule={{ type: 'yearly', start_date: '2000-01-01T00:00' }} paused />);
  expect(await screen.findByText('Now, with no end date')).toBeTruthy();
  expect(screen.getByText(/switched off, so it won't run until you switch it on/)).toBeTruthy();
});

test('only one request for a burst of edits', async () => {
  fetch.mockImplementation(() => reply({ windows: [] }));
  const { rerender } = render(<ScheduleRunPreview apiUrl={apiUrl} schedule={{ ...mothersDay, recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[1]}' }} />);
  rerender(<ScheduleRunPreview apiUrl={apiUrl} schedule={mothersDay} />);
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  expect(JSON.parse(fetch.mock.calls[0][1].body).recurrence_pattern).toBe(mothersDay.recurrence_pattern);
});
