import { describe, it, expect, vi } from 'vitest';
import { screen } from '@testing-library/svelte';
import { renderTyped } from '../../../../../test/render-helpers';
import DetectionCardGrid from './DetectionCardGrid.svelte';

describe('Recent audio and camera detections', () => {
  it.each([false, true])('keeps cards ordered with compact=%s', compact => {
    const { container } = renderTyped(DetectionCardGrid, {
      props: {
        compact,
        data: [
          {
            id: 8,
            date: '2026-11-13',
            time: '17:30:00',
            timestamp: '2026-11-13T22:30:00Z',
            beginTime: '',
            endTime: '',
            speciesCode: 'norcar',
            commonName: 'Northern Cardinal',
            scientificName: 'Cardinalis cardinalis',
            confidence: 0.9,
            verified: 'unverified',
            locked: false,
            spectrogramOnly: true,
          },
        ],
        cameraData: [
          {
            id: 8,
            camera: 'feeder',
            commonName: 'Blue Jay',
            startTime: '2026-11-13T22:45:30Z',
            snapshotStatus: 'available',
          },
        ],
        onRefresh: vi.fn(),
      },
    });
    expect(container.querySelectorAll('.spectrogram-container')).toHaveLength(compact ? 0 : 1);
    const cards = container.querySelectorAll('article');
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent('Blue Jay');
    expect(screen.getByText('Northern Cardinal')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Blue Jay' })).toHaveAttribute(
      'src',
      '/api/v2/visual-detections/8/snapshot'
    );
  });
});
