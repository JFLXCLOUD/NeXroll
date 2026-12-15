import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import NexUpApprovedPages, { videoQualityNote } from './NexUpApprovedPages';

// Issue #59: 4K is saved as '2160', and above 1080p YouTube only has VP9,
// which the Video quality description now says.
const openSettings = settings => {
  const onUpdateSettings = jest.fn();
  render(<NexUpApprovedPages activeTab="nexup/settings" settings={{ storage_path: 'C:/trailers', ...settings }}
    storage={{ total_size_gb: 1.2 }} potoken={{ status: {} }} youtubeSetup={{ status: {} }}
    onUpdateSettings={onUpdateSettings} onOpenFolder={() => {}} onTestPotoken={() => {}}
    onConfigureYoutube={() => {}} onInstallPotoken={() => {}} onTestTmdbKey={() => {}} />);
  return onUpdateSettings;
};

test('choosing 4K saves 2160', () => {
  const onUpdateSettings = openSettings({ quality: '1080' });
  const quality = screen.getByRole('combobox', { name: 'Video quality' });
  expect(quality).toHaveValue('1080');
  expect(screen.queryByText(/VP9/)).not.toBeInTheDocument();
  fireEvent.change(quality, { target: { value: '2160' } });
  expect(onUpdateSettings).toHaveBeenCalledWith({ quality: '2160' });
});

test('4K and Best available explain VP9', () => {
  openSettings({ quality: '2160' });
  expect(screen.getByRole('combobox', { name: 'Video quality' })).toHaveValue('2160');
  expect(screen.getByText(/VP9 video, which some Plex players can't play as a preroll/)).toBeInTheDocument();
  for (const quality of ['2160', '4k', 'best']) expect(videoQualityNote(quality)).toMatch(/VP9/);
  for (const quality of ['1080', '720', undefined]) expect(videoQualityNote(quality)).toBe('Resolution used for new trailers.');
});
