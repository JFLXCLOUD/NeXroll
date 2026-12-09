import React from 'react';
import { render, screen } from '@testing-library/react';
import SoundLevelWave, { waveScale, waveShape } from './SoundLevelWave';

beforeAll(() => { HTMLCanvasElement.prototype.getContext = () => null; });

test('the wave is drawn bigger or smaller by the real gain, within what fits', () => {
  expect(waveScale(-24, -24)).toBe(1);
  expect(waveScale(-30, -24)).toBeCloseTo(0.501, 3);
  expect(waveScale(-14, -24)).toBe(2.1); // 10 dB too loud spills past the target lines, capped
  expect(waveScale(-60, -24)).toBe(0.3);
  expect(waveScale(null, -24)).toBe(1.7);
});

test('each bar keeps its height and stays in range', () => {
  for (let i = 0; i < 3000; i += 1) {
    const value = waveShape(i);
    expect(value).toBeGreaterThanOrEqual(0.12);
    expect(value).toBeLessThanOrEqual(1);
    expect(waveShape(i)).toBe(value);
  }
});

test('shows its labels and copes without a canvas', () => {
  const { container } = render(<SoundLevelWave leftLabel="Target -24.0 LUFS" rightLabel="Now -14.2 LUFS" paused />);
  expect(screen.getByText('Target -24.0 LUFS')).toBeInTheDocument();
  expect(screen.getByText('Now -14.2 LUFS')).toBeInTheDocument();
  expect(container.firstChild).toHaveClass('nx-sound-wave', 'is-paused');
  expect(container.firstChild).toHaveAttribute('aria-hidden', 'true');
});
