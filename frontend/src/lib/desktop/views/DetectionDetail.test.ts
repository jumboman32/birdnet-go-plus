import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { waitFor, cleanup, fireEvent, within } from '@testing-library/svelte';
import { createComponentTestFactory } from '../../../test/render-helpers';
import DetectionDetail from './DetectionDetail.svelte';
import AudioPlayer from '$lib/desktop/components/media/AudioPlayer.svelte';
import type { Detection } from '$lib/types/detection.types';
import { appState } from '$lib/stores/appState.svelte';
import { fetchWithCSRF } from '$lib/utils/api';

vi.mock('$lib/utils/api', async importOriginal => ({
  ...(await importOriginal<typeof import('$lib/utils/api')>()),
  fetchWithCSRF: vi.fn().mockResolvedValue({ total: 0 }),
}));

// Heavy / context-dependent children are not relevant to the fetch-race logic.
vi.mock('$lib/desktop/components/media/AudioPlayer.svelte');
vi.mock('$lib/desktop/components/data/ConfidenceCircle.svelte');
vi.mock('$lib/desktop/components/data/WeatherDetails.svelte');
vi.mock('$lib/desktop/components/ui/VerificationBadges.svelte');

const detailTest = createComponentTestFactory(DetectionDetail);

/** Build a minimal valid Detection for the detail view. */
function makeDetection(overrides: Partial<Detection>): Detection {
  return {
    id: 1,
    date: '2024-01-01',
    time: '10:00:00',
    timestamp: '2024-01-01T10:00:00Z',
    beginTime: '2024-01-01T10:00:00Z',
    endTime: '2024-01-01T10:00:03Z',
    speciesCode: 'spc',
    scientificName: 'Default scientific',
    commonName: 'Default common',
    confidence: 0.9,
    verified: 'unverified',
    locked: false,
    ...overrides,
  };
}

// Sentinel scientific names referenced by both the fixtures and the assertions,
// so a typo cannot silently desync the two.
const FRESH_SCIENTIFIC = 'Fresh-sci-B';
const STALE_SCIENTIFIC = 'Stale-sci-A';

describe('DetectionDetail all-time species count', () => {
  beforeEach(() => {
    vi.mocked(fetchWithCSRF).mockReset();
    vi.mocked(fetchWithCSRF).mockResolvedValue({ total: 12345 });
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/api/v2/detections/one')) {
          return Promise.resolve(
            jsonResponse(
              makeDetection({ scientificName: 'Cyanocitta cristata', commonName: 'Blue Jay' })
            )
          );
        }
        if (url.endsWith('/api/v2/detections/two')) {
          return Promise.resolve(
            jsonResponse(
              makeDetection({
                id: 2,
                scientificName: 'Cardinalis cardinalis',
                commonName: 'Northern Cardinal',
              })
            )
          );
        }
        return Promise.resolve(jsonResponse({}));
      })
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.mocked(fetchWithCSRF).mockReset();
    vi.mocked(fetchWithCSRF).mockResolvedValue({ total: 0 });
  });

  it('shows the full-history total in the species box and requests only one result', async () => {
    const { container } = detailTest.render({ detectionId: 'one' });
    await waitFor(() => expect(within(container).getByText('12,345')).toBeInTheDocument());
    const count = within(container).getByText('12,345');
    const box = count.closest('.hero-identity-card');
    expect(box?.querySelector('a[href="https://ebird.org/species/blujay"]')).not.toBeNull();
    const request = vi.mocked(fetchWithCSRF).mock.calls.at(0);
    const url = new URL(String(request?.[0]), 'http://birdnet.invalid');
    expect(url.searchParams.get('species')).toBe('Cyanocitta cristata');
    expect(url.searchParams.get('queryType')).toBe('species');
    expect(url.searchParams.get('numResults')).toBe('1');
    expect(url.searchParams.has('date')).toBe(false);
    expect(url.searchParams.has('start_date')).toBe(false);
    expect(url.searchParams.has('end_date')).toBe(false);
  });

  it('updates the sourced fun fact when moving between species', async () => {
    const { container, rerender } = detailTest.render({ detectionId: 'one' });
    await waitFor(() =>
      expect(within(container).getByText(/Blue Jays are not blue because/)).toBeInTheDocument()
    );
    const section = container.querySelector('section[aria-labelledby="fun-fact-heading"]');
    expect(section?.querySelector('a')).toHaveAttribute(
      'href',
      'https://www.allaboutbirds.org/guide/Blue_Jay/overview'
    );
    await rerender({ detectionId: 'two' });
    await waitFor(() =>
      expect(within(container).getByText(/A cardinal may spend hours/)).toBeInTheDocument()
    );
    expect(within(container).queryByText(/Blue Jays are not blue because/)).not.toBeInTheDocument();
  });

  it('displays a valid zero count', async () => {
    vi.mocked(fetchWithCSRF).mockResolvedValue({ total: 0 });
    const { container } = detailTest.render({ detectionId: 'one' });
    await waitFor(() =>
      expect(container.querySelector('.species-lifetime-count strong')).toHaveTextContent('0')
    );
  });

  it('links birds outside the former short list directly to eBird', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(
      jsonResponse(
        makeDetection({ scientificName: 'Turdus migratorius', commonName: 'American Robin' })
      )
    );
    const { container } = detailTest.render({ detectionId: 'one' });
    await waitFor(() =>
      expect(
        within(container).getByRole('link', {
          name: 'detections.detail.resources.viewEbirdAria',
        })
      ).toHaveAttribute('href', 'https://ebird.org/species/amerob')
    );
  });

  it('offers a retry on failure instead of displaying a false zero', async () => {
    vi.mocked(fetchWithCSRF).mockRejectedValueOnce(new Error('Offline'));
    const { container } = detailTest.render({ detectionId: 'one' });
    await waitFor(() =>
      expect(within(container).getByRole('button', { name: 'common.retry' })).toBeInTheDocument()
    );
    expect(container.querySelector('.species-lifetime-count strong')).toHaveTextContent(
      'common.unknown'
    );
    vi.mocked(fetchWithCSRF).mockResolvedValue({ total: 12 });
    await fireEvent.click(within(container).getByRole('button', { name: 'common.retry' }));
    await waitFor(() =>
      expect(container.querySelector('.species-lifetime-count strong')).toHaveTextContent('12')
    );
  });

  it('drops a stale count when navigating to another species', async () => {
    let resolveOld: ((value: { total: number }) => void) | undefined;
    vi.mocked(fetchWithCSRF).mockReturnValueOnce(
      new Promise(resolve => {
        resolveOld = resolve;
      })
    );
    vi.mocked(fetchWithCSRF).mockResolvedValue({ total: 7 });
    const { container, rerender } = detailTest.render({ detectionId: 'one' });
    await waitFor(() => expect(fetchWithCSRF).toHaveBeenCalledTimes(1));
    const oldSignal = vi.mocked(fetchWithCSRF).mock.calls[0]?.[1]?.signal;
    await rerender({ detectionId: 'two' });
    await waitFor(() =>
      expect(container.querySelector('.species-lifetime-count strong')).toHaveTextContent('7')
    );
    expect(oldSignal?.aborted).toBe(true);
    resolveOld?.({ total: 999 });
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(container.querySelector('.species-lifetime-count strong')).toHaveTextContent('7');
  });
});

/** Minimal fetch Response stub carrying a JSON body. */
function jsonResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    json: () => Promise.resolve(body),
    // Serialize lazily and reject (never throw synchronously) so this
    // Promise-returning method honors its contract even on a non-serializable body.
    text: () => {
      try {
        return Promise.resolve(JSON.stringify(body));
      } catch (error) {
        return Promise.reject(error instanceof Error ? error : new Error(String(error)));
      }
    },
  } as unknown as Response;
}

describe('DetectionDetail stale-response race (#978)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  // Regression: navigating from detection A to B while A's request is still in
  // flight must not let A's late response overwrite B. The fix captures the
  // AbortController signal locally and checks the captured signal (not the shared
  // controller reference, which by then points at B's non-aborted controller).
  it('does not let a stale detection response overwrite a newer one', async () => {
    let resolveStale!: (r: Response) => void;
    const staleResponse = new Promise<Response>(resolve => {
      resolveStale = resolve;
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        // Detection A: held in flight until we resolve it manually (after switching to B).
        if (url.includes('/api/v2/detections/det-a')) {
          return staleResponse;
        }
        // Detection B: resolves immediately and becomes the current detection.
        if (url.includes('/api/v2/detections/det-b')) {
          return Promise.resolve(
            jsonResponse(
              makeDetection({ id: 2, scientificName: FRESH_SCIENTIFIC, commonName: 'Fresh B' })
            )
          );
        }
        // Secondary species/taxonomy/attribution endpoints: irrelevant here.
        return Promise.resolve(jsonResponse({}));
      })
    );

    const { container, rerender } = detailTest.render({ detectionId: 'det-a' });

    // Switch to detection B before A resolves.
    await rerender({ detectionId: 'det-b' });
    await waitFor(() => {
      expect(container.textContent).toContain(FRESH_SCIENTIFIC);
    });

    // A's response now arrives late; the captured-signal guard must drop it.
    resolveStale(
      jsonResponse(
        makeDetection({ id: 1, scientificName: STALE_SCIENTIFIC, commonName: 'Stale A' })
      )
    );
    // Flush the production stale-handling path: await the promise it awaits, then
    // a macrotask so every microtask hop (response.json, the captured-signal
    // guard) and the Svelte DOM flush complete before asserting. A microtask-only
    // flush (await tick) under-drains and lets the negative assertion fire early.
    await staleResponse;
    await new Promise(resolve => setTimeout(resolve, 0));

    expect(container.textContent).toContain(FRESH_SCIENTIFIC);
    expect(container.textContent).not.toContain(STALE_SCIENTIFIC);
  });
});

describe('DetectionDetail audio download', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('uses the ID-based endpoint when downloading the original audio', async () => {
    const detection = makeDetection({
      id: 1239,
      scientificName: 'Phalaenoptilus nuttallii',
      commonName: 'Common Poorwill',
      clipName: 'phalaenoptilus_nuttallii_88p_20260720T051601Z.m4a',
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        if (String(input).includes('/api/v2/detections/1239')) {
          return Promise.resolve(jsonResponse(detection));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );

    const { container } = detailTest.render({ detectionId: '1239' });

    await waitFor(() => {
      expect(container.querySelector('a.meta-download')).not.toBeNull();
    });

    const downloadLink = container.querySelector<HTMLAnchorElement>('a.meta-download');
    expect(downloadLink?.getAttribute('href')).toBe('/api/v2/audio/1239');
    // Keep the attribute valueless so the response's Content-Disposition header
    // supplies the canonical filename and extension.
    expect(downloadLink).toHaveAttribute('download', '');
  });

  it('downloads the denoised clip when a playback denoise default is set', async () => {
    const detection = makeDetection({
      id: 1240,
      scientificName: 'Phalaenoptilus nuttallii',
      commonName: 'Common Poorwill',
      clipName: 'phalaenoptilus_nuttallii_88p_20260720T051601Z.m4a',
    });
    appState.playbackDenoise = 'light-medium';

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        if (String(input).includes('/api/v2/detections/1240')) {
          return Promise.resolve(jsonResponse(detection));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );

    try {
      const { container } = detailTest.render({ detectionId: '1240' });

      await waitFor(() => {
        expect(container.querySelector('a.meta-download')).not.toBeNull();
      });

      expect(container.querySelector('a.meta-download')?.getAttribute('href')).toBe(
        '/api/v2/audio/1240?denoise=light-medium'
      );
    } finally {
      appState.playbackDenoise = '';
    }
  });

  it('passes the clip sample rate from the detail response to the player', async () => {
    const detection = makeDetection({
      id: 1242,
      clipName: 'bat_1242.wav',
      modelType: 'bat',
      clipSampleRate: 384_000,
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        if (String(input).includes('/api/v2/detections/1242')) {
          return Promise.resolve(jsonResponse(detection));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );

    detailTest.render({ detectionId: '1242' });

    await waitFor(() => {
      expect(vi.mocked(AudioPlayer)).toHaveBeenCalled();
    });
    // A Svelte 5 component is called as (internals, props); the legacy typings
    // describe a one-argument constructor, so read the call as a plain list.
    const lastCall: unknown[] | undefined = vi.mocked(AudioPlayer).mock.calls.at(-1);
    expect(lastCall?.[1]).toMatchObject({
      modelType: 'bat',
      clipSampleRate: 384_000,
    });
  });

  it('lets the player render the spectrogram from the denoised clip', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) =>
        Promise.resolve(
          jsonResponse(
            String(input).includes('/api/v2/detections/1243')
              ? makeDetection({ id: 1243, clipName: 'clip_1243.wav' })
              : {}
          )
        )
      )
    );

    detailTest.render({ detectionId: '1243' });

    await waitFor(() => {
      expect(vi.mocked(AudioPlayer)).toHaveBeenCalled();
    });
    const lastCall: unknown[] | undefined = vi.mocked(AudioPlayer).mock.calls.at(-1);
    expect(lastCall?.[1]).toMatchObject({ spectrogramFollowsDenoise: true });
  });

  it('labels the media region as an audio recording when the detection has a clip', async () => {
    const detection = makeDetection({
      id: 1241,
      scientificName: 'Phalaenoptilus nuttallii',
      commonName: 'Common Poorwill',
      clipName: 'phalaenoptilus_nuttallii_88p_20260720T051601Z.m4a',
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        if (String(input).includes('/api/v2/detections/1241')) {
          return Promise.resolve(jsonResponse(detection));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );

    const { container } = detailTest.render({ detectionId: '1241' });

    await waitFor(() => {
      expect(container.querySelector('section[aria-labelledby="media-heading"]')).not.toBeNull();
    });

    expect(
      container
        .querySelector('section[aria-labelledby="media-heading"] [role="region"]')
        ?.getAttribute('aria-label')
    ).toBe('detections.detail.aria.audioRecordingFor');
    // Positive control: the automocked player records its render, so the negative assertion in the
    // spectrogram-only test can fail.
    expect(vi.mocked(AudioPlayer)).toHaveBeenCalled();
  });
});

describe('DetectionDetail spectrogram-only detection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('shows the kept spectrogram image without a player or download link', async () => {
    const detection = makeDetection({
      id: 1240,
      scientificName: 'Phalaenoptilus nuttallii',
      commonName: 'Common Poorwill',
      clipName: '',
      spectrogramOnly: true,
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        if (String(input).includes('/api/v2/detections/1240')) {
          return Promise.resolve(jsonResponse(detection));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );

    const { container } = detailTest.render({ detectionId: '1240' });

    await waitFor(() => {
      expect(container.querySelector('img.spectrogram-img')).not.toBeNull();
    });

    expect(container.querySelector('img.spectrogram-img')?.getAttribute('src')).toContain(
      '/api/v2/spectrogram/1240?size=lg&raw=false'
    );
    expect(container.querySelector('a.meta-download')).toBeNull();
    expect(container.querySelector('#media-heading')).not.toBeNull();
    // The region names the image, not an audio recording that no longer exists.
    expect(
      container
        .querySelector('section[aria-labelledby="media-heading"] [role="region"]')
        ?.getAttribute('aria-label')
    ).toBe('components.audio.spectrogramForSpecies');
    expect(vi.mocked(AudioPlayer)).not.toHaveBeenCalled();
  });
});

describe('DetectionDetail rarity location coordinates', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  // Render the detail view with a species-rarity payload, stubbing the detection and the
  // species-info endpoint (which carries rarity) and ignoring everything else.
  function renderWithRarity(rarity: Record<string, unknown>) {
    const detection = makeDetection({
      id: 77,
      scientificName: 'Turdus merula',
      commonName: 'Blackbird',
    });
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/v2/detections/77')) {
          return Promise.resolve(jsonResponse(detection));
        }
        // The species-info endpoint (not /species/taxonomy) supplies rarity.
        if (url.includes('/api/v2/species?scientific_name=')) {
          return Promise.resolve(jsonResponse({ scientific_name: 'Turdus merula', rarity }));
        }
        return Promise.resolve(jsonResponse({}));
      })
    );
    return detailTest.render({ detectionId: '77' });
  }

  function raritySection(container: HTMLElement): HTMLElement | null {
    return container.querySelector<HTMLElement>('section[aria-labelledby="rarity-heading"]');
  }

  // A station configured at exactly 0.0 latitude/longitude (equator / prime meridian). The
  // API now sends latitude:0 / longitude:0 (previously dropped by float64+omitempty), and
  // the component must render the based-on-location line without throwing on toFixed(0).
  it('renders the location line when coordinates are exactly 0', async () => {
    const { container } = renderWithRarity({
      status: 'rare',
      score: 0.08,
      location_based: true,
      latitude: 0,
      longitude: 0,
      date: '2024-06-15',
      threshold_applied: 0.05,
    });

    await waitFor(() => {
      expect(raritySection(container)).not.toBeNull();
    });

    // The based-on-location paragraph is the only <p> inside the rarity section.
    expect(raritySection(container)?.querySelectorAll('p')).toHaveLength(1);
  });

  // Defensive: if the API ever reports location_based while omitting the coordinates (a
  // contract violation), the != null guard must hide the line instead of crashing on
  // undefined.toFixed. The rarity status/score still render.
  it('omits the location line and does not crash when coordinates are missing', async () => {
    const { container } = renderWithRarity({
      status: 'unknown',
      score: 0,
      location_based: true,
      date: '2024-06-15',
      threshold_applied: 0.05,
    });

    await waitFor(() => {
      expect(raritySection(container)).not.toBeNull();
    });

    const section = raritySection(container);
    expect(section?.querySelector('.rarity-label')).not.toBeNull();
    expect(section?.querySelectorAll('p')).toHaveLength(0);
  });
});
